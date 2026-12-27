"""시간대·ISO 8601 파싱 유틸 (표준 라이브러리만 사용)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo

_OFFSET_RE = re.compile(r"^([+-])(\d{2}):?(\d{2})?$")


def parse_timezone(spec, default_tz):
    """``+09:00`` 같은 오프셋 또는 IANA 이름(``Asia/Seoul``)을 tzinfo로 바꾼다."""
    if spec is None or spec == "":
        return default_tz
    if not isinstance(spec, str):
        raise ValueError("timezone은 문자열이어야 합니다")
    s = spec.strip()
    if s.upper() in ("Z", "UTC"):
        return timezone.utc
    m = _OFFSET_RE.match(s)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        minutes = int(m.group(3) or 0)
        if hours > 23 or minutes > 59:
            raise ValueError(f"timezone 오프셋이 올바르지 않습니다: {spec!r}")
        return timezone(sign * timedelta(hours=hours, minutes=minutes))
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(s)
    except Exception as exc:  # noqa: BLE001 - zoneinfo 오류 종류가 환경마다 다르다
        raise ValueError(f"timezone을 해석할 수 없습니다: {spec!r} ({exc})") from None


def parse_iso_datetime(value, default_tz=None):
    """ISO 8601 문자열을 시간대가 붙은 datetime으로 파싱한다."""
    if not isinstance(value, str):
        raise ValueError("ISO 8601 문자열이어야 합니다")
    s = value.strip()
    if not s:
        raise ValueError("빈 시각 문자열입니다")
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        if default_tz is None:
            raise ValueError("시간대가 없는 시각입니다")
        dt = dt.replace(tzinfo=default_tz)
    return dt


def isoformat_seconds(dt: datetime) -> str:
    """초 단위 ISO 8601 문자열 (오프셋 포함)."""
    return dt.isoformat(timespec="seconds")
