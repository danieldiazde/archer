"""The paper portfolio, with invented prices."""

import json
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_crowd import DAYS, INDEX, PRICES, close, prices

from archer.forecasts import holdings, stocks
from archer.forecasts.holdings import Round, choose, orders, path, solve, summary
from archer.sessions import market_hours

AT = 600
NEXT = AT + 20
SESSIONS = DAYS[AT : AT + 60]
FIRST, SECOND = INDEX[AT + 1], INDEX[NEXT + 1]


def flat(price=100.0):
    """A stock that never moves."""
    return pd.DataFrame(
        {
            "Open": price,
            "High": price,
            "Low": price,
            "Close": price,
            "Adj Close": price,
            "Volume": 1e6,
        },
        index=INDEX,
    )


def move(frame, at, factor, columns=PRICES):
    """Multiply prices from a session on."""
    frame.loc[INDEX[at] :, columns] *= factor
    return frame


def rnd(at, names, cost=20.0, sectors=None):
    names = tuple(names)
    return Round(
        DAYS[at],
        names,
        dict.fromkeys(names, cost),
        sectors or {n: f"S{i}" for i, n in enumerate(names)},
    )


def frames(*names):
    return {"SPY": flat()} | {n: flat() for n in names}


def run(rounds, data, notes=None, sessions=SESSIONS):
    return path(rounds, data, notes or {}, sessions)


def names(count, start=0):
    return [f"T{i:03d}" for i in range(start, start + count)]


def ranked(count):
    """Scores in the order of the names, the first one best."""
    return {n: 1 - i / count for i, n in enumerate(names(count))}


def test_new_stocks_need_the_best_tenth_and_held_ones_the_best_fifth():
    scores = ranked(100)
    sectors = {n: f"S{i}" for i, n in enumerate(scores)}
    assert choose(scores, sectors, []) == names(10)
    held = ["T019", "T020", "T012"]
    # The tenth is 10 stocks, the fifth 20. T019 is the 20th and T020 the 21st.
    assert choose(scores, sectors, held) == ["T012", "T019", *names(10)]


def test_one_industry_takes_at_most_eight_and_held_stocks_go_first():
    scores = ranked(100)
    sectors = dict.fromkeys(scores, "Banks")
    assert choose(scores, sectors, []) == names(8)
    held = ["T012"]
    assert choose(scores, sectors, held) == ["T012", *names(7)]
    sectors["T009"] = "Energy"
    assert choose(scores, sectors, held) == ["T012", *names(7), "T009"]


def test_the_list_stops_at_forty_and_stays_short_when_too_few_qualify():
    scores = ranked(1000)
    sectors = {n: f"S{i % 20}" for i, n in enumerate(scores)}
    assert choose(scores, sectors, []) == names(40)
    held = names(45, 100)
    assert choose(scores, sectors, held) == names(40, 100)
    assert choose(ranked(30), sectors, []) == names(3)
    assert choose({}, {}, []) == []


def test_ties_are_broken_by_ticker_and_bad_scores_refused():
    scores = dict.fromkeys(["C", "A", "B", "D"], 0.5)
    assert choose(scores, dict.fromkeys(scores, "x"), []) == ["A"]
    with pytest.raises(ValueError, match="not a number"):
        choose({"A": float("nan")}, {"A": "x"}, [])


@pytest.mark.parametrize(
    ("tickers", "targets", "sectors", "message"),
    [
        (["A", "A"], [0.02, 0.02], {"A": "x"}, "twice"),
        (names(41), [0.01] * 41, {n: n for n in names(41)}, "More than 40"),
        (names(9), [0.025] * 9, dict.fromkeys(names(9), "x"), "one industry"),
        (["A"], [0.0251], {"A": "x"}, "per stock"),
        (["A"], [-0.01], {"A": "x"}, "per stock"),
    ],
)
def test_broken_limits_are_refused(tickers, targets, sectors, message):
    with pytest.raises(ValueError, match=message):
        holdings.check(tickers, targets, sectors)


def test_the_limits_themselves_are_allowed(monkeypatch):
    holdings.check(names(40), [0.025] * 40, {n: n[-1] + "x" for n in names(40)})
    holdings.check(names(8), [0.025] * 8, dict.fromkeys(names(8), "x"))
    monkeypatch.setattr(holdings, "WEIGHT", 0.6)
    with pytest.raises(ValueError, match="borrowed"):
        holdings.check(["A", "B"], [0.6, 0.6], {"A": "x", "B": "y"})


def test_two_stocks_and_two_rounds_by_hand():
    data = frames("A", "B", "C")
    # A closes 10% up on the first day and stays there. C starts at 50.
    data["A"].loc[FIRST:, ["High", "Close", "Adj Close"]] = 110.0
    data["A"].loc[INDEX[AT + 2] :, ["Open", "Low"]] = 110.0
    data["C"] = flat(50.0)
    rounds = [rnd(AT, "AB", cost=100.0), rnd(NEXT, "AC", cost=100.0)]
    found = run(rounds, data)

    # One side costs 0.5%. Buying 2 x 2.5% of v: v = 1 - 0.005 * 0.05 v.
    v = 1 / 1.00025
    one = 0.025 * v
    assert found.index[0] == FIRST
    assert found["value"].iloc[0] == pytest.approx(v + one * 0.1, abs=1e-12)
    assert found["cost"].iloc[0] == pytest.approx(1 - v, abs=1e-12)

    # Round two: A is worth 1.1 * one, B one. Sell B, trim A, buy C.
    before = v + one * 0.1
    # A: 1.1 one - 0.025 w, B: one, C: 0.025 w.
    # w + 0.005 (1.1 one - 0.025 w + one + 0.025 w) = before
    w = before - 0.005 * 2.1 * one
    last = found.iloc[-1]
    assert last["value"] == pytest.approx(w, abs=1e-12)
    assert found["cost"].loc[SECOND] == pytest.approx((before - w) / before, abs=1e-12)
    assert found["replaced"].loc[SECOND] == pytest.approx(0.025, abs=1e-12)
    assert last["stocks"] == 2 and last["cash"] == pytest.approx(0.95, abs=1e-12)
    assert found.attrs["weights"] == pytest.approx({"A": 0.025, "C": 0.025})
    assert last["index"] == pytest.approx(1 - 0.0005, abs=1e-12)
    report = summary(found, rounds)
    paid = (1 - v) + (before - w) / before
    assert report["costs_paid"] == pytest.approx(paid, abs=1e-12)
    assert report["replaced_per_round"] == pytest.approx(0.025, abs=1e-12)


def test_a_stock_is_sold_at_the_open_and_not_at_the_last_close():
    data = frames("A", "B")
    data["A"].loc[SECOND, ["Open", "High"]] = 120.0
    found = run([rnd(AT, "A", cost=0.0), rnd(NEXT, "B", cost=0.0)], data)
    assert found["value"].iloc[-1] == pytest.approx(1 + 0.025 * 0.2, abs=1e-12)


def bisected(stock, cash, weights, rate):
    """Halve towards v + rate * sum(|w * v - held|) = money now. It must stay
    independent of holdings.solve, so never call the code under test from here."""
    low, high = 0.0, cash + sum(stock)
    for _ in range(100):
        middle = (low + high) / 2
        fee = rate * sum(
            abs(w * middle - s) for w, s in zip(weights, stock, strict=True)
        )
        low, high = (
            (low, middle) if middle + fee > cash + sum(stock) else (middle, high)
        )
    return high


def test_equal_rates_agree_with_a_second_calculation():
    stock, cash, bp = [0.3, 0.0, 0.5, 0.1], 0.1, [2500, 2500, 0, 2500]
    value, targets = solve(stock, cash, [b / 1e4 for b in bp], [0.003] * 4)
    wealth = bisected(stock, cash, [b / 1e4 for b in bp], 0.003)
    assert targets == pytest.approx([b / 1e4 * wealth for b in bp], abs=1e-12)
    assert value - sum(targets) == pytest.approx(0.25 * wealth, abs=1e-12)


def test_each_stock_pays_its_own_rate_by_hand():
    # Sell 0.5 of the first at 1% and buy the second at 3%.
    # v + 0.01 * (0.5 - 0.25 v) + 0.03 * 0.25 v = 1
    value, targets = solve([0.5, 0.0], 0.5, [0.25, 0.25], [0.01, 0.03])
    assert value == pytest.approx(0.995 / 1.005, abs=1e-12)
    assert targets == pytest.approx([0.25 * value] * 2, abs=1e-12)


def test_money_in_a_stuck_stock_is_never_borrowed_against():
    value, targets = solve([0.0, 0.0], 0.4, [0.5, 0.5], [0.0, 0.0], frozen=0.6)
    assert value == pytest.approx(1.0) and targets == pytest.approx([0.2, 0.2])


amounts = st.floats(0, 1e6)


@given(
    st.lists(
        st.tuples(amounts, st.floats(0, 1), st.floats(0, 0.5)), min_size=1, max_size=8
    ),
    amounts,
    amounts,
)
def test_money_before_is_money_after_plus_costs(rows, cash, frozen):
    stock = [r[0] for r in rows]
    weights = [r[1] / len(rows) for r in rows]
    rates = [r[2] for r in rows]
    value, targets = solve(stock, cash, weights, rates, frozen)
    cost = sum(r * abs(t - s) for r, t, s in zip(rates, targets, stock, strict=True))
    before = cash + sum(stock) + frozen
    assert value + cost == pytest.approx(before, rel=1e-9, abs=1e-6)
    assert value - frozen - sum(targets) >= -1e-9 * before - 1e-9


def moving(*tickers):
    return {t: prices(7 + i, 0.02) for i, t in enumerate(["SPY", *tickers])}


def test_splits_and_dividends_do_not_change_the_path():
    rounds = [rnd(AT, "AB"), rnd(NEXT, "AB")]
    data = moving("A", "B")
    expected = run(rounds, data)
    split = dict(data)
    split["A"] = data["A"].copy()
    split["A"].loc[:, PRICES] *= 0.5
    split["A"]["Volume"] *= 2
    pd.testing.assert_frame_equal(run(rounds, split), expected)
    # A dividend of 2%: the price drops, and the adjusted close stays in proportion.
    paid = dict(data)
    paid["A"] = data["A"].copy()
    move(paid["A"], AT + 10, 0.98, ["Open", "High", "Low", "Close"])
    paid["A"]["Adj Close"] *= 0.98
    pd.testing.assert_frame_equal(run(rounds, paid), expected)


def test_the_index_starts_at_the_same_open_and_counts_dividends():
    data = frames("A")
    data["SPY"].loc[:, "Adj Close"] *= 0.9
    data["SPY"].loc[INDEX[AT + 5] :, "Adj Close"] = 99.0
    # A move during the first day belongs to the index too.
    data["SPY"].loc[FIRST, ["High", "Close"]] = 102.0
    data["SPY"].loc[FIRST, "Adj Close"] = 91.8
    found = run([rnd(AT, "A")], data)
    assert found["index"].iloc[0] == pytest.approx(0.9995 * 1.02)
    assert found["index"].iloc[-1] == pytest.approx(0.9995 * 1.1)


def test_no_value_uses_a_later_price():
    rounds = [rnd(AT, "AB"), rnd(NEXT, "BC")]
    data = moving("A", "B", "C")
    expected = run(rounds, data)
    for cut in (AT + 5, NEXT, NEXT + 1, NEXT + 10):
        changed = {t: move(f.copy(), cut + 1, 1.7) for t, f in data.items()}
        rows = cut - AT
        pd.testing.assert_frame_equal(
            run(rounds, changed).iloc[:rows], expected.iloc[:rows]
        )
        short = run(rounds, data, sessions=DAYS[AT : cut + 1])
        pd.testing.assert_frame_equal(short, expected.iloc[:rows])


def test_a_stock_without_a_first_price_is_not_bought():
    data = frames("A", "B")
    data["B"].loc[FIRST, PRICES] = np.nan
    move(data["B"], AT + 5, 2.0)
    found = run([rnd(AT, "AB", cost=0.0)], data)
    assert found["value"].iloc[-1] == 1.0 and found["stocks"].iloc[0] == 1
    assert found["cash"].iloc[-1] == pytest.approx(0.975)
    assert found.attrs["not_bought"] == {str(DAYS[AT]): ["B"]}


def test_a_halted_stock_carries_its_value():
    data = frames("A")
    move(data["A"], AT + 5, 1.2)
    data["A"].loc[INDEX[AT + 8] : INDEX[AT + 9], PRICES] = np.nan
    found = run([rnd(AT, "A", cost=0.0)], data)
    assert found["value"].loc[INDEX[AT + 8]] == pytest.approx(1.005)
    assert found["stocks"].loc[INDEX[AT + 8]] == 1


def test_a_vanished_stock_uses_the_note_and_waits_in_cash():
    data = frames("A", "B")
    data["A"].loc[INDEX[AT + 6] :, PRICES] = np.nan
    notes = {DAYS[AT]: {"A": [str(DAYS[AT + 8]), -0.6]}}
    found = run([rnd(AT, "AB", cost=100.0), rnd(NEXT, "B", cost=100.0)], data, notes)
    v = 1 / 1.00025
    one = 0.025 * v
    # Before the note's date nothing newer is known.
    assert found["value"].loc[INDEX[AT + 7]] == pytest.approx(v, abs=1e-12)
    assert found["value"].loc[INDEX[AT + 8]] == pytest.approx(v - 0.6 * one, abs=1e-12)
    assert found["stocks"].loc[INDEX[AT + 8]] == 2
    assert found["stocks"].loc[INDEX[AT + 9]] == 1
    assert found["cash"].loc[INDEX[AT + 9]] == pytest.approx(
        (v - 1.6 * one) / (v - 0.6 * one)
    )
    # At the next round it still owes its selling cost, and only B is reset.
    before = v - 0.6 * one - 0.005 * 0.4 * one
    # B holds one. w + 0.005 * |0.025 w - one| = before, and w < v, so B is sold down.
    w = (before - 0.005 * one) / (1 - 0.005 * 0.025)
    assert found["value"].loc[SECOND] == pytest.approx(w, abs=1e-12)
    assert found["cost"].loc[SECOND] == pytest.approx(
        (before + 0.002 * one - w) / (before + 0.002 * one), abs=1e-12
    )


def test_a_note_from_the_next_round_day_is_not_lost():
    data = frames("A")
    data["A"].loc[INDEX[AT + 6] :, PRICES] = np.nan
    notes = {DAYS[AT]: {"A": [str(DAYS[NEXT + 1]), -0.8]}}
    found = run([rnd(AT, "A", cost=0.0), rnd(NEXT, "A", cost=0.0)], data, notes)
    assert found["value"].loc[INDEX[NEXT]] == 1.0
    assert found["value"].loc[SECOND] == pytest.approx(0.98)


def test_a_stock_that_stops_right_before_a_round_keeps_its_last_day():
    data = frames("A")
    move(data["A"], NEXT, 0.5)
    data["A"].loc[SECOND:, PRICES] = np.nan
    found = run([rnd(AT, "A", cost=0.0), rnd(NEXT, "A", cost=0.0)], data)
    assert found["value"].loc[SECOND] == pytest.approx(0.9875)


def test_a_note_replaces_prices_the_source_deleted():
    notes = {DAYS[AT]: {"A": [str(DAYS[AT + 3]), 0.4]}}
    found = run([rnd(AT, "A", cost=0.0)], frames(), notes)
    assert found["value"].loc[INDEX[AT + 2]] == 1.0
    assert found["value"].iloc[-1] == pytest.approx(1.01)
    assert found["cash"].iloc[-1] == 1.0
    old = {DAYS[AT]: {"A": [str(DAYS[AT]), 0.4]}}
    assert run([rnd(AT, "A", cost=0.0)], frames(), old)["value"].iloc[-1] == 1.0
    bad = {DAYS[AT]: {"A": [str(DAYS[AT + 3]), -1.5]}}
    with pytest.raises(ValueError, match="note"):
        run([rnd(AT, "A")], frames(), bad)


def test_a_note_from_after_the_last_session_still_proves_the_purchase():
    notes = {DAYS[AT]: {"A": [str(DAYS[AT + 10]), 0.4]}}
    found = run([rnd(AT, "A", cost=0.0)], frames(), notes, DAYS[AT : AT + 10])
    assert found["stocks"].iloc[-1] == 1 and not found.attrs["not_bought"]
    # What it says is not known yet.
    assert found["value"].iloc[-1] == 1.0


def test_a_short_silence_at_the_end_may_be_a_late_feed():
    data = frames("A")
    data["A"].loc[INDEX[AT + 5] :, PRICES] = np.nan
    last = AT + 4 + stocks.PATIENCE
    late = run([rnd(AT, "A")], data, sessions=DAYS[AT : last + 1])
    assert late["stocks"].tolist() == [1] * len(late)
    gone = run([rnd(AT, "A")], data, sessions=DAYS[AT : last + 2])
    assert gone["stocks"].tolist() == [1] * 4 + [0] * (len(gone) - 4)


def test_an_older_note_does_not_replace_a_price():
    data = frames("A")
    move(data["A"], AT + 5, 1.2)
    data["A"].loc[INDEX[AT + 10] :, PRICES] = np.nan
    notes = {DAYS[AT]: {"A": [str(DAYS[AT + 9]), -0.9]}}
    found = run([rnd(AT, "A", cost=0.0)], data, notes)
    assert found["value"].iloc[-1] == pytest.approx(1.005)


def test_a_broken_price_ends_the_stock():
    data = frames("A")
    move(data["A"], AT + 5, 1.2)
    move(data["A"], AT + 10, 100.0)
    notes = {DAYS[AT]: {"A": [str(DAYS[AT + 12]), 50.0]}}
    found = run([rnd(AT, "A", cost=0.0)], data, notes)
    assert found["value"].iloc[-1] == pytest.approx(1.005)
    assert found["stocks"].loc[INDEX[AT + 9]] == 1
    assert found["stocks"].loc[INDEX[AT + 10]] == 0
    # No late feed is awaited, unlike for a stock that is only silent.
    short = run([rnd(AT, "A")], data, notes, DAYS[AT : AT + 11])
    assert short["stocks"].iloc[-1] == 0


def test_a_price_broken_at_the_next_open_is_not_a_sale_price():
    data = frames("A")
    move(data["A"], NEXT + 1, 100.0)
    found = run([rnd(AT, "A", cost=0.0), rnd(NEXT, "A", cost=0.0)], data)
    # Nobody earned the jump. The new purchase is at the new price.
    assert found["value"].iloc[-1] == 1.0 and found["stocks"].iloc[-1] == 1


def test_a_stock_halted_on_a_round_day_stays_as_it_is():
    held = names(40)
    data = frames(*held, "Z")
    data["T000"].loc[SECOND, PRICES] = np.nan
    move(data["T000"], NEXT + 2, 2.0)
    sectors = {n: f"S{i % 8}" for i, n in enumerate([*held, "Z"])}
    rounds = [
        rnd(AT, held, cost=0.0, sectors=sectors),
        rnd(NEXT, [*held[1:], "Z"], cost=0.0, sectors=sectors),
    ]
    found = run(rounds, data)
    # The stuck stock is still one of the 40, so there is no room for Z.
    assert found["cash"].loc[SECOND] == pytest.approx(0, abs=1e-12)
    assert found["stocks"].loc[SECOND] == 40
    assert found.attrs["not_bought"] == {str(DAYS[NEXT]): ["Z"]}
    assert found["cost"].loc[SECOND] == pytest.approx(0, abs=1e-12)
    assert found["value"].iloc[-1] == pytest.approx(1.025)


def test_new_stocks_make_room_in_the_industry_of_a_stuck_one(monkeypatch):
    held = names(8)
    banks = dict.fromkeys([*held, "X", "Y"], "Banks") | {"Z": "Energy"}
    data = frames(*banks)
    data["T000"].loc[SECOND, PRICES] = np.nan
    # Two banks leave and two enter. One of the two that leave cannot be sold.
    rounds = [
        rnd(AT, held, cost=0.0, sectors=banks),
        rnd(NEXT, [*held[2:], "X", "Y", "Z"], cost=0.0, sectors=banks),
    ]
    found = run(rounds, data)
    assert found.attrs["weights"].keys() == {"T000", *held[2:], "X", "Z"}
    assert found.attrs["not_bought"] == {str(DAYS[NEXT]): ["Y"]}
    # Eight banks and one other stock. The place of Y waits in cash.
    assert found["cash"].iloc[-1] == pytest.approx(1 - 9 * 0.025)
    # The limits are checked once more after the choice.
    with monkeypatch.context() as patch:
        patch.setattr(holdings, "_fit", lambda names, *_: list(names))
        with pytest.raises(ValueError, match="one industry"):
            run(rounds, data)
    # Its industry still counts if the new round no longer knows the stock.
    later = {n: s for n, s in banks.items() if n != "T000"}
    rounds[1] = rnd(NEXT, [*held[2:], "X", "Y", "Z"], cost=0.0, sectors=later)
    assert run(rounds, data).attrs["not_bought"] == {str(DAYS[NEXT]): ["Y"]}


def test_a_stuck_stock_still_counts_in_the_value_that_sets_the_targets():
    data = frames("A", "B")
    move(data["A"], AT + 5, 2.0)
    data["A"].loc[SECOND, PRICES] = np.nan
    found = run([rnd(AT, "AB", cost=0.0), rnd(NEXT, "B", cost=0.0)], data)
    assert found.attrs["weights"]["B"] == pytest.approx(0.025, abs=1e-12)


def test_bad_inputs_are_refused():
    data = frames("A")
    data["SPY"].loc[INDEX[AT + 9], PRICES] = np.nan
    with pytest.raises(ValueError, match="market"):
        run([rnd(AT, "A")], data)
    with pytest.raises(ValueError, match="begin after"):
        run([rnd(AT, "A")], frames("A"), sessions=DAYS[AT + 2 : AT + 30])
    with pytest.raises(ValueError, match="order"):
        run([rnd(NEXT, "A"), rnd(AT, "A")], frames("A"))
    with pytest.raises(ValueError, match="one industry"):
        run([rnd(AT, names(9), sectors=dict.fromkeys(names(9), "x"))], frames())
    with pytest.raises(ValueError, match="Invalid cost"):
        run([rnd(AT, "A", cost=-1.0)], frames("A"))
    assert run([rnd(AT, "A")], frames("A"), sessions=DAYS[AT : AT + 1]).empty


def test_orders_sell_first_and_leave_out_dust():
    before = {"A": 0.03, "B": 0.025, "C": 0.02, "E": 0.02495}
    found = orders(before, ["A", "C", "D", "E"], 10_000, {"B": "no score"})
    assert [tuple(o.values()) for o in found] == [
        ("A", "sell", 50.0, "back to 2.5%"),
        ("B", "sell", 250.0, "no score"),
        ("C", "buy", 50.0, "back to 2.5%"),
        ("D", "buy", 250.0, "new"),
    ]
    # Exactly one dollar is still traded.
    assert orders({"A": 0.025 - 1 / 8192}, ["A"], 8192, {})[0]["dollars"] == 1.0


def test_summary():
    data = frames("A", "B")
    move(data["A"], AT + 5, 2.0, ["Open", "High", "Low", "Close", "Adj Close"])
    move(data["A"], AT + 8, 0.5)
    rounds = [rnd(AT, "AB", cost=0.0), rnd(NEXT, "B", cost=0.0), rnd(AT + 90, "B")]
    found = run(rounds, data)
    report = summary(found, rounds)
    assert report["rounds"] == 2 and report["sessions"] == len(found) == 59
    assert report["return"] == pytest.approx(0)
    assert report["difference"] == pytest.approx(0.0005)
    assert report["largest_fall"] == pytest.approx(1 / 1.025 - 1)
    assert report["index_largest_fall"] == pytest.approx(-0.0005)
    assert report["replaced_per_round"] == 0
    assert report["largest_position"] == pytest.approx(0.025)
    assert report["largest_industry"] == pytest.approx(0.025)
    assert report["cash"] == pytest.approx(0.975)
    assert "yearly" not in report
    assert summary(found.iloc[:0], rounds) == {"rounds": 0, "sessions": 0}


def test_yearly_rates_need_a_year():
    rounds = [rnd(AT, "A", cost=0.0)]
    data = frames("A")
    short = run(rounds, data, sessions=DAYS[AT : AT + 252])
    assert "yearly" not in summary(short, rounds)
    found = summary(run(rounds, data, sessions=DAYS[AT : AT + 253]), rounds)
    assert found["yearly"] == 0
    assert found["index_yearly"] == pytest.approx(-0.0005)


@pytest.fixture
def go(tmp_path, monkeypatch):
    tickers = names(60)
    data = {t: prices(50 + i, 0.005) for i, t in enumerate(tickers)}
    data["SPY"] = prices(1, 0.002)

    def feed(symbols, sessions):
        first, last = str(sessions[0]), str(sessions[-1])
        return {n: data[n].loc[first:last].copy() for n in symbols if n in data}

    monkeypatch.setattr(holdings, "download", feed)
    monkeypatch.setattr(stocks, "download", feed)

    class Go:
        root = tmp_path

        @staticmethod
        def score(at=AT, order=tickers, left=()):
            listed = [t for t in tickers if t not in left]
            rows = pd.DataFrame({"ticker": listed, "cik": range(1, len(listed) + 1)})
            table = pd.DataFrame(
                {
                    "ticker": tickers,
                    "sector": [f"S{i % 3}" for i in range(60)],
                    "group": "large",
                    "score": [np.nan if t not in order else 0.0 for t in tickers],
                }
            )
            for i, t in enumerate(order):
                table.loc[table["ticker"] == t, "score"] = 1 - i / 60
            for part in stocks.PARTS:
                table[part] = table["score"]
            table = table[~table["ticker"].isin(left)].reset_index(drop=True)
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(stocks, "score", lambda _: table)
                stocks.record(
                    tmp_path,
                    rows,
                    session=DAYS[at],
                    clock=lambda: close(at) + timedelta(hours=1),
                )

        def lock(self, at=AT, when=None):
            when = when or close(at) + timedelta(hours=2)
            return holdings.lock(tmp_path, session=DAYS[at], clock=lambda: when)

        def update(self, at):
            when = close(at) + timedelta(hours=2)
            return holdings.update(tmp_path, clock=lambda: when)

        @staticmethod
        def follow(at):
            return stocks.follow(tmp_path, clock=lambda: close(at) + timedelta(hours=1))

    go = Go()
    go.data, go.tickers = data, tickers
    return go


@pytest.fixture
def twenty(go, monkeypatch):
    """Twenty stocks per round, so that exactly one may be missing."""
    monkeypatch.setattr(holdings, "BEST", 1 / 3)
    monkeypatch.setattr(holdings, "STAY", 1 / 3)
    return go


def test_a_round_is_locked_once(go):
    go.score()
    first = go.lock()
    assert first["names"] == go.tickers[:6]
    assert first["cost_bp"] == dict.fromkeys(go.tickers[:6], 10.0)
    assert first["sectors"]["T001"] == "S1"
    assert first["orders"][0] == {
        "ticker": "T000",
        "side": "buy",
        "dollars": 250.0,
        "reason": "new",
    }
    assert first["orders_from"] is None
    # A second run, even much later, changes nothing.
    assert go.lock(when=close(AT + 30)) == first
    assert not list((go.root / "book").glob("*.tmp"))


def test_nothing_is_locked_once_the_market_is_open(go):
    go.score()
    opens = market_hours(DAYS[AT + 1])[0]
    with pytest.raises(ValueError, match="before the next open"):
        go.lock(when=opens)
    assert not (go.root / "book").exists()
    assert go.lock(when=opens - timedelta(seconds=1))["names"]


def test_a_round_needs_scores(go):
    with pytest.raises(ValueError, match="No forecast log"):
        go.lock()
    go.score()
    with pytest.raises(ValueError, match="No scores"):
        go.lock(at=AT + 1)


def test_only_this_version_of_the_score_is_followed(go, monkeypatch):
    for key in ("ARM", "VERSION"):
        with monkeypatch.context() as patch:
            patch.setattr(stocks, key, "other")
            go.score()
    with pytest.raises(ValueError, match="No scores"):
        go.lock()


def test_a_round_written_late_is_refused(go):
    go.score()
    go.lock()
    file = go.root / "book" / f"{DAYS[AT]}.json"
    record = json.loads(file.read_text())
    record["written_at"] = market_hours(DAYS[AT + 1])[0].isoformat()
    file.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="after the open"):
        holdings.load(go.root)


def test_the_next_round_explains_every_sale(go):
    go.score()
    go.lock()
    go.update(NEXT)
    # T000 has no score, T001 falls out of the fifth, T002 to T005 stay.
    rest = [t for t in go.tickers[2:] if t != "T001"]
    go.score(NEXT, [*rest, "T001"])
    second = go.lock(NEXT)
    assert second["names"] == ["T002", "T003", "T004", "T005", "T006", "T007"]
    assert second["orders_from"] == f"weights at the close of {DAYS[NEXT]}"
    reasons = {o["ticker"]: o["reason"] for o in second["orders"]}
    assert reasons["T000"] == "no score"
    assert reasons["T001"] == "left the best fifth"
    assert reasons["T006"] == "new" and reasons["T002"] == "back to 2.5%"
    assert second["cost_bp"]["T000"] == 10.0


def test_a_full_industry_is_given_as_the_reason(go, monkeypatch):
    go.score()
    go.lock()
    monkeypatch.setattr(holdings, "MOST_IN_SECTOR", 1)
    # The first round holds more than the lowered limit allows.
    monkeypatch.setattr(holdings, "check", lambda *_: None)
    go.score(NEXT)
    second = go.lock(NEXT)
    # No weights are known for this close, so the last targets are assumed.
    assert second["orders_from"] == "targets of the last round"
    assert {o["reason"] for o in second["orders"]} == {"industry full"}


def test_old_weights_are_not_used_for_new_orders(go):
    go.score()
    go.lock()
    go.update(NEXT - 2)
    go.score(NEXT)
    assert go.lock(NEXT)["orders_from"] == "targets of the last round"


def test_a_stock_that_left_the_table_can_still_be_sold(go, monkeypatch):
    go.score()
    go.lock()
    monkeypatch.setitem(stocks.COST, "large", 60.0)
    go.score(NEXT, go.tickers[1:], left=["T000"])
    second = go.lock(NEXT)
    assert second["cost_bp"]["T000"] == 10.0 and second["sectors"]["T000"] == "S0"
    # The others pay what trading costs now.
    assert second["cost_bp"]["T001"] == 60.0
    reasons = {o["ticker"]: o["reason"] for o in second["orders"]}
    assert reasons["T000"] == "no score"


def test_a_file_written_meanwhile_is_not_replaced(go):
    go.score()
    file = go.root / "book" / f"{DAYS[AT]}.json"

    def clock():
        file.parent.mkdir(exist_ok=True)
        file.write_text("first")
        return close(AT) + timedelta(hours=2)

    with pytest.raises(FileExistsError):
        holdings.lock(go.root, session=DAYS[AT], clock=clock)
    assert file.read_text() == "first"
    assert not list((go.root / "book").glob("*.tmp"))


def test_update_saves_the_path_and_summary(go):
    go.score()
    go.lock()
    waiting = {"status": "not started", "problems": []}
    assert go.update(AT) == waiting
    noon = market_hours(DAYS[AT + 1])[0] + timedelta(hours=2)
    assert holdings.update(go.root, clock=lambda: noon) == waiting
    report = go.update(AT + 10)
    assert report["status"] == "ok" and report["sessions"] == 10
    assert report["last_session"] == str(DAYS[AT + 10])
    saved = pd.read_csv(go.root / "book" / "value.csv")
    assert list(saved) == ["session", "value", "index", "cash", "stocks"]
    assert saved["session"].iloc[0] == str(DAYS[AT + 1]) and len(saved) == 10
    assert saved["value"].iloc[-1] == round(1 + report["return"], 6)
    kept = json.loads((go.root / "book" / "summary.json").read_text())
    assert kept["weights"].keys() == set(go.tickers[:6])


def test_a_sold_stock_does_not_hold_back_the_others(go):
    go.score()
    go.lock()
    go.score(AT + 5, go.tickers[1:])
    assert "T000" not in go.lock(AT + 5)["names"]
    go.data["T000"].loc[INDEX[AT + 10], PRICES] = np.nan
    assert go.update(AT + 10)["last_session"] == str(DAYS[AT + 10])


def test_update_stops_at_the_last_complete_session(go):
    go.score()
    go.lock()
    go.data["T000"].loc[INDEX[AT + 10], PRICES] = np.nan
    assert go.update(AT + 10)["last_session"] == str(DAYS[AT + 9])
    go.data["SPY"].loc[INDEX[AT + 9], PRICES] = np.nan
    go.data["T000"].loc[INDEX[AT + 10], PRICES] = 1.0
    go.data["SPY"].loc[INDEX[AT + 10], PRICES] = np.nan
    assert go.update(AT + 10)["last_session"] == str(DAYS[AT + 8])


@pytest.mark.parametrize("silent", [stocks.PATIENCE, stocks.PATIENCE + 1])
def test_a_long_silent_stock_does_not_hold_back_the_others(go, silent):
    go.score()
    go.lock()
    go.data["T000"].loc[INDEX[AT + 11 - silent] :, PRICES] = np.nan
    last = AT + 10 if silent > stocks.PATIENCE else AT + 10 - silent
    assert go.update(AT + 10)["last_session"] == str(DAYS[last])


def test_a_broken_stock_does_not_hold_back_the_others(go):
    go.score()
    go.lock()
    move(go.data["T000"], AT + 5, 100.0)
    go.data["T000"].loc[INDEX[AT + 5] :, "Volume"] = 1.0
    go.data["T000"].loc[INDEX[AT + 10], PRICES] = np.nan
    assert go.update(AT + 10)["last_session"] == str(DAYS[AT + 10])


def test_update_writes_nothing_on_bad_data(go):
    go.score()
    go.lock()
    spy = go.data.pop("SPY")
    assert go.update(AT + 10)["problems"] == ["No market prices."]
    go.data["SPY"] = spy
    del go.data["T000"]
    assert go.update(AT + 10)["problems"] == ["1 stocks have no prices and no note."]
    assert not (go.root / "book" / "value.csv").exists()
    (go.root / "notes").mkdir()
    note = {"T000": [str(DAYS[AT + 3]), 0.1]}
    (go.root / "notes" / f"{DAYS[AT]}.json").write_text(json.dumps(note))
    report = go.update(AT + 10)
    assert report["status"] == "ok" and report["without_prices"] == []


def test_update_refuses_a_hole_in_the_market(go):
    go.score()
    go.lock()
    go.data["SPY"].loc[INDEX[AT + 5], PRICES] = np.nan
    assert go.update(AT + 10)["problems"] == ["Incomplete market prices."]


def test_one_missing_stock_in_twenty_is_tolerated(twenty):
    go = twenty
    go.score()
    assert len(go.lock()["names"]) == 20
    del go.data["T000"]
    second = go.data.pop("T001")
    problem = "2 stocks have no prices and no note."
    assert go.update(AT + 10) == {"status": "failed", "problems": [problem]}
    go.data["T001"] = second
    report = go.update(AT + 10)
    assert report["status"] == "ok" and report["without_prices"] == ["T000"]
    assert report["not_bought"] == {str(DAYS[AT]): ["T000"]}
    # It stays on record, because nobody knows what it did.
    go.score(NEXT, go.tickers[1:], left=["T000"])
    go.lock(NEXT)
    assert go.update(NEXT + 5)["not_bought"] == report["not_bought"]


# The score's note of the first round ends after the second open, or right before it.
@pytest.mark.parametrize(("gap", "fall"), [(18, 3), (20, 0)])
def test_a_forgotten_stock_keeps_the_result_of_every_round(twenty, gap, fall):
    go, second = twenty, AT + gap
    go.data["T000"] = move(flat(), second + 1 + fall, 0.1)
    # It is sold at the open. The rest of that day belongs to the next purchase.
    go.data["T000"].loc[INDEX[second + 1], ["Open", "Low"]] *= 0.9
    go.score()
    go.lock()
    go.follow(second)
    go.update(second)
    go.score(second)
    assert "T000" in go.lock(second)["names"]
    go.follow(second + 5)
    expected = go.update(second + 5)
    del go.data["T000"]
    report = go.update(second + 5)
    assert report["status"] == "ok" and report["without_prices"] == []
    assert report["return"] == pytest.approx(expected["return"], abs=1e-12)
    assert report["weights"] == pytest.approx(expected["weights"], abs=1e-12)


def test_the_stored_result_of_a_stuck_stock_ends_at_its_sale(twenty):
    go, third = twenty, NEXT + 20
    go.data["T000"] = move(flat(), third + 5, 0.1)
    go.data["T000"].loc[SECOND, PRICES] = np.nan
    go.score()
    go.lock()
    # It leaves the list, but it finds no buyer before the third round.
    go.score(NEXT, [*go.tickers[1:], "T000"])
    go.lock(NEXT)
    go.score(third, [*go.tickers[1:], "T000"])
    go.lock(third)
    expected = go.update(third + 8)
    del go.data["T000"]
    report = go.update(third + 8)
    assert report["return"] == pytest.approx(expected["return"], abs=1e-12)


def test_a_newer_weekly_note_beats_the_stored_result(twenty):
    go = twenty
    go.data["T000"] = move(flat(), AT + 8, 0.1)
    go.score()
    go.lock()
    go.update(AT + 5)
    # The next update never ran, but the score's note saw the fall.
    go.follow(AT + 10)
    del go.data["T000"]
    report = go.update(AT + 10)
    results = json.loads((go.root / "book" / "results.json").read_text())
    assert results[str(DAYS[AT])]["T000"] == [str(DAYS[AT + 5]), 0.0]
    # It lost 90%, so it weighs a tenth of what a flat stock would.
    flat_weight = 0.025 / (1 + 0.0005 * 0.5) / (1 + report["return"])
    assert report["weights"]["T000"] == pytest.approx(0.1 * flat_weight, abs=1e-12)


def test_older_prices_do_not_replace_a_newer_result(twenty):
    go = twenty
    go.data["T000"] = move(flat(), AT + 8, 0.1)
    go.score()
    go.lock()
    go.update(AT + 5)
    expected = go.update(AT + 10)
    # The source forgets only the last days, and with them the fall.
    go.data["T000"].loc[INDEX[AT + 7] :, PRICES] = np.nan
    for at in (AT + 10, AT + 10):
        report = go.update(at)
        assert report["return"] == pytest.approx(expected["return"], abs=1e-12)


def test_a_stock_without_its_newest_price_is_still_held(twenty):
    go = twenty
    go.score()
    go.lock()
    go.data["T000"].loc[INDEX[AT + 10], PRICES] = np.nan
    report = go.update(AT + 10)
    assert report["last_session"] == str(DAYS[AT + 10])
    assert "T000" in report["weights"] and report["cash"] < 0.51
    go.score(AT + 10, [*go.tickers[1:], "T000"])
    reasons = {o["ticker"]: o["reason"] for o in go.lock(AT + 10)["orders"]}
    assert reasons["T000"] == "left the best fifth"


def test_a_failed_download_changes_nothing(twenty):
    go = twenty
    go.score()
    go.lock()
    go.update(AT + 5)
    book = go.root / "book"
    before = {f.name: f.read_text() for f in book.iterdir()}
    assert before.keys() == {
        f"{DAYS[AT]}.json",
        "results.json",
        "summary.json",
        "value.csv",
    }
    second = go.data["T001"].copy()
    del go.data["T000"]
    # Yahoo can also answer with nothing but blanks.
    go.data["T001"].loc[:] = np.nan
    problem = "2 stocks lost all prices since the last update."
    # A second bad week, and any other within four weeks, is no better than the first.
    for at in (AT + 10, AT + 5 + stocks.HORIZON):
        assert go.update(at) == {"status": "failed", "problems": [problem]}
    assert before == {f.name: f.read_text() for f in book.iterdir()}
    # One of 20 may leave the market. After four weeks, so may the other.
    blank, go.data["T001"] = go.data["T001"], second
    assert go.update(AT + 10)["status"] == "ok"
    (book / "results.json").write_text(before["results.json"])
    go.data["T001"] = blank
    assert go.update(AT + 6 + stocks.HORIZON)["status"] == "ok"


@pytest.mark.parametrize("known", [False, True])
def test_a_day_of_purchase_that_many_stocks_lost_is_refused(twenty, known):
    go = twenty
    go.score()
    go.lock()
    if known:
        go.update(AT + 5)
    go.data["T000"].loc[FIRST, PRICES] = np.nan
    assert go.update(AT + 10)["status"] == "ok"
    go.data["T001"].loc[FIRST, PRICES] = np.nan
    problem = f"2 stocks have no price on {DAYS[AT + 1]}, the day of purchase."
    assert go.update(AT + 10) == {"status": "failed", "problems": [problem]}
