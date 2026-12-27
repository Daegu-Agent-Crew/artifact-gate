"""3번째 칸 — freshness: 파일 수정 시각 · 파일명 날짜 · 내부 날짜 · JSON 타임스탬프 · git 커밋 시각."""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import date, datetime, time as dt_time, timezone
from pathlib import Path

from ..jsonptr import json_pointer_get
from ..timeutil import parse_iso_datetime, parse_timezone
from .httpclient import http_get
from .result import CheckResult


class SourceError(Exception):
    def __init__(self, message: str, target: str = ""):
        super().__init__(message)
        self.target = target


def _resolve(path_str: str, root: Path) -> Path:
    p = Path(path_str).expanduser()
    return p if p.is_absolute() else (root / p)


def _filename_date(path: Path, tz) -> datetime:
    name = path.name
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", name) or re.search(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)", name)
    if not m:
        raise ValueError("파일명에서 날짜(YYYY-MM-DD 또는 YYYYMMDD)를 찾지 못함")
    return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=tz)


def _resolve_source(src: dict, root: Path, now: datetime):
    """(timestamp, target_label)를 돌려준다. 실패는 SourceError."""
    stype = src["type"]
    fallback_tz = now.tzinfo

    if stype == "file_mtime":
        path_str = src["path"]
        p = _resolve(path_str, root)
        if not p.exists():
            raise SourceError("파일 없음", path_str)
        try:
            ts = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        except OSError as exc:
            raise SourceError(f"수정 시각을 읽을 수 없음: {exc}", path_str) from None
        return ts, path_str

    if stype == "filename_date":
        path_str = src["path"]
        p = _resolve(path_str, root)
        if not p.exists():
            raise SourceError("파일 없음", path_str)
        tz = parse_timezone(src.get("timezone"), fallback_tz)
        try:
            return _filename_date(p, tz), path_str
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
            return datetime.fromtimestamp(float(value), tz=timezone.utc), target
        if isinstance(value, str):
            try:
                return parse_iso_datetime(value, default_tz=tz), target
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
        return dt, path_str

    if stype == "git_commit_time":
        rel = src.get("path", "") or ""
        target = f"git:{rel or 'HEAD'}"
        cmd = ["git", "-C", str(root), "log", "-1", "--format=%cI"]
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
        out = (proc.stdout or "").strip()
        if not out:
            raise SourceError("해당 경로의 커밋 기록이 없음", target)
        try:
            ts = parse_iso_datetime(out.splitlines()[0], default_tz=fallback_tz)
        except ValueError as exc:
            raise SourceError(f"커밋 시각 해석 실패: {out!r} ({exc})", target) from None
        return ts, target

    raise SourceError(f"알 수 없는 freshness 소스 유형: {stype}")


def _check_source(src: dict, root: Path, now: datetime, max_age_hours: float) -> dict:
    stype = src["type"]
    target = _fallback_target(src)
    problems: list[str] = []
    ts = None
    try:
        ts, target = _resolve_source(src, root, now)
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
    return {
        "type": stype,
        "target": target,
        "timestamp": ts.isoformat(timespec="seconds") if ts is not None else None,
        "age_hours": age_hours,
        "max_age_hours": max_age_hours,
        "status": "PASS" if not problems else "FAIL",
        "problems": problems,
    }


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
    details = {
        "max_age_hours": config["max_age_hours"],
        "mode": mode,
        "now": now.isoformat(timespec="seconds"),
        "total": total,
        "passed": passed,
        "failed": failed,
        "sources": source_results,
    }
    return CheckResult(status, message, details, duration_ms=int((time.monotonic() - start) * 1000))
