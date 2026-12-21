import csv
import json
import random
import sys
from datetime import date
from pathlib import Path

import pytest

from archer.allocation import EqualWeight, InverseVolatility, TopTwo
from archer.baskets import BasketPlan, compare_baskets, main
from archer.compare import compare
from archer.ledger import Bar
from archer.portfolio import (
    Allocation,
    AssetView,
    Holding,
    Portfolio,
    PortfolioSnapshot,
    Weight,
    decide,
    settle,
)
from archer.sessions import advance
from archer.strategy import Abstain


def bar(asset: str, n: int, price: float = 100.0, **changes: float) -> Bar:
    return Bar(
        asset=asset,
        session=advance(date(2023, 1, 3), n),
        open=price,
        close=price,
        **changes,
    )


def target(**weights: int) -> Allocation:
    return Allocation(
        snapshot_id="x",
        weights=tuple(Weight(asset=k, bp=v) for k, v in weights.items()),
    )


def book(cash: float = 0.0) -> Portfolio:
    return Portfolio(
        session=bar("A", 0).session,
        cash=cash,
        holdings=(
            Holding(asset="A", shares=100, close=100),
            Holding(asset="B", shares=0, close=100),
        ),
    )


def test_rotation_charges_both_legs_and_no_other_capital() -> None:
    fill = settle(book(), target(B=10000, A=0), (bar("A", 1), bar("B", 1)), 10)
    purchase = 10000 * (1 - 0.001) / (1 + 0.001)
    assert fill.traded_values == pytest.approx((-10000, purchase))
    assert fill.after.cash == 0 and fill.after.holdings[0].shares == 0
    assert fill.fee == pytest.approx((10000 + purchase) * 0.001)
    assert fill.after.nav == pytest.approx(purchase)


def test_random_portfolios_are_self_financing() -> None:
    rng = random.Random(47)
    for _ in range(500):
        a = rng.randrange(10001)
        b = rng.randrange(10001 - a)
        rate = rng.choice([0.0, 2.0, 10.0, 25.0, 1500.0])
        opening = book(rng.uniform(0, 10000))
        prices = (bar("A", 1, rng.uniform(10, 300)), bar("B", 1, rng.uniform(10, 300)))
        fill = settle(opening, target(A=a, B=b), prices, rate)
        closing = fill.after
        assert closing.nav + fill.fee == pytest.approx(
            100 * prices[0].open + opening.cash
        )
        assert closing.cash + sum(fill.traded_values) + fill.fee == pytest.approx(
            opening.cash, abs=1e-8
        )
        assert fill.fee == pytest.approx(
            sum(map(abs, fill.traded_values)) * rate / 10000
        )
        for h, w in zip(closing.holdings, (a, b), strict=True):
            assert h.shares * h.close == pytest.approx(closing.nav * w / 10000)


def test_one_asset_matches_existing_ledger_every_day(tmp_path: Path) -> None:
    tape = [bar("X", i, 100 + i, cash_return_bp=2) for i in range(48)]
    tape[10] = bar("X", 10, 55, split=2, dividend_per_old_share=1, cash_return_bp=2)
    tape[11] = bar("X", 11, 110, split=0.5, cash_return_bp=2).model_copy(
        update={"open": 115.0}
    )
    old = compare(tape, tmp_path / "old", first_fill=tape[1].session, candidates={})
    new = compare_baskets(
        tape,
        tmp_path / "new",
        first_fill=tape[1].session,
        candidates={"fixed60": BasketPlan(EqualWeight(6000))},
    )
    with (
        (tmp_path / "old" / "wealth.csv").open() as f,
        (tmp_path / "new" / "wealth.csv").open() as g,
    ):
        for x, y in zip(csv.DictReader(f), csv.DictReader(g), strict=True):
            assert x["session"] == y["session"]
            for name in old:
                assert float(x[name]) == pytest.approx(float(y[name]), abs=1e-7, rel=0)
    for name in old:
        assert new[name]["fees"] == pytest.approx(old[name]["fees"])


def test_abstain_preserves_shares_and_accrues_cash_only_once() -> None:
    prices = (
        bar("A", 1, 49, split=2, dividend_per_old_share=2, cash_return_bp=100),
        bar("B", 1, cash_return_bp=100, dividend_per_old_share=5),
    )
    fill = settle(book(1000), Abstain(kind="abstain", snapshot_id="x"), prices, 10)
    assert fill.turnover == fill.fee == 0
    assert fill.after.cash == 1210
    assert fill.after.holdings[0].shares == 200
    exit_all = settle(book(1000), target(A=0, B=0), prices, 10)
    assert exit_all.after.cash == pytest.approx(1210 + 9800 * 0.999)


@pytest.mark.parametrize(
    "bad", [(-1, 0), (5001, 5000), (True, 0), (10001, 0), (0.5, 0)]
)
def test_invalid_weights(bad: tuple[int, int]) -> None:
    with pytest.raises(ValueError):
        target(A=bad[0], B=bad[1])


def sample() -> PortfolioSnapshot:
    return PortfolioSnapshot(
        snapshot_id="x",
        as_of=date(2024, 1, 3),
        assets=tuple(
            AssetView(
                asset=name, current_weight_bp=0, return_252=0.05, volatility_63=vol
            )
            for name, vol in zip(("Z", "B", "A"), (0.02, 0.02, 0.01), strict=True)
        ),
    )


def test_ties_and_rounding_are_stable() -> None:
    s = sample()
    assert decide(TopTwo(), s) == target(Z=0, B=5000, A=5000)
    assert decide(EqualWeight(), s) == target(Z=3333, B=3333, A=3334)
    assert decide(InverseVolatility(), s) == target(Z=2500, B=2500, A=5000)
    with pytest.raises(ValueError):
        decide(
            InverseVolatility(),
            s.model_copy(
                update={
                    "assets": (
                        AssetView(asset="Z", current_weight_bp=0, volatility_63=0),
                    )
                }
            ),
        )


def test_reject_bad_strategy_output() -> None:
    s = sample()

    class Broken:
        def __init__(self, order: Allocation):
            self.order = order

        def decide(self, snapshot: PortfolioSnapshot) -> Allocation:
            return self.order

    good = target(Z=0, B=0, A=10000)
    for wrong in (
        target(A=5000),
        target(A=5000, B=0, C=5000),
        good.model_copy(update={"snapshot_id": "old"}),
        good.model_copy(update={"weights": (good.weights[0],) * 3}),
    ):
        with pytest.raises(ValueError):
            decide(Broken(wrong), s)


@pytest.mark.parametrize(
    "problem", ["missing", "duplicate", "gap", "cash", "proxy", "insufficient"]
)
def test_invalid_market_input_cannot_score(tmp_path: Path, problem: str) -> None:
    tape = [bar(a, i) for i in range(4) for a in "AB"]
    if problem == "missing":
        tape.pop()
    elif problem == "duplicate":
        tape[-2:] = tape[-4:-2]
    elif problem == "gap":
        tape[-2:] = [bar(a, 4) for a in "AB"]
    elif problem == "cash":
        tape[-1] = bar("B", 3, cash_return_bp=1)
    elif problem == "proxy":
        tape[0] = bar("A", 0, split=2)
    plans = {"early": BasketPlan(TopTwo())} if problem == "insufficient" else {}
    with pytest.raises(ValueError):
        compare_baskets(
            tape,
            tmp_path / "run",
            first_fill=tape[2].session,
            candidates=plans,
            close_proxy=True,
        )
    assert not (tmp_path / "run" / "report.json").exists()


def test_shock_and_input_permutation_cannot_change_first_decision(
    tmp_path: Path,
) -> None:
    first = []
    for run, symbols, shock in [("rising", "ABC", 300.0), ("falling", "CBA", 1.0)]:
        tape = [
            bar(
                a,
                i,
                shock
                if a == "C" and i == 253
                else 100 + i * {"A": 0.2, "B": 0.1, "C": 0}[a],
            )
            for i in range(255)
            for a in symbols
        ]
        scores = compare_baskets(
            tape,
            tmp_path / run,
            first_fill=tape[253 * 3].session,
            candidates={
                "momentum": BasketPlan(TopTwo()),
                "copy": BasketPlan(EqualWeight()),
            },
        )
        assert scores["copy"] == scores["equal"]
        with (tmp_path / run / "events.jsonl").open() as f:
            records = [json.loads(x) for x in f]
        orders = [x for x in records if "order" in x and x["book"] == "momentum"]
        assert len(orders) == 1
        first.append(orders[0])
        assert records.index(orders[0]) < next(
            i for i, x in enumerate(records) if "market" in x
        )
    assert first[0] == first[1]
    assert [x["bp"] for x in first[0]["order"]["weights"]] == [5000, 5000, 0]


def test_cli_close_proxy_with_raw_actions_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "panel.csv"
    with file.open("w", newline="") as stream:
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
        for i in range(255):
            for j, symbol in enumerate("ABC"):
                px = 100 + i * (j + 1)
                writer.writerow([symbol, bar(symbol, i).session, px, px, 1, 0, 0])
    dest = tmp_path / "run"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "baskets",
            str(file),
            str(dest),
            "--first-fill",
            str(bar("A", 253).session),
            "--close-proxy",
        ],
    )
    main()
    report = json.loads((dest / "report.json").read_text())
    assert report["execution"] == "next_adjusted_close_proxy"
    assert report["assets"] == list("ABC")
    assert set(report["scores"]) == {
        "cash",
        "buy_hold",
        "equal",
        "top_two",
        "inverse_vol",
    }
    with pytest.raises(FileExistsError):
        main()
