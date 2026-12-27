"""receipt를 사람이 바로 읽는 텍스트/마크다운 요약으로 바꾼다."""
from __future__ import annotations

CHECK_LABELS = {
    "files": "파일 존재·크기",
    "url": "공개 URL",
    "freshness": "신선도",
    "delivery": "전달 흔적",
}
STATUS_TAG = {"PASS": "[PASS]", "WARN": "[WARN]", "FAIL": "[FAIL]", "SKIPPED": "[SKIPPED]"}


def collect_problems(name: str, check: dict) -> list[str]:
    """검사 details에서 개별 문제를 뽑아 '대상 — 문제' 문자열 목록으로 돌려준다."""
    out: list[str] = []
    details = check.get("details") or {}
    if name == "files":
        for item in details.get("items", []):
            for prob in item.get("problems", []):
                out.append(f"{item.get('path')} — {prob}")
    elif name == "url":
        for res in details.get("results", []):
            for prob in res.get("problems", []):
                out.append(f"{res.get('url')} — {prob}")
    elif name == "freshness":
        for src in details.get("sources", []):
            for prob in src.get("problems", []):
                out.append(f"{src.get('target')} — {prob}")
    elif name == "delivery":
        for ev in details.get("evidence", []):
            for prob in ev.get("problems", []):
                out.append(f"{ev.get('type')} — {prob}")
    return out


def _header_line(receipt: dict) -> str:
    title = receipt.get("title") or ""
    name = receipt.get("name", "")
    tail = f" · {title}" if title else ""
    return f"🛡️ artifact-gate v{receipt.get('gate_version')} — {name}{tail}"


def render_text(receipt: dict, receipt_path: str | None = None, summary_md_path: str | None = None) -> str:
    summary = receipt.get("summary") or {}
    lines = [
        _header_line(receipt),
        (
            f"판정: {receipt.get('status')} · PASS {summary.get('passed', 0)} · "
            f"WARN {summary.get('warned', 0)} · FAIL {summary.get('failed', 0)} · "
            f"{summary.get('duration_ms', 0)}ms · {receipt.get('generated_at')}"
        ),
        "",
    ]
    checks = receipt.get("checks") or {}
    detail_blocks: list[list[str]] = []
    for name in ("files", "url", "freshness", "delivery"):
        check = checks.get(name) or {}
        tag = STATUS_TAG.get(check.get("status"), "[?]")
        lines.append(f"  {tag:<9} {name:<9} — {check.get('message', '')}")
        dyn = (check.get("details") or {}).get("dynamic") or {}
        if dyn:
            lines.append("     동적: " + ", ".join(f"{k} → {v}" for k, v in dyn.items()))
        for entry in (check.get("details") or {}).get("resolved") or []:
            parts = []
            if entry.get("resolved_path"):
                parts.append(f"path={entry['resolved_path']}")
            if entry.get("resolved_commit"):
                parts.append(f"commit={str(entry['resolved_commit'])[:12]}")
            if entry.get("run_id") is not None:
                parts.append(f"run={entry['run_id']}")
            if parts:
                lines.append(f"     선택: {' · '.join(parts)}")
        if check.get("status") != "PASS":
            probs = collect_problems(name, check)
            if probs:
                block = [f"  {name} 상세:"] + [f"     - {p}" for p in probs]
                detail_blocks.append(block)
    for ext_name, ext in (receipt.get("extensions") or {}).items():
        tag = STATUS_TAG.get(ext.get("status"), "[?]")
        lines.append(f"  {tag:<9} extensions.{ext_name} — {ext.get('message', '')}")
    if detail_blocks:
        lines.append("")
        for block in detail_blocks:
            lines.extend(block)
    lines.append("")
    if receipt_path:
        lines.append(f"영수증: {receipt_path}")
    if summary_md_path:
        lines.append(f"요약 MD: {summary_md_path}")
    return "\n".join(lines).rstrip() + "\n"


def _md_cell(value) -> str:
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _fmt_hours(value) -> str:
    if isinstance(value, (int, float)):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return "—"


def render_markdown(receipt: dict) -> str:
    summary = receipt.get("summary") or {}
    checks = receipt.get("checks") or {}
    lines: list[str] = []
    lines.append(f"# 🛡️ artifact-gate 검수 영수증 — {receipt.get('name')}")
    lines.append("")
    lines.append("| 항목 | 값 |")
    lines.append("|---|---|")
    lines.append(f"| 판정 | **{receipt.get('status')}** |")
    if receipt.get("title"):
        lines.append(f"| 제목 | {_md_cell(receipt.get('title'))} |")
    if receipt.get("repo"):
        lines.append(f"| 저장소 | `{receipt.get('repo')}` |")
    if receipt.get("artifact_url"):
        lines.append(f"| 공개 URL | {receipt.get('artifact_url')} |")
    if receipt.get("artifact_type"):
        lines.append(f"| 유형 | {receipt.get('artifact_type')} |")
    lines.append(f"| 검수 시각 | {receipt.get('generated_at')} |")
    lines.append(f"| 게이트 | artifact-gate v{receipt.get('gate_version')} · receipt schema v{receipt.get('schema_version')} |")
    lines.append(
        f"| 요약 | 4칸 중 PASS {summary.get('passed', 0)} · WARN {summary.get('warned', 0)} · "
        f"FAIL {summary.get('failed', 0)} · {summary.get('duration_ms', 0)}ms |"
    )
    lines.append("")
    lines.append("## 4칸 판정")
    lines.append("")
    lines.append("| 칸 | 판정 | 요약 |")
    lines.append("|---|---|---|")
    for name in ("files", "url", "freshness", "delivery"):
        check = checks.get(name) or {}
        lines.append(f"| {name} ({CHECK_LABELS[name]}) | **{check.get('status')}** | {_md_cell(check.get('message'))} |")
    lines.append("")

    # 동적 값 해석({{latest:...}} / {{latest_date:...}})
    dyn_rows = []
    for name in ("files", "url", "freshness", "delivery"):
        dyn = ((checks.get(name) or {}).get("details") or {}).get("dynamic") or {}
        for key, value in dyn.items():
            dyn_rows.append((name, key, value))
    if dyn_rows:
        lines.append("## 동적 값 해석")
        lines.append("")
        lines.append("| 칸 | 자리표시자 | 해석된 값 |")
        lines.append("|---|---|---|")
        for name, key, value in dyn_rows:
            lines.append(f"| {name} | `{_md_cell(key)}` | `{_md_cell(value)}` |")
        lines.append("")

    # 실제로 선택된 파일·커밋 (dynamic 탐색 결과의 재현용 기록)
    res_rows = []
    for name in ("files", "url", "freshness", "delivery"):
        for entry in ((checks.get(name) or {}).get("details") or {}).get("resolved") or []:
            res_rows.append((name, entry))
    if res_rows:
        lines.append("## 선택된 파일·커밋 (resolved)")
        lines.append("")
        lines.append("| 칸 | 종류 | 패턴·경로 | 선택된 경로 | 선택된 커밋 | 비고 |")
        lines.append("|---|---|---|---|---|---|")
        for name, entry in res_rows:
            pattern = entry.get("pattern") or entry.get("path") or "—"
            memo_parts = []
            if entry.get("resolved_from"):
                memo_parts.append(str(entry.get("resolved_from")))
            if entry.get("by"):
                memo_parts.append(f"by={entry.get('by')}")
            if entry.get("run_id") is not None:
                memo_parts.append(f"run={entry.get('run_id')}")
            if entry.get("branch"):
                memo_parts.append(f"branch={entry.get('branch')}")
            lines.append(
                f"| {name} | {_md_cell(entry.get('type') or entry.get('source'))} | `{_md_cell(pattern)}` | "
                f"`{_md_cell(entry.get('resolved_path') or '—')}` | `{_md_cell(entry.get('resolved_commit') or '—')}` | {_md_cell(', '.join(memo_parts) or '—')} |"
            )
        lines.append("")

    # 1. files
    files = checks.get("files") or {}
    fdet = files.get("details") or {}
    lines.append(f"## 1. files — {files.get('status')}")
    lines.append("")
    lines.append(f"- 기준 루트: `{fdet.get('root', '.')}` · 항목 {fdet.get('passed', 0)}/{fdet.get('total', 0)} 통과 · 파일 {fdet.get('file_count', 0)}개 · {fdet.get('total_bytes', 0):,}B")
    lines.append("")
    lines.append("| 경로 | 종류 | 판정 | 바이트 | 메모 |")
    lines.append("|---|---|---|---|---|")
    for item in fdet.get("items", []):
        kind = f"glob (일치 {item.get('matched_count', 0)}개 / 최소 {item.get('min_count', 1)})" if item.get("glob") else "파일"
        memo = "; ".join(item.get("problems", [])) or "OK"
        bytes_str = f"{item['bytes']:,}" if isinstance(item.get("bytes"), int) else "—"
        lines.append(f"| `{_md_cell(item.get('path'))}` | {kind} | {item.get('status')} | {bytes_str} | {_md_cell(memo)} |")
    lines.append("")

    # 2. url
    urls = checks.get("url") or {}
    udet = urls.get("details") or {}
    lines.append(f"## 2. url — {urls.get('status')}")
    lines.append("")
    lines.append(f"- 타임아웃 {udet.get('timeout_seconds')}s · 재시도 {udet.get('retries', 0)} · {udet.get('passed', 0)}/{udet.get('total', 0)} 통과")
    lines.append("")
    lines.append("| URL | HTTP | Content-Type | 바이트 | 판정 | 메모 |")
    lines.append("|---|---|---|---|---|---|")
    for res in udet.get("results", []):
        memo = "; ".join(res.get("problems", [])) or "OK"
        status = res.get("http_status")
        lines.append(
            f"| {_md_cell(res.get('url'))} | {status if status is not None else '—'} | "
            f"{_md_cell(res.get('content_type') or '—')} | {res.get('bytes', 0):,} | {res.get('status')} | {_md_cell(memo)} |"
        )
    lines.append("")

    # 3. freshness
    fresh = checks.get("freshness") or {}
    frdet = fresh.get("details") or {}
    lines.append(f"## 3. freshness — {fresh.get('status')}")
    lines.append("")
    lines.append(
        f"- 기준: `max_age_hours` = {frdet.get('max_age_hours')} · mode = {frdet.get('mode')} · "
        f"now = {frdet.get('now')} · {frdet.get('passed', 0)}/{frdet.get('total', 0)} 통과"
    )
    lines.append("")
    lines.append("| 유형 | 대상 | 타임스탬프 | 경과(h) | 판정 | 메모 |")
    lines.append("|---|---|---|---|---|---|")
    for src in frdet.get("sources", []):
        memo = "; ".join(src.get("problems", [])) or "OK"
        lines.append(
            f"| {src.get('type')} | `{_md_cell(src.get('target'))}` | {_md_cell(src.get('timestamp') or '—')} | "
            f"{_fmt_hours(src.get('age_hours'))} | {src.get('status')} | {_md_cell(memo)} |"
        )
    lines.append("")

    # 4. delivery
    delivery = checks.get("delivery") or {}
    ddet = delivery.get("details") or {}
    lines.append(f"## 4. delivery — {delivery.get('status')}")
    lines.append("")
    lines.append(
        f"- mode = {ddet.get('mode')} · on_missing = {ddet.get('on_missing')} · "
        f"{ddet.get('passed', 0)}/{ddet.get('total', 0)} 확인"
    )
    lines.append("")
    lines.append("| 증거 | 판정 | 요약 | 메모 |")
    lines.append("|---|---|---|---|")
    for ev in ddet.get("evidence", []):
        memo = "; ".join(ev.get("problems", [])) or "OK"
        lines.append(f"| {ev.get('type')} | {ev.get('status')} | {_md_cell(ev.get('summary'))} | {_md_cell(memo)} |")
    lines.append("")

    # extensions
    exts = receipt.get("extensions") or {}
    lines.append("## 확장 슬롯 (extensions)")
    lines.append("")
    if exts:
        lines.append("| 이름 | 상태 | 플러그인 버전 | 메시지 |")
        lines.append("|---|---|---|---|")
        for name, ext in exts.items():
            lines.append(
                f"| {name} | {ext.get('status')} | {_md_cell(ext.get('plugin_version') or '—')} | {_md_cell(ext.get('message'))} |"
            )
    else:
        lines.append("- 선언된 확장 없음")
    lines.append("")

    # 실패 항목 상세
    lines.append("## 실패·경고 항목 상세")
    lines.append("")
    any_problem = False
    for name in ("files", "url", "freshness", "delivery"):
        check = checks.get(name) or {}
        if check.get("status") != "PASS":
            probs = collect_problems(name, check)
            if probs:
                any_problem = True
                lines.append(f"### {name} — {check.get('status')}")
                for prob in probs:
                    lines.append(f"- {prob}")
                lines.append("")
    if not any_problem:
        lines.append("- 없음 (4칸 모두 통과)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
