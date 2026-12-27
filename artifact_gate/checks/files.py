"""1번째 칸 — files: 지정 경로(또는 glob) 존재 · 0바이트 아님 · 최소 개수/크기/문구/해시."""
from __future__ import annotations

import glob as glob_mod
import hashlib
import time
from pathlib import Path

from ..dynamic import latest_match
from .result import CheckResult


def _resolve(path_str: str, root: Path) -> Path:
    p = Path(path_str).expanduser()
    return p if p.is_absolute() else (root / p)


def _rel_label(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _file_problems(
    path: Path,
    *,
    min_bytes: int,
    max_bytes,
    must_contain: list[str],
    sha256: str | None,
) -> list[str]:
    problems: list[str] = []
    try:
        size = path.stat().st_size
    except OSError as exc:
        return [f"파일 정보를 읽을 수 없음: {exc}"]
    if size == 0 and min_bytes >= 1:
        problems.append("0바이트 파일(빈 파일)")
    elif size < min_bytes:
        problems.append(f"{size}B < 최소 {min_bytes}B")
    if max_bytes is not None and size > int(max_bytes):
        problems.append(f"{size}B > 최대 {max_bytes}B")
    if must_contain or sha256:
        try:
            data = path.read_bytes()
        except OSError as exc:
            problems.append(f"파일을 읽을 수 없음: {exc}")
            return problems
        if must_contain:
            text = data.decode("utf-8", errors="replace")
            for needle in must_contain:
                if needle not in text:
                    problems.append(f"필수 문구 없음: {needle[:60]!r}")
        if sha256:
            actual = hashlib.sha256(data).hexdigest()
            if actual.lower() != sha256.lower():
                problems.append(f"sha256 불일치 (실제 {actual[:12]}…)")
    return problems


def _check_item(item: dict, root: Path) -> dict:
    pattern = item["path"]
    is_glob = bool(item.get("glob", False))
    min_bytes = int(item.get("min_bytes", 1))
    max_bytes = item.get("max_bytes")
    min_count = int(item.get("min_count", 1))
    must_contain = _as_list(item.get("must_contain"))
    sha256 = item.get("sha256")
    problems: list[str] = []

    if is_glob:
        if Path(pattern).expanduser().is_absolute():
            paths = sorted(Path(p) for p in glob_mod.glob(str(Path(pattern).expanduser()), recursive=True))
        else:
            paths = sorted(root.glob(pattern))
        paths = [p for p in paths if p.is_file()]
        all_count = len(paths)
        pick = item.get("pick")
        by = item.get("by", "name")
        selected_paths = paths
        if not paths:
            problems.append("패턴과 일치하는 파일 없음")
        else:
            if all_count < min_count:
                problems.append(f"일치 파일 {all_count}개 < 최소 {min_count}개")
            if pick == "latest":
                # pick: latest — 일치 파일 가운데 가장 최신 하나만 검사한다.
                chosen = latest_match(root, pattern, by)
                selected_paths = [chosen] if chosen is not None else []
        matched = [_rel_label(p, root) for p in selected_paths]
        total_bytes = 0
        for p, label in zip(selected_paths, matched):
            try:
                total_bytes += p.stat().st_size
            except OSError:
                pass
            for prob in _file_problems(
                p, min_bytes=min_bytes, max_bytes=max_bytes, must_contain=must_contain, sha256=sha256
            ):
                problems.append(f"{label}: {prob}")
        result = {
            "path": pattern,
            "glob": True,
            "status": "PASS" if not problems else "FAIL",
            "min_count": min_count,
            "matched_count": all_count,
            "matched": matched,
            "bytes": total_bytes,
            "problems": problems,
        }
        if pick:
            result["pick"] = pick
            result["by"] = by
            if len(matched) == 1:
                result["resolved_path"] = matched[0]
        return result

    p = _resolve(pattern, root)
    size = None
    if not p.exists():
        problems.append("파일 없음")
    elif not p.is_file():
        problems.append("파일이 아님(디렉터리)")
    else:
        try:
            size = p.stat().st_size
        except OSError as exc:
            problems.append(f"파일 정보를 읽을 수 없음: {exc}")
        else:
            problems.extend(
                _file_problems(p, min_bytes=min_bytes, max_bytes=max_bytes, must_contain=must_contain, sha256=sha256)
            )
    return {
        "path": pattern,
        "glob": False,
        "status": "PASS" if not problems else "FAIL",
        "bytes": size,
        "problems": problems,
    }


def run_files_check(config: dict, root: Path, root_label: str) -> CheckResult:
    start = time.monotonic()
    item_results = [_check_item(item, root) for item in config["items"]]
    total = len(item_results)
    passed = sum(1 for r in item_results if r["status"] == "PASS")
    failed = total - passed
    file_count = 0
    total_bytes = 0
    for r in item_results:
        if r.get("glob"):
            file_count += int(r.get("matched_count", 0))
        elif r["status"] == "PASS" or isinstance(r.get("bytes"), int):
            file_count += 1
        if isinstance(r.get("bytes"), int):
            total_bytes += r["bytes"]
    if failed == 0:
        status = "PASS"
        message = f"{passed}/{total} 항목 통과 (파일 {file_count}개, {total_bytes:,}B)"
    else:
        status = "FAIL"
        first = next(r for r in item_results if r["status"] != "PASS")
        message = f"{passed}/{total} 항목 통과 · 실패: {first['path']}"
    resolved = []
    for idx, r in enumerate(item_results):
        if r.get("resolved_path"):
            resolved.append(
                {
                    "source": f"files.items[{idx}]",
                    "pattern": r["path"],
                    "by": r.get("by"),
                    "resolved_path": r["resolved_path"],
                }
            )
    details = {
        "root": root_label,
        "total": total,
        "passed": passed,
        "failed": failed,
        "file_count": file_count,
        "total_bytes": total_bytes,
        "items": item_results,
    }
    if resolved:
        details["resolved"] = resolved
    return CheckResult(status, message, details, duration_ms=int((time.monotonic() - start) * 1000))
