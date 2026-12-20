"""Reconcile hand calculations against serialized paper books."""

import json
from datetime import date
from pathlib import Path

import pytest

from archer.ledger import Bar, Book, Ledger, Position
from archer.risk import RiskReview, review
from archer.sessions import advance
from archer.strategy import Abstain, Decision, Snapshot, Target


def day(n: int) -> date:
    return advance(date(2025, 1, 2), n)


def book() -> Book:
    return Book(
        name="test",
        asset="XYZ",
        initial=Position(session=day(10), close=100, shares=10, cash=9000),
        cost_bp=10,
        cap_bp=10000,
    )


def signal(ledger: Ledger, weight: int | None) -> RiskReview:
    p = ledger.position
    code = str(p.session)
    s = Snapshot(
        snapshot_id=code,
        asset="XYZ",
        as_of=p.session,
        current_weight_bp=p.weight_bp,
        forecast_daily_variance=0.0002,
    )
    d: Decision = (
        Abstain(kind="abstain", snapshot_id=code)
        if weight is None
        else Target(
            kind="target",
            snapshot_id=code,
            target_weight_bp=weight,
            evidence=("forecast_daily_variance",),
        )
    )
    return review(s, d, cap_bp=ledger.book.cap_bp)


def bar(n: int) -> Bar:
    return Bar(asset="XYZ", session=day(n), open=100, close=110)


def test_gap_restart_and_sell(tmp_path: Path) -> None:
    path = tmp_path / "run"
    ledger = Ledger(path, book())
    buy = signal(ledger, 10000)
    ledger.lock(buy)
    ledger.lock(buy)
    with pytest.raises(ValueError):
        ledger.lock(signal(ledger, 4000))
    ledger = Ledger(path, book())
    first = bar(11).model_copy(update={"open": 120.0})
    fill = ledger.settle(first)
    assert fill.after.cash == 0
    assert fill.traded_value == pytest.approx(9000 / 1.001)
    assert fill.fee == pytest.approx(9000 - 9000 / 1.001)
    assert fill.after.nav == pytest.approx((1200 + 9000 / 1.001) * 110 / 120)
    ledger = Ledger(path, book())
    assert ledger.settle(first) == fill
    assert len(path.read_text().splitlines()) == 3
    with pytest.raises(ValueError):
        ledger.settle(bar(11))
    ledger.lock(signal(ledger, 0))
    last = ledger.settle(bar(12))
    assert last.after.shares == 0
    assert last.after.cash == pytest.approx(fill.after.shares * 100 * 0.999)
    assert Ledger(path, book()).position == last.after
    bad = json.loads(path.read_text().splitlines()[-1])
    bad["fee"] += 2
    path.write_text(
        "\n".join(path.read_text().splitlines()[:-1] + [json.dumps(bad)]) + "\n"
    )
    with pytest.raises(ValueError, match="reconciliation"):
        Ledger(path, book())


def test_no_trade_corporate_actions_and_overweight_drift(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "cash", book().model_copy(update={"cap_bp": 2000}))
    ledger.lock(signal(ledger, None))
    m = Bar(
        asset="XYZ",
        session=day(11),
        open=49,
        close=49,
        dividend_per_old_share=2,
        split=2,
        cash_return_bp=10,
    )
    f = ledger.settle(m)
    assert f.after.shares == pytest.approx(20)
    assert f.after.nav == pytest.approx(10009)
    assert f.fee == pytest.approx(0)
    ledger.lock(signal(ledger, None))
    f = ledger.settle(Bar(asset="XYZ", session=day(12), open=200, close=200))
    assert f.after.weight_bp == 2000 and f.fee > 0


def test_calendar_and_no_skip(tmp_path: Path) -> None:
    assert advance(date(2025, 7, 3), 1) == date(2025, 7, 7)
    assert advance(date(2025, 12, 31), 1) == date(2026, 1, 2)
    ledger = Ledger(tmp_path / "f", book())
    with pytest.raises(ValueError):
        ledger.settle(bar(11))
    ledger.lock(signal(ledger, 1000))
    with pytest.raises(ValueError, match="next session"):
        ledger.settle(bar(12))
    assert ledger.pending is not None


@pytest.mark.parametrize("weight", [0, 1000, 9999, 10000])
@pytest.mark.parametrize("rate", [0.0, 10.0, 250.0])
def test_cash_and_stock_reconcile(tmp_path: Path, weight: int, rate: float) -> None:
    ledger = Ledger(tmp_path / "check", book().model_copy(update={"cost_bp": rate}))
    ledger.lock(signal(ledger, weight))
    f = ledger.settle(bar(11))
    assert f.after.cash + f.traded_value + f.fee == pytest.approx(f.before.cash)
    assert (f.after.shares - f.before.shares) * 100 == pytest.approx(f.traded_value)
    assert f.after.shares * 100 / (10000 - f.fee) == pytest.approx(weight / 10000)


def test_blocked_day_still_marks_old_shares(tmp_path: Path) -> None:
    from archer.ledger import Blocked

    path = tmp_path / "halt.jsonl"
    ledger = Ledger(path, book())
    ledger.lock(
        Blocked(
            snapshot_id="halt",
            asset="XYZ",
            as_of=day(10),
            reason="invalid_forecast",
            raw_variance=-0.00005228,
        )
    )
    f = ledger.settle(Bar(asset="XYZ", session=day(11), open=105, close=90))
    assert f.fee == f.traded_value == 0
    assert f.after.nav == 9900
    assert f.after.shares == 10
    assert Ledger(path, book()).position == f.after
    assert f.return_bp == pytest.approx(-100)


@pytest.mark.parametrize(
    "field,value",
    [
        ("asset", "OTHER"),
        ("session", day(9)),
        ("cash", 4000.0),
        ("cap", 500),
    ],
)
def test_reject_mismatched_decision(tmp_path: Path, field: str, value: object) -> None:
    original = book()
    decision = signal(Ledger(tmp_path / "prior", original), 9000)
    if field in {"session", "cash"}:
        new = original.model_copy(
            update={"initial": original.initial.model_copy(update={field: value})}
        )
    else:
        new = original.model_copy(update={"cap_bp" if field == "cap" else field: value})
    path = tmp_path / "run"
    ledger = Ledger(path, new)
    with pytest.raises(ValueError, match="does not match"):
        ledger.lock(decision)
    assert ledger.pending is None
    assert len(path.read_text().splitlines()) == 1


def test_reject_partial_write_and_duplicate_fields(tmp_path: Path) -> None:
    path = tmp_path / "book"
    ledger = Ledger(path, book())
    ledger.lock(signal(ledger, 1000))
    data = path.read_text()
    path.write_text(data.rstrip())
    with pytest.raises(ValueError, match="Incomplete"):
        Ledger(path, book())
    path.write_text(data.replace('"cap_bp":', '"cap_bp":0,"cap_bp":'))
    with pytest.raises(ValueError, match="Duplicate"):
        Ledger(path, book())
