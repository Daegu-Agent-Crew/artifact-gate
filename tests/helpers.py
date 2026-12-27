"""테스트 공용 도구: 로컬 목 HTTP 서버, 고정 시각, 최소 선언 생성."""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

KST = timezone(timedelta(hours=9))
FIXED_NOW = datetime(2026, 12, 27, 22, 0, 0, tzinfo=KST)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 조용히
        return

    def do_GET(self):  # noqa: N802
        srv = self.server
        srv.requests.append(self.path)
        route = srv.routes.get(self.path) or srv.routes.get(urlsplit(self.path).path)
        if callable(route):
            try:
                route = route(self.path)
            except Exception as exc:  # noqa: BLE001
                route = (500, {"Content-Type": "text/plain"}, f"route error: {exc}".encode())
        if route is None:
            route = (
                404,
                {"Content-Type": "text/html; charset=utf-8"},
                b"<!doctype html><html><head><title>404: File not found</title></head><body>Not Found</body></html>",
            )
        if isinstance(route, bytes):
            route = (200, {"Content-Type": "text/html; charset=utf-8"}, route)
        status, headers, body = route[0], route[1], route[2]
        delay = route[3] if len(route) > 3 else 0
        if delay:
            time.sleep(delay)
        if isinstance(body, str):
            body = body.encode("utf-8")
        try:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class MockServer:
    """127.0.0.1 무작위 포트의 목 HTTP 서버.

    routes: {경로: (status, headers, body[, delay]) 또는 callable(path) 또는 bytes}
    경로는 쿼리 포함 문자열을 우선 찾고, 없으면 쿼리를 뗀 경로를 찾는다.
    """

    def __init__(self, routes: dict | None = None):
        self.routes = dict(routes or {})
        self.server = None
        self.thread = None
        self.requests: list[str] = []

    def __enter__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.server.routes = self.routes
        self.server.requests = self.requests
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        return False

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"


@contextlib.contextmanager
def temp_dir():
    with tempfile.TemporaryDirectory(prefix="artifact-gate-test-") as d:
        yield Path(d)


def write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def set_mtime(path: Path, when: datetime) -> None:
    ts = when.timestamp()
    os.utime(path, (ts, ts))


def make_full_config(base_url: str, *, name: str = "demo-artifact", delivery_on_missing: str = "FAIL", extensions=None) -> dict:
    """모든 4칸이 통과하도록 로컬 목 서버를 쓰는 최소 선언."""
    cfg = {
        "schema_version": "1.0",
        "name": name,
        "title": "테스트 제작물",
        "repo": "o/r",
        "artifact_type": "B",
        "url": f"{base_url}/ok",
        "checks": {
            "files": {
                "items": [
                    {"path": "hello.txt", "min_bytes": 3, "must_contain": "hello"},
                ]
            },
            "url": {
                "timeout_seconds": 5,
                "urls": [
                    {
                        "url": f"{base_url}/ok",
                        "expect_status": 200,
                        "min_bytes": 10,
                        "content_type": "text/html",
                        "must_contain": "hello",
                    }
                ],
            },
            "freshness": {
                "max_age_hours": 24,
                "sources": [
                    {"type": "filename_date", "path": "2026-12-27-hello.txt", "timezone": "+09:00"},
                ],
            },
            "delivery": {
                "on_missing": delivery_on_missing,
                "evidence": [{"type": "log_file", "path": "delivered.log", "must_contain": "delivered"}],
            },
        },
    }
    if extensions is not None:
        cfg["extensions"] = extensions
    return cfg


def prepare_passing_root(root: Path) -> None:
    """make_full_config가 통과하도록 파일·매출 로그·mtime을 만든다."""
    write_text(root / "hello.txt", "hello artifact\n")
    write_text(root / "2026-12-27-hello.txt", "hello dated file\n")
    write_text(root / "delivered.log", "2026-12-27 21:30 delivered to pages\n")


def write_config_json(folder: Path, config: dict, name: str = "artifact.json") -> Path:
    p = folder / name
    p.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
