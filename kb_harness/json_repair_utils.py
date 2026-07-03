"""JSON repair and lightweight schema validation for LLM outputs."""

from __future__ import annotations

import json
import re
from typing import Any


class JsonRepairError(ValueError):
    """Raised when a model response cannot be converted to JSON."""


class SchemaValidationError(ValueError):
    """Raised when repaired JSON misses required fields."""


def repair_json_text(text: str) -> tuple[Any, str]:
    """Parse JSON from a model response, applying conservative repairs."""
    candidates = _candidate_json_strings(text)
    errors: list[str] = []
    for candidate in candidates:
        repaired = _repair_common_json(candidate)
        try:
            return json.loads(repaired), repaired
        except json.JSONDecodeError as exc:
            errors.append(str(exc))
    raise JsonRepairError("; ".join(errors) if errors else "no JSON object or array found")


def validate_required_fields(data: Any, required_fields: list[str]) -> None:
    missing = []
    for field in required_fields:
        try:
            _get_nested(data, field)
        except KeyError:
            missing.append(field)
    if missing:
        raise SchemaValidationError(f"missing required fields: {', '.join(missing)}")


def validate_schema(data: Any, schema: dict[str, Any]) -> None:
    """Validate a conservative JSON Schema subset used by harness LLM outputs."""
    _validate_schema_node(data, schema, "$")


def _candidate_json_strings(text: str) -> list[str]:
    stripped = text.strip()
    candidates = []
    fenced = re.findall(r"```(?:json)?\s*(.*?)```", stripped, flags=re.DOTALL | re.IGNORECASE)
    candidates.extend(item.strip() for item in fenced if item.strip())
    if stripped:
        candidates.append(stripped)
    object_candidate = _extract_balanced(stripped, "{", "}")
    if object_candidate:
        candidates.append(object_candidate)
    array_candidate = _extract_balanced(stripped, "[", "]")
    if array_candidate:
        candidates.append(array_candidate)
    return list(dict.fromkeys(candidates))


def _repair_common_json(text: str) -> str:
    repaired = text.strip()
    repaired = repaired.replace("\ufeff", "")
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
    return repaired


def _extract_balanced(text: str, open_char: str, close_char: str) -> str | None:
    start = text.find(open_char)
    if start < 0:
        return None
    depth = 0
    in_string = False
    escape = False
    for index, char in enumerate(text[start:], start=start):
        if escape:
            escape = False
            continue
        if char == "\\":
            escape = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if char == open_char:
            depth += 1
        elif char == close_char:
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def _get_nested(data: Any, field: str) -> Any:
    current = data
    for part in field.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        raise KeyError(field)
    return current


def _validate_schema_node(data: Any, schema: dict[str, Any], path: str) -> None:
    expected_type = schema.get("type")
    if expected_type and not _matches_type(data, str(expected_type)):
        raise SchemaValidationError(f"{path} expected {expected_type}, got {type(data).__name__}")

    if isinstance(data, dict):
        required = schema.get("required", [])
        if isinstance(required, list):
            missing = [str(field) for field in required if str(field) not in data]
            if missing:
                raise SchemaValidationError(f"{path} missing required fields: {', '.join(missing)}")
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for key, child_schema in properties.items():
                if key in data and isinstance(child_schema, dict):
                    _validate_schema_node(data[key], child_schema, f"{path}.{key}")

    if isinstance(data, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(data):
                _validate_schema_node(item, item_schema, f"{path}[{index}]")


def _matches_type(data: Any, expected_type: str) -> bool:
    if expected_type == "object":
        return isinstance(data, dict)
    if expected_type == "array":
        return isinstance(data, list)
    if expected_type == "string":
        return isinstance(data, str)
    if expected_type == "number":
        return isinstance(data, (int, float)) and not isinstance(data, bool)
    if expected_type == "integer":
        return isinstance(data, int) and not isinstance(data, bool)
    if expected_type == "boolean":
        return isinstance(data, bool)
    if expected_type == "null":
        return data is None
    return True
