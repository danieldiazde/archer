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
