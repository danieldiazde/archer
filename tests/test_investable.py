"""Synthetic feeds only. No network, keys or provider data in CI."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from archer import investable
from archer.data import daily
from archer.investable import Universe, compare_profile, freeze

START = date(2024, 1, 2)
NOW = datetime(2025, 2, 3, 23, tzinfo=UTC)
SPEC = Universe(
    version="test",
    assets={"A": "A", "B": "B"},
    profiles={"both": ("A", "B"), "one": ("A",)},
)


@pytest.fixture(scope="module")
def dates():
    return daily.completed_sessions(START, NOW)


@pytest.fixture
def tape(dates):
    close = pd.Series(
        [100 + i * 0.01 for i in range(len(dates))], index=pd.DatetimeIndex(dates)
    )
    return pd.DataFrame(
        {
            "Open": close,
            "High": close,
            "Low": close,
            "Close": close,
            "Adj Close": close,
            "Volume": 200000,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        }
    )


def test_early_close_holiday_and_weekend():
    before = datetime(2025, 11, 28, 17, 59, tzinfo=UTC)
    after = before + timedelta(minutes=1)
    start = date(2025, 11, 26)
    assert daily.completed_sessions(start, before) == (start,)
    assert daily.completed_sessions(start, after) == (start, date(2025, 11, 28))
    assert daily.completed_sessions(
        start, after + timedelta(days=2)
    ) == daily.completed_sessions(start, after)
    with pytest.raises(ValueError):
        daily.completed_sessions(start, before.replace(tzinfo=None))


def test_yahoo_options(monkeypatch, tape, dates):
    def provider(batch, **kwargs):
        assert batch == ["A", "B"]
        assert kwargs["end"] == "2025-02-04"
        assert kwargs["start"] == "2024-01-02"
        assert kwargs["auto_adjust"] is False and kwargs["actions"] is True
        assert kwargs["keepna"] is True and kwargs["interval"] == "1d"
        return pd.concat({"B": tape}, axis=1)

    monkeypatch.setattr(daily.yf, "download", provider)
    frames = daily.download(("A", "B"), dates)
    assert set(frames) == {"B"}
    pd.testing.assert_frame_equal(frames["B"], tape)


def test_catalog():
    u = Universe.read(Path("config/paper_universe.json"))
    assert len(u.assets) == 27 and len(u.profiles["sectors"]) == 11
    assert not {"VXX", "SVXY", "BTC", "IBIT", "^GSPC", "^VIX"} & set(u.assets)
    assert set(u.profiles["core"]) == {"SPY", "EFA", "EEM", "IEF", "GLD", "DBC"}


@pytest.mark.parametrize(
    "invalid",
    [
        '{"version":"v","assets":{"A":"x","A":"y"},"profiles":{"p":["A"]}}',
        '{"version":"v","assets":{"A":"x"},"profiles":{"p":["A","A"]}}',
        '{"version":"v","assets":{"A":"x"},"profiles":{"p":["B"]}}',
        '{"version":"v","assets":{"^VIX":"x"},"profiles":{"p":["^VIX"]}}',
        '{"version":"v","assets":{"A":"x"},"profiles":{"../p":["A"]}}',
    ],
)
def test_invalid_membership(invalid, tmp_path):
    path = tmp_path / "spec"
    path.write_text(invalid)
    with pytest.raises(ValueError):
        Universe.read(path)


@pytest.mark.parametrize(
    "error",
    [
        "late",
        "hole",
        "duplicate",
        "volume",
        "bad_open",
        "missing",
        "nan",
        "action",
        "adjustment",
    ],
)
def test_quality_errors(error, tape, dates):
    if error == "late":
        tape = tape.iloc[:-1]
    if error == "hole":
        tape = tape.drop(tape.index[5])
    if error == "duplicate":
        tape = pd.concat([tape, tape.iloc[-1:]])
    if error == "volume":
        tape.loc[tape.index[-1], "Volume"] = 0
    if error == "bad_open":
        tape.loc[tape.index[0], "Open"] = 200
    if error == "missing":
        tape = tape.drop(columns="Dividends")
    if error == "nan":
        tape.loc[tape.index[0], "Adj Close"] = float("nan")
    if error == "action":
        tape.loc[tape.index[3], "Stock Splits"] = -1
    if error == "adjustment":
        tape.loc[tape.index[3], "Dividends"] = 1
    with pytest.raises(ValueError):
        daily.validate(tape, dates)


def test_split_already_adjusted_and_cash_credited_once(tape, dates):
    tape.loc[tape.index[23], "Stock Splits"] = 2.0
    tape.loc[tape.index[-1], "Dividends"] = 1.0
    tape["Capital Gains"] = 0.0
    tape.loc[tape.index[-1], "Capital Gains"] = 0.5
    tape.loc[tape.index[:-1], "Adj Close"] *= 1 - 1.5 / tape.Close.iloc[-2]
    daily.validate(tape, dates)
    b = daily.to_bars("A", tape)
    assert b[23].split == 1 and b[23].open == pytest.approx(tape.Open.iloc[23])
    assert b[-1].dividend_per_old_share == 1.5


@pytest.mark.parametrize("blocked", ["missing", "last_day", "thin"])
def test_no_silent_substitution(tmp_path, monkeypatch, tape, dates, blocked):
    feeds = {"A": tape}
    if blocked == "thin":
        feeds["B"] = tape.assign(Volume=100)
    if blocked == "last_day":
        feeds["B"] = tape.iloc[:-1]
    monkeypatch.setattr(investable, "download", lambda *args: feeds)
    out = tmp_path / "snapshot"
    freeze(SPEC, out, start=START, now=NOW)
    data = json.loads((out / "manifest.json").read_text())
    assert data["profiles"]["both"]["blocked"] == ["B"]
    assert data["profiles"]["one"]["blocked"] == []
    with pytest.raises(ValueError, match="Blocked B"):
        compare_profile(out, SPEC, "both", first_fill=dates[253], now=NOW)
    assert not (out / "both").exists()
    scores = compare_profile(out, SPEC, "one", first_fill=dates[253], now=NOW)
    assert scores["cash"]["net_profit"] == 0
    assert scores["equal"]["ending_wealth"] == pytest.approx(
        scores["top_two"]["ending_wealth"]
    )
    with pytest.raises(FileExistsError):
        freeze(SPEC, out, start=START, now=NOW)


def test_stale_settings_and_modified_snapshot(tmp_path, monkeypatch, tape, dates):
    monkeypatch.setattr(investable, "download", lambda *args: {"A": tape, "B": tape})
    out = tmp_path / "snapshot"
    freeze(SPEC, out, start=START, now=NOW)
    with pytest.raises(ValueError, match="Stale"):
        compare_profile(
            out, SPEC, "both", first_fill=dates[253], now=NOW + timedelta(days=1)
        )
    with pytest.raises(ValueError, match="Universe changed"):
        compare_profile(
            out,
            SPEC.model_copy(update={"version": "v2"}),
            "both",
            first_fill=dates[253],
            now=NOW,
        )
    (out / "A.parquet").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Snapshot changed"):
        compare_profile(out, SPEC, "both", first_fill=dates[253], now=NOW)


def test_liquidity_threshold_uses_last_20_sessions(tape, dates):
    tape.loc[tape.index[:-20], "Volume"] = 99999999
    tape.loc[tape.index[-20:], "Volume"] = 5000
    tape.loc[tape.index[-1], "Volume"] = 99999999
    assert daily.validate(tape, dates) == pytest.approx(
        5000 * tape.Close.tail(20).median()
    )


def test_smaller_order_changes_only_liquidity_screen(tmp_path, monkeypatch, tape):
    monkeypatch.setattr(
        investable, "download", lambda *args: {"A": tape.assign(Volume=5000)}
    )
    for size, expected in [(100000, False), (1000, True)]:
        out = tmp_path / str(size)
        freeze(SPEC, out, start=START, now=NOW, order_usd=size)
        manifest = json.loads((out / "manifest.json").read_text())
        assert manifest["assets"]["A"]["eligible"] is expected
        assert manifest["assets"]["A"]["screened_capacity_usd"] == pytest.approx(
            tape.Close.tail(20).median() * 50
        )
        assert manifest["assets"]["B"]["eligible"] is False


def test_cli_runs_with_synthetic_feed(tmp_path, monkeypatch, tape, dates):
    import sys

    class Clock:
        @staticmethod
        def now(_zone):
            return NOW

    monkeypatch.setattr(investable, "datetime", Clock)
    monkeypatch.setattr(investable, "download", lambda *args: {"A": tape, "B": tape})
    cfg = tmp_path / "spec.json"
    cfg.write_text(SPEC.model_dump_json())
    dest = tmp_path / "output"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "investable",
            str(dest),
            "--config",
            str(cfg),
            "--start",
            str(START),
            "--compare",
            "both",
            "--first-fill",
            str(dates[253]),
        ],
    )
    investable.main()
    r = json.loads((dest / "both" / "report.json").read_text())
    assert r["assets"] == ["A", "B"] and r["execution"] == "next_open"
