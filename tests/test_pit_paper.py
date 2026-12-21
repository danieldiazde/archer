import json
from pathlib import Path

import pytest
from test_pit_events import D, R, evidence, series

from archer.allocation import EqualWeight
from archer.point_in_time.__main__ import run
from archer.point_in_time.events import Listing, Membership, Tape, cutoff
from archer.point_in_time.paper import Account, execute, propose
from archer.point_in_time.screen import screen


def replay(tmp_path, events, end=23, fee=0.0):
    file = tmp_path / "input.jsonl"
    file.write_text("".join(x.model_dump_json() + "\n" for x in events))
    output = tmp_path / "paper"
    run(
        file,
        output,
        start=D[19],
        end=D[end],
        rules=R,
        policy=EqualWeight(),
        cost_bp=fee,
        capital=1000,
    )
    return json.loads((output / "report.json").read_text()), [
        json.loads(line) for line in (output / "journal.jsonl").read_text().splitlines()
    ]


def event(i, **changes):
    return Listing(
        **(evidence(i) | {"available_at": cutoff(D[i - 1])}), symbol="A", **changes
    )


def test_removal_is_a_sale_and_costs_money(tmp_path: Path):
    left = Membership(
        **(evidence(21) | {"available_at": cutoff(D[19])}), included=False
    )
    report, log = replay(tmp_path, series() + [left], fee=10.0)
    assert report["ending_wealth"] == pytest.approx(1000 * 0.999 / 1.001)
    assert log[3]["trades"]["s"] < 0 and not log[3]["positions"]
    assert report["fees"] == pytest.approx(1000 - report["ending_wealth"])


@pytest.mark.parametrize(
    "kind,cash", [("acquired", 13.0), ("bankrupt", 0.0), ("delisted", 5.0)]
)
def test_terminal_cash_is_paid_exactly_once(tmp_path, kind, cash):
    events = series()[:23] + [event(21, state=kind, cash_per_share=cash)]
    report, log = replay(tmp_path, events)
    assert log[3]["terminal_proceeds"] == {"s": 100 * cash}
    assert log[5]["terminal_proceeds"] == {}
    assert report["ending_wealth"] == 100 * cash and report["fees"] == 0


@pytest.mark.parametrize(
    "kind", ["acquired", "bankrupt", "halted", "delisted", "missing"]
)
def test_unknown_recovery_or_missing_market_stops_without_erasing_exposure(
    tmp_path, kind
):
    events = series()[:23]
    if kind != "missing":
        events.append(event(21, state=kind))
    with pytest.raises(ValueError):
        replay(tmp_path, events)
    assert not (tmp_path / "paper/report.json").exists()
    stop = json.loads((tmp_path / "paper/journal.jsonl").read_text().splitlines()[-1])
    assert "blocked" in stop and stop["last_nav"] == 1000


def test_reassignment_and_reentry(tmp_path):
    events = series() + series("new", "B")
    events += [
        Membership(**(evidence(21) | {"available_at": cutoff(D[16])}), included=False),
        Membership(**(evidence(22) | {"available_at": cutoff(D[21])}), included=True),
    ]
    r, log = replay(tmp_path, events)
    assert log[3]["trades"] == {"s": -500.0, "new": 500.0}
    assert log[5]["trades"] == {"s": 500.0, "new": -500.0}
    assert r["ending_wealth"] == 1000


def test_disagreement_on_same_date_cannot_reuse_order():
    t = Tape(series())
    s = screen(t, D[20], R)
    order = propose(s, Account(1000), EqualWeight(), True)
    with pytest.raises(ValueError, match="Stale"):
        execute(t, Account(500), s, order, 10)


def test_future_quote_change_does_not_modify_locked_order(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    data = series()
    _, original = replay(a, data)
    data[22] = data[22].model_copy(update={"open": 12.0, "close": 15.0})
    _, mutated = replay(b, data)
    assert original[0] == mutated[0]
    assert original[1]["wealth"] != mutated[1]["wealth"]


def test_partial_universe_is_diagnostic_only(tmp_path, monkeypatch):
    from archer.point_in_time.__main__ import main

    rows = series() + series("other", "B")[:2]
    with pytest.raises(ValueError, match="Incomplete universe"):
        replay(tmp_path, rows)
    assert not (tmp_path / "paper/report.json").exists()
    out = tmp_path / "diagnostic"
    monkeypatch.setattr(
        "sys.argv",
        [
            "archer.point_in_time",
            str(tmp_path / "input.jsonl"),
            str(out),
            "--start",
            str(D[19]),
            "--screen-only",
            "--at",
            cutoff(D[19]).isoformat(),
            "--min-closes",
            "20",
        ],
    )
    main()
    evidence = json.loads((out / "screen.json").read_text())
    assert not evidence["complete"]
    assert sorted(x["reason"] for x in evidence["screen"]["rows"]) == [
        "eligible",
        "missing_quote",
    ]
    assert not (out / "report.json").exists()
    with pytest.raises(FileExistsError):
        main()


def test_member_cannot_disappear_without_a_listing():
    with pytest.raises(ValueError, match="without a listing"):
        screen(Tape(series()[1:]), D[19], R)


def test_no_known_catalog_does_not_score_as_cash(tmp_path):
    with pytest.raises(ValueError, match="Incomplete universe"):
        replay(tmp_path, [event(24, state="active")])
    assert not (tmp_path / "paper/report.json").exists()


def test_cash_exit_is_a_bound_decision():
    from archer.portfolio import Allocation, Holding

    left = Membership(
        **(evidence(21) | {"available_at": cutoff(D[19])}), included=False
    )
    tape = Tape(series() + [left])
    view = screen(tape, D[20], R)
    account = Account(0.0, (Holding(asset="s", shares=100, close=10),))
    order = propose(view, account, EqualWeight(), True)
    assert isinstance(order, Allocation)
    assert [(w.asset, w.bp) for w in order.weights] == [("s", 0)]
    with pytest.raises(ValueError, match="Stale"):
        execute(tape, Account(5.0, account.holdings), view, order, 10)
    result = execute(tape, account, view, order, 10)
    assert result.account.cash == pytest.approx(999, abs=1e-10)
    assert not result.account.holdings
    assert result.fee == 1


def test_empty_cash_book_needs_no_order(tmp_path):
    left = Membership(**evidence(18), included=False)
    report, log = replay(tmp_path, series() + [left])
    assert log[0]["order"]["kind"] == "abstain"
    assert report["ending_wealth"] == 1000


def test_abstention_cannot_ignore_required_exit():
    from archer.portfolio import Holding
    from archer.strategy import Abstain

    class Skip:
        def decide(self, snapshot):
            return Abstain(kind="abstain", snapshot_id=snapshot.snapshot_id)

    left = Membership(
        **(evidence(21) | {"available_at": cutoff(D[19])}), included=False
    )
    tape = Tape(series() + series("other", "B") + [left])
    view = screen(tape, D[20], R)
    account = Account(0.0, (Holding(asset="s", shares=100, close=10),))
    order = propose(view, account, Skip(), True)
    with pytest.raises(ValueError, match="required exit"):
        execute(tape, account, view, order, 10)
