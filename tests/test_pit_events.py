from datetime import date, timedelta
from pathlib import Path

import pytest

from archer.point_in_time.events import (
    Event,
    Fundamental,
    Listing,
    Membership,
    Quote,
    Tape,
    cutoff,
    read_events,
)
from archer.point_in_time.screen import Rules, screen
from archer.sessions import advance, market_hours, window

D = window(date(2024, 9, 26), 26)
R = Rules(min_closes=20)


def evidence(i: int, sid: str = "s") -> dict:
    return dict(sid=sid, source="fixture", effective=D[i], available_at=cutoff(D[i]))


def series(sid: str = "s", symbol: str = "A") -> list[Event]:
    return [
        Listing(**evidence(0, sid), state="active", symbol=symbol),
        Membership(**evidence(0, sid), included=True),
        *(
            Quote(**evidence(i, sid), open=10, close=10, volume=2e6)
            for i in range(len(D))
        ),
    ]


def test_announcement_effective_and_revision_clocks_are_independent():
    old = series()
    remove = Membership(
        **(evidence(22) | {"available_at": cutoff(D[3])}), included=False
    )
    revision = Membership(
        **(evidence(22) | {"available_at": cutoff(D[22]) + timedelta(seconds=1)}),
        included=True,
    )
    tape = Tape(reversed([*old, remove, revision, revision]))
    assert screen(tape, D[20], R).eligible == ("s",)
    assert screen(tape, D[21], R).eligible == ()
    assert screen(tape, D[22], R).eligible == ()
    assert screen(tape, D[23], R).eligible == ("s",)
    with pytest.raises(ValueError, match="rewind"):
        screen(tape, D[21], R)


def test_late_membership_and_future_id_never_rewrite_a_prefix():
    events = series()
    surprise = Membership(
        **(evidence(2) | {"available_at": cutoff(D[22])}), included=False
    )
    future = [
        e.model_copy(update={"available_at": cutoff(D[25])})
        for e in series("future", "F")
    ]
    a = screen(Tape(events), D[20], R)
    b = screen(Tape(events + future + [surprise]), D[20], R)
    assert a == b
    assert "future" not in b.model_dump_json()
    assert screen(Tape(events + [surprise]), D[22], R).eligible == ()


def test_security_identity_survives_rename_and_symbol_reuse():
    renamed = Listing(**evidence(20), state="active", symbol="NEW")
    newcomer = Listing(**evidence(21, "new"), state="active", symbol="A")
    t = Tape([*series(), renamed, newcomer])
    s = screen(t, D[21], R)
    assert {r.listing.sid: r.listing.symbol for r in s.rows} == {"new": "A", "s": "NEW"}
    assert s.eligible == ("s",)
    assert s.rows[0].reason == "unknown_membership"
    with pytest.raises(ValueError, match="Ambiguous"):
        screen(Tape([*series(), newcomer]), D[21], R)


def test_prelisting_history_and_liquidity():
    old = series()
    old[0] = Listing(**evidence(4), symbol="A", state="active")
    t = Tape(old)
    assert screen(t, D[22], R).rows[0].reason == "new_listing"
    assert screen(t, D[23], R).eligible == ("s",)
    assert (
        screen(t, D[23], Rules(min_closes=20, order_usd=200001)).rows[0].reason
        == "illiquid"
    )
    assert screen(t, D[23], Rules(min_closes=20, order_usd=200000)).eligible == ("s",)


def test_filing_is_absent_until_release_and_then_versioned():
    facts = [
        Fundamental(
            **(evidence(2) | {"available_at": cutoff(D[i])}),
            metric="q_eps_usd",
            value=x,
        )
        for i, x in [(21, 1.0), (22, 2.0), (23, None)]
    ]
    t = Tape([*series(), *facts])
    assert screen(t, D[20], R).rows[0].facts == ()
    for i, f in enumerate(facts, 21):
        assert screen(t, D[i], R).rows[0].facts == (f,)


@pytest.mark.parametrize("i,reason", [(3, "history_gap"), (20, "missing_quote")])
def test_delayed_observations_do_not_get_filled_in(i, reason):
    events = series()
    events[2 + i] = events[2 + i].model_copy(update={"available_at": cutoff(D[21])})
    tape = Tape(events)
    assert screen(tape, D[20], R).rows[0].reason == reason
    assert screen(tape, D[21], R).eligible == ("s",)


def test_liquidity_reacts_only_after_revision():
    old = series()
    updates = [
        Quote(
            **(evidence(i) | {"available_at": cutoff(D[22])}),
            open=10,
            close=10,
            volume=1000,
        )
        for i in range(6, 20)
    ]
    tape = Tape(old + updates)
    assert screen(tape, D[21], R).eligible == ("s",)
    assert screen(tape, D[22], R).rows[0].reason == "illiquid"


def test_conflict_bad_dates_and_duplicate_json(tmp_path: Path):
    with pytest.raises(ValueError, match="Conflicting"):
        Tape([*series(), Membership(**evidence(0), included=False)])
    with pytest.raises(ValueError, match="before the close"):
        Tape(
            [
                Quote(
                    **(
                        evidence(0)
                        | {"available_at": market_hours(D[0])[1] - timedelta(minutes=1)}
                    ),
                    open=1,
                    close=1,
                    volume=20,
                )
            ]
        )
    with pytest.raises(ValueError):
        Listing(
            **(evidence(1) | {"available_at": cutoff(D[1]).replace(tzinfo=None)}),
            state="active",
            symbol="A",
        )
    path = tmp_path / "evidence"
    path.write_text('{"sid":"a","sid":"b"}\n')
    with pytest.raises(ValueError, match="Duplicate"):
        list(read_events(path))
    with pytest.raises(ValueError):
        window(D[1], 0)
    assert market_hours(date(2025, 11, 28))[1].hour == 18


def test_halt_and_resumption():
    tape = Tape(
        [
            *series(),
            Listing(**evidence(20), state="halted", symbol="A"),
            Listing(**evidence(21), state="active", symbol="A"),
        ]
    )
    assert screen(tape, D[20], R).rows[0].reason == "halted"
    assert screen(tape, D[21], R).eligible == ("s",)


def test_real_change_calendar():
    assert advance(date(2024, 9, 20), 1) == date(2024, 9, 23)


def test_weekend_knowledge_cannot_backdate_or_cross_next_open():
    friday = date(2024, 9, 20)
    saturday = cutoff(friday) + timedelta(days=1)
    late = Membership(**(evidence(19) | {"available_at": saturday}), included=False)
    t = Tape(series() + [late])
    assert screen(t, friday, R).eligible == ("s",)
    assert screen(t, friday, R, at=saturday).eligible == ()
    with pytest.raises(ValueError, match="next open"):
        screen(t, friday, R, at=market_hours(advance(friday, 1))[0])


def test_no_prior_observation_is_visible_before_first_listing():
    t = Tape([Listing(**evidence(24), symbol="NEW", state="active")])
    assert screen(t, D[21], R).rows == ()
