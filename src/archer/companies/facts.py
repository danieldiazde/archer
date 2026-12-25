"""What a company had reported before a given day.

The SEC publishes every number from a company's reports with the date it was filed.
Later reports can restate a period, so the same period has several versions. Only the
versions filed before the day may be used, or the past would know the future.
"""

from datetime import date, timedelta
from typing import NamedTuple

FORMS = ("10-K", "10-Q", "10-KT", "10-QT")
# Companies name the same thing differently. The first name with a value wins, so the
# broadest comes first.
FLOWS = {
    "revenue": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ),
    "cost_of_revenue": (
        "CostOfRevenue",
        "CostOfGoodsAndServicesSold",
        "CostOfGoodsSold",
    ),
    "gross_profit": ("GrossProfit",),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "operating_cash": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ),
}
LEVELS = {
    "assets": ("Assets",),
    "equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
}
# The cover page counts the shares on its own date. The other counts are restated for
# splits until the filing.
COVER = "EntityCommonStockSharesOutstanding"
COUNTS = (
    "WeightedAverageNumberOfSharesOutstandingBasic",
    "CommonStockSharesOutstanding",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
)
# The value of all shares held by outsiders, on the cover of each annual report.
FLOAT = "EntityPublicFloat"
# The part of subsidiaries that belongs to others. Redeemable means that they can
# demand money for it.
OTHERS = "MinorityInterest"
OTHERS_REDEEMABLE = "RedeemableNoncontrollingInterestEquityCarryingAmount"
WANTED = {t for tags in (*FLOWS.values(), *LEVELS.values()) for t in tags}
WANTED |= {COVER, *COUNTS, FLOAT, OTHERS, OTHERS_REDEEMABLE}
# A small company has 90 days for its annual report, after a last report on nine months.
STALE = timedelta(days=270)
YEAR = timedelta(days=365)
NEAR = timedelta(days=10)
# Counts that differ this much mean a wrong scale or a missing class of shares.
DISAGREE = 5.0
# All shares against those of outsiders. Below one leaves room for buybacks and for a
# price from another day. Insiders can own most of a company.
FEWEST_PER_PUBLIC, MOST_PER_PUBLIC = 0.6, 10.0
# A larger count than the chosen one may mean that shares are missing from it.
MOST_LARGER = 1.5
# This many times larger and outside the float is a number typed in the wrong unit.
UNIT_ERROR = 500
# With a larger part for others, the whole company's figures say little about the value
# of the listed company.
MOST_FOR_OTHERS = 0.25
# Unless their part is below this share of the company's value.
LEAST_FOR_OTHERS = 0.10
# Below this part of the assets, a profit is too small to split.
LEAST_PROFIT = 0.01
# How far the price may be from the day of the public float.
PRICE_NEAR = timedelta(days=20)


class Fact(NamedTuple):
    start: date | None
    end: date
    value: float
    filed: date


type Facts = dict[str, list[Fact]]
type Periods = dict[tuple[date | None, date], Fact]


def trim(page: dict, since: date) -> dict[str, list[list]]:
    """Keep the few numbers that the table needs, for periods that end after a day."""
    kept: dict[str, list[list]] = {}
    for group in page.get("facts", {}).values():
        for tag in WANTED & group.keys():
            units = group[tag]["units"]
            # Numbers in another currency are left out.
            for row in units.get("USD", []) + units.get("shares", []):
                form = str(row.get("form", "")).removesuffix("/A")
                if form in FORMS and row["end"] >= since.isoformat():
                    line = [row.get("start"), row["end"], row["val"], row["filed"]]
                    kept.setdefault(tag, []).append(line)
    return kept


def load(kept: dict[str, list[list]]) -> Facts:
    def day(text: str) -> date:
        return date.fromisoformat(text)

    return {
        tag: [
            Fact(day(start) if start else None, day(end), float(value), day(filed))
            for start, end, value, filed in rows
        ]
        for tag, rows in kept.items()
    }


def known(facts: Facts, tag: str, as_of: date) -> Periods:
    """The newest version of every period, from reports filed before that day."""
    found: Periods = {}
    for fact in sorted(facts.get(tag, []), key=lambda f: f.filed):
        if fact.filed < as_of:
            found[fact.start, fact.end] = fact
    return found


def _length(fact: Fact) -> timedelta:
    return fact.end - fact.start if fact.start else timedelta(0)


def _is_year(fact: Fact) -> bool:
    return abs(_length(fact) - YEAR) <= 2 * NEAR


def past_year(periods: Periods, end: date) -> tuple[float, date] | None:
    """Total of the twelve months up to `end`, and when its last part was filed.

    Quarterly reports give the total since the start of the fiscal year. The rest comes
    from the last full year, minus the same months of that year.
    """
    ending = [f for f in periods.values() if f.start and f.end == end]
    whole = [f for f in ending if _is_year(f)]
    if whole:
        return whole[0].value, whole[0].filed
    parts = [f for f in ending if timedelta(days=80) <= _length(f) < YEAR - 2 * NEAR]
    if not parts:
        return None
    now = max(parts, key=_length)
    year = before = None
    for f in periods.values():
        if not f.start:
            continue
        if _is_year(f) and abs(now.start - f.end) <= NEAR:
            year = f
        same = abs(now.start - f.start - YEAR) <= NEAR
        if same and abs(now.end - f.end - YEAR) <= NEAR:
            before = f
    if year is None or before is None:
        return None
    filed = max(now.filed, year.filed, before.filed)
    return year.value + now.value - before.value, filed


def _first(
    facts: Facts, tags: tuple[str, ...], as_of: date, end: date, *, flow: bool
) -> tuple[float, date] | None:
    for tag in tags:
        periods = known(facts, tag, as_of)
        if flow:
            found = past_year(periods, end)
        else:
            level = periods.get((None, end))
            found = (level.value, level.filed) if level else None
        if found:
            return found
    return None


def public_shares(facts: Facts, as_of: date, closes: dict[str, float]) -> float | None:
    """Shares held by outsiders on the scale of today's prices, or None.

    `closes` holds closing prices by date, already restated for every split.
    """
    floats = [f for f in known(facts, FLOAT, as_of).values() if f.value > 0]
    if not floats or not closes:
        return None
    last = max(floats, key=lambda f: f.end)
    prices = {date.fromisoformat(day): price for day, price in closes.items()}
    day = min(prices, key=lambda d: abs(d - last.end))
    return last.value / prices[day] if abs(day - last.end) <= PRICE_NEAR else None


def shares(
    facts: Facts,
    as_of: date,
    splits: dict[date, float],
    public: float | None = None,
) -> tuple[float | None, str]:
    """Shares outstanding on the scale of today's prices, or why they are unknown.

    `splits` holds new shares per old share on each split's date. `public` is the
    number of shares held by outsiders, if known.
    """

    def scaled(value: float, since: date) -> float:
        for day, ratio in splits.items():
            if day > since:
                value *= ratio
        return value

    counts = []
    cover = known(facts, COVER, as_of).values()
    if cover:
        last = max(cover, key=lambda f: (f.end, f.filed))
        counts.append((last, scaled(last.value, last.end)))
    for tag in COUNTS:
        periods = known(facts, tag, as_of).values()
        if periods:
            # The shortest period up to the newest date is the closest to today.
            last = max(periods, key=lambda f: (f.end, -_length(f), f.filed))
            counts.append((last, scaled(last.value, last.filed)))
    counts = [(f, n) for f, n in counts if n > 0 and as_of - f.end <= STALE]
    if not counts:
        return None, "no share count"
    numbers = [n for _, n in counts]
    if public is None:
        if max(numbers) > DISAGREE * min(numbers):
            return None, "share counts disagree"
        chosen, fitting = numbers[0], numbers
    else:
        low, high = FEWEST_PER_PUBLIC, MOST_PER_PUBLIC
        fitting = [n for n in numbers if low <= n / public <= high]
        if not fitting:
            return None, "share count does not fit the public float"
        chosen = fitting[0]
    # A float can be older than a merger, so a count outside it still speaks.
    larger = [n for n in numbers if n in fitting or n <= UNIT_ERROR * chosen]
    if max(larger) > MOST_LARGER * chosen:
        return None, "share counts disagree"
    return chosen, ""


def others_own_much(
    facts: Facts, as_of: date, end: date, value: float | None = None
) -> bool:
    """Whether outsiders of the listed company own more than a quarter of the whole.

    They can be partners or holders of another class in a subsidiary. The reported
    figures include their part, and the listed shares do not.
    """

    def level(tag: str) -> float | None:
        found = known(facts, tag, as_of).get((None, end))
        return found.value if found else None

    minority = level(OTHERS) or 0.0
    theirs = minority + (level(OTHERS_REDEEMABLE) or 0.0)
    if theirs > 0:
        own, both = (level(tag) for tag in LEVELS["equity"])
        if own is None and both is not None:
            own = both - minority
        total = None if own is None else own + theirs
        # Years of buybacks can leave no equity. Then a tiny part looks like a large one.
        small = value is not None and theirs < LEAST_FOR_OTHERS * (value + theirs)
        if not small and (
            total is None or total <= 0 or theirs / total > MOST_FOR_OTHERS
        ):
            return True
    ours = _first(facts, ("NetIncomeLoss",), as_of, end, flow=True)
    whole = _first(facts, ("ProfitLoss",), as_of, end, flow=True)
    assets = level("Assets")
    if not (ours and whole and assets and assets > 0):
        return False
    if abs(whole[0]) < LEAST_PROFIT * assets:
        return False
    return 1 - ours[0] / whole[0] > MOST_FOR_OTHERS


def figures(facts: Facts, as_of: date) -> dict | None:
    """The newest reported figures. All belong to one period end, or are missing."""
    ends = [end for start, end in known(facts, "Assets", as_of) if start is None]
    if not ends or as_of - max(ends) > STALE:
        return None
    end = max(ends)
    earlier = [d for d in ends if abs(end - d - YEAR) <= NEAR]
    row: dict = {"period_end": end.isoformat()}
    dates = []

    def fill(name: str, tags: tuple[str, ...], day: date | None, *, flow: bool) -> None:
        found = _first(facts, tags, as_of, day, flow=flow) if day else None
        row[name] = found[0] if found else None
        if found:
            dates.append(found[1])

    for name, tags in FLOWS.items():
        fill(name, tags, end, flow=True)
    for name, tags in LEVELS.items():
        fill(name, tags, end, flow=False)
    before = earlier[0] if earlier else None
    fill("revenue_before", FLOWS["revenue"], before, flow=True)
    fill("assets_before", LEVELS["assets"], before, flow=False)
    cost = row.pop("cost_of_revenue")
    if row["gross_profit"] is None and None not in (row["revenue"], cost):
        row["gross_profit"] = row["revenue"] - cost
    # Nobody could know this row before that day.
    row["filed"] = max(dates).isoformat()
    return row
