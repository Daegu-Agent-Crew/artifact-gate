"""RFC 6901 JSON 포인터 최소 구현."""
from __future__ import annotations


def json_pointer_get(doc, pointer=""):
    """``pointer`` 위치의 값을 돌려준다. 없으면 ``KeyError``."""
    if pointer is None or pointer == "":
        return doc
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise KeyError(f"JSON 포인터는 '/'로 시작해야 합니다: {pointer!r}")
    cur = doc
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if token not in cur:
                raise KeyError(f"포인터 경로가 없습니다: {pointer}")
            cur = cur[token]
        elif isinstance(cur, list):
            try:
                idx = int(token)
            except ValueError:
                raise KeyError(f"리스트 인덱스가 아닙니다: {token!r}") from None
            if idx < 0 or idx >= len(cur):
                raise KeyError(f"리스트 범위를 벗어났습니다: {token!r}")
            cur = cur[idx]
        else:
            raise KeyError(f"포인터 경로가 없습니다: {pointer}")
    return cur
