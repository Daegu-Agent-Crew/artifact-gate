"""4번째 칸 — delivery: PR·커밋·워크플로·로그 파일·JSON 매니페스트·원격 URL 전달 흔적 확인."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import quote

from ..jsonptr import json_pointer_get
from .httpclient import github_api_get, github_error_message, http_get
from .result import CheckResult

LATEST_TOKENS = ("head", "latest")


def _has_glob(pattern: str) -> bool:
    return any(ch in pattern for ch in "*?[")


def _first_commit_sha(repo: str, branch: str | None, path: str | None):
    """branch(비우면 저장소 기본 브랜치)의 최신 커밋 sha. path가 있으면 그 경로를 바꾼 최신 커밋."""
    params = ["per_page=1"]
    if branch:
        params.append(f"sha={quote(branch, safe='')}")
    if path:
        params.append(f"path={quote(path, safe='/')}")
    res, data = github_api_get(f"/repos/{repo}/commits?" + "&".join(params))
    if res.error and res.status is None:
        return None, f"GitHub API 요청 실패: {res.error}"
    if res.status != 200 or not isinstance(data, list):
        msg = github_error_message(data)
        return None, f"커밋 목록 HTTP {res.status}" + (f" · {msg}" if msg else "")
    if not data:
        return None, "해당 브랜치·경로에 커밋 없음" + (f" (path={path})" if path else "")
    first = data[0] if isinstance(data[0], dict) else {}
    sha = first.get("sha")
    if not isinstance(sha, str) or not sha:
        return None, "커밋 응답에 sha 없음"
    return sha, None


def _resolve_latest_commit(repo: str, branch: str | None, path: str | None, limit: int = 30):
    """branch의 최신 커밋 중 path(glob 가능)를 바꾼 최신 커밋을 찾는다.

    반환: (sha | None, detail dict, problems list)
    """
    detail: dict = {"resolved": "latest"}
    if branch:
        detail["branch"] = branch
    if path and _has_glob(path):
        params = ["per_page=100"]
        if branch:
            params.append(f"sha={quote(branch, safe='')}")
        res, data = github_api_get(f"/repos/{repo}/commits?" + "&".join(params))
        if res.error and res.status is None:
            return None, detail, [f"GitHub API 요청 실패: {res.error}"]
        if res.status != 200 or not isinstance(data, list):
            msg = github_error_message(data)
            return None, detail, [f"커밋 목록 HTTP {res.status}" + (f" · {msg}" if msg else "")]
        if not data:
            return None, detail, ["브랜치에 커밋 없음"]
        scanned = 0
        for item in data[:limit]:
            sha = item.get("sha") if isinstance(item, dict) else None
            if not isinstance(sha, str) or not sha:
                continue
            scanned += 1
            dres, ddata = github_api_get(f"/repos/{repo}/commits/{sha}")
            if dres.status != 200 or not isinstance(ddata, dict):
                continue
            files = [
                f.get("filename")
                for f in (ddata.get("files") or [])
                if isinstance(f, dict) and isinstance(f.get("filename"), str)
            ]
            if any(fnmatchcase(fn, path) for fn in files):
                detail["scanned_commits"] = scanned
                detail["resolved_path"] = next(fn for fn in files if fnmatchcase(fn, path))
                return sha, detail, []
        detail["scanned_commits"] = scanned
        return None, detail, [f"최근 커밋 {scanned}개에서 path 패턴과 일치하는 커밋 없음: {path}"]
    sha, err = _first_commit_sha(repo, branch, path if path else None)
    if err:
        detail["scanned_commits"] = 0
        return None, detail, [err]
    return sha, detail, []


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
    requested_sha = ev.get("sha")
    branch = ev.get("branch")
    want_path = ev.get("path")
    msg_needle = ev.get("message_contains")
    problems: list[str] = []
    detail: dict = {"repo": repo, "sha": requested_sha}
    sha = requested_sha
    if sha is None or str(sha).strip().lower() in LATEST_TOKENS:
        resolved_sha, res_detail, res_problems = _resolve_latest_commit(repo, branch, want_path)
        detail.update(res_detail)
        if res_problems or not resolved_sha:
            return _ev(
                "commit",
                False,
                f"{repo} 최신 커밋 확인 실패",
                detail,
                res_problems or ["최신 커밋을 찾지 못함"],
            )
        sha = resolved_sha
        detail["sha"] = sha
    res, data = github_api_get(f"/repos/{repo}/commits/{sha}")
    if res.error and res.status is None:
        return _ev("commit", False, f"{repo}@{str(sha)[:7]}", detail, [f"GitHub API 요청 실패: {res.error}"])
    if res.status != 200 or not isinstance(data, dict):
        msg = github_error_message(data)
        return _ev(
            "commit",
            False,
            f"{repo}@{str(sha)[:7]}",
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
    files = [f.get("filename") for f in (data.get("files") or []) if isinstance(f, dict) and f.get("filename")]
    detail.update({"sha": full_sha, "date": date, "message": first_line, "files": files[:20]})
    if want_path:
        detail["requested_path"] = want_path
        matched_files = [fn for fn in files if fnmatchcase(fn, want_path)]
        if matched_files and "resolved_path" not in detail:
            detail["resolved_path"] = matched_files[0]
    if want_path and not any(fnmatchcase(fn, want_path) for fn in files):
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
    branch = ev.get("branch")
    conclusion = ev.get("conclusion", "success")
    detail: dict = {"repo": repo, "workflow": workflow, "sha": sha, "branch": branch, "conclusion": conclusion}
    resolved_sha = None
    if sha and str(sha).strip().lower() in LATEST_TOKENS:
        # sha: HEAD / latest — branch(없으면 기본 브랜치)의 최신 커밋을 자동 확인한다.
        tip, err = _first_commit_sha(repo, branch, None)
        if err:
            return _ev("workflow_run", False, f"워크플로 {workflow}", detail, [f"최신 커밋 확인 실패: {err}"])
        resolved_sha = tip
        detail["resolved_sha"] = tip
    elif sha:
        resolved_sha = sha
    params = ["per_page=100"]
    if resolved_sha:
        params.append(f"head_sha={quote(resolved_sha, safe='')}")
    if branch:
        params.append(f"branch={quote(branch, safe='')}")
    path = f"/repos/{repo}/actions/runs?" + "&".join(params)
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
            + (f" (head_sha={str(resolved_sha)[:7]})" if resolved_sha else "")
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
    resolved = []
    for idx, (ev, r) in enumerate(zip(config["evidence"], results)):
        d = r.get("detail") or {}
        entry = None
        if ev.get("type") == "commit" and d.get("sha"):
            entry = {
                "source": f"delivery.evidence[{idx}]",
                "type": "commit",
                "resolved_commit": d.get("sha"),
                "resolved_from": "latest" if d.get("resolved") == "latest" or str(ev.get("sha") or "").lower() in LATEST_TOKENS or "sha" not in ev else "pinned",
            }
            if d.get("branch"):
                entry["branch"] = d.get("branch")
            if d.get("requested_path"):
                entry["path"] = d.get("requested_path")
            if d.get("resolved_path"):
                entry["resolved_path"] = d.get("resolved_path")
        elif ev.get("type") == "workflow_run" and d.get("run_id") is not None:
            entry = {
                "source": f"delivery.evidence[{idx}]",
                "type": "workflow_run",
                "resolved_commit": d.get("resolved_sha") or d.get("head_sha"),
                "run_id": d.get("run_id"),
                "resolved_from": "latest" if d.get("resolved_sha") else ("branch" if d.get("branch") else "latest_success"),
            }
            if d.get("branch"):
                entry["branch"] = d.get("branch")
        if entry is not None:
            resolved.append(entry)
    if resolved:
        details["resolved"] = resolved
    return CheckResult(status, message, details, duration_ms=int((time.monotonic() - start) * 1000))
