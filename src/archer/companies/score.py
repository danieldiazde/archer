"""Score every company with one fixed formula. See docs/stock-score.md.

The formula uses four published ideas with equal weight. Nothing in it was fitted to
data. A change needs a new version, which runs beside the old one.
"""

import numpy as np
import pandas as pd

VERSION = "1"
PARTS = ("trend", "cheapness", "profitability", "careful_growth")
# Comparing fewer companies than this says little.
SMALLEST = 20
OTHER = "Other"
# Industry codes grouped by what companies sell. The first match counts.
SECTORS: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] = (
    ("Health", ((2830, 2839), (3693, 3693), (3840, 3859), (8000, 8099))),
    ("Technology", ((3570, 3579), (3660, 3699), (3810, 3829), (7370, 7379))),
    ("Energy", ((1200, 1399), (2900, 2999))),
    ("Chemicals", ((2800, 2829), (2840, 2899))),
    ("Telecom and media", ((2700, 2749), (4800, 4899), (7800, 7999))),
    ("Utilities", ((4900, 4949),)),
    ("Banks", ((6000, 6199), (6710, 6719))),
    ("Real estate", ((6500, 6599), (6798, 6798))),
    ("Finance and insurance", ((6200, 6499), (6700, 6799))),
    ("Shops and restaurants", ((5000, 5999), (7000, 7299))),
    ("Consumer goods", ((100, 999), (2000, 2399), (2500, 2519), (3100, 3199))),
    ("Vehicles and machines", ((3400, 3569), (3580, 3659), (3700, 3799))),
    ("Materials", ((1000, 1199), (1400, 1499), (2400, 2499), (2600, 2699))),
    ("Materials", ((3000, 3099), (3200, 3399))),
    ("Building and transport", ((1500, 1799), (4000, 4799))),
    ("Services", ((7300, 7369), (7380, 7799), (8100, 8999))),
)


def sector(code: object) -> str:
    try:
        number = int(str(code))
    except ValueError:
        return OTHER
    for name, spans in SECTORS:
        if any(low <= number <= high for low, high in spans):
            return name
    return OTHER


def _place(values: pd.Series, groups: pd.Series) -> pd.Series:
    """Position among companies of the same industry, from 0 (worst) to 1 (best)."""
    cells = values.groupby(groups)
    return (cells.rank() - 0.5) / cells.transform("count")


def score(table: pd.DataFrame) -> pd.DataFrame:
    """One row per company with its four parts and its score. Missing stays missing."""
    names = table["sic"].map(sector)
    sizes = names.map(names.value_counts())
    names = names.where(sizes >= SMALLEST, OTHER)

    def number(key: str) -> pd.Series:
        return pd.to_numeric(table[key], errors="coerce").astype(float)

    def positive(key: str) -> pd.Series:
        found = number(key)
        return found.where(found > 0)

    cap, assets = positive("market_cap"), positive("assets")
    value = [number(key) / cap for key in ("net_income", "operating_cash", "equity")]
    quality = [number(key) / assets for key in ("gross_profit", "operating_cash")]
    growth = assets / positive("assets_before") - 1

    def part(measures: list[pd.Series], least: int) -> pd.Series:
        places = pd.concat([_place(m, names) for m in measures], axis=1)
        return places.mean(axis=1).where(places.notna().sum(axis=1) >= least)

    found = pd.DataFrame(
        {
            "ticker": table["ticker"],
            "sector": names,
            "group": table["group"],
            "trend": part([number("year_return")], 1),
            # A single measure can mislead, so two of the three must be known.
            "cheapness": part(value, 2),
            "profitability": part(quality, 1),
            # Companies that grow their assets quickly have tended to do worse.
            "careful_growth": part([-growth], 1),
        }
    )
    found["score"] = found[list(PARTS)].mean(axis=1, skipna=False)
    return found


def missing(row: pd.Series) -> str:
    """Name the parts that could not be computed."""
    lost = [name for name in PARTS if not np.isfinite(row[name])]
    return f"No figures for: {', '.join(lost)}"
