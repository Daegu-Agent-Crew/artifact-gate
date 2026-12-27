"""표준 라이브러리 HTTP GET 클라이언트와 GitHub API 헬퍼."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request

DEFAULT_USER_AGENT = "artifact-gate/1.0 (+https://github.com/Daegu-Agent-Crew/artifact-gate)"
MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MiB 상한
DEFAULT_GITHUB_API_BASE = "https://api.github.com"


class HttpResult:
    """HTTP GET 결과(상태·헤더·본문·오류를 모두 담는다)."""

    def __init__(
        self,
        *,
        status: int | None,
        headers: dict,
        body: bytes,
        elapsed_ms: int,
        error: str | None = None,
        error_kind: str | None = None,
        truncated: bool = False,
    ):
        self.status = status
        self.headers = headers
        self.body = body
        self.elapsed_ms = elapsed_ms
        self.error = error
        self.error_kind = error_kind  # "http_error" | "timeout" | "network" | None
        self.truncated = truncated

    @property
    def content_type(self) -> str | None:
        for key, value in self.headers.items():
            if key.lower() == "content-type":
                return value
        return None


def _header_dict(headers) -> dict:
    if headers is None:
        return {}
    try:
        return {k: v for k, v in headers.items()}
    except Exception:  # noqa: BLE001
        return {}


def http_get(
    url: str,
    *,
    timeout: float = 15,
    headers: dict | None = None,
    user_agent: str | None = None,
    max_bytes: int = MAX_BODY_BYTES,
    accept: str = "*/*",
) -> HttpResult:
    """실제 HTTP GET을 보내고 결과를 :class:`HttpResult`로 돌려준다(예외를 올리지 않는다)."""
    req_headers = {"User-Agent": user_agent or DEFAULT_USER_AGENT, "Accept": accept}
    if headers:
        req_headers.update(headers)
    try:
        req = urllib.request.Request(url, headers=req_headers, method="GET")
    except ValueError as exc:
        return HttpResult(status=None, headers={}, body=b"", elapsed_ms=0, error=f"URL 오류: {exc}", error_kind="network")
    start = time.monotonic()

    def elapsed_ms() -> int:
        return int((time.monotonic() - start) * 1000)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - 의도한 http(s) GET
            raw = resp.read(max_bytes + 1)
            truncated = len(raw) > max_bytes
            if truncated:
                raw = raw[:max_bytes]
            status = getattr(resp, "status", None) or resp.getcode()
            return HttpResult(
                status=int(status) if status is not None else None,
                headers=_header_dict(resp.headers),
                body=raw,
                elapsed_ms=elapsed_ms(),
                truncated=truncated,
            )
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(max_bytes + 1)[:max_bytes]
        except Exception:  # noqa: BLE001
            raw = b""
        return HttpResult(
            status=int(exc.code),
            headers=_header_dict(exc.headers),
            body=raw,
            elapsed_ms=elapsed_ms(),
            error=f"HTTP {exc.code}",
            error_kind="http_error",
        )
    except (socket.timeout, TimeoutError) as exc:
        return HttpResult(
            status=None, headers={}, body=b"", elapsed_ms=elapsed_ms(), error=f"시간 초과 ({exc})", error_kind="timeout"
        )
    except urllib.error.URLError as exc:
        reason = exc.reason
        is_timeout = isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower()
        kind = "timeout" if is_timeout else "network"
        msg = "시간 초과" if is_timeout else f"요청 실패: {reason}"
        return HttpResult(status=None, headers={}, body=b"", elapsed_ms=elapsed_ms(), error=msg, error_kind=kind)
    except (OSError, ValueError) as exc:
        return HttpResult(
            status=None, headers={}, body=b"", elapsed_ms=elapsed_ms(), error=f"요청 실패: {exc}", error_kind="network"
        )


def github_api_base() -> str:
    """GitHub API 기본 주소. 테스트에서 ``ARTIFACT_GATE_GITHUB_API_BASE``로 바꿀 수 있다."""
    return os.environ.get("ARTIFACT_GATE_GITHUB_API_BASE", DEFAULT_GITHUB_API_BASE).rstrip("/")


# 실제 GitHub 토큰 형식만 인증 헤더로 보낸다. (gh CLI 래퍼가 넣는 자리표시자 문자열을
# 그대로 보내면 401이 나므로 거르고, 필요하면 gh CLI 폴백을 쓴다.)
_TOKEN_PREFIXES = ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "gha_", "github_pat_")


def _github_token() -> str | None:
    for key in ("ARTIFACT_GATE_GITHUB_TOKEN", "GITHUB_TOKEN"):
        value = (os.environ.get(key) or "").strip()
        if value and value.startswith(_TOKEN_PREFIXES):
            return value
    return None


def _gh_cli_get(path: str, timeout: float) -> tuple[dict | None, str | None]:
    """gh CLI가 인증돼 있으면 ``gh api <path>``로 대신 조회한다(선택 폴백)."""
    try:
        proc = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=timeout + 10)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return None, f"gh CLI 실행 실패: {exc}"
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip().splitlines()
        return None, (msg[0][:200] if msg else f"gh exit {proc.returncode}")
    try:
        return json.loads(proc.stdout), None
    except ValueError as exc:
        return None, f"gh 출력 JSON 파싱 실패: {exc}"


def github_api_get(path: str, *, timeout: float = 20) -> tuple[HttpResult, object]:
    """GitHub REST API GET.

    - 토큰은 ``ARTIFACT_GATE_GITHUB_TOKEN`` 또는 ``GITHUB_TOKEN`` 환경변수에서 읽는다(출력하지 않음).
    - 공개 저장소는 토큰 없이도 조회된다. 401/403이면 토큰 없이 한 번 다시 시도하고,
      그래도 안 되면(비공개 저장소 등) API 주소를 바꾸지 않은 경우에 한해 ``gh api`` CLI로 폴백한다.
    """
    base = github_api_base()
    url = base + path
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    res = http_get(url, timeout=timeout, headers=headers, accept="application/vnd.github+json")
    if res.status in (401, 403) and token:
        plain_headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        res = http_get(url, timeout=timeout, headers=plain_headers, accept="application/vnd.github+json")
    payload = None
    if res.body:
        try:
            payload = json.loads(res.body.decode("utf-8", errors="replace"))
        except (ValueError, UnicodeDecodeError):
            payload = None
    default_base = os.environ.get("ARTIFACT_GATE_GITHUB_API_BASE") in (None, "", DEFAULT_GITHUB_API_BASE)
    if res.status in (401, 403) and default_base and not os.environ.get("ARTIFACT_GATE_NO_GH_CLI"):
        gh_payload, gh_err = _gh_cli_get(path, timeout)
        if gh_payload is not None:
            body = json.dumps(gh_payload).encode("utf-8")
            return (
                HttpResult(status=200, headers={"Content-Type": "application/json"}, body=body, elapsed_ms=res.elapsed_ms),
                gh_payload,
            )
        if gh_err and isinstance(payload, dict):
            payload = {"message": f"{payload.get('message', 'HTTP ' + str(res.status))} / gh: {gh_err}"}
    return res, payload


def github_error_message(payload) -> str:
    if isinstance(payload, dict):
        msg = payload.get("message")
        if isinstance(msg, str):
            return msg[:200]
    return ""
