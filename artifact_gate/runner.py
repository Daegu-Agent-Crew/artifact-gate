"""4칸 검사 + extensions 실행 → receipt v1.0 조립."""
from __future__ import annotations

import time
import traceback
from datetime import datetime
from pathlib import Path

from . import RECEIPT_SCHEMA_VERSION, __version__
from .checks.delivery import run_delivery_check
from .checks.files import run_files_check
from .checks.freshness import run_freshness_check
from .checks.result import CheckResult
from .checks.url import run_url_check
from .extensions import run_extensions
from .timeutil import isoformat_seconds

CHECK_NAMES = ("files", "url", "freshness", "delivery")
STATUS_SEVERITY = {"PASS": 0, "WARN": 1, "FAIL": 2}


def aggregate_status(statuses) -> str:
    """PASS < WARN < FAIL 중 가장 나쁜 상태."""
    worst = "PASS"
    for status in statuses:
        if STATUS_SEVERITY[status] > STATUS_SEVERITY[worst]:
            worst = status
    return worst


def run_gate(config: dict, root: Path, root_label: str, now: datetime, registry: dict | None = None) -> dict:
    """선언과 문맥으로 4칸을 실행하고 receipt dict를 만든다."""
    started = time.monotonic()
    runners = {
        "files": lambda: run_files_check(config["checks"]["files"], root, root_label),
        "url": lambda: run_url_check(config["checks"]["url"]),
        "freshness": lambda: run_freshness_check(config["checks"]["freshness"], root, root_label, now),
        "delivery": lambda: run_delivery_check(config["checks"]["delivery"], root, root_label, now),
    }
    checks: dict[str, CheckResult] = {}
    checked_at = isoformat_seconds(now)
    for name in CHECK_NAMES:
        t0 = time.monotonic()
        try:
            res = runners[name]()
        except Exception as exc:  # noqa: BLE001 - 한 칸의 예외가 전체를 깨지 않게 FAIL로 기록
            res = CheckResult(
                "FAIL",
                f"검사 실행 중 예외: {type(exc).__name__}: {exc}",
                {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc(limit=5)},
            )
        res.duration_ms = int((time.monotonic() - t0) * 1000)
        res.checked_at = checked_at
        checks[name] = res

    extensions = run_extensions(config, root, now, registry=registry)
    statuses = [checks[name].status for name in CHECK_NAMES]
    passed = sum(1 for s in statuses if s == "PASS")
    warned = sum(1 for s in statuses if s == "WARN")
    failed = sum(1 for s in statuses if s == "FAIL")
    total_ms = int((time.monotonic() - started) * 1000)
    return {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "gate_version": __version__,
        "generated_at": checked_at,
        "name": config["name"],
        "title": config.get("title"),
        "repo": config.get("repo"),
        "artifact_url": config.get("url"),
        "artifact_type": config.get("artifact_type"),
        "status": aggregate_status(statuses),
        "summary": {
            "total": len(CHECK_NAMES),
            "passed": passed,
            "warned": warned,
            "failed": failed,
            "duration_ms": total_ms,
        },
        "checks": {name: checks[name].to_receipt() for name in CHECK_NAMES},
        "extensions": extensions,
    }
