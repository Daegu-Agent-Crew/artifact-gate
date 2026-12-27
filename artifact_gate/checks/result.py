"""검사 결과 공통 자료구조."""
from __future__ import annotations

from dataclasses import dataclass, field

CHECK_STATUSES = ("PASS", "WARN", "FAIL")


@dataclass
class CheckResult:
    status: str
    message: str
    details: dict = field(default_factory=dict)
    duration_ms: int | None = None
    checked_at: str | None = None

    def to_receipt(self) -> dict:
        out = {"status": self.status, "message": self.message}
        if self.checked_at is not None:
            out["checked_at"] = self.checked_at
        if self.duration_ms is not None:
            out["duration_ms"] = int(self.duration_ms)
        out["details"] = self.details
        return out
