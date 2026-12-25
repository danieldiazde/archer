"""Exact descriptions of the models in use. A changed line is a new experiment."""

import re
from datetime import date

from .calls import ModelSpec

# https://platform.claude.com/docs/en/models/haiku-5-5/overview, read 2026-12-22.
# The provider asks callers to leave temperature unset.
HAIKU = ModelSpec(
    provider="anthropic",
    name="claude-haiku-5-5",
    trained_through=date(2026, 6, 30),
    settings={"effort": "medium", "api_version": "2026-10-21"},
    input_usd=0.10,
    output_usd=0.50,
    max_output=6000,
)

# The same model, asked in batches at half the price. Prices are not part of identity(),
# so both belong to one series.
HAIKU_BATCH = HAIKU.model_copy(update={"input_usd": 0.05, "output_usd": 0.25})

# Agreed by the owner on December 22, 2026. Raising it is the owner's decision.
MONTHLY_USD = 5.0

# The share of MONTHLY_USD for the study of unseen releases, fixed in
# docs/studies/unseen-releases.md. Months that are not listed give it nothing.
STUDY_USD = {"2026-12": 4.5, "2027-01": 2.5, "2027-02": 2.0}


def study_limit(month: str) -> float:
    """Dollars the study of unseen releases may spend in a month such as 2026-12."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError(f"Write a month as 2026-12, not {month!r}.")
    return STUDY_USD.get(month, 0.0)


def nightly_limit(month: str) -> float:
    """Dollars left for the nightly reader in the same month."""
    return MONTHLY_USD - study_limit(month)
