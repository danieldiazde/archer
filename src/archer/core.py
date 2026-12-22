"""Core allocation study and one-session-at-a-time local paper comparison."""

import argparse
import csv
import hashlib
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from .allocation import EqualWeight
from .baskets import BasketPlan, _panel
from .baskets import _snapshot as basket_view
from .capital import MxnAccount, Scenario
from .compare import _history
from .data.daily import completed_sessions
from .experiments import Plan, register, run
from .experiments.study import Arm
from .investable import Universe, freeze, profile_bars
from .journal import load_object
from .ledger import Bar
from .portfolio import Holding, Portfolio, Proposal, decide, settle
from .revisions import LIMIT_BP, ReviewRequired, Revision, reconcile
from .sessions import advance, market_hours
from .strategy import Abstain


def _download_core(path: Path, start: date, now: datetime) -> list[Bar]:
    catalog = Universe.read(Path("config/paper_universe.json"))
    members = catalog.profiles["core"]
    universe = Universe(
        version=catalog.version,
        assets={k: catalog.assets[k] for k in members},
        profiles={"core": members},
    )
    freeze(universe, path, start=start, now=now, order_usd=1000)
    return profile_bars(path, universe, "core", now=now)


def register_study(root: Path, now: datetime) -> list[str]:
    """Register all comparisons before inspecting any outcome. Keep 2026 out."""
    bars = _download_core(root / "core_snapshot", date(2015, 1, 2), now)
    path = root / "core_snapshot" / "panel.csv"
    end = date(2025, 12, 31)
    if max(b.session for b in bars) < end:
        raise ValueError("Incomplete study window.")
    with path.open("x", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(Bar.model_fields))
        writer.writeheader()
        for bar in bars:
            if bar.session <= end:
                writer.writerow(bar.model_dump())
    equal = Arm(rule="equal", interval=21)
    trend = Arm(rule="trend_cash", interval=21)
    common = dict(
        family="core_trend",
        source="Yahoo Finance via yfinance, fixed core profile, zero cash yield",
        first_fill=date(2017, 1, 3),
        last_mark=end,
        cost_bp=10,
        stress_bp=30,
        hurdle_bp=0,
        drawdown_budget_pct=20,
        account=MxnAccount(
            initial_mxn=20000,
            fx_fee_bp=0,
            benchmark=Scenario(kind="scenario", mxn_per_usd=20, annual_effective_pct=0),
        ),
    )
    plans = [
        Plan(
            **common,
            experiment="core_trend_21",
            control=equal,
            candidate=trend,
            hypothesis="Leaving nonpositive 252-session sleeves in cash improves net return over equal weights.",
        )
    ]
    for interval in (5, 1):
        plans.append(
            Plan(
                **common,
                experiment=f"core_trend_{interval}",
                hypothesis=f"A {interval}-session review interval improves trend return over 21-session reviews.",
                control=trend,
                candidate=Arm(rule="trend_cash", interval=interval),
            )
        )
    for plan in plans:
        register(root, plan, path)
    return [plan.experiment for plan in plans]


# Review all books each close, but only submit new targets on their scheduled days.
_BOOKS = {
    "buy_hold": BasketPlan(EqualWeight(), None),
    "equal": Arm(rule="equal", interval=21).build(),
    "trend": Arm(rule="trend_cash", interval=21).build(),
    "trend_5": Arm(rule="trend_cash", interval=5).build(),
    "trend_1": Arm(rule="trend_cash", interval=1).build(),
}
_COST_BP = 10
_ORDER = TypeAdapter(Proposal)


def _late_distributions(
    revisions: tuple[Revision, ...], books_before: Callable[[date], dict | None]
) -> dict[str, float]:
    """Cash owed on the shares each book held going into a revised distribution."""
    owed = dict.fromkeys(_BOOKS, 0.0)
    for revision in revisions:
        if revision.field != "dividend_per_old_share":
            continue
        # No record before the series began means there were no shares to pay.
        for key, book in (books_before(revision.session) or {}).items():
            held = {h["asset"]: h["shares"] for h in book["holdings"]}
            owed[key] += held[revision.asset] * (revision.now - revision.was)
    return owed


def _mark(
    bars: list[Bar],
    previous: dict | None,
    session: date,
    *,
    accept: str | None = None,
    books_before: Callable[[date], dict | None] = lambda day: None,
) -> dict:
    panel = _panel(bars, False)[-253:]
    if len(panel) < 253 or panel[-1][0].session != session:
        raise ValueError("Expected 253 completed sessions through the latest close.")
    levels = [_history(column) for column in zip(*panel, strict=True)]
    market = panel[-1]
    encoded = [[b.model_dump(mode="json") for b in row] for row in panel]
    revisions: tuple[Revision, ...] = ()
    accepted = None
    if previous:
        recorded = [
            [Bar.model_validate_json(json.dumps(b)) for b in row]
            for row in previous["panel"][1:]
        ]
        revisions, accepted = reconcile(recorded, panel[:-1], accept)
    owed = _late_distributions(revisions, books_before)
    step = previous["step"] + 1 if previous else 0
    books, orders, fills, views, nav = {}, {}, {}, {}, {}
    rules = {
        k: dict(strategy=type(p.strategy).__name__, interval=p.interval)
        for k, p in _BOOKS.items()
    }
    if previous and (previous["rules"] != rules or previous["cost_bp"] != _COST_BP):
        raise ValueError("Changed paper rules or costs.")
    for key, plan in _BOOKS.items():
        if previous:
            state = previous["books"][key]
            cash = state["cash"] + owed[key]
            if cash < 0:
                raise ValueError(f"{key} cannot repay a reduced distribution.")
            before = Portfolio.model_validate_json(json.dumps({**state, "cash": cash}))
            order = _ORDER.validate_json(json.dumps(previous["orders"][key]))
            if order.snapshot_id != f"{key}-{before.session}":
                raise ValueError("Order does not match the previous close.")
            fill = settle(before, order, market, _COST_BP)
            book = fill.after
            fills[key] = fill.model_dump(mode="json")
        else:
            book = Portfolio(
                session=session,
                cash=1000,
                holdings=tuple(
                    Holding(asset=b.asset, shares=0, close=b.close) for b in market
                ),
            )
        nav[key] = book.nav
        books[key] = book.model_dump(mode="json")
        view = basket_view(key, book, len(panel) - 1, levels)
        views[key] = view.model_dump(mode="json")
        if step == 0 or (plan.interval is not None and step % plan.interval == 0):
            proposal = decide(plan.strategy, view)
        else:
            proposal = Abstain(kind="abstain", snapshot_id=view.snapshot_id)
        orders[key] = proposal.model_dump(mode="json")
    return dict(
        session=str(session),
        next_open=str(advance(session, 1)),
        step=step,
        rules=rules,
        books=books,
        nav_usd=nav,
        orders=orders,
        fills=fills,
        views=views,
        panel=encoded,
        cost_bp=_COST_BP,
        revision_limit_bp=LIMIT_BP,
        revisions=[r.model_dump(mode="json") for r in revisions],
        accepted_revision=accepted,
        late_distributions_usd=owed,
    )


def _verified(day: str, raw: str, digest: str) -> dict:
    record = load_object(raw)
    if (
        day != record.get("session")
        or hashlib.sha256(raw.encode()).hexdigest() != digest
    ):
        raise ValueError("Damaged forward record.")
    return record


def forward(
    root: Path,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    accept: str | None = None,
) -> dict:
    """Lock the latest close before the next open. Refuse to invent missed decisions."""
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(root / "core.sqlite")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS closes (session TEXT PRIMARY KEY, raw TEXT NOT NULL, digest TEXT NOT NULL)"
        )
        now = clock()
        session = completed_sessions(now.date() - timedelta(days=10), now)[-1]
        row = db.execute(
            "SELECT session,raw,digest FROM closes ORDER BY session DESC LIMIT 1"
        ).fetchone()
        previous = None
        if row:
            previous = _verified(*row)
            if previous["session"] == str(session):
                return previous
            if previous["next_open"] != str(session):
                raise ValueError("Paper decisions require consecutive sessions.")
        deadline = market_hours(advance(session, 1))[0]
        if now >= deadline:
            raise ValueError("Next open has passed.")

        def books_before(day: date) -> dict | None:
            found = db.execute(
                "SELECT session,raw,digest FROM closes WHERE session < ? "
                "ORDER BY session DESC LIMIT 1",
                (str(day),),
            ).fetchone()
            return _verified(*found)["books"] if found else None

        with TemporaryDirectory(dir=root) as temp:
            bars = _download_core(
                Path(temp) / "market", session - timedelta(days=400), now
            )
            record = _mark(
                bars, previous, session, accept=accept, books_before=books_before
            )
        locked = clock()
        if not now <= locked < deadline:
            raise ValueError("Invalid time or missed next open.")
        record["locked_at"] = locked.astimezone(UTC).isoformat()
        raw = json.dumps(record, sort_keys=True, allow_nan=False)
        db.execute(
            "INSERT INTO closes VALUES(?,?,?)",
            (str(session), raw, hashlib.sha256(raw.encode()).hexdigest()),
        )
        return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("command", choices=("study", "forward"))
    parser.add_argument(
        "--accept", metavar="TOKEN", help="accept the exact revision shown for review"
    )
    args = parser.parse_args()
    if args.accept and args.command != "forward":
        parser.error("--accept applies only to forward.")
    if args.command == "study":
        keys = register_study(args.root, datetime.now(UTC))
        for key in keys:
            result = run(args.root, key)
            print(key, json.dumps(result["net"]))
    else:
        try:
            record = forward(args.root, accept=args.accept)
        except ReviewRequired as exc:
            raise SystemExit(str(exc)) from None
        print(
            json.dumps(
                {
                    k: record[k]
                    for k in (
                        "session",
                        "next_open",
                        "locked_at",
                        "nav_usd",
                        "orders",
                        "revisions",
                        "late_distributions_usd",
                    )
                },
                indent=2,
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
