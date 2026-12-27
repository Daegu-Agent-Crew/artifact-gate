"""2번째 칸 — url: 실제 HTTP GET 200 확인 · 빈 본문/소프트 404 차단 · 타임아웃 처리."""
from __future__ import annotations

import html as html_mod
import re
import time

from .httpclient import http_get
from .result import CheckResult

# 소프트 404(HTTP 200인데 오류 페이지인 경우) 판별용.
# 긴 문서(가시 텍스트 2000자 초과)에서는 본문 속 '404'·'Not Found' 언급을 오탐하지 않도록
# 제목·문서 시작 부분만 본다.
SOFT_ERROR_VISIBLE_LIMIT = 2000
SOFT_ERROR_PHRASES = (
    "404 not found",
    "not found",
    "page not found",
    "file not found",
    "error 404",
    "404 error",
    "http 404",
    "찾을 수 없음",
    "찾을 수 없습니다",
    "페이지를 찾을 수 없",
    "페이지를 찾을수 없",
    "존재하지 않는 페이지",
    "존재하지 않는 문서",
    "페이지를 표시할 수 없",
)
TITLE_ERROR_RE = re.compile(
    r"(?i)(\b404\b|not\s*found|찾을\s*수\s*없|존재하지\s*않|ページが見つかりません|ページを表示できません)"
)
TITLE_RE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")
_STANDALONE_404_RE = re.compile(r"(?<![\d.])404(?![\d.])")


def _is_text_for_soft_check(content_type: str | None) -> bool:
    ct = (content_type or "").lower()
    if not ct:
        return True
    if ct.startswith(("image/", "audio/", "video/")) or "octet-stream" in ct or "pdf" in ct:
        return False
    if "html" in ct or "json" in ct or "xml" in ct or ct.startswith("text/"):
        return True
    return False


def _visible_text(text: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript|template)\b[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_mod.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def detect_soft_error(text: str, content_type: str | None = None) -> str | None:
    """HTTP 200 본문이 빈 본문이거나 소프트 404(오류 페이지)면 이유 문자열, 아니면 None."""
    if not _is_text_for_soft_check(content_type):
        return None
    if not text or not text.strip():
        return "빈 본문"
    m = TITLE_RE.search(text)
    if m:
        title = html_mod.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
        title = re.sub(r"\s+", " ", title).strip()
        if title and TITLE_ERROR_RE.search(title):
            return f"소프트 에러 제목: {title[:80]}"
    visible = _visible_text(text)
    if not visible:
        # SPA 셸처럼 가시 텍스트가 없는 정상 페이지는 오류로 보지 않는다(본문은 비어 있지 않음).
        return None
    low = visible.lower()
    if len(visible) <= SOFT_ERROR_VISIBLE_LIMIT:
        for phrase in SOFT_ERROR_PHRASES:
            if phrase in low:
                return f"소프트 에러 문구: {phrase!r}"
        if _STANDALONE_404_RE.search(visible):
            return "소프트 에러 문구: '404'"
        return None
    # 긴 문서: 문서 첫머리만 검사해 기사 본문 속 404/Not Found 언급 오탐을 막는다.
    head = visible[:200]
    if re.match(r"^\s*404\b", head) or re.search(
        r"(?i)(^\s*(404\s+)?(not found|page not found|file not found)|찾을 수 없|존재하지 않는 페이지)", head
    ):
        return "소프트 에러 문구(문서 시작)"
    return None


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _evaluate(item: dict, res, expect: int, timeout: float) -> list[str]:
    """HTTP 응답 하나를 URL 항목 규칙으로 판정해 문제 목록을 돌려준다."""
    problems: list[str] = []
    http_status = res.status
    body = res.body
    size = len(body)
    content_type = res.content_type
    if res.error and http_status is None:
        if res.error_kind == "timeout":
            problems.append(f"시간 초과({timeout:g}s)")
        else:
            problems.append(res.error)
    if http_status is not None and http_status != expect:
        problems.append(f"HTTP {http_status} (기대 {expect})")

    if http_status is not None:
        min_bytes = int(item.get("min_bytes", 1))
        max_bytes = item.get("max_bytes")
        if size < min_bytes:
            suffix = " (빈 본문)" if size == 0 else ""
            problems.append(f"본문 {size}B < 최소 {min_bytes}B{suffix}")
        if max_bytes is not None and size > int(max_bytes):
            problems.append(f"본문 {size}B > 최대 {max_bytes}B")
        if http_status == expect:
            want_ct = item.get("content_type")
            if want_ct:
                actual = (content_type or "").lower()
                if not actual.startswith(want_ct.lower()):
                    problems.append(f"Content-Type {content_type or '(없음)'!r} ≠ {want_ct!r}")
            text = body.decode("utf-8", errors="replace")
            for needle in _as_list(item.get("must_contain")):
                if needle not in text:
                    problems.append(f"필수 문구 없음: {needle[:60]!r}")
            for needle in item.get("must_not_contain") or []:
                if needle in text:
                    problems.append(f"금지 문구 발견: {needle[:60]!r}")
            if item.get("soft_error_check", True):
                soft = detect_soft_error(text, content_type)
                if soft:
                    problems.append(soft)
    return problems


def _check_single(
    item: dict,
    *,
    timeout: float,
    retries: int,
    user_agent: str | None,
    retry_delay_seconds: float = 0.0,
    retry_on_status: tuple[int, ...] = (),
    retry_on_mismatch: bool = False,
) -> dict:
    url = item["url"]
    expect = int(item.get("expect_status", 200))
    problems: list[str] = []
    attempts = 0
    res = None
    while True:
        attempts += 1
        res = http_get(url, timeout=timeout, user_agent=user_agent)
        problems = _evaluate(item, res, expect, timeout)
        retryable = (
            res.error_kind in ("timeout", "network")
            or (res.status is not None and res.status >= 500)
            or (res.status is not None and res.status in retry_on_status)
            or (retry_on_mismatch and res.status is not None and bool(problems))
        )
        if retryable and attempts <= retries:
            if retry_delay_seconds > 0:
                time.sleep(retry_delay_seconds)
            continue
        break

    http_status = res.status
    size = len(res.body)
    result = {
        "url": url,
        "status": "PASS" if not problems else "FAIL",
        "http_status": http_status,
        "content_type": res.content_type,
        "bytes": size,
        "elapsed_ms": res.elapsed_ms,
        "attempts": attempts,
        "problems": problems,
    }
    if res.truncated:
        result["truncated"] = True
    return result


def run_url_check(config: dict) -> CheckResult:
    start = time.monotonic()
    timeout = float(config.get("timeout_seconds", 15))
    retries = int(config.get("retries", 0))
    user_agent = config.get("user_agent")
    retry_delay = float(config.get("retry_delay_seconds", 0) or 0)
    retry_on_status = tuple(int(s) for s in (config.get("retry_on_status") or []))
    retry_on_mismatch = bool(config.get("retry_on_mismatch", False))
    results = [
        _check_single(
            item,
            timeout=timeout,
            retries=retries,
            user_agent=user_agent,
            retry_delay_seconds=retry_delay,
            retry_on_status=retry_on_status,
            retry_on_mismatch=retry_on_mismatch,
        )
        for item in config["urls"]
    ]
    total = len(results)
    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = total - passed
    if failed == 0:
        status = "PASS"
        message = f"{passed}/{total} URL 통과"
    else:
        status = "FAIL"
        first = next(r for r in results if r["status"] != "PASS")
        message = f"{passed}/{total} URL 통과 · 실패: {first['url']}"
    details = {
        "timeout_seconds": config.get("timeout_seconds", 15),
        "retries": retries,
        "retry_delay_seconds": retry_delay,
        "retry_on_status": list(retry_on_status),
        "retry_on_mismatch": retry_on_mismatch,
        "total": total,
        "passed": passed,
        "failed": failed,
        "results": results,
    }
    return CheckResult(status, message, details, duration_ms=int((time.monotonic() - start) * 1000))
