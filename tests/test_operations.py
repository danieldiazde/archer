"""Network-free provider contracts, reporting and recovery."""

import json
import sqlite3
import sys
from datetime import UTC, date, datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest

from archer.investable import Universe
from archer.operations.__main__ import main
from archer.operations.feeds import FeedError, collect
from archer.operations.monitor import due, inspect, refresh

DAY = date(2026, 12, 11)
NOW = datetime(2026, 12, 12, 2, tzinfo=UTC)
SPEC = Universe(
    version="v1", assets={"A": "one", "B": "two"}, profiles={"pair": ("A", "B")}
)
BAR = {"o": 7.5, "h": 9, "l": 7, "c": 8, "v": 301.25}


@pytest.fixture(autouse=True)
def fake_credentials(monkeypatch):
    for name in ["APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "MASSIVE_API_KEY"]:
        monkeypatch.setenv(name, "fixture-only")


def response(*names, **fields):
    return {
        "status": "OK",
        "adjusted": False,
        "results": [dict(BAR, T=n, t=1797037200000) | fields for n in names],
    }


def test_us_day_can_end_next_utc_day():
    def get(req):
        assert req.host == "api.massive.com"
        assert "adjusted=false" in req.full_url and "fixture-only" not in req.full_url
        assert req.get_header("Authorization") == "Bearer fixture-only"
        return response("A", "B", "C")

    bars = collect("massive", DAY, ("A", "B"), get)
    assert set(bars) == {"A", "B"}
    assert bars["A"].volume == 301.25


@pytest.mark.parametrize(
    "bad",
    [
        response("A", "A"),
        response("A", v=0),
        response("A", c=10),
        response("A", t=1797037200000 - 86400000),
        response("A", l=True),
        response("A", o=float("nan")),
        response("A") | {"adjusted": True},
        {"status": "ERROR", "message": "private"},
        response("A", t="no"),
    ],
)
def test_reject_bad_inputs(bad):
    with pytest.raises(FeedError):
        collect("massive", DAY, ("A",), lambda req: bad)


def test_alpaca_handles_pages():
    def get(req):
        args = parse_qs(urlparse(req.full_url).query)
        assert req.host == "data.alpaca.markets" and "fixture-only" not in req.full_url
        assert args["asof"] == ["-"] and args["feed"] == ["sip"]
        assert args["adjustment"] == ["raw"]
        more = args.get("page_token") == ["n"]
        return {
            "bars": {"B" if more else "A": [dict(BAR, t="2026-12-11T05:00:00Z")]},
            "next_page_token": None if more else "n",
        }

    assert len(collect("alpaca", DAY, ("A", "B"), get)) == 2


def test_page_loop_and_unexpected_tickers():
    with pytest.raises(FeedError, match="pagination"):
        collect("alpaca", DAY, ("A",), lambda r: {"bars": {}, "next_page_token": "x"})
    with pytest.raises(FeedError, match="unexpected"):
        collect("alpaca", DAY, ("A",), lambda r: {"bars": {"B": []}})


def test_rate_limit_is_safe_to_log(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise HTTPError("url", 429, "fixture-only", None, None)

    monkeypatch.setattr("urllib.request.OpenerDirector.open", fail)
    run = refresh(tmp_path, "massive", SPEC, clock=lambda: NOW)
    assert run["state"] == "failed" and run["error"] == "http_429"
    assert b"fixture-only" not in (tmp_path / "market.sqlite").read_bytes()


def test_due_holiday_weekend_and_daylight_time():
    assert due("massive", NOW) == DAY
    assert due("massive", NOW - timedelta(minutes=31)) == date(2026, 12, 10)
    assert due("alpaca", NOW - timedelta(hours=3)) == DAY
    assert due("massive", NOW + timedelta(days=2)) == DAY
    assert due("massive", datetime(2025, 7, 4, 0, 30, tzinfo=UTC)) == date(2025, 7, 3)
    assert due("massive", datetime(2025, 7, 5, 4, tzinfo=UTC)) == date(2025, 7, 3)


def test_partial_retries_and_missing_heartbeat(tmp_path):
    def run(*names):
        return refresh(
            tmp_path, "massive", SPEC, get=lambda r: response(*names), clock=lambda: NOW
        )

    assert not (tmp_path / "market.sqlite").exists()
    assert inspect(tmp_path, "massive", SPEC, NOW)["state"] == "not_started"
    assert run("A")["missing"] == ["B"]
    first = inspect(tmp_path, "massive", SPEC, NOW)["notice"]
    assert first["level"] == "attention"
    assert (
        first
        == inspect(tmp_path, "massive", SPEC, NOW + timedelta(minutes=5))["notice"]
    )
    assert inspect(tmp_path, "massive", SPEC, NOW)["state"] == "partial"
    complete = run("A", "B")
    after = inspect(tmp_path, "massive", SPEC, NOW)["notice"]
    assert first["key"] != after["key"] and after["level"] == "info"
    cached = run()
    assert cached["reused"] and cached["sha256"] == complete["sha256"]
    result = inspect(tmp_path, "massive", SPEC, NOW + timedelta(days=3))
    assert result["state"] == "missed" and result["current"] is None
    assert result["last_complete"] == str(DAY) and len(result["history"]) == 2
    assert inspect(tmp_path, "alpaca", SPEC, NOW)["state"] == "not_started"
    other = SPEC.model_copy(update={"version": "v2"})
    assert inspect(tmp_path, "massive", other, NOW)["state"] == "not_started"


def test_backfill_does_not_backdate(tmp_path):
    later = NOW + timedelta(days=3)
    clock = iter([later, later + timedelta(seconds=30)])
    run = refresh(
        tmp_path,
        "massive",
        SPEC,
        get=lambda r: response("A", "B"),
        clock=lambda: next(clock),
        session=DAY,
    )
    assert run["received_at"] == (later + timedelta(seconds=30)).isoformat()
    with pytest.raises(ValueError, match="future"):
        inspect(tmp_path, "massive", SPEC, NOW)
    for day in [DAY + timedelta(days=1), DAY + timedelta(days=5)]:
        with pytest.raises(ValueError, match="session"):
            refresh(
                tmp_path,
                "massive",
                SPEC,
                get=lambda r: pytest.fail(),
                clock=lambda: later,
                session=day,
            )


def test_hash_mismatch(tmp_path):
    refresh(
        tmp_path, "massive", SPEC, get=lambda r: response("A", "B"), clock=lambda: NOW
    )
    db = sqlite3.connect(tmp_path / "market.sqlite")
    with db:
        db.execute("UPDATE attempts SET payload='{}'")
    db.close()
    with pytest.raises(ValueError, match="Damaged"):
        inspect(tmp_path, "massive", SPEC, NOW)


def test_absent_credentials_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MASSIVE_API_KEY")
    for action in ["collect", "status"]:
        monkeypatch.setattr(
            sys, "argv", ["ops", action, "--root", str(tmp_path), "--source", "massive"]
        )
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 2
        assert (
            json.loads(capsys.readouterr().out)["error"]
            == "missing_or_invalid_credentials"
        )
