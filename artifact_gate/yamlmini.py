"""의존성 없는 최소 YAML 서브셋 파서.

지원 범위
- 블록 매핑 / 블록 시퀀스(``-``), 시퀀스 항목 안의 인라인 매핑(``- key: value``)
- 인라인 리스트(``[a, b]``) / 인라인 맵(``{a: 1}``)
- 작은따옴표·큰따옴표 문자열, 주석(``#``), 빈 줄, ``---``/``...`` 문서 구분선
- 불리언·정수·실수·null, 블록 스칼라(``|``, ``>``, ``|-`` 등)

이 서브셋을 벗어나는 문법(앵커·태그·복잡한 다중행 등)을 만나면
:class:`YamlSubsetError`를 올린다. 호출자(loader)는 PyYAML이 설치돼 있으면
그쪽으로 폴백할 수 있다.

의도적으로 진짜 YAML 1.1과 다른 점: ``yes``/``no``/``on``/``off`` 같은 단어를
불리언으로 바꾸지 않는다(오탐 방지). ``true``/``false``와 ``null``/``~``만 특수값.
"""
from __future__ import annotations

import json
import re

__all__ = ["YamlSubsetError", "parse_yaml"]


class YamlSubsetError(ValueError):
    """내장 YAML 서브셋 파서가 해석할 수 없는 입력."""

    def __init__(self, message: str, line_no: int | None = None):
        self.line_no = line_no
        if line_no is not None:
            message = f"{line_no}행: {message}"
        super().__init__(message)


_INT_RE = re.compile(r"^[-+]?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(
    r"^[-+]?(?:(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?|[0-9]+[eE][-+]?[0-9]+)$"
)
_BLOCK_SCALAR_RE = re.compile(r"^[|>][-+]?$")

_TRUE = {"true", "True", "TRUE"}
_FALSE = {"false", "False", "FALSE"}
_NULL = {"null", "Null", "NULL", "~"}


def _strip_comment(text: str) -> str:
    """따옴표 밖의 `` #`` 주석을 떼어낸다."""
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            if ch == "'":
                if i + 1 < len(text) and text[i + 1] == "'":
                    i += 2
                    continue
                quote = None
        elif quote == '"':
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                quote = None
        else:
            if ch in ("'", '"'):
                quote = ch
            elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
                return text[:i].rstrip()
        i += 1
    return text.rstrip()


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    """따옴표·괄호 깊이를 따지며 ``sep``로 나눈다."""
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            buf.append(ch)
            if ch == "'":
                if i + 1 < len(text) and text[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                quote = None
        elif quote == '"':
            buf.append(ch)
            if ch == "\\" and i + 1 < len(text):
                buf.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                quote = None
        else:
            if ch in ("'", '"'):
                quote = ch
                buf.append(ch)
            elif ch in "[{":
                depth += 1
                buf.append(ch)
            elif ch in "]}":
                depth -= 1
                if depth < 0:
                    raise YamlSubsetError("괄호 짝이 맞지 않습니다")
                buf.append(ch)
            elif ch == sep and depth == 0:
                items.append("".join(buf).strip())
                buf = []
            else:
                buf.append(ch)
        i += 1
    if quote is not None:
        raise YamlSubsetError("닫히지 않은 문자열이 있습니다")
    tail = "".join(buf).strip()
    if tail or items:
        items.append(tail)
    return items


def _find_key_colon(text: str) -> int:
    """따옴표·괄호 밖에서 뒤에 공백 또는 줄 끝이 오는 첫 ``:`` 위치."""
    quote = None
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            if ch == "'":
                if i + 1 < len(text) and text[i + 1] == "'":
                    i += 2
                    continue
                quote = None
        elif quote == '"':
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                quote = None
        else:
            if ch in ("'", '"'):
                quote = ch
            elif ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == ":" and depth == 0:
                if i + 1 == len(text) or text[i + 1] in " \t":
                    return i
        i += 1
    return -1


def _parse_scalar(text: str, line_no: int | None = None):
    t = text.strip()
    if t == "":
        return None
    if t.startswith("'"):
        if len(t) < 2 or not t.endswith("'"):
            raise YamlSubsetError("작은따옴표 문자열이 닫히지 않았습니다", line_no)
        return t[1:-1].replace("''", "'")
    if t.startswith('"'):
        if len(t) < 2 or not t.endswith('"'):
            raise YamlSubsetError("큰따옴표 문자열이 닫히지 않았습니다", line_no)
        try:
            return json.loads(t)
        except json.JSONDecodeError as exc:
            raise YamlSubsetError(f"큰따옴표 문자열을 해석할 수 없습니다 ({exc.msg})", line_no) from None
    if t.startswith("["):
        if not t.endswith("]"):
            raise YamlSubsetError("인라인 리스트가 닫히지 않았습니다", line_no)
        inner = t[1:-1].strip()
        if inner == "":
            return []
        return [_parse_scalar(part, line_no) for part in _split_top_level(inner, ",")]
    if t.startswith("{"):
        if not t.endswith("}"):
            raise YamlSubsetError("인라인 맵이 닫히지 않았습니다", line_no)
        inner = t[1:-1].strip()
        if inner == "":
            return {}
        out = {}
        for part in _split_top_level(inner, ","):
            idx = _find_key_colon(part)
            if idx < 0:
                raise YamlSubsetError(f"인라인 맵 항목에 ':'가 없습니다: {part!r}", line_no)
            key = _parse_scalar(part[:idx].strip(), line_no)
            if not isinstance(key, str):
                key = str(key)
            out[key] = _parse_scalar(part[idx + 1 :].strip(), line_no)
        return out
    if t in _NULL:
        return None
    if t in _TRUE:
        return True
    if t in _FALSE:
        return False
    if _INT_RE.match(t):
        return int(t)
    if _FLOAT_RE.match(t):
        return float(t)
    if t[0] in "&*!%@`":
        raise YamlSubsetError(f"지원하지 않는 YAML 문법입니다: {t[:20]!r}", line_no)
    return t


class _Parser:
    def __init__(self, text: str):
        self.lines = text.splitlines()
        self.i = 0

    def _peek(self):
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if not raw.strip():
                self.i += 1
                continue
            leading_ws = raw[: len(raw) - len(raw.lstrip(" \t"))]
            if "\t" in leading_ws:
                raise YamlSubsetError("들여쓰기에 탭을 쓸 수 없습니다", self.i + 1)
            stripped = raw.lstrip(" ")
            if stripped.startswith("#") or stripped.strip() in ("---", "..."):
                self.i += 1
                continue
            indent = len(raw) - len(stripped)
            content = _strip_comment(stripped)
            if not content.strip():
                self.i += 1
                continue
            return indent, content.strip(), self.i + 1
        return None

    def parse(self):
        first = self._peek()
        if first is None:
            return None
        indent, content, line_no = first
        if indent != 0:
            raise YamlSubsetError("최상위 들여쓰기는 0이어야 합니다", line_no)
        if content == "-" or content.startswith("- "):
            value = self._parse_sequence(0)
        else:
            value = self._parse_mapping(0)
        rest = self._peek()
        if rest is not None:
            raise YamlSubsetError(f"예상치 못한 내용 또는 들여쓰기: {rest[1][:40]!r}", rest[2])
        return value

    def _parse_block_at(self, nxt):
        indent, content, _line_no = nxt
        if content == "-" or content.startswith("- "):
            return self._parse_sequence(indent)
        return self._parse_mapping(indent)

    def _split_key(self, content: str, line_no: int):
        idx = _find_key_colon(content)
        if idx < 0:
            raise YamlSubsetError(f"'key: value' 형식이 아닙니다: {content[:40]!r}", line_no)
        raw_key = content[:idx].strip()
        rest = content[idx + 1 :].strip()
        if not raw_key:
            raise YamlSubsetError("빈 키는 쓸 수 없습니다", line_no)
        key = _parse_scalar(raw_key, line_no)
        if not isinstance(key, str):
            key = str(key)
        return key, rest

    def _parse_value_after_key(self, rest: str, key_indent: int, line_no: int):
        rest = rest.strip()
        if rest == "":
            nxt = self._peek()
            if nxt is not None and nxt[0] > key_indent:
                return self._parse_block_at(nxt)
            return None
        if _BLOCK_SCALAR_RE.match(rest):
            return self._parse_block_scalar(key_indent, rest, line_no)
        return _parse_scalar(rest, line_no)

    def _parse_mapping(self, indent: int) -> dict:
        result = {}
        while True:
            nxt = self._peek()
            if nxt is None:
                break
            cur_indent, content, line_no = nxt
            if cur_indent < indent:
                break
            if cur_indent > indent:
                raise YamlSubsetError("매핑 들여쓰기가 맞지 않습니다", line_no)
            if content == "-" or content.startswith("- "):
                raise YamlSubsetError("매핑 자리에 시퀀스('-')가 있습니다", line_no)
            key, rest = self._split_key(content, line_no)
            self.i += 1
            value = self._parse_value_after_key(rest, indent, line_no)
            if key in result:
                raise YamlSubsetError(f"중복 키: {key}", line_no)
            result[key] = value
        return result

    def _parse_sequence(self, indent: int) -> list:
        items: list = []
        while True:
            nxt = self._peek()
            if nxt is None:
                break
            cur_indent, content, line_no = nxt
            if cur_indent < indent:
                break
            if cur_indent > indent:
                raise YamlSubsetError("시퀀스 들여쓰기가 맞지 않습니다", line_no)
            if not (content == "-" or content.startswith("- ")):
                break
            self.i += 1
            rest_raw = "" if content == "-" else content[2:]
            leading = len(rest_raw) - len(rest_raw.lstrip(" "))
            rest = rest_raw.lstrip(" ")
            if rest == "":
                nxt2 = self._peek()
                if nxt2 is not None and nxt2[0] > indent:
                    items.append(self._parse_block_at(nxt2))
                else:
                    items.append(None)
                continue
            if _BLOCK_SCALAR_RE.match(rest):
                items.append(self._parse_block_scalar(indent, rest, line_no))
                continue
            if rest[0] not in "[{'\"" and _find_key_colon(rest) >= 0:
                item_indent = indent + 2 + leading
                item = {}
                key, key_rest = self._split_key(rest, line_no)
                item[key] = self._parse_value_after_key(key_rest, item_indent, line_no)
                while True:
                    nxt2 = self._peek()
                    if nxt2 is None:
                        break
                    ci, c2, ln2 = nxt2
                    if ci < item_indent:
                        break
                    if ci > item_indent:
                        raise YamlSubsetError("시퀀스 항목 매핑의 들여쓰기가 맞지 않습니다", ln2)
                    if c2 == "-" or c2.startswith("- "):
                        break
                    k2, r2 = self._split_key(c2, ln2)
                    self.i += 1
                    if k2 in item:
                        raise YamlSubsetError(f"중복 키: {k2}", ln2)
                    item[k2] = self._parse_value_after_key(r2, item_indent, ln2)
                items.append(item)
            else:
                items.append(_parse_scalar(rest, line_no))
        return items

    def _parse_block_scalar(self, parent_indent: int, header: str, line_no: int) -> str:
        style = header[0]
        chomp = header[1:] if len(header) > 1 else ""
        collected: list[str] = []
        block_indent = None
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if raw.strip() == "":
                collected.append("")
                self.i += 1
                continue
            ind = len(raw) - len(raw.lstrip(" "))
            if ind <= parent_indent:
                break
            if block_indent is None:
                block_indent = ind
            if ind < block_indent:
                raise YamlSubsetError("블록 스칼라 들여쓰기가 맞지 않습니다", self.i + 1)
            collected.append(raw[block_indent:])
            self.i += 1
        trailing = 0
        while collected and collected[-1] == "":
            collected.pop()
            trailing += 1
        if style == "|":
            body = "\n".join(collected)
        else:
            pieces: list[str] = []
            for line in collected:
                if line == "":
                    pieces.append("\n")
                else:
                    if pieces and not pieces[-1].endswith("\n"):
                        pieces.append(" ")
                    pieces.append(line)
            body = "".join(pieces)
        if chomp == "-":
            pass
        elif chomp == "+":
            body += "\n" * (trailing + (1 if body else 0))
        else:
            body += "\n" if body else ""
        return body


def parse_yaml(text: str):
    """최소 YAML 서브셋으로 텍스트를 파이썬 객체로 파싱한다."""
    if not isinstance(text, str):
        raise YamlSubsetError("텍스트가 문자열이 아닙니다")
    return _Parser(text).parse()
