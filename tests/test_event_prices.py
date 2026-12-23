import json

import pytest
from test_crowd import DAYS, INDEX, PRICES, prices

from archer.events import earnings
from archer.events import prices as sudden


def test_a_missed_reverse_split_is_listed_with_its_context():
    frame = prices(5)
    frame["Stock Splits"] = 0.0
    frame.loc[INDEX[400] :, PRICES] *= 20
    frame.loc[INDEX[400] :, "Volume"] /= 20
    frame.loc[INDEX[402], "Stock Splits"] = 0.05
    (row,) = sudden.sudden("BAD", frame)
    assert row["session"] == str(DAYS[400]) and row["previous"] == str(DAYS[399])
    assert row["times"] == pytest.approx(20, rel=0.1)
    assert row["times_after_5"] == pytest.approx(20, rel=0.2)
    assert row["splits_nearby"] == {str(DAYS[402]): 0.05} and row["in_a_group"]
    assert row["broken"]


@pytest.mark.parametrize(
    ("times", "volume", "expected"),
    [
        # A missed reverse split and new shares after a bankruptcy.
        (3.1, 0.3, True),
        (250, 0.6, True),
        (3.1, 1.0, True),
        # News brings a rush of trading.
        (3.1, 2.0, False),
        # Large but possible without news, and a fall.
        (2.5, 0.5, False),
        (0.2, 0.5, False),
    ],
)
def test_only_a_tripling_without_more_trading_is_broken(times, volume, expected):
    frame = prices(5, 0.0001)
    frame.loc[INDEX[400] :, PRICES] *= times
    frame.loc[INDEX[400] :, "Volume"] *= volume
    marks = sudden.broken(frame)
    assert marks.sum() == expected and marks[400] == expected
    # Blank days in between do not hide it.
    frame.loc[INDEX[390:400], PRICES] = float("nan")
    assert sudden.broken(frame)[400] == expected


def test_a_spike_and_a_change_across_blank_days_are_both_seen():
    frame = prices(6)
    frame.loc[INDEX[300], PRICES] /= 10
    frame.loc[INDEX[500:510], PRICES] = float("nan")
    frame.loc[INDEX[510] :, PRICES] *= 4
    rows = sudden.sudden("BAD", frame)
    assert [r["session"] for r in rows] == [str(DAYS[i]) for i in (300, 301, 510)]
    assert rows[0]["times_after_5"] == pytest.approx(1, rel=0.2)
    assert rows[2]["previous"] == str(DAYS[499])


def test_ordinary_and_thin_stocks(tmp_path, monkeypatch):
    monkeypatch.setattr(earnings, "START", DAYS[0])
    (tmp_path / "prices").mkdir()
    (tmp_path / "through.txt").write_text(str(DAYS[-1]))
    thin = prices(7)
    thin["Volume"] = 1000.0
    thin.loc[INDEX[400] :, PRICES] /= 5
    for name, frame in (("GOOD", prices(5)), ("THIN", thin)):
        frame.to_csv(tmp_path / "prices" / f"{name}.csv")
    report = json.loads(json.dumps(sudden.check(tmp_path)))
    assert report["stocks"] == 2
    assert [(r["ticker"], r["in_a_group"]) for r in report["sudden"]] == [
        ("THIN", False)
    ]
