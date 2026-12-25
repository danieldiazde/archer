import gzip
import json
from collections import Counter
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
import requests
from test_crowd import DAYS, INDEX, NAMES, PRICES, prices, world

from archer.events import crowd, earnings, late
from archer.events.edgar import Edgar

LATE = [f"L{i:02d}" for i in range(40)]


def notice(ticker, filed, form="NT 10-K", cik=1):
    return {
        "cik": cik,
        "ticker": ticker,
        "form": form,
        "filed": str(filed),
        "accession": f"{ticker}-{filed}",
    }


def find(frames, rows):
    data = crowd.panels(frames, INDEX)
    return data, late.events(data, rows, INDEX)


def test_notice_is_traded_at_the_next_days_open():
    friday = next(i for i, d in enumerate(DAYS) if i > 300 and d.weekday() == 4)
    saturday = DAYS[friday] + timedelta(days=1)
    for filed in (DAYS[friday], saturday):
        table = find(world(), [notice("N03", filed)])[1]
        assert table["at"].tolist() == [friday]
    # The return starts at the open of the session after `at`.
    frames = world()
    frames["N03"].loc[INDEX[friday + 1] :, PRICES] *= 0.5
    data, table = find(frames, [notice("N03", DAYS[friday])])
    assert abs(crowd.edges(data, table, 63, Counter()).iloc[0]) < 0.4


def test_only_the_first_notice_in_a_year_counts():
    days = [DAYS[300], DAYS[360], DAYS[590], DAYS[850]]
    assert (days[2] - days[1]).days < 365 < (days[3] - days[2]).days + 1
    table = find(world(), [notice("N03", d) for d in reversed(days)])[1]
    assert table["at"].tolist() == [300, 850]
    # A notice from before the prices start still makes the next one a repeat.
    old = notice("N04", DAYS[100] - timedelta(days=200))
    assert find(world(), [old, notice("N04", DAYS[100])])[1].empty


def test_thin_unknown_and_too_recent_notices_are_left_out():
    frames = world()
    frames["N03"]["Volume"] = 1000.0
    rows = [notice("N03", DAYS[400]), notice("GONE", DAYS[400])]
    rows.append(notice("N05", DAYS[-1]))
    assert find(frames, rows)[1].empty


def test_late_filers_are_compared_only_with_ordinary_stocks():
    frames = world() | {n: prices(100 + i) for i, n in enumerate(LATE)}
    for name in LATE:
        frames[name].loc[INDEX[401] :, PRICES] *= np.linspace(
            1, 0.8, len(DAYS) - 401
        ).reshape(-1, 1)
    data, table = find(frames, [notice(n, DAYS[400]) for n in LATE])
    ordinary = np.isin(data["names"], NAMES)
    column = int(table.iloc[0]["column"])
    returns = data["return_63"][400]
    expected = returns[column] - returns[ordinary].mean()
    found = crowd.edges(data, table, 63, Counter(), ordinary)
    assert found.iloc[0] == pytest.approx(expected)
    # A late filer among the ordinary stocks is not compared with itself.
    data, table = find(frames, [notice("N03", DAYS[400])])
    others = np.isin(data["names"], [n for n in NAMES if n != "N03"])
    own = data["return_63"][400][list(data["names"]).index("N03")]
    found = crowd.edges(data, table, 63, Counter(), ordinary)
    assert found.iloc[0] == pytest.approx(own - data["return_63"][400][others].mean())


class Sec:
    """Serves one small index. Company 9 no longer has a ticker."""

    def __init__(self, packed=True):
        self.asked, self.packed = [], packed

    def _get(self, url):
        self.asked.append(url)
        lines = ["Description: Master Index", "CIK|Company Name|Form Type|x|y"]
        year = url.split("full-index/")[1][:4]
        if url.endswith("QTR2/master.gz"):
            for cik, form in ((1, "NT 10-K"), (1, "10-K"), (9, "NT 10-Q")):
                path = f"edgar/data/{cik}/0001-{year}-{cik}.txt"
                lines.append(f"{cik}|Société {cik}|{form}|{year}-05-11|{path}")
            lines.append(f"1|A|NT 10-K/A|{year}-05-12|edgar/data/1/2.txt")
        page = "\n".join(lines).encode("latin-1")
        return type("R", (), {"content": gzip.compress(page) if self.packed else page})

    def companies(self):
        return [{"cik_str": 1, "ticker": "ONE"}, {"cik_str": 2, "ticker": "TWO"}]


@pytest.fixture
def compare(tmp_path):
    path = tmp_path / "first.jsonl"
    rows = [{"cik": 2, "ticker": "TWO", "used": True}]
    rows.append({"cik": 3, "ticker": "FUND", "used": False})
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@pytest.mark.parametrize("packed", [True, False])
def test_collect_keeps_listed_companies_and_counts_the_rest(tmp_path, compare, packed):
    sec, root = Sec(packed), tmp_path / "late"
    today = date(2016, 5, 20)
    report = late.collect(sec, root, compare=compare, today=today)
    assert len(sec.asked) == 10 and sec.asked[-1].endswith("2016/QTR2/master.gz")
    assert report["companies"] == 1 and report["filings"] == 3
    assert report["late_companies"]["2015"] == {"all": 2, "listed": 1}
    first = json.loads((root / "filings.jsonl").read_text().splitlines()[0])
    assert first == {
        "cik": 1,
        "form": "NT 10-K",
        "filed": "2014-05-11",
        "accession": "0001-2014-1",
        "ticker": "ONE",
    }
    # A second try asks for nothing and changes nothing.
    assert late.collect(sec, root, compare=compare) == report and len(sec.asked) == 10


def test_collect_refuses_an_empty_comparison(tmp_path):
    with pytest.raises(ValueError, match="No companies to compare"):
        late.collect(Sec(), tmp_path / "late", compare=tmp_path / "none")


def test_dates_before_publication_are_reported():
    class Header:
        def header_time(self, filing):
            assert filing.url.endswith("/1/A20250310/A-2025-03-10.txt")
            return pd.Timestamp("2025-03-10 17:00")

    assert late.too_late(Header(), [notice("A", "2025-03-10")]) == []
    Header.header_time = lambda self, filing: pd.Timestamp("2025-03-11 08:00")
    assert late.too_late(Header(), [notice("A", "2025-03-10")]) == ["A-2025-03-10"]


@pytest.mark.parametrize("status", [404, 504, 403])
def test_older_filings_carry_their_stamp_in_the_full_text(monkeypatch, status):
    asked = []

    def get(self, url):
        asked.append(url)
        if url.endswith("-index-headers.html"):
            response = type("R", (), {"status_code": status})()
            raise requests.HTTPError(response=response)
        text = "<SEC-HEADER>x\n<ACCEPTANCE-DATETIME>20140318061133\n"
        return type("R", (), {"text": text})

    monkeypatch.setattr(Edgar, "_get", get)
    row = notice("A", "2014-03-18")
    # A page that is missing or keeps failing has a second source. A refusal has none.
    if status != 403:
        assert late.too_late(Edgar("A b@c.d"), [row]) == []
        assert asked[-1].endswith("/A-2014-03-18.txt")
    else:
        with pytest.raises(requests.HTTPError):
            late.too_late(Edgar("A b@c.d"), [row])


def save(root, frames, rows):
    (root / "prices").mkdir(parents=True)
    (root / "through.txt").write_text(str(DAYS[-1]))
    for name, frame in frames.items():
        frame.to_csv(root / "prices" / f"{name}.csv")
    for name, lines in (
        ("filings", rows),
        ("companies", [{"cik": 1, "ticker": n, "used": True} for n in NAMES]),
    ):
        text = "".join(json.dumps(r) + "\n" for r in lines)
        (root / f"{name}.jsonl").write_text(text)


@pytest.mark.parametrize(("drift", "expected"), [(-0.2, "pass"), (0.2, "fail")])
def test_measure_finds_a_planted_drift(tmp_path, monkeypatch, drift, expected):
    monkeypatch.setattr(late, "SPLIT", DAYS[450])
    monkeypatch.setattr(earnings, "START", DAYS[0])
    frames, rows = world(), []
    for i, name in enumerate(LATE * 2):
        name, at = f"{name}{i // 40}", 80 + 9 * i
        frame = prices(100 + i)
        path = np.zeros(len(DAYS))
        path[at + 1 :] = np.clip(np.arange(len(DAYS) - at - 1) / 62, 0, 1) * drift
        frame[PRICES] = frame[PRICES].mul(np.exp(path), axis=0)
        frames[name] = frame
        rows.append(notice(name, DAYS[at], late.FORMS[i % 2]))
    save(tmp_path, frames, rows)
    report = late.measure(tmp_path)
    assert report["verdict"] == expected and report["compared_with"] == len(NAMES)
    whole = report["horizons"]["63"]["all"]
    # One planted stock ends in a group with too few others. Nothing vanishes uncounted.
    assert whole["events"] == 79 and report["dropped"] == {"too few other stocks": 1}
    assert np.sign(whole["mean_bp"]) == np.sign(drift)
    assert report["compare"]["NT 10-Q"]["events"] == 40


def test_stocks_that_never_traded_enough_are_not_saved(tmp_path, monkeypatch):
    frames = {n: prices(i) for i, n in enumerate(("SPY", "BUSY", "ONCE", "THIN"))}
    frames["THIN"]["Volume"] = 1000.0
    # Busy for half a year only, which is enough to count then.
    frames["ONCE"].loc[INDEX[130] :, "Volume"] = 1000.0
    save(tmp_path, {}, [notice(n, "2025-03-10") for n in ("BUSY", "ONCE", "THIN")])
    (tmp_path / "companies.jsonl").write_text("")
    asked = []

    def feed(symbols, sessions):
        asked.extend(symbols)
        return {n: frames[n] for n in symbols if n != "GONE"}

    monkeypatch.setattr(earnings, "download", feed)
    monkeypatch.setattr(earnings, "START", DAYS[0])
    for _ in range(2):
        assert late.save_prices(tmp_path) == {"saved": 4, "missing": []}
    assert sorted(asked) == ["BUSY", "ONCE", "SPY", "THIN"]
    saved = sorted(p.stem for p in (tmp_path / "prices").glob("*.csv"))
    assert saved == ["BUSY", "ONCE", "SPY"]
