"""Strict rules for everything that is saved."""

import json
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, StringConstraints

Identifier = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


class Contract(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        revalidate_instances="always",
    )


def _unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def load_object(raw: str | bytes) -> dict[str, Any]:
    """Reject ambiguous JSON objects, including nested duplicate keys."""
    record = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(record, dict):
        raise ValueError("Expected a JSON object.")
    return record
