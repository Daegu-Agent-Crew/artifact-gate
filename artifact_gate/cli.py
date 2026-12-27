"""artifact-gate 명령줄 진입점.

종료 코드: PASS/WARN → 0, FAIL → 1, 입력 오류 → 2.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .errors import InputError
from .extensions import REGISTRY
from .loader import load_validated_artifact, resolve_root
from .runner import run_gate
from .summary import render_markdown, render_text
from .timeutil import parse_iso_datetime


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="artifact-gate",
        description="제작물 전달 검수 게이트 — 필수 4칸(files·url·freshness·delivery) + extensions 슬롯, receipt.json v1.0",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="check")
    check = sub.add_parser("check", help="artifact 선언을 검사하고 receipt.json을 만든다")
    check.add_argument("artifact", help="artifact.yaml / artifact.yml / artifact.json 경로")
    check.add_argument(
        "--root",
        default=None,
        help="파일·매니페스트 기준 루트 (생략 시 checks.files.root, 그것도 없으면 선언 파일 디렉터리)",
    )
    check.add_argument("--out", default="receipt.json", help="receipt.json 저장 경로 (기본: ./receipt.json)")
    check.add_argument("--summary-md", default=None, help="사람이 읽는 요약 마크다운 저장 경로 (선택)")
    check.add_argument("--now", default=None, help="기준 시각 ISO 8601 (생략 시 현재 시각; 재현용)")
    check.add_argument(
        "--plugin-module",
        action="append",
        default=[],
        help="확장 플러그인 파이썬 모듈 파일 경로 (register(registry) 함수 필요, 반복 지정 가능)",
    )
    check.add_argument("--quiet", action="store_true", help="stdout 요약 출력 생략")
    return parser


def _parse_now(value: str | None) -> datetime:
    local_now = datetime.now().astimezone()
    if value is None:
        return local_now.replace(microsecond=0)
    try:
        dt = parse_iso_datetime(value, default_tz=local_now.tzinfo)
    except ValueError as exc:
        raise InputError(f"--now 값이 올바른 ISO 8601 시각이 아닙니다: {value!r} ({exc})") from None
    return dt.replace(microsecond=0)


def _load_plugin_modules(paths: list[str], registry: dict) -> None:
    for idx, raw in enumerate(paths or []):
        p = Path(raw).expanduser()
        if not p.exists() or not p.is_file():
            raise InputError(f"플러그인 모듈 파일을 찾을 수 없습니다: {raw}")
        spec = importlib.util.spec_from_file_location(f"artifact_gate_user_plugin_{idx}", str(p))
        if spec is None or spec.loader is None:
            raise InputError(f"플러그인 모듈을 불러올 수 없습니다: {raw}")
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001
            raise InputError(f"플러그인 모듈 로드 실패: {raw} ({type(exc).__name__}: {exc})") from None
        register = getattr(module, "register", None)
        if not callable(register):
            raise InputError(f"플러그인 모듈에 register(registry) 함수가 없습니다: {raw}")
        try:
            register(registry)
        except Exception as exc:  # noqa: BLE001
            raise InputError(f"플러그인 register() 실패: {raw} ({type(exc).__name__}: {exc})") from None


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "check":
        parser.print_help()
        return 2
    try:
        now = _parse_now(args.now)
        artifact_path = Path(args.artifact)
        config = load_validated_artifact(artifact_path)
        root, root_label = resolve_root(config, artifact_path, args.root)
        if not root.exists() or not root.is_dir():
            raise InputError(f"기준 루트 디렉터리를 찾을 수 없습니다: {root_label}")
        registry = dict(REGISTRY)
        _load_plugin_modules(args.plugin_module, registry)
        receipt = run_gate(config, root, root_label, now, registry=registry)
        out_path = Path(args.out)
        md_path = Path(args.summary_md) if args.summary_md else None
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if md_path is not None:
                md_path.parent.mkdir(parents=True, exist_ok=True)
                md_path.write_text(render_markdown(receipt), encoding="utf-8")
        except OSError as exc:
            raise InputError(f"출력 파일을 쓸 수 없습니다: {exc}") from None
    except InputError as exc:
        print(f"artifact-gate: 입력 오류 — {exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        text = render_text(
            receipt,
            receipt_path=str(out_path),
            summary_md_path=(str(args.summary_md) if args.summary_md else None),
        )
        print(text, end="")
    return 0 if receipt["status"] in ("PASS", "WARN") else 1
