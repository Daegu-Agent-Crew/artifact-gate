"""artifact 선언 파일(artifact.yaml / artifact.json) 로드와 구조 검증."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .errors import InputError
from .timeutil import parse_timezone
from .yamlmini import YamlSubsetError, parse_yaml
from .dynamic import VALID_BY, validate_templates

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HTTP_RE = re.compile(r"^https?://\S+$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
CHECK_KEYS = ("files", "url", "freshness", "delivery")


def _is_valid_sha_ref(value) -> bool:
    """커밋 SHA(7~40자리 hex) 또는 최신 커밋 토큰(HEAD/latest)."""
    if not isinstance(value, str):
        return False
    return bool(SHA_RE.match(value)) or value.strip().lower() in ("head", "latest")


def _validate_glob_selector(obj: dict, p: str, err):
    """glob/pick/by 공통 검사: glob: true일 때만 pick: latest·by를 쓸 수 있다."""
    is_glob = obj.get("glob", False)
    if "glob" in obj and not isinstance(is_glob, bool):
        err(f"{p}.glob", "true/false여야 합니다")
    if "pick" in obj:
        if obj["pick"] != "latest":
            err(f"{p}.pick", "'latest'만 지원합니다")
        elif not is_glob:
            err(f"{p}.pick", "glob: true 항목에만 쓸 수 있습니다")
    if "by" in obj:
        if obj["by"] not in VALID_BY:
            err(f"{p}.by", f"{'|'.join(VALID_BY)} 중 하나여야 합니다")
        elif not is_glob:
            err(f"{p}.by", "glob: true 항목에만 쓸 수 있습니다")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def load_structured(path):
    """YAML(최소 서브셋, 실패 시 PyYAML 폴백) 또는 JSON을 읽는다."""
    p = Path(path)
    if not p.exists():
        raise InputError(f"artifact 선언 파일을 찾을 수 없습니다: {path}")
    if not p.is_file():
        raise InputError(f"artifact 선언 경로가 파일이 아닙니다: {path}")
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"artifact 선언 파일을 읽을 수 없습니다: {path} ({exc})") from None
    suffix = p.suffix.lower()
    if suffix == ".json":
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise InputError(f"JSON 파싱 실패: {path} ({exc})") from None
    if suffix in (".yaml", ".yml"):
        try:
            return parse_yaml(text)
        except YamlSubsetError as mini_err:
            try:
                import yaml  # type: ignore
            except ImportError:
                raise InputError(
                    f"YAML 파싱 실패(내장 서브셋): {path} — {mini_err}. "
                    "전체 YAML 문법이 필요하면 PyYAML을 설치하세요."
                ) from None
            try:
                return yaml.safe_load(text)
            except Exception as py_err:  # noqa: BLE001
                raise InputError(f"YAML 파싱 실패: {path} — {mini_err} / PyYAML: {py_err}") from None
    raise InputError(f"지원하지 않는 선언 파일 확장자입니다(.yaml/.yml/.json): {path}")


def _check_str_or_list(value, path, err):
    if isinstance(value, str):
        if not value:
            err(path, "빈 문자열은 쓸 수 없습니다")
        return
    if isinstance(value, list) and value and all(isinstance(x, str) and x for x in value):
        return
    err(path, "문자열 또는 비어 있지 않은 문자열 목록이어야 합니다")


def _unknown_keys(obj: dict, allowed: set, path: str, err):
    for key in obj:
        if key not in allowed:
            where = path or "최상위"
            err(where, f"알 수 없는 키 '{key}'")


def _validate_files(c, err):
    if not isinstance(c, dict):
        err("checks.files", "매핑이어야 합니다")
        return
    _unknown_keys(c, {"root", "items"}, "checks.files", err)
    if "root" in c and (not isinstance(c["root"], str) or not c["root"]):
        err("checks.files.root", "비어 있지 않은 문자열이어야 합니다")
    items = c.get("items")
    if not isinstance(items, list) or not items:
        err("checks.files.items", "1개 이상의 항목 배열이어야 합니다")
        return
    item_keys = {"path", "glob", "pick", "by", "min_bytes", "max_bytes", "min_count", "must_contain", "sha256"}
    for i, item in enumerate(items):
        p = f"checks.files.items[{i}]"
        if not isinstance(item, dict):
            err(p, "매핑이어야 합니다")
            continue
        _unknown_keys(item, item_keys, p, err)
        if not isinstance(item.get("path"), str) or not item.get("path"):
            err(p, "'path'가 필요합니다")
        if "glob" in item and not isinstance(item["glob"], bool):
            err(f"{p}.glob", "true/false여야 합니다")
        else:
            _validate_glob_selector(item, p, err)
        if "min_bytes" in item and (not _is_int(item["min_bytes"]) or item["min_bytes"] < 0):
            err(f"{p}.min_bytes", "0 이상 정수여야 합니다")
        if "max_bytes" in item and (not _is_int(item["max_bytes"]) or item["max_bytes"] < 1):
            err(f"{p}.max_bytes", "1 이상 정수여야 합니다")
        if (
            "min_bytes" in item
            and "max_bytes" in item
            and _is_int(item["min_bytes"])
            and _is_int(item["max_bytes"])
            and item["min_bytes"] > item["max_bytes"]
        ):
            err(p, "min_bytes가 max_bytes보다 큽니다")
        if "min_count" in item:
            if not _is_int(item["min_count"]) or item["min_count"] < 1:
                err(f"{p}.min_count", "1 이상 정수여야 합니다")
            elif not item.get("glob", False):
                err(f"{p}.min_count", "glob: true 항목에만 쓸 수 있습니다")
        if "must_contain" in item:
            _check_str_or_list(item["must_contain"], f"{p}.must_contain", err)
        if "sha256" in item and (not isinstance(item["sha256"], str) or not SHA256_RE.match(item["sha256"])):
            err(f"{p}.sha256", "64자리 16진수여야 합니다")


def _validate_url(c, err):
    if not isinstance(c, dict):
        err("checks.url", "매핑이어야 합니다")
        return
    _unknown_keys(c, {"urls", "timeout_seconds", "retries", "retry_delay_seconds", "retry_on_status", "retry_on_mismatch", "user_agent"}, "checks.url", err)
    if "timeout_seconds" in c and (not _is_num(c["timeout_seconds"]) or c["timeout_seconds"] <= 0):
        err("checks.url.timeout_seconds", "0보다 큰 숫자여야 합니다")
    if "retries" in c and (not _is_int(c["retries"]) or c["retries"] < 0):
        err("checks.url.retries", "0 이상 정수여야 합니다")
    if "retry_delay_seconds" in c and (not _is_num(c["retry_delay_seconds"]) or c["retry_delay_seconds"] < 0):
        err("checks.url.retry_delay_seconds", "0 이상 숫자여야 합니다")
    if "retry_on_status" in c:
        ros = c["retry_on_status"]
        if not isinstance(ros, list) or not ros or not all(_is_int(x) and 100 <= x <= 599 for x in ros):
            err("checks.url.retry_on_status", "100~599 정수 목록이어야 합니다")
    if "retry_on_mismatch" in c and not isinstance(c["retry_on_mismatch"], bool):
        err("checks.url.retry_on_mismatch", "true/false여야 합니다")
    if "user_agent" in c and (not isinstance(c["user_agent"], str) or not c["user_agent"]):
        err("checks.url.user_agent", "비어 있지 않은 문자열이어야 합니다")
    urls = c.get("urls")
    if not isinstance(urls, list) or not urls:
        err("checks.url.urls", "1개 이상의 URL 배열이어야 합니다")
        return
    item_keys = {
        "url",
        "expect_status",
        "min_bytes",
        "max_bytes",
        "content_type",
        "must_contain",
        "must_not_contain",
        "soft_error_check",
    }
    for i, item in enumerate(urls):
        p = f"checks.url.urls[{i}]"
        if not isinstance(item, dict):
            err(p, "매핑이어야 합니다")
            continue
        _unknown_keys(item, item_keys, p, err)
        if not isinstance(item.get("url"), str) or not HTTP_RE.match(item.get("url", "")):
            err(p, "'url'은 http(s) URL이어야 합니다")
        if "expect_status" in item and (
            not _is_int(item["expect_status"]) or not (100 <= item["expect_status"] <= 599)
        ):
            err(f"{p}.expect_status", "100~599 정수여야 합니다")
        if "min_bytes" in item and (not _is_int(item["min_bytes"]) or item["min_bytes"] < 0):
            err(f"{p}.min_bytes", "0 이상 정수여야 합니다")
        if "max_bytes" in item and (not _is_int(item["max_bytes"]) or item["max_bytes"] < 1):
            err(f"{p}.max_bytes", "1 이상 정수여야 합니다")
        if "content_type" in item and (not isinstance(item["content_type"], str) or not item["content_type"]):
            err(f"{p}.content_type", "비어 있지 않은 문자열이어야 합니다")
        if "must_contain" in item:
            _check_str_or_list(item["must_contain"], f"{p}.must_contain", err)
        if "must_not_contain" in item:
            v = item["must_not_contain"]
            if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
                err(f"{p}.must_not_contain", "비어 있지 않은 문자열 목록이어야 합니다")
        if "soft_error_check" in item and not isinstance(item["soft_error_check"], bool):
            err(f"{p}.soft_error_check", "true/false여야 합니다")


def _validate_tz(value, path, err):
    if value is None:
        return
    try:
        parse_timezone(value, None)
    except ValueError as exc:
        err(path, str(exc))


def _validate_freshness(c, err):
    if not isinstance(c, dict):
        err("checks.freshness", "매핑이어야 합니다")
        return
    _unknown_keys(c, {"max_age_hours", "mode", "sources"}, "checks.freshness", err)
    if "max_age_hours" not in c or not _is_num(c.get("max_age_hours")) or c.get("max_age_hours") <= 0:
        err("checks.freshness.max_age_hours", "0보다 큰 숫자가 필요합니다")
    if "mode" in c and c["mode"] not in ("all", "newest"):
        err("checks.freshness.mode", "'all' 또는 'newest'여야 합니다")
    sources = c.get("sources")
    if not isinstance(sources, list) or not sources:
        err("checks.freshness.sources", "1개 이상의 소스 배열이어야 합니다")
        return
    allowed = {
        "file_mtime": {"type", "path", "glob", "pick", "by"},
        "filename_date": {"type", "path", "timezone", "glob", "pick", "by"},
        "json_timestamp": {"type", "path", "url", "pointer", "timezone", "glob", "pick", "by"},
        "text_date": {"type", "path", "regex", "format", "timezone", "glob", "pick", "by"},
        "git_commit_time": {"type", "path", "glob", "pick", "by"},
        "github_commit_time": {"type", "repo", "path", "branch", "glob", "pick", "by"},
    }
    for i, src in enumerate(sources):
        p = f"checks.freshness.sources[{i}]"
        if not isinstance(src, dict):
            err(p, "매핑이어야 합니다")
            continue
        stype = src.get("type")
        if stype not in allowed:
            err(
                f"{p}.type",
                "file_mtime|filename_date|json_timestamp|text_date|git_commit_time|github_commit_time 중 하나여야 합니다",
            )
            continue
        _unknown_keys(src, allowed[stype], p, err)
        if stype in ("file_mtime", "filename_date", "text_date"):
            if not isinstance(src.get("path"), str) or not src.get("path"):
                err(p, "이 유형에는 'path'가 필요합니다")
        if stype == "json_timestamp":
            has_path = "path" in src
            has_url = "url" in src
            if has_path == has_url:
                err(p, "json_timestamp는 'path'와 'url' 중 정확히 하나가 필요합니다")
            if has_path and (not isinstance(src.get("path"), str) or not src.get("path")):
                err(f"{p}.path", "비어 있지 않은 문자열이어야 합니다")
            if has_url and (not isinstance(src.get("url"), str) or not HTTP_RE.match(src.get("url", ""))):
                err(f"{p}.url", "http(s) URL이어야 합니다")
            if has_url and any(k in src for k in ("glob", "pick", "by")):
                err(p, "json_timestamp의 url 소스에는 glob/pick/by를 쓸 수 없습니다")
            if "pointer" in src and not isinstance(src["pointer"], str):
                err(f"{p}.pointer", "문자열이어야 합니다")
            if "timezone" in src:
                _validate_tz(src["timezone"], f"{p}.timezone", err)
        if stype == "filename_date" and "timezone" in src:
            _validate_tz(src["timezone"], f"{p}.timezone", err)
        if stype == "github_commit_time":
            if not isinstance(src.get("repo"), str) or not REPO_RE.match(src.get("repo", "")):
                err(f"{p}.repo", "'owner/name' 형식이 필요합니다")
            if "branch" in src and (not isinstance(src["branch"], str) or not src["branch"]):
                err(f"{p}.branch", "비어 있지 않은 문자열이어야 합니다")
            if "path" in src and (not isinstance(src["path"], str) or not src["path"]):
                err(f"{p}.path", "비어 있지 않은 문자열이어야 합니다")
            if src.get("glob") is True and not src.get("path"):
                err(f"{p}.path", "glob: true에는 path(패턴)가 필요합니다")
        _validate_glob_selector(src, p, err)
        if stype == "text_date":
            if not isinstance(src.get("regex"), str) or not src.get("regex"):
                err(f"{p}.regex", "비어 있지 않은 정규식 문자열이 필요합니다")
            else:
                try:
                    re.compile(src["regex"])
                except re.error as exc:
                    err(f"{p}.regex", f"정규식 오류: {exc}")
            if "format" in src and (not isinstance(src["format"], str) or not src["format"]):
                err(f"{p}.format", "비어 있지 않은 문자열이어야 합니다")
            if "timezone" in src:
                _validate_tz(src["timezone"], f"{p}.timezone", err)
        if stype == "git_commit_time" and "path" in src and not isinstance(src["path"], str):
            err(f"{p}.path", "문자열이어야 합니다")


def _validate_delivery(c, err):
    if not isinstance(c, dict):
        err("checks.delivery", "매핑이어야 합니다")
        return
    _unknown_keys(c, {"mode", "on_missing", "evidence"}, "checks.delivery", err)
    if "mode" in c and c["mode"] not in ("all", "any"):
        err("checks.delivery.mode", "'all' 또는 'any'여야 합니다")
    if "on_missing" in c and c["on_missing"] not in ("FAIL", "WARN"):
        err("checks.delivery.on_missing", "'FAIL' 또는 'WARN'이어야 합니다")
    evidence = c.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        err("checks.delivery.evidence", "1개 이상의 증거 배열이어야 합니다")
        return
    allowed = {
        "commit": {"type", "repo", "sha", "branch", "path", "message_contains"},
        "pr": {"type", "repo", "number", "require_merged", "path"},
        "log_file": {"type", "path", "must_contain", "regex"},
        "manifest": {"type", "path", "pointer", "equals"},
        "remote_url": {"type", "url", "must_contain", "min_bytes"},
        "workflow_run": {"type", "repo", "workflow", "sha", "branch", "conclusion"},
    }
    for i, ev in enumerate(evidence):
        p = f"checks.delivery.evidence[{i}]"
        if not isinstance(ev, dict):
            err(p, "매핑이어야 합니다")
            continue
        etype = ev.get("type")
        if etype not in allowed:
            err(
                f"{p}.type",
                "commit|pr|log_file|manifest|remote_url|workflow_run 중 하나여야 합니다",
            )
            continue
        _unknown_keys(ev, allowed[etype], p, err)
        if etype in ("commit", "pr", "workflow_run"):
            if not isinstance(ev.get("repo"), str) or not REPO_RE.match(ev.get("repo", "")):
                err(f"{p}.repo", "'owner/name' 형식이 필요합니다")
        if etype == "commit":
            if "sha" not in ev and "branch" not in ev:
                err(p, "'sha' 또는 'branch'가 필요합니다(생략 시 branch의 최신 커밋 자동 확인)")
            if "sha" in ev and not _is_valid_sha_ref(ev.get("sha")):
                err(f"{p}.sha", "7~40자리 16진수 커밋 SHA 또는 HEAD/latest가 필요합니다")
            if "branch" in ev and (not isinstance(ev["branch"], str) or not ev["branch"]):
                err(f"{p}.branch", "비어 있지 않은 문자열이어야 합니다")
            if "path" in ev and (not isinstance(ev["path"], str) or not ev["path"]):
                err(f"{p}.path", "비어 있지 않은 문자열이어야 합니다")
            if "message_contains" in ev and (not isinstance(ev["message_contains"], str) or not ev["message_contains"]):
                err(f"{p}.message_contains", "비어 있지 않은 문자열이어야 합니다")
        elif etype == "pr":
            if not _is_int(ev.get("number")) or ev.get("number") < 1:
                err(f"{p}.number", "1 이상 정수가 필요합니다")
            if "require_merged" in ev and not isinstance(ev["require_merged"], bool):
                err(f"{p}.require_merged", "true/false여야 합니다")
            if "path" in ev and (not isinstance(ev["path"], str) or not ev["path"]):
                err(f"{p}.path", "비어 있지 않은 문자열이어야 합니다")
        elif etype == "log_file":
            if not isinstance(ev.get("path"), str) or not ev.get("path"):
                err(p, "'path'가 필요합니다")
            if "must_contain" in ev:
                _check_str_or_list(ev["must_contain"], f"{p}.must_contain", err)
            if "regex" in ev:
                if not isinstance(ev["regex"], str) or not ev["regex"]:
                    err(f"{p}.regex", "비어 있지 않은 정규식 문자열이 필요합니다")
                else:
                    try:
                        re.compile(ev["regex"])
                    except re.error as exc:
                        err(f"{p}.regex", f"정규식 오류: {exc}")
        elif etype == "manifest":
            if not isinstance(ev.get("path"), str) or not ev.get("path"):
                err(p, "'path'가 필요합니다")
            if "pointer" in ev and not isinstance(ev["pointer"], str):
                err(f"{p}.pointer", "문자열이어야 합니다")
        elif etype == "remote_url":
            if not isinstance(ev.get("url"), str) or not HTTP_RE.match(ev.get("url", "")):
                err(f"{p}.url", "http(s) URL이 필요합니다")
            if "must_contain" in ev:
                _check_str_or_list(ev["must_contain"], f"{p}.must_contain", err)
            if "min_bytes" in ev and (not _is_int(ev["min_bytes"]) or ev["min_bytes"] < 0):
                err(f"{p}.min_bytes", "0 이상 정수여야 합니다")
        elif etype == "workflow_run":
            if not isinstance(ev.get("workflow"), str) or not ev.get("workflow"):
                err(f"{p}.workflow", "워크플로 이름이 필요합니다")
            if "sha" in ev and not _is_valid_sha_ref(ev.get("sha")):
                err(f"{p}.sha", "7~40자리 16진수 커밋 SHA 또는 HEAD/latest여야 합니다")
            if "branch" in ev and (not isinstance(ev["branch"], str) or not ev["branch"]):
                err(f"{p}.branch", "비어 있지 않은 문자열이어야 합니다")
            if "conclusion" in ev and (not isinstance(ev["conclusion"], str) or not ev["conclusion"]):
                err(f"{p}.conclusion", "비어 있지 않은 문자열이어야 합니다")


def _validate_extensions(ext, err):
    if not isinstance(ext, dict):
        err("extensions", "매핑이어야 합니다")
        return
    for name, entry in ext.items():
        p = f"extensions.{name}"
        if not name:
            err("extensions", "플러그인 이름이 비어 있습니다")
            continue
        if not isinstance(entry, dict):
            err(p, "매핑이어야 합니다")
            continue
        _unknown_keys(entry, {"enabled", "params"}, p, err)
        if not isinstance(entry.get("enabled"), bool):
            err(p, "'enabled' true/false가 필요합니다")
        if "params" in entry and not isinstance(entry["params"], dict):
            err(f"{p}.params", "매핑이어야 합니다")


def validate_artifact_config(config) -> list[str]:
    """선언 구조를 검사해 문제 목록을 돌려준다(빈 목록이면 정상)."""
    errors: list[str] = []

    def err(path: str, msg: str):
        errors.append(f"{path}: {msg}" if path else msg)

    if not isinstance(config, dict):
        return ["artifact 선언 최상위는 매핑(오브젝트)이어야 합니다"]
    _unknown_keys(
        config,
        {
            "schema_version",
            "name",
            "title",
            "description",
            "repo",
            "artifact_type",
            "url",
            "checks",
            "extensions",
        },
        "",
        err,
    )
    if config.get("schema_version") != "1.0":
        err("schema_version", '문자열 "1.0"이어야 합니다 (따옴표로 감싸 주세요)')
    name = config.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        err("name", "소문자·숫자·._- 로 된 식별자여야 합니다 (예: agent-weekly-card)")
    for opt in ("title", "description"):
        if opt in config and (not isinstance(config[opt], str) or not config[opt]):
            err(opt, "비어 있지 않은 문자열이어야 합니다")
    if "repo" in config and (not isinstance(config["repo"], str) or not REPO_RE.match(config["repo"])):
        err("repo", "'owner/name' 형식이어야 합니다")
    if "artifact_type" in config and config["artifact_type"] not in ("A", "B", "C", "D"):
        err("artifact_type", "A|B|C|D 중 하나여야 합니다")
    if "url" in config and (not isinstance(config["url"], str) or not HTTP_RE.match(config["url"])):
        err("url", "http(s) URL이어야 합니다")

    checks = config.get("checks")
    if not isinstance(checks, dict):
        err("checks", "매핑이어야 하며 files/url/freshness/delivery 4칸이 모두 필요합니다")
    else:
        _unknown_keys(checks, set(CHECK_KEYS), "checks", err)
        for key in CHECK_KEYS:
            if key not in checks:
                err("checks", f"필수 검사 '{key}'가 없습니다")
        if "files" in checks:
            _validate_files(checks["files"], err)
        if "url" in checks:
            _validate_url(checks["url"], err)
        if "freshness" in checks:
            _validate_freshness(checks["freshness"], err)
        if "delivery" in checks:
            _validate_delivery(checks["delivery"], err)
    if "extensions" in config:
        _validate_extensions(config["extensions"], err)
    for tpl_err in validate_templates(config):
        err("동적 자리표시자", tpl_err)
    return errors


def load_validated_artifact(path):
    """선언 파일을 읽고 검증한다. 문제가 있으면 :class:`InputError`."""
    config = load_structured(path)
    errors = validate_artifact_config(config)
    if errors:
        detail = "\n  - ".join(errors)
        raise InputError(f"artifact 선언이 올바르지 않습니다 ({path}):\n  - {detail}")
    return config


def resolve_root(config, artifact_path, root_arg=None):
    """파일 검사 기준 루트와 표시용 라벨을 돌려준다.

    우선순위: ``--root`` > ``checks.files.root``(선언 파일 기준 상대) > 선언 파일 디렉터리.
    """
    if root_arg is not None:
        root = Path(root_arg).expanduser()
        if not root.is_absolute():
            root = Path.cwd() / root
        return root.resolve(), root_arg
    configured = ((config.get("checks") or {}).get("files") or {}).get("root")
    if configured:
        root = Path(configured).expanduser()
        if not root.is_absolute():
            root = Path(artifact_path).resolve().parent / root
        return root.resolve(), configured
    return Path(artifact_path).resolve().parent, "."
