"""4번째 칸 — delivery: PR·커밋·워크플로·로그 파일·JSON 매니페스트·원격 URL 전달 흔적 확인."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path

from ..jsonptr import json_pointer_get
from .httpclient import github_api_get, github_error_message, http_get
from .result import CheckResult


def _resolve(path_str: str, root: Path) -> Path:
    p = Path(path_str).expanduser()
    return p if p.is_absolute() else (root / p)


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _ev(ev_type: str, ok: bool, summary: str, detail: dict | None = None, problems: list[str] | None = None) -> dict:
    return {
        "type": ev_type,
        "status": "PASS" if ok else "FAIL",
        "summary": summary,
        "detail": detail or {},
        "problems": problems or [],
    }


def _evidence_commit(ev: dict) -> dict:
    repo = ev["repo"]
    sha = ev["sha"]
    branch = ev.get("branch")
    want_path = ev.get("path")
    msg_needle = ev.get("message_contains")
    problems: list[str] = []
    detail: dict = {"repo": repo, "sha": sha}
    res, data = github_api_get(f"/repos/{repo}/commits/{sha}")
    if res.error and res.status is None:
        return _ev("commit", False, f"{repo}@{sha[:7]}", detail, [f"GitHub API 요청 실패: {res.error}"])
    if res.status != 200 or not isinstance(data, dict):
        msg = github_error_message(data)
        return _ev(
            "commit",
            False,
            f"{repo}@{sha[:7]}",
            detail,
            [f"커밋 조회 HTTP {res.status}" + (f" · {msg}" if msg else "")],
        )
    full_sha = data.get("sha") or sha
    commit = data.get("commit") if isinstance(data.get("commit"), dict) else {}
    committer = commit.get("committer") if isinstance(commit.get("committer"), dict) else {}
    author = commit.get("author") if isinstance(commit.get("author"), dict) else {}
    date = committer.get("date") or author.get("date")
    message = (commit.get("message") or "").strip()
    first_line = message.splitlines()[0] if message else ""
    files = [f.get("filename") for f in (data.get("files") or []) if isinstance(f, dict)]
    detail.update({"sha": full_sha, "date": date, "message": first_line, "files": files[:20]})
    if want_path and want_path not in files:
        if len(files) >= 300:
            problems.append(f"커밋 파일 목록이 300개로 잘려 '{want_path}' 확인 불가")
        else:
            problems.append(f"커밋에 파일 없음: {want_path}")
    if msg_needle and msg_needle not in message:
        problems.append(f"커밋 메시지에 {msg_needle!r} 없음")
    if branch:
        cres, cdata = github_api_get(f"/repos/{repo}/compare/{branch}...{full_sha}")
        cstatus = cdata.get("status") if isinstance(cdata, dict) else None
        detail["branch"] = branch
        detail["compare_status"] = cstatus
        if cres.error and cres.status is None:
            problems.append(f"브랜치 포함 확인 요청 실패: {cres.error}")
        elif cres.status != 200:
            problems.append(f"브랜치 비교 HTTP {cres.status}")
        elif cstatus not in ("identical", "behind"):
            problems.append(f"커밋이 {branch}에 포함되지 않음 (compare status={cstatus})")
    summary = f"커밋 {full_sha[:7]} — {first_line}" + (f" @ {branch}" if branch else "")
    return _ev("commit", not problems, summary, detail, problems)


def _evidence_pr(ev: dict) -> dict:
    repo = ev["repo"]
    number = int(ev["number"])
    require_merged = ev.get("require_merged", True)
    want_path = ev.get("path")
    problems: list[str] = []
    detail: dict = {"repo": repo, "number": number}
    res, data = github_api_get(f"/repos/{repo}/pulls/{number}")
    if res.error and res.status is None:
        return _ev("pr", False, f"{repo}#{number}", detail, [f"GitHub API 요청 실패: {res.error}"])
    if res.status != 200 or not isinstance(data, dict):
        msg = github_error_message(data)
        return _ev("pr", False, f"{repo}#{number}", detail, [f"PR 조회 HTTP {res.status}" + (f" · {msg}" if msg else "")])
    state = data.get("state")
    merged = bool(data.get("merged"))
    title = data.get("title") or ""
    detail.update(
        {
            "state": state,
            "merged": merged,
            "merged_at": data.get("merged_at"),
            "title": title,
            "html_url": data.get("html_url"),
        }
    )
    if require_merged and not merged:
        problems.append(f"PR #{number} 미머지 (state={state})")
    if want_path:
        fres, fdata = github_api_get(f"/repos/{repo}/pulls/{number}/files?per_page=100")
        names = [f.get("filename") for f in fdata if isinstance(f, dict)] if isinstance(fdata, list) else []
        if fres.error and fres.status is None:
            problems.append(f"PR 파일 목록 요청 실패: {fres.error}")
        elif fres.status != 200:
            problems.append(f"PR 파일 목록 HTTP {fres.status}")
        elif want_path not in names:
            problems.append(f"PR에 파일 없음: {want_path}")
    summary = f"PR #{number} {state}{' · merged' if merged else ''} — {title}".strip()
    return _ev("pr", not problems, summary, detail, problems)


def _evidence_log_file(ev: dict, root: Path) -> dict:
    path_str = ev["path"]
    p = _resolve(path_str, root)
    problems: list[str] = []
    detail: dict = {"path": path_str}
    size = None
    if not p.exists():
        problems.append("로그 파일 없음")
    elif not p.is_file():
        problems.append("파일이 아님(디렉터리)")
    else:
        try:
            size = p.stat().st_size
            detail["bytes"] = size
            if size == 0:
                problems.append("빈 로그 파일(0바이트)")
            else:
                text = p.read_text(encoding="utf-8", errors="replace")
                for needle in _as_list(ev.get("must_contain")):
                    if needle not in text:
                        problems.append(f"필수 문구 없음: {needle[:60]!r}")
                if ev.get("regex"):
                    try:
                        if re.search(ev["regex"], text, re.MULTILINE) is None:
                            problems.append("regex와 일치하는 내용 없음")
                    except re.error as exc:
                        problems.append(f"regex 오류: {exc}")
        except OSError as exc:
            problems.append(f"로그 파일을 읽을 수 없음: {exc}")
    summary = f"로그 파일 {path_str}" + (f" ({size}B)" if isinstance(size, int) else "")
    return _ev("log_file", not problems, summary, detail, problems)


def _evidence_manifest(ev: dict, root: Path) -> dict:
    path_str = ev["path"]
    pointer = ev.get("pointer", "") or ""
    p = _resolve(path_str, root)
    problems: list[str] = []
    detail: dict = {"path": path_str, "pointer": pointer}
    if not p.exists():
        problems.append("매니페스트 파일 없음")
        return _ev("manifest", False, f"매니페스트 {path_str}", detail, problems)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        problems.append(f"JSON 파싱 실패: {exc}")
        return _ev("manifest", False, f"매니페스트 {path_str}", detail, problems)
    try:
        value = json_pointer_get(data, pointer)
    except KeyError as exc:
        problems.append(str(exc).strip("'\""))
        return _ev("manifest", False, f"매니페스트 {path_str}#{pointer}", detail, problems)
    try:
        preview = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        preview = repr(value)
    detail["value_preview"] = preview[:300]
    if "equals" in ev:
        if value != ev["equals"]:
            problems.append(f"값 불일치: {preview[:80]} ≠ {ev['equals']!r}")
    elif value is None or value is False or value == "" or value == [] or value == {}:
        problems.append("값이 비어 있음")
    summary = f"매니페스트 {path_str}#{pointer or '/'}"
    return _ev("manifest", not problems, summary, detail, problems)


def _evidence_remote_url(ev: dict) -> dict:
    url = ev["url"]
    min_bytes = int(ev.get("min_bytes", 1))
    problems: list[str] = []
    res = http_get(url, timeout=20)
    detail: dict = {"url": url, "http_status": res.status, "bytes": len(res.body)}
    if res.error and res.status is None:
        problems.append(res.error if res.error_kind == "timeout" else f"요청 실패: {res.error}")
    elif res.status != 200:
        problems.append(f"HTTP {res.status}")
    else:
        detail["content_type"] = res.content_type
        if len(res.body) < min_bytes:
            problems.append(f"본문 {len(res.body)}B < 최소 {min_bytes}B")
        text = res.body.decode("utf-8", errors="replace")
        for needle in _as_list(ev.get("must_contain")):
            if needle not in text:
                problems.append(f"필수 문구 없음: {needle[:60]!r}")
    summary = f"원격 URL {res.status if res.status is not None else '실패'} ({len(res.body):,}B) — {url}"
    return _ev("remote_url", not problems, summary, detail, problems)


def _evidence_workflow_run(ev: dict) -> dict:
    repo = ev["repo"]
    workflow = ev["workflow"]
    sha = ev.get("sha")
    conclusion = ev.get("conclusion", "success")
    path = f"/repos/{repo}/actions/runs?per_page=100"
    if sha:
        path += f"&head_sha={sha}"
    detail: dict = {"repo": repo, "workflow": workflow, "sha": sha, "conclusion": conclusion}
    res, data = github_api_get(path)
    if res.error and res.status is None:
        return _ev("workflow_run", False, f"워크플로 {workflow}", detail, [f"GitHub API 요청 실패: {res.error}"])
    if res.status != 200 or not isinstance(data, dict):
        msg = github_error_message(data)
        return _ev("workflow_run", False, f"워크플로 {workflow}", detail, [f"워크플로 실행 조회 HTTP {res.status}" + (f" · {msg}" if msg else "")])
    runs = data.get("workflow_runs") if isinstance(data.get("workflow_runs"), list) else []
    matches = [
        r
        for r in runs
        if isinstance(r, dict)
        and r.get("name") == workflow
        and r.get("status") == "completed"
        and r.get("conclusion") == conclusion
    ]
    if not matches:
        problems = [
            f"워크플로 {workflow!r} {conclusion} 실행 없음"
            + (f" (head_sha={sha[:7]})" if sha else "")
        ]
        return _ev("workflow_run", False, f"워크플로 {workflow!r}", detail, problems)
    chosen = matches[0]
    detail.update(
        {
            "run_id": chosen.get("id"),
            "html_url": chosen.get("html_url"),
            "head_sha": chosen.get("head_sha"),
            "created_at": chosen.get("created_at"),
            "updated_at": chosen.get("updated_at"),
            "matched_runs": len(matches),
        }
    )
    summary = f"워크플로 {workflow!r} {conclusion} (run {chosen.get('id')})"
    return _ev("workflow_run", True, summary, detail, [])


def _check_evidence(ev: dict, root: Path) -> dict:
    etype = ev["type"]
    try:
        if etype == "commit":
            return _evidence_commit(ev)
        if etype == "pr":
            return _evidence_pr(ev)
        if etype == "log_file":
            return _evidence_log_file(ev, root)
        if etype == "manifest":
            return _evidence_manifest(ev, root)
        if etype == "remote_url":
            return _evidence_remote_url(ev)
        if etype == "workflow_run":
            return _evidence_workflow_run(ev)
    except Exception as exc:  # noqa: BLE001 - 증거 하나의 예외가 검수 전체를 깨지 않게
        return _ev(etype, False, f"{etype} 확인 중 예외", {}, [f"확인 중 예외: {type(exc).__name__}: {exc}"])
    return _ev(str(etype), False, f"알 수 없는 증거 유형: {etype}", {}, [f"알 수 없는 증거 유형: {etype}"])


def run_delivery_check(config: dict, root: Path, root_label: str, now: datetime) -> CheckResult:
    start = time.monotonic()
    mode = config.get("mode", "all")
    on_missing = config.get("on_missing", "FAIL")
    results = [_check_evidence(ev, root) for ev in config["evidence"]]
    total = len(results)
    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = total - passed
    ok = (failed == 0) if mode == "all" else (passed >= 1)
    if ok:
        status = "PASS"
        message = f"전달 증거 {passed}/{total} 확인 ({mode})"
    else:
        status = on_missing
        first = next(r for r in results if r["status"] != "PASS")
        prefix = "전달 증거 미확인(경고)" if status == "WARN" else "전달 증거 확인 실패"
        message = f"{prefix}: {first['type']} ({passed}/{total})"
    details = {
        "mode": mode,
        "on_missing": on_missing,
        "total": total,
        "passed": passed,
        "failed": failed,
        "evidence": results,
    }
    return CheckResult(status, message, details, duration_ms=int((time.monotonic() - start) * 1000))
