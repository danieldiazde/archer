import json
from collections import Counter
from datetime import UTC, date

import numpy as np
import pandas as pd
import pytest
from trading_days import window

from archer.events import crowd, earnings
from archer.sessions import market_hours

DAYS = window(date(2024, 12, 31), 900)
INDEX = pd.DatetimeIndex(DAYS)
PRICES = earnings.PRICES
NAMES = [f"N{i:02d}" for i in range(30)]


def prices(seed, spread=0.01):
    rng = np.random.default_rng(seed)
    gap, move = rng.normal(0, spread / 3, len(DAYS)), rng.normal(0, spread, len(DAYS))
    close = 100 * np.exp((gap + move).cumsum())
    opened = close / np.exp(move)
    return pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close) * 1.001,
            "Low": np.minimum(opened, close) * 0.999,
            "Close": close,
            "Adj Close": close,
            "Volume": 1e6,
        },
        index=INDEX,
    )


def world():
    return {"SPY": prices(1, 0.0005)} | {n: prices(10 + i) for i, n in enumerate(NAMES)}


def jump(frame, at, size, volume=8e6):
    """Move the price during one session, on heavy trading."""
    frame.loc[INDEX[at + 1] :, PRICES] *= np.exp(size)
    row = INDEX[at]
    frame.loc[row, ["High", "Close", "Adj Close"]] *= np.exp(size)
    frame.loc[row, "Low"] = min(frame.loc[row, ["Low", "Close"]])
    frame.loc[row, "High"] = max(frame.loc[row, ["High", "Open"]])
    frame.loc[row, "Volume"] = volume


def filing(ticker, moment):
    stamp = moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {"ticker": ticker, "accepted": stamp}


def find(frames, rows=()):
    data = crowd.panels(frames, INDEX)
    return data, crowd.events(data, list(rows), INDEX)


def close(at):
    return market_hours(DAYS[at])[1]


def test_quiet_market_has_no_events():
    assert find(world())[1].empty


@pytest.mark.parametrize(
    ("size", "volume", "expected"),
    [
        (0.12, 8e6, ["crowd"]),
        (-0.12, 8e6, ["fall_without_filing"]),
        (0.12, 1.5e6, []),
        (0.005, 8e6, []),
    ],
)
def test_event_needs_a_big_move_on_heavy_volume(size, volume, expected):
    frames = world()
    # Remove the day's own noise, so that only the planted move counts.
    frames["N03"].loc[INDEX[400], PRICES] = frames["N03"].loc[INDEX[399], "Close"]
    frames["N03"].loc[INDEX[401] :, PRICES] = (
        prices(13).loc[INDEX[401] :, PRICES]
        * frames["N03"].loc[INDEX[399], "Close"]
        / prices(13).loc[INDEX[400], "Close"]
    )
    jump(frames["N03"], 400, size, volume)
    table = find(frames)[1]
    assert table["kind"].tolist() == expected
    if expected:
        assert table.iloc[0]["ticker"] == "N03" and table.iloc[0]["at"] == 400


@pytest.mark.parametrize(
    ("hours", "expected"),
    [
        (-1, "jump_with_filing"),
        (0, "jump_with_filing"),
        # Filed after the close of the jump. Nobody could know.
        (1, "crowd"),
        (30, "crowd"),
        # Older than two sessions.
        (-24 * 7, "crowd"),
    ],
)
def test_only_news_known_at_the_close_explains_a_jump(hours, expected):
    frames = world()
    jump(frames["N03"], 400, 0.15)
    rows = [filing("N03", close(400) + pd.Timedelta(hours=hours))]
    rows.append(filing("N04", close(400)))
    assert find(frames, rows)[1]["kind"].tolist() == [expected]


def test_usual_move_and_volume_come_from_the_days_before():
    frames = world()
    jump(frames["N03"], 400, 0.15)
    data = crowd.panels(frames, INDEX)
    column = list(data["names"]).index("N03")
    own, market = (np.log(frames[n]["Adj Close"].to_numpy()) for n in ("N03", "SPY"))
    daily = np.diff(own - market, prepend=np.nan)
    before = slice(400 - 63, 400)
    expected = daily[400] / daily[before].std(ddof=1)
    assert data["move"][400, column] == pytest.approx(expected)
    assert data["volume"][400, column] == pytest.approx(8.0)
    traded = (frames["N03"]["Close"] * frames["N03"]["Volume"]).to_numpy()
    assert data["dollars"][400, column] == pytest.approx(np.median(traded[before]))


def test_second_jump_within_a_month_is_ignored():
    frames = world()
    for at in (400, 410, 421, 440):
        jump(frames["N03"], at, 0.3)
    # 410 and 421 follow 400 too closely. 440 is far enough from it.
    assert find(frames)[1]["at"].tolist() == [400, 440]


def test_later_data_changes_no_event():
    frames = world()
    jump(frames["N03"], 400, 0.15)
    before = find(frames)[1]
    for name in NAMES:
        frames[name].loc[INDEX[401] :, PRICES] *= 3.0
        frames[name].loc[INDEX[401] :, "Volume"] = 1.0
    after = find(frames)[1]
    assert after[after["at"] <= 400].equals(before)


def test_return_starts_at_the_next_open_and_is_compared_on_the_same_days():
    def edge(change):
        frames = world()
        jump(frames["N03"], 400, 0.15)
        change(frames)
        data, table = find(frames)
        table = table[table["at"] == 400]
        return crowd.edges(data, table, 21, Counter()).iloc[0]

    def later(names, at, size):
        def change(frames):
            for name in names:
                frames[name].loc[INDEX[at] :, PRICES] *= np.exp(size)

        return change

    plain = edge(lambda frames: None)
    # A gap into the next open is lost to the reader. A later fall is not.
    assert edge(later(["N03"], 401, -0.1)) == pytest.approx(plain)
    assert edge(later(["N03"], 402, -0.1)) < plain - 0.07
    assert edge(later(["N03"], 422, -0.1)) == pytest.approx(plain)
    # If every other stock falls too, the jump is not to blame.
    assert abs(edge(later(NAMES, 402, -0.1)) - plain * np.exp(-0.1)) < 0.002


def test_stock_that_stops_trading_is_counted_not_guessed():
    frames = world()
    jump(frames["N03"], 400, 0.15)
    frames["N03"].loc[INDEX[410] :, PRICES] = np.nan
    data, table = find(frames)
    dropped = Counter()
    assert crowd.edges(data, table, 21, dropped).empty
    assert dropped == {"no complete 21-session return": 1}
    assert len(crowd.edges(data, table, 5, dropped)) == 1


def part(low, mean, high):
    return {"events": 100, "low_bp": low, "mean_bp": mean, "high_bp": high}


@pytest.mark.parametrize(
    ("whole", "early", "late", "expected"),
    [
        (part(-90, -50, -1), -40, -60, "pass"),
        (part(-90, -50, 1), -40, -60, "inconclusive"),
        (part(-90, -50, -1), 5, -90, "inconclusive"),
        (part(-24, 20, 60), 20, 20, "fail"),
        (part(-26, 20, 60), 20, 20, "inconclusive"),
    ],
)
def test_verdict_follows_the_registered_rule(whole, early, late, expected):
    halves = [part(0, m, 0) for m in (early, late)]
    assert crowd.verdict(whole, *halves) == expected
    assert crowd.verdict(whole, {"events": 3}, halves[1]) == "inconclusive"


@pytest.fixture
def study(tmp_path, monkeypatch):
    monkeypatch.setattr(earnings, "START", DAYS[0])
    monkeypatch.setattr(crowd, "SPLIT", DAYS[480])
    (tmp_path / "through.txt").write_text(str(DAYS[-1]))
    (tmp_path / "prices").mkdir()

    def run(fade):
        frames, rows = world(), []
        for i, name in enumerate(NAMES):
            # Random times, so that a stock is as likely to jump again as its peers.
            rng = np.random.default_rng(500 + i)
            for at in np.flatnonzero(rng.random(850) < 1 / 80):
                if at < 90:
                    continue
                jump(frames[name], at, 0.15)
                if rng.random() < 0.25:
                    rows.append(filing(name, close(at - 1)))
                else:
                    frames[name].loc[INDEX[at + 5] :, PRICES] *= np.exp(fade)
        for name, frame in frames.items():
            frame.to_csv(tmp_path / "prices" / f"{name}.csv")
        text = "".join(json.dumps(r) + "\n" for r in rows)
        (tmp_path / "filings.jsonl").write_text(text)
        return crowd.measure(tmp_path)

    return run


def test_study_finds_a_planted_crowd(study):
    report = study(-0.05)
    assert report["verdict"] == "pass"
    assert report["stocks"] == 30
    assert -600 < report["horizons"]["21"]["all"]["mean_bp"] < -350
    # Jumps with a filing were left alone and do not fall.
    assert abs(report["compare"]["jump_with_filing"]["mean_bp"]) < 200
    assert report["events"]["crowd"] > 2 * report["events"]["jump_with_filing"]


def test_study_does_not_pass_without_a_fall(study):
    assert study(0.0)["verdict"] != "pass"


def test_a_broken_price_spoils_neither_the_event_nor_its_peers():
    clean = world()
    jump(clean["N03"], 400, 0.15)
    data, table = find(clean)
    others = crowd.edges(data, table, 21, Counter()).iloc[0]

    def with_break(name, at):
        frames = world()
        jump(frames["N03"], 400, 0.15)
        frames[name].loc[INDEX[at] :, PRICES] *= 250
        frames[name].loc[INDEX[at] :, "Volume"] *= 0.5
        return find(frames)

    # A peer with new shares inside the month is left out of the comparison.
    data, table = with_break("N04", 410)
    left = crowd.edges(data, table, 21, Counter()).iloc[0]
    assert abs(left - others) < 0.01 and np.isnan(data["return_21"][400, 4])
    # The stock's own gain is unknown, and counted as such.
    data, table = with_break("N03", 410)
    dropped = Counter()
    assert crowd.edges(data, table, 21, dropped).empty
    assert dropped == {"no complete 21-session return": 1}
    # The break itself is not a jump, and its return is never earned.
    data, table = with_break("N04", 300)
    assert table["ticker"].tolist() == ["N03"]
    assert np.nanmax(data["return_63"]) < 2
