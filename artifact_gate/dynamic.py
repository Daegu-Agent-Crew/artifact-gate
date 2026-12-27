"""동적 선택 — 날짜·커밋 SHA를 박지 않고 '지금 최신'을 선언 시점에 해석한다.

지원 자리표시자 (문자열 값 어디에나 쓸 수 있음. YAML에서는 반드시 따옴표로 감쌀 것):

    {{latest:GLOB}}             GLOB과 일치하는 가장 최신 파일의 루트 기준 상대 경로
    {{latest_date:GLOB}}        같은 최신 파일 이름에서 뽑은 날짜(YYYY-MM-DD)

선택 기준은 기본 ``name``(파일명 자연 정렬 — 날짜가 박힌 파일명이면 가장 최근 날짜)이고,
``|mtime`` · ``|git_commit_time`` 접미사로 바꿀 수 있다::

    {{latest:cards/weekly-card-*.png}}
    {{latest:cards/weekly-card-*.png|mtime}}
    {{latest_date:context/records/2026-*.md}}

해석에 실패하면(일치 파일 없음·날짜 없는 이름 등) :class:`DynamicError`를 올리고,
검사 칸은 그 이유를 남기고 FAIL이 된다.
"""
from __future__ import annotations

import glob as glob_mod
import re
import subprocess
from pathlib import Path

VALID_BY = ("name", "mtime", "git_commit_time")
PLACEHOLDER_NAMES = ("latest", "latest_date")

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([^{}]+?)\s*\}\}")
_DIGITS_RE = re.compile(r"(\d+)")


class DynamicError(ValueError):
    """동적 자리표시자를 해석할 수 없음."""


def _rel_label(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _natural_key(text: str) -> tuple:
    """숫자 구간을 정수로 비교하는 자연 정렬 키 (card-9 < card-10)."""
    parts = _DIGITS_RE.split(text)
    return tuple((1, int(p)) if p.isdigit() else (0, p) for p in parts if p != "")


def _git_commit_ts(root: Path, rel: str) -> int | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%ct", "--", rel],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    out = (proc.stdout or "").strip()
    if proc.returncode != 0 or not out:
        return None
    try:
        return int(out.splitlines()[0])
    except ValueError:
        return None


def glob_files(root: Path, pattern: str) -> list[Path]:
    """루트 기준(또는 절대) GLOB과 일치하는 파일 목록."""
    expanded = Path(pattern).expanduser()
    if expanded.is_absolute():
        paths = [Path(p) for p in glob_mod.glob(str(expanded), recursive=True)]
    else:
        paths = list(Path(root).glob(pattern))
    return [p for p in paths if p.is_file()]


def latest_match(root: Path, pattern: str, by: str = "name") -> Path | None:
    """GLOB과 일치하는 파일 가운데 '가장 최신' 하나를 고른다(없으면 None)."""
    if by not in VALID_BY:
        raise DynamicError(f"알 수 없는 최신 기준입니다: {by!r} ({' | '.join(VALID_BY)} 중 하나)")
    root = Path(root)
    paths = glob_files(root, pattern)
    if not paths:
        return None
    rels = [(_rel_label(p, root), p) for p in paths]
    if by == "name":
        return max(rels, key=lambda item: _natural_key(item[0]))[1]
    if by == "mtime":

        def mkey(item):
            try:
                ts = item[1].stat().st_mtime
            except OSError:
                ts = float("-inf")
            return (ts, _natural_key(item[0]))

        return max(rels, key=mkey)[1]
    # git_commit_time: 각 파일의 마지막 커밋 시각이 가장 최근인 파일
    scored = []
    for rel, p in rels:
        ts = _git_commit_ts(root, rel)
        scored.append((ts if ts is not None else float("-inf"), _natural_key(rel), p))
    return max(scored, key=lambda item: (item[0], item[1]))[2]


def date_from_name(name: str) -> str | None:
    """파일명에서 YYYY-MM-DD 또는 YYYYMMDD 날짜를 뽑아 ``YYYY-MM-DD``로 돌려준다."""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", name)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)", name)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def parse_placeholder(inner: str) -> tuple[str, str, str]:
    """``latest:cards/*.png|mtime`` → (name, glob pattern, by)."""
    if ":" not in inner:
        raise DynamicError(f"자리표시자에 ':'가 없습니다: {{{{{inner}}}}}")
    name, rest = inner.split(":", 1)
    name = name.strip()
    if name not in PLACEHOLDER_NAMES:
        raise DynamicError(
            f"알 수 없는 동적 자리표시자입니다: {{{{ {name}… }}}} ({' | '.join(PLACEHOLDER_NAMES)} 지원)"
        )
    rest = rest.strip()
    by = "name"
    if "|" in rest:
        pattern, by_raw = rest.rsplit("|", 1)
        pattern = pattern.strip()
        by = by_raw.strip()
        if by not in VALID_BY:
            raise DynamicError(f"알 수 없는 최신 기준입니다: {by!r} ({' | '.join(VALID_BY)} 중 하나)")
    else:
        pattern = rest
    if not pattern:
        raise DynamicError("동적 자리표시자의 GLOB 패턴이 비어 있습니다")
    return name, pattern, by


def render_dynamic(text: str, root: Path) -> tuple[str, dict[str, str]]:
    """문자열 안의 자리표시자를 모두 해석해 (결과 문자열, {자리표시자: 값})을 돌려준다."""
    resolutions: dict[str, str] = {}
    if not isinstance(text, str) or "{{" not in text:
        return text, resolutions

    def repl(match):
        raw = match.group(0)
        inner = f"{match.group(1)}:{match.group(2)}"
        name, pattern, by = parse_placeholder(inner)
        chosen = latest_match(root, pattern, by)
        if chosen is None:
            raise DynamicError(f"패턴과 일치하는 파일 없음: {pattern}")
        rel = _rel_label(chosen, root)
        if name == "latest":
            value = rel
        else:
            value = date_from_name(chosen.name)
            if value is None:
                raise DynamicError(f"최신 파일 이름에서 날짜를 찾지 못함: {rel}")
        resolutions[raw] = value
        return value

    out = _PLACEHOLDER_RE.sub(repl, text)
    return out, resolutions


def resolve_dynamic(obj, root: Path):
    """선언(중첩 dict/list/str)의 모든 문자열 자리표시자를 해석한 사본을 돌려준다."""
    resolutions: dict[str, str] = {}

    def walk(value):
        if isinstance(value, str):
            out, found = render_dynamic(value, root)
            for key, val in found.items():
                resolutions.setdefault(key, val)
            return out
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        return value

    resolved = walk(obj)
    return resolved, resolutions


def _validate_string(text: str, errors: list[str]) -> None:
    if "{{" not in text:
        return
    for match in _PLACEHOLDER_RE.finditer(text):
        try:
            parse_placeholder(f"{match.group(1)}:{match.group(2)}")
        except DynamicError as exc:
            errors.append(f"동적 자리표시자 오류 {match.group(0)[:80]!r}: {exc}")
    # 닫히지 않았거나 모양이 깨진 우리 자리표시자
    for match in re.finditer(r"\{\{\s*(latest|latest_date)\b", text):
        if not _PLACEHOLDER_RE.match(text, match.start()):
            errors.append(f"동적 자리표시자 형식이 올바르지 않습니다: {text[match.start():match.start() + 60]!r}")


def validate_templates(obj) -> list[str]:
    """선언 전체의 문자열을 훑어 자리표시자 문법 오류 목록을 돌려준다."""
    errors: list[str] = []

    def walk(value):
        if isinstance(value, str):
            _validate_string(value, errors)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)

    walk(obj)
    return errors
