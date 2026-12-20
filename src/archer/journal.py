"""Reject ambiguous JSON objects, including nested duplicate keys."""

import json
from typing import Any


def _unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def load_object(raw: str | bytes) -> dict[str, Any]:
    record = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(record, dict):
        raise ValueError("Expected a JSON object.")
    return record
