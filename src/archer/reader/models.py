"""Exact descriptions of the models in use. A changed line is a new experiment."""

from datetime import date

from .calls import ModelSpec

# https://platform.claude.com/docs/en/models/haiku-5-5/overview, read 2026-12-22.
# The provider asks callers to leave temperature unset.
HAIKU = ModelSpec(
    provider="anthropic",
    name="claude-haiku-5-5",
    trained_through=date(2026, 6, 30),
    settings={"effort": "medium"},
    input_usd=0.10,
    output_usd=0.50,
    max_output=6000,
)
