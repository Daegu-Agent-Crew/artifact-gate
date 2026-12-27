"""3번째 칸 — freshness: 파일 수정 시각 · 파일명 날짜 · 내부 날짜 · JSON 타임스탬프 · git/GitHub 커밋 시각."""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import date, datetime, time as dt_time, timezone
from pathlib import Path
from urllib.parse import quote

from ..dynamic import latest_match
from ..jsonptr import json_pointer_get
from ..timeutil import parse_iso_datetime, parse_timezone
from .httpclient import github_api_get, github_error_message, http_get
from .result import CheckResult


class SourceError(Exception):
    def __init__(self, message: str, target: str = ""):
        super().__init__(message)
        self.target = target


def _resolve(path_str: str, root: Path) -> Path:
    p = Path(path_str).expanduser()
    return p if p.is_absolute() else (root / p)


def _rel_label(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _filename_date(path: Path, tz) -> datetime:
    name = path.name
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", name) or re.search(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)", name)
    if not m:
        raise ValueError("파일명에서 날짜(YYYY-MM-DD 또는 YYYYMMDD)를 찾지 못함")
    return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=tz)


def _resolve_source(src: dict, root: Path, now: datetime):
    """(timestamp, target_label, extra)를 돌려준다. 실패는 SourceError."""
    stype = src["type"]
    fallback_tz = now.tzinfo
    extra: dict = {}
    if src.get("glob"):
        # glob: true — path 패턴과 일치하는 파일 중 가장 최신 하나를 자동 선택한다.
        pattern = src["path"]
        chosen = latest_match(root, pattern, src.get("by", "name"))
        if chosen is None:
            raise SourceError(f"패턴과 일치하는 파일 없음: {pattern}", pattern)
        rel = _rel_label(chosen, root)
        extra = {"pattern": pattern, "matched": rel, "resolved_path": rel, "by": src.get("by", "name")}
        src = {**src, "path": rel}

    if stype == "file_mtime":
        path_str = src["path"]
        p = _resolve(path_str, root)
        if not p.exists():
            raise SourceError("파일 없음", path_str)
        try:
            ts = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        except OSError as exc:
            raise SourceError(f"수정 시각을 읽을 수 없음: {exc}", path_str) from None
        return ts, path_str, extra

    if stype == "filename_date":
        path_str = src["path"]
        p = _resolve(path_str, root)
        if not p.exists():
            raise SourceError("파일 없음", path_str)
        tz = parse_timezone(src.get("timezone"), fallback_tz)
        try:
            return _filename_date(p, tz), path_str, extra
        except ValueError as exc:
            raise SourceError(str(exc), path_str) from None

    if stype == "json_timestamp":
        pointer = src.get("pointer", "") or ""
        tz = parse_timezone(src.get("timezone"), fallback_tz)
        if "url" in src:
            url = src["url"]
            target = f"{url}#{pointer}" if pointer else url
            res = http_get(url, timeout=15, accept="application/json, */*")
            if res.error and res.status is None:
                raise SourceError(f"JSON 요청 실패: {res.error}", target)
            if res.status != 200:
                raise SourceError(f"JSON HTTP {res.status}", target)
            try:
                data = json.loads(res.body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise SourceError(f"JSON 파싱 실패: {exc}", target) from None
        else:
            path_str = src["path"]
            target = f"{path_str}#{pointer}" if pointer else path_str
            p = _resolve(path_str, root)
            if not p.exists():
                raise SourceError("파일 없음", target)
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise SourceError(f"JSON 파싱 실패: {exc}", target) from None
        try:
            value = json_pointer_get(data, pointer)
        except KeyError as exc:
            raise SourceError(str(exc).strip("'\""), target) from None
        if value is None:
            raise SourceError("포인터 위치 값이 null", target)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return datetime.fromtimestamp(float(value), tz=timezone.utc), target, extra
        if isinstance(value, str):
            try:
                return parse_iso_datetime(value, default_tz=tz), target, extra
            except ValueError as exc:
                raise SourceError(f"타임스탬프 해석 실패: {value!r} ({exc})", target) from None
        raise SourceError(f"타임스탬프 형식이 아님({type(value).__name__})", target)

    if stype == "text_date":
        path_str = src["path"]
        p = _resolve(path_str, root)
        if not p.exists():
            raise SourceError("파일 없음", path_str)
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise SourceError(f"파일을 읽을 수 없음: {exc}", path_str) from None
        try:
            pattern = re.compile(src["regex"], re.MULTILINE)
        except re.error as exc:
            raise SourceError(f"정규식 오류: {exc}", path_str) from None
        m = pattern.search(text)
        if not m:
            raise SourceError("regex와 일치하는 날짜 없음", path_str)
        value = m.group(1) if pattern.groups >= 1 and m.group(1) is not None else m.group(0)
        tz = parse_timezone(src.get("timezone"), fallback_tz)
        fmt = src.get("format")
        if fmt:
            try:
                dt = datetime.strptime(value.strip(), fmt)
            except ValueError as exc:
                raise SourceError(f"날짜 형식 불일치: {value!r} ({exc})", path_str) from None
        else:
            try:
                dt = parse_iso_datetime(value, default_tz=tz)
            except ValueError:
                try:
                    dt = datetime.combine(date.fromisoformat(value.strip()), dt_time(0, 0), tzinfo=tz)
                except ValueError as exc:
                    raise SourceError(f"날짜 해석 실패: {value!r} ({exc})", path_str) from None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt, path_str, extra

    if stype == "git_commit_time":
        rel = src.get("path", "") or ""
        target = f"git:{rel or 'HEAD'}"
        cmd = ["git", "-C", str(root), "log", "-1", "--format=%H%n%cI"]
        if rel:
            cmd += ["--", rel]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        except FileNotFoundError:
            raise SourceError("git 실행 파일을 찾을 수 없음", target) from None
        except subprocess.TimeoutExpired:
            raise SourceError("git log 시간 초과", target) from None
        if proc.returncode != 0:
            msg = (proc.stderr or "").strip().splitlines()
            raise SourceError(f"git log 실패: {msg[0][:160] if msg else proc.returncode}", target)
        lines = [line for line in (proc.stdout or "").splitlines() if line.strip()]
        if not lines:
            raise SourceError("해당 경로의 커밋 기록이 없음", target)
        if len(lines) >= 2:
            extra["resolved_commit"] = lines[0].strip()
            time_str = lines[1].strip()
        else:
            time_str = lines[0].strip()
        try:
            ts = parse_iso_datetime(time_str, default_tz=fallback_tz)
        except ValueError as exc:
            raise SourceError(f"커밋 시각 해석 실패: {time_str!r} ({exc})", target) from None
        return ts, target, extra

    if stype == "github_commit_time":
        # 로컬 git 이력이 없는 shallow 체크아웃에서도 동작하는 커밋 시각 (GitHub API).
        repo = src["repo"]
        branch = src.get("branch")
        rel_path = src.get("path", "") or ""
        target = f"github:{repo}@{branch or 'default'}:{rel_path or 'HEAD'}"
        if src.get("glob") and not rel_path:
            raise SourceError("github_commit_time glob에는 path가 필요합니다", target)
        params = ["per_page=1"]
        if branch:
            params.append(f"sha={quote(branch, safe='')}")
        if rel_path:
            params.append(f"path={quote(rel_path, safe='/')}")
        res, data = github_api_get(f"/repos/{repo}/commits?" + "&".join(params))
        if res.error and res.status is None:
            raise SourceError(f"GitHub API 요청 실패: {res.error}", target)
        if res.status != 200 or not isinstance(data, list):
            msg = github_error_message(data)
            raise SourceError(f"커밋 조회 HTTP {res.status}" + (f" · {msg}" if msg else ""), target)
        if not data:
            raise SourceError("해당 경로의 커밋 기록이 없음" + (f": {rel_path}" if rel_path else ""), target)
        first = data[0] if isinstance(data[0], dict) else {}
        commit = first.get("commit") if isinstance(first.get("commit"), dict) else {}
        committer = commit.get("committer") if isinstance(commit.get("committer"), dict) else {}
        author = commit.get("author") if isinstance(commit.get("author"), dict) else {}
        date_str = committer.get("date") or author.get("date")
        if not date_str:
            raise SourceError("커밋 응답에 시각이 없음", target)
        try:
            ts = parse_iso_datetime(date_str, default_tz=fallback_tz)
        except ValueError as exc:
            raise SourceError(f"커밋 시각 해석 실패: {date_str!r} ({exc})", target) from None
        sha = first.get("sha")
        if isinstance(sha, str) and sha:
            extra["resolved_commit"] = sha
        return ts, target, extra

    raise SourceError(f"알 수 없는 freshness 소스 유형: {stype}")


def _check_source(src: dict, root: Path, now: datetime, max_age_hours: float) -> dict:
    stype = src["type"]
    target = _fallback_target(src)
    problems: list[str] = []
    ts = None
    extra: dict = {}
    if src.get("glob"):
        extra["pattern"] = src["path"]
        extra["by"] = src.get("by", "name")
    try:
        ts, target, resolved_extra = _resolve_source(src, root, now)
        extra.update(resolved_extra)
    except SourceError as exc:
        if exc.target:
            target = exc.target
        problems.append(str(exc))
    age_hours = None
    if ts is not None:
        now_utc = now.astimezone(timezone.utc)
        age = (now_utc - ts.astimezone(timezone.utc)).total_seconds() / 3600.0
        age_hours = round(age, 2)
        if age < -0.0833:  # 5분 넘게 미래
            problems.append(f"미래 시각({abs(age) * 60:.0f}분 뒤)")
        else:
            if age < 0:
                age = 0.0
                age_hours = 0.0
            if age > max_age_hours:
                problems.append(f"신선도 초과: {age:.1f}h > {max_age_hours:g}h")
    result = {
        "type": stype,
        "target": target,
        "timestamp": ts.isoformat(timespec="seconds") if ts is not None else None,
        "age_hours": age_hours,
        "max_age_hours": max_age_hours,
        "status": "PASS" if not problems else "FAIL",
        "problems": problems,
    }
    result.update(extra)
    return result


def _fallback_target(src: dict) -> str:
    if "path" in src:
        return str(src["path"])
    if "url" in src:
        return str(src["url"])
    return str(src.get("type", "?"))


def run_freshness_check(config: dict, root: Path, root_label: str, now: datetime) -> CheckResult:
    start = time.monotonic()
    max_age = float(config["max_age_hours"])
    mode = config.get("mode", "all")
    source_results = [_check_source(src, root, now, max_age) for src in config["sources"]]
    total = len(source_results)
    passed = sum(1 for r in source_results if r["status"] == "PASS")
    failed = total - passed
    ages = [r["age_hours"] for r in source_results if r["status"] == "PASS" and r["age_hours"] is not None]
    if mode == "all":
        ok = failed == 0
    else:  # newest
        ok = passed > 0
    if ok:
        status = "PASS"
        if mode == "newest":
            message = f"최신 {min(ages):.1f}h ≤ {max_age:g}h ({passed}/{total} 소스)"
        elif total == 1 and ages:
            message = f"{ages[0]:.1f}h ≤ {max_age:g}h"
        else:
            message = f"{passed}/{total} 소스 신선 (≤ {max_age:g}h, 최장 {max(ages):.1f}h)"
    else:
        status = "FAIL"
        if failed:
            first = next(r for r in source_results if r["status"] != "PASS")
            message = f"{passed}/{total} 소스 신선 · 실패: {first['target']}"
        else:
            message = "신선한 소스 없음"
    resolved = []
    for idx, r in enumerate(source_results):
        if not (r.get("resolved_path") or r.get("resolved_commit")):
            continue
        entry = {"source": f"freshness.sources[{idx}]", "type": r["type"]}
        if r.get("pattern"):
            entry["pattern"] = r["pattern"]
            entry["by"] = r.get("by")
        if r.get("resolved_path"):
            entry["resolved_path"] = r["resolved_path"]
        if r.get("resolved_commit"):
            entry["resolved_commit"] = r["resolved_commit"]
        resolved.append(entry)
    details = {
        "max_age_hours": config["max_age_hours"],
        "mode": mode,
        "now": now.isoformat(timespec="seconds"),
        "total": total,
        "passed": passed,
        "failed": failed,
        "sources": source_results,
    }
    if resolved:
        details["resolved"] = resolved
    return CheckResult(status, message, details, duration_ms=int((time.monotonic() - start) * 1000))
