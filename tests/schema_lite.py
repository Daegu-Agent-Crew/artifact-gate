"""테스트용 경량 JSON Schema 검증기 (표준 라이브러리만 사용).

저장소 스키마(schemas/*.schema.json)가 쓰는 키워드만 지원한다:
type, const, enum, required, properties, additionalProperties, items,
$ref(로컬 #/$defs/...), oneOf, anyOf, not, minItems, minimum, maximum,
exclusiveMinimum, minLength, pattern. format/default/description은 무시.
"""
from __future__ import annotations

import json
import re

_TYPE_MAP = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _resolve_ref(root_schema: dict, ref: str):
    if not ref.startswith("#/"):
        raise ValueError(f"로컬 $ref만 지원합니다: {ref}")
    cur = root_schema
    for token in ref[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if not isinstance(cur, dict) or token not in cur:
            raise ValueError(f"$ref 대상을 찾을 수 없습니다: {ref}")
        cur = cur[token]
    return cur


def validate(instance, schema: dict, root_schema: dict | None = None, path: str = "$") -> list[str]:
    """검증 오류 문자열 목록을 돌려준다(빈 목록이면 통과)."""
    root_schema = root_schema if root_schema is not None else schema
    errors: list[str] = []
    if schema is True or schema == {}:
        return errors
    if schema is False:
        return [f"{path}: 허용되지 않는 값"]

    if "$ref" in schema:
        return validate(instance, _resolve_ref(root_schema, schema["$ref"]), root_schema, path)

    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_TYPE_MAP[t](instance) for t in types):
            return [f"{path}: 타입이 {types} 중 하나여야 합니다 (실제 {type(instance).__name__})"]

    if "const" in schema:
        if _canonical(instance) != _canonical(schema["const"]):
            errors.append(f"{path}: {schema['const']!r}여야 합니다 (실제 {instance!r})")

    if "enum" in schema:
        if not any(_canonical(instance) == _canonical(opt) for opt in schema["enum"]):
            errors.append(f"{path}: {schema['enum']} 중 하나여야 합니다 (실제 {instance!r})")

    if "oneOf" in schema:
        valid = [i for i, sub in enumerate(schema["oneOf"]) if not validate(instance, sub, root_schema, path)]
        if len(valid) != 1:
            errors.append(f"{path}: oneOf {len(schema['oneOf'])}개 중 정확히 1개만 맞아야 합니다 (맞은 항목 {valid})")
    if "anyOf" in schema:
        if not any(not validate(instance, sub, root_schema, path) for sub in schema["anyOf"]):
            errors.append(f"{path}: anyOf 항목 중 어느 것도 맞지 않습니다")
    if "not" in schema:
        if not validate(instance, schema["not"], root_schema, path):
            errors.append(f"{path}: 'not' 조건에 걸리면 안 됩니다")

    if isinstance(instance, str):
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append(f"{path}: 패턴 {schema['pattern']!r}과 맞지 않습니다")
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: 길이가 {schema['minLength']} 이상이어야 합니다")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {schema['minimum']} 이상이어야 합니다")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: {schema['maximum']} 이하여야 합니다")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: {schema['exclusiveMinimum']}보다 커야 합니다")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: 항목이 {schema['minItems']}개 이상이어야 합니다")
        if "items" in schema:
            for i, item in enumerate(instance):
                errors.extend(validate(item, schema["items"], root_schema, f"{path}[{i}]"))

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: 필수 키 {key!r}가 없습니다")
        props = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, value in instance.items():
            if key in props:
                errors.extend(validate(value, props[key], root_schema, f"{path}.{key}"))
            elif additional is False:
                errors.append(f"{path}: 허용되지 않는 키 {key!r}")
            elif isinstance(additional, dict):
                errors.extend(validate(value, additional, root_schema, f"{path}.{key}"))

    return errors


def load_schema(path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
