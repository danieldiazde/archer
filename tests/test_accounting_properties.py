"""Check settlement against a second calculation on generated portfolios.

The reference uses decimal arithmetic and a different solution method. It must never
call the functions it checks.
"""

import json
from datetime import date
from decimal import Decimal, localcontext

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from archer import portfolio
from archer.allocation import EqualWeight, InverseVolatility, TopTwo, TrendToCash
from archer.baskets import BasketPlan, compare_baskets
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

TODAY = date(2025, 1, 2)
NEXT = advance(TODAY, 1)
TOLERANCE = 1e-8
prices = st.floats(0.5, 2000)
amounts = st.floats(0, 1e6)


@st.composite
def weights(draw, n):
    """Long-only targets, often exactly fully invested or entirely in cash."""
    budget = draw(st.sampled_from([0, 10000, 10000]) | st.integers(0, 10000))
    cuts = sorted(draw(st.lists(st.integers(0, budget), min_size=n, max_size=n)))
    cuts[-1] = budget
    return [b - a for a, b in zip([0, *cuts], cuts, strict=False)]


@st.composite
def cases(draw):
    n = draw(st.integers(1, 6))
    names = [chr(65 + i) for i in range(n)]
    cash_return = draw(st.sampled_from([0.0, 1.5]) | st.floats(-50, 50))
    holdings = tuple(
        Holding(asset=a, shares=draw(st.just(0.0) | amounts), close=draw(prices))
        for a in names
    )
    cash = draw(st.just(0.0) | amounts)
    assume(cash + sum(h.shares * h.close for h in holdings) > 1)
    bars = tuple(
        Bar(
            asset=a,
            session=NEXT,
            open=draw(prices),
            close=draw(prices),
            split=draw(st.sampled_from([1.0, 1.0, 2.0, 0.1, 1.5])),
            dividend_per_old_share=draw(st.just(0.0) | st.floats(0, 20)),
            cash_return_bp=cash_return,
        )
        for a in names
    )
    if draw(st.integers(0, 3)):
        target = draw(weights(n))
        order = Allocation(
            snapshot_id="s",
            weights=tuple(
                Weight(asset=a, bp=w) for a, w in zip(names, target, strict=True)
            ),
        )
    else:
        order = Abstain(kind="abstain", snapshot_id="s")
    cost = draw(st.sampled_from([0.0, 10.0, 30.0]) | st.floats(0, 500))
    return Portfolio(session=TODAY, cash=cash, holdings=holdings), order, bars, cost


def reference(before, order, bars, cost_bp):
    """Repeat 'fee depends on wealth, wealth depends on fee' until it settles."""
    with localcontext() as context:
        context.prec = 50
        D = Decimal
        rate = D(cost_bp) / 10000
        cash = D(before.cash) * (1 + D(bars[0].cash_return_bp) / 10000)
        opens, stock = [], []
        for holding, bar in zip(before.holdings, bars, strict=True):
            cash += D(holding.shares) * D(bar.dividend_per_old_share)
            opens.append(D(bar.open))
            stock.append(D(holding.shares) * D(bar.split) * D(bar.open))
        if isinstance(order, Abstain):
            return [float(s / p) for s, p in zip(stock, opens, strict=True)], (
                float(cash),
                0.0,
            )
        target = [D(w.bp) / 10000 for w in order.weights]
        total = cash + sum(stock)
        fee = D(0)
        for _ in range(60):
            fee = rate * sum(
                abs(w * (total - fee) - s) for w, s in zip(target, stock, strict=True)
            )
        wealth = total - fee
        shares = [float(w * wealth / p) for w, p in zip(target, opens, strict=True)]
        return shares, (float(wealth * (1 - sum(target))), float(fee))


@given(cases())
def test_settlement_matches_the_second_calculation(case):
    before, order, bars, cost = case
    result = settle(*case)
    shares, (cash, fee) = reference(*case)
    values = [q * b.open for q, b in zip(shares, bars, strict=True)]
    scale = max(1.0, cash + fee, *values)
    close = dict(rel=0, abs=scale * TOLERANCE)
    for held, expected, bar in zip(result.after.holdings, shares, bars, strict=True):
        assert held.shares * bar.open == pytest.approx(expected * bar.open, **close)
        assert held.close == bar.close
    assert result.after.cash == pytest.approx(cash, **close)
    assert result.fee == pytest.approx(fee, **close)
    assert result.after.session == NEXT


def test_unbalanced_cash_stops_the_settlement(monkeypatch):
    """The alarm itself has to work, not only the calculation it guards."""
    solve = portfolio._solve

    def leaky(*args):
        values, cash = solve(*args)
        return values, cash + 0.01

    before = Portfolio(
        session=TODAY, cash=1000, holdings=(Holding(asset="A", shares=0, close=100),)
    )
    order = Allocation(snapshot_id="s", weights=(Weight(asset="A", bp=5000),))
    bars = (Bar(asset="A", session=NEXT, open=100, close=100),)
    assert settle(before, order, bars, 10).fee > 0
    monkeypatch.setattr(portfolio, "_solve", leaky)
    with pytest.raises(ArithmeticError, match="reconcile"):
        settle(before, order, bars, 10)


@given(cases())
def test_trading_never_creates_wealth(case):
    before, order, bars, cost = case
    result = settle(*case)

    def at_open(book, splits):
        return book.cash + sum(
            h.shares * s * b.open
            for h, s, b in zip(book.holdings, splits, bars, strict=True)
        )

    income = before.cash * bars[0].cash_return_bp / 10000 + sum(
        h.shares * b.dividend_per_old_share
        for h, b in zip(before.holdings, bars, strict=True)
    )
    start = at_open(before, [b.split for b in bars]) + income
    end = at_open(result.after, [1] * len(bars))
    assert result.fee >= 0
    assert end == pytest.approx(start - result.fee, rel=1e-9)
    if cost == 0 or isinstance(order, Abstain):
        assert result.fee == 0


@given(cases(), st.sampled_from([0.1, 0.5, 2.0, 3.0, 10.0]))
def test_a_split_alone_changes_no_wealth(case, ratio):
    before, order, bars, cost = case
    split = tuple(
        b.model_copy(
            update=dict(
                split=b.split * ratio, open=b.open / ratio, close=b.close / ratio
            )
        )
        for b in bars
    )
    plain = settle(before, order, bars, cost)
    adjusted = settle(before, order, split, cost)
    assert adjusted.after.nav == pytest.approx(plain.after.nav, rel=1e-9)
    assert adjusted.fee == pytest.approx(plain.fee, rel=1e-9, abs=1e-6)


@st.composite
def snapshots(draw):
    n = draw(st.integers(2, 6))
    current = draw(weights(n))
    return PortfolioSnapshot(
        snapshot_id="s",
        as_of=TODAY,
        assets=tuple(
            AssetView(
                asset=chr(65 + i),
                current_weight_bp=current[i],
                return_252=draw(st.just(0.0) | st.floats(-0.9, 5)),
                volatility_63=draw(st.floats(1e-4, 0.2)),
            )
            for i in range(n)
        ),
    )


@given(snapshots())
def test_every_rule_spends_what_it_should(snapshot):
    n = len(snapshot.assets)
    spent = {}
    for rule in (EqualWeight(), TopTwo(), InverseVolatility(), TrendToCash()):
        order = decide(rule, snapshot)
        spent[type(rule)] = [w.bp for w in order.weights]
    for rule in (EqualWeight, TopTwo, InverseVolatility):
        assert sum(spent[rule]) == 10000
    assert max(spent[EqualWeight]) - min(spent[EqualWeight]) <= 1
    returns = [v.return_252 for v in snapshot.assets]
    held = [r for r, w in zip(returns, spent[TopTwo], strict=True) if w]
    assert sorted(held, reverse=True) == sorted(returns, reverse=True)[:2]
    # Lower volatility never earns a smaller share, beyond one rounding unit.
    ranked = sorted(
        zip(
            (v.volatility_63 for v in snapshot.assets),
            spent[InverseVolatility],
            strict=True,
        )
    )
    assert all(a[1] >= b[1] - 1 for a, b in zip(ranked, ranked[1:], strict=False))
    for r, w in zip(returns, spent[TrendToCash], strict=True):
        assert abs(w - 10000 / n) <= 1 if r > 0 else w == 0


@settings(max_examples=25)
@given(
    st.lists(
        st.tuples(st.floats(-0.08, 0.08), st.floats(-0.08, 0.08), st.floats(0, 1)),
        min_size=4,
        max_size=4,
    ),
    st.integers(0, 6),
)
def test_future_prices_never_change_a_recorded_decision(
    tmp_path_factory, shock, changed_at
):
    """Two histories agree until one day. So must everything recorded before it."""
    warmup, live = 253, 8
    days = [advance(date(2024, 1, 2), i) for i in range(warmup + live)]

    def tape(edit):
        bars = []
        for k, (gap, move, dividend) in enumerate(shock):
            for i, day in enumerate(days):
                price = 100 + 5 * k + 0.02 * i * (1.5 - k) + i % 3
                late = edit and i >= warmup + changed_at
                bars.append(
                    Bar(
                        asset=chr(65 + k),
                        session=day,
                        open=price * (1 + gap if late else 1),
                        close=price * (1 + move if late else 1),
                        dividend_per_old_share=dividend if late else 0,
                    )
                )
        return bars

    def record(edit):
        output = tmp_path_factory.mktemp("tape") / "run"
        compare_baskets(
            tape(edit),
            output,
            first_fill=days[warmup],
            candidates={
                "trend": BasketPlan(TrendToCash(), 1),
                "inverse": BasketPlan(InverseVolatility(), 1),
                "top_two": BasketPlan(TopTwo(), 1),
            },
        )
        before = []
        for line in (output / "events.jsonl").read_text().splitlines():
            event = json.loads(line)
            if "market" in event and event["market"][0]["session"] >= str(
                days[warmup + changed_at]
            ):
                break
            before.append(event)
        return before

    original = record(False)
    assert sum("order" in e for e in original) >= 6 + 3 * changed_at
    assert record(True) == original
