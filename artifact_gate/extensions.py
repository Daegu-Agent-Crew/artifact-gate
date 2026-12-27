"""`extensions` 확장 슬롯 실행 훅.

v1 계약
- 선언 파일의 ``extensions`` 각 항목은 ``{enabled: bool, params: {...}}``.
- ``enabled: true``이고 플러그인이 등록돼 있으면 실행해 결과를 receipt의
  ``extensions[name]``에 남긴다.
- 등록되지 않은(아직 구현하지 않은) 플러그인은 ``SKIPPED``로 기록하고
  v1의 4칸 판정·종료 코드에는 영향을 주지 않는다.
- 플러그인 결과 형식: ``{"status": "PASS|FAIL|WARN|SKIPPED", "message": str,
  "details": dict, "plugin_version": str|None(선택)}``.
- 플러그인을 추가하려면 ``register_plugin("이름", 함수)``로 등록하거나,
  CLI ``--plugin-module path.py``로 ``register(registry)``를 정의한 모듈을 불러온다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

EXTENSION_STATUSES = ("PASS", "FAIL", "WARN", "SKIPPED")


@dataclass
class ExtensionContext:
    """플러그인에 넘기는 실행 문맥."""

    name: str
    params: dict
    artifact: dict
    root: Path
    now: datetime


PluginFunc = Callable[[ExtensionContext], dict]

# 이름 -> 플러그인 함수. v1에는 기본 내장 플러그인이 없다.
REGISTRY: dict[str, PluginFunc] = {}


def register_plugin(name: str, func: PluginFunc) -> PluginFunc:
    """플러그인을 레지스트리에 등록한다(데코레이터로도 쓸 수 있다)."""
    if not isinstance(name, str) or not name:
        raise ValueError("플러그인 이름이 필요합니다")
    if not callable(func):
        raise TypeError("플러그인은 호출 가능한 함수여야 합니다")
    REGISTRY[name] = func
    return func


def normalize_plugin_result(result) -> dict:
    """플러그인 반환값을 receipt 확장 결과 형식으로 정규화한다."""
    if not isinstance(result, dict):
        raise ValueError("플러그인 결과는 dict여야 합니다")
    status = result.get("status")
    if status not in EXTENSION_STATUSES:
        raise ValueError(f"status는 {'|'.join(EXTENSION_STATUSES)} 중 하나여야 합니다")
    message = result.get("message", "")
    if not isinstance(message, str):
        raise ValueError("message는 문자열이어야 합니다")
    details = result.get("details", {})
    if details is None:
        details = {}
    if not isinstance(details, dict):
        raise ValueError("details는 dict여야 합니다")
    plugin_version = result.get("plugin_version")
    if plugin_version is not None and not isinstance(plugin_version, str):
        raise ValueError("plugin_version은 문자열이어야 합니다")
    return {
        "status": status,
        "plugin_version": plugin_version,
        "message": message,
        "details": details,
    }


def run_extensions(artifact_config: dict, root: Path, now: datetime, registry: dict | None = None) -> dict:
    """선언된 모든 extension의 결과 dict를 돌려준다(예외를 밖으로 올리지 않는다)."""
    reg = REGISTRY if registry is None else registry
    declared = artifact_config.get("extensions") or {}
    results: dict = {}
    for name, entry in declared.items():
        enabled = bool(entry.get("enabled", False))
        params = entry.get("params") or {}
        if not enabled:
            results[name] = {
                "status": "SKIPPED",
                "plugin_version": None,
                "message": "설정에서 비활성화됨(enabled: false)",
                "details": {"enabled": False, "reason": "disabled", "params": params},
            }
            continue
        func = reg.get(name)
        if func is None:
            results[name] = {
                "status": "SKIPPED",
                "plugin_version": None,
                "message": f"플러그인 '{name}'은(는) artifact-gate v1에 구현되어 있지 않습니다",
                "details": {"enabled": True, "reason": "not_implemented", "params": params},
            }
            continue
        ctx = ExtensionContext(name=name, params=params, artifact=artifact_config, root=root, now=now)
        try:
            results[name] = normalize_plugin_result(func(ctx))
        except Exception as exc:  # noqa: BLE001 - 플러그인 오류가 v1 4칸 검사를 깨지 않게
            results[name] = {
                "status": "FAIL",
                "plugin_version": None,
                "message": f"플러그인 '{name}' 실행 오류: {type(exc).__name__}: {exc}",
                "details": {"enabled": True, "error": f"{type(exc).__name__}: {exc}", "params": params},
            }
    return results
