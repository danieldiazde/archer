"""Hand-checked counterfactuals for the same starting pesos."""

import csv
import json
from datetime import date
from pathlib import Path

import pytest

from archer.allocation import EqualWeight
from archer.baselines import FixedWeight
from archer.baskets import BasketPlan, compare_baskets
from archer.capital import MxnAccount
from archer.compare import Plan, compare
from archer.ledger import Bar

DAYS = (date(2024, 1, 5), date(2024, 1, 8), date(2024, 1, 9))


def account(**kwargs):
    data = {
        "initial_mxn": 20000,
        "fx_fee_bp": 0,
        "benchmark": {
            "kind": "series",
            "source": "synthetic",
            "marks": [
                {"session": str(d), "mxn_per_usd": fx, "outside_index": level}
                for d, fx, level in zip(
                    DAYS, (20, 22, 18), (200, 201, 202), strict=True
                )
            ],
        },
    }
    return MxnAccount.model_validate_json(json.dumps(data | kwargs))


def run(dest: Path, capital, basket=False, fee=0, last=100):
    tape = [
        Bar(asset="A", session=d, open=100, close=last if d == DAYS[-1] else 100)
        for d in DAYS
    ]
    if basket:
        fn = compare_baskets
        paid = BasketPlan(EqualWeight(), None, daily_expense=1)
    else:
        fn = compare
        paid = Plan(FixedWeight(), None, daily_expense=1, fixed_weight_bp=10000)
    return fn(
        tape,
        dest,
        first_fill=DAYS[1],
        capital=capital,
        cost_bp=fee,
        candidates={"paid": paid},
    )


@pytest.mark.parametrize("basket", [False, True])
def test_usd_gain_can_lose_pesos_and_lose_to_outside(tmp_path, basket):
    dest = tmp_path / "run"
    a = account(expenses=[{"session": str(DAYS[1]), "book": "paid", "amount_mxn": 10}])
    scores = run(dest, a, basket, last=110)
    report = json.loads((dest / "report.json").read_text())
    assert report["capital"] == 1000
    assert report["mxn_account"] == a.model_dump(mode="json")
    assert scores == report["scores"]
    passive = scores["buy_hold"]
    assert passive["net_profit"] == pytest.approx(100)
    assert passive["net_profit_mxn"] == pytest.approx(-200)
    assert passive["outside_wealth_mxn"] == pytest.approx(20200)
    assert passive["vs_outside_mxn"] == pytest.approx(-400)
    assert passive["return_mxn_pct"] == pytest.approx(-1)
    assert passive["max_drawdown_mxn_pct"] == pytest.approx(10)
    assert scores["cash"]["net_profit_mxn"] == pytest.approx(-2000)
    paid = scores["paid"]
    assert paid["expenses_mxn"] == pytest.approx(22 + 18 + 10)
    assert paid["vs_buy_hold_mxn"] == pytest.approx(-50)
    with (dest / "mxn.csv").open() as stream:
        rows = [r for r in csv.DictReader(stream) if r["book"] == "paid"]
    assert [float(r["wealth_mxn"]) for r in rows] == pytest.approx(
        [20000, 21968, 19750]
    )
    assert float(rows[-1]["vs_outside_mxn"]) == pytest.approx(-450)


def test_round_trip_costs_once_and_weekend_compounding(tmp_path):
    a = account(
        fx_fee_bp=100,
        benchmark={"kind": "scenario", "mxn_per_usd": 20, "annual_effective_pct": 8},
    )
    scores = run(tmp_path / "run", a, fee=100)
    assert scores["cash"]["ending_wealth"] == pytest.approx(990)
    s = scores["buy_hold"]
    assert s["ending_wealth_mxn"] == pytest.approx(20000 * 0.99**2 / 1.01)
    assert s["outside_wealth_mxn"] == pytest.approx(20000 * 1.08 ** (4 / 365))
    assert s["max_drawdown_mxn_pct"] == pytest.approx(-s["return_mxn_pct"])


def test_future_marks_never_reach_strategy_or_trading_cash(tmp_path):
    run(tmp_path / "a", account(), True)
    run(tmp_path / "b", 1000, True)
    for name in ["wealth.csv", "events.jsonl"]:
        assert (tmp_path / "a" / name).read_bytes() == (
            tmp_path / "b" / name
        ).read_bytes()
    assert not (tmp_path / "b" / "mxn.csv").exists()


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "duplicate",
        "reordered",
        "zero",
        "nan",
        "book",
        "date",
        "exhausted",
        "fee",
    ],
)
def test_refuse_ambiguous_or_invalid_marks_and_charges(tmp_path, bad):
    cfg = account().model_dump(mode="json")
    marks = cfg["benchmark"]["marks"]
    if bad == "missing":
        marks.pop(1)
    elif bad == "duplicate":
        marks[1] = marks[0]
    elif bad == "reordered":
        marks.reverse()
    elif bad == "zero":
        marks[0]["outside_index"] = 0
    elif bad == "nan":
        marks[1]["mxn_per_usd"] = float("nan")
    elif bad == "fee":
        cfg["fx_fee_bp"] = 10000
    else:
        cfg["expenses"] = [
            {
                "book": "unknown" if bad == "book" else "paid",
                "session": str(DAYS[0] if bad == "date" else DAYS[1]),
                "amount_mxn": 30000 if bad == "exhausted" else 20,
            }
        ]
    with pytest.raises(ValueError):
        run(tmp_path / "bad", account(**cfg))
    assert not (tmp_path / "bad" / "report.json").exists()


def test_peso_profit_reconciles_after_costs_and_fx(tmp_path):
    scores = run(tmp_path / "run", account(fx_fee_bp=20), fee=10, last=120)
    for s in scores.values():
        assert s["net_profit_mxn"] == pytest.approx(
            s["portfolio_pnl_mxn"]
            + s["currency_pnl_mxn"]
            - s["entry_fx_fee_mxn"]
            - s["exit_fx_fee_mxn"]
            - s["expenses_mxn"]
        )
    assert scores["paid"]["entry_fx_fee_mxn"] == pytest.approx(40)
    assert scores["paid"]["currency_pnl_mxn"] == pytest.approx(-1996)


def test_cli_preserves_assumptions_and_rejects_conflicting_capital(
    tmp_path, monkeypatch, capsys
):
    import sys

    from archer.baskets import main
    from archer.sessions import window

    cfg = tmp_path / "capital.json"
    cfg.write_text(account().model_dump_json())
    panel = tmp_path / "panel.csv"
    with panel.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "asset",
                "session",
                "open",
                "close",
                "split",
                "dividend_per_old_share",
                "cash_return_bp",
            ]
        )
        for i, d in enumerate(window(DAYS[-1], 255)):
            for k in "AB":
                writer.writerow([k, d, 100 + i, 100 + i, 1, 0, 0])
    dest = tmp_path / "out"
    args = [
        "baskets",
        str(panel),
        str(dest),
        "--first-fill",
        str(DAYS[1]),
        "--mxn-account",
        str(cfg),
    ]
    monkeypatch.setattr(sys, "argv", [*args, "--capital", "100000"])
    with pytest.raises(SystemExit) as err:
        main()
    assert err.value.code == 2
    monkeypatch.setattr(sys, "argv", args)
    main()
    assert "MXN · series" in capsys.readouterr().out
    assert json.loads((dest / "report.json").read_text())["capital"] == 1000
    cfg.write_text('{"fx_fee_bp":0,"fx_fee_bp":50}')
    with pytest.raises(ValueError, match="Duplicate"):
        MxnAccount.read(str(cfg))


def test_profitable_year_can_trail_both_alternatives(tmp_path):
    """Synthetic 10% price gain over 365 days. Paid and passive own the same shares."""
    from archer.sessions import advance

    start, end = date(2025, 1, 2), date(2026, 1, 2)
    day = start
    bars = []
    while day <= end:
        price = 100 + 10 * (day - start).days / 365
        bars.append(
            Bar(
                asset="SYN",
                session=day,
                open=100 if len(bars) == 1 else price,
                close=price,
            )
        )
        day = advance(day, 1)
    a = account(
        fx_fee_bp=20,
        benchmark={"kind": "scenario", "mxn_per_usd": 20, "annual_effective_pct": 7},
        expenses=[{"book": "paid", "amount_mxn": 600, "session": str(bars[1].session)}],
    )
    results = compare(
        bars,
        tmp_path / "year",
        first_fill=bars[1].session,
        capital=a,
        cost_bp=10,
        candidates={"paid": Plan(FixedWeight(), None, fixed_weight_bp=10000)},
    )
    paid = results["paid"]
    assert paid["net_profit_mxn"] == pytest.approx(1290.20, abs=0.005)
    assert paid["vs_outside_mxn"] == pytest.approx(-109.80, abs=0.005)
    assert paid["vs_buy_hold_mxn"] == pytest.approx(-600)
