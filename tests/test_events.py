import json
import sys
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest
import requests

from archer.events import __main__ as cli
from archer.events import edgar as sec
from archer.events import study
from archer.events.departures import departure
from archer.events.edgar import NEW_YORK, Edgar, available, decision_session, plain_text
from archer.events.files import gather, read_rows
from archer.sessions import window


@pytest.mark.parametrize(
    "text",
    [
        "On May 1, 2024, Jane Roe notified the Board that she will resign as Chief "
        "Executive Officer effective June 1.",
        "John A. Doe, Chief Executive Officer, will retire at year end.",
        "The Board removed Mr. Doe from his position as CEO.",
        "Ms. Roe is stepping down as our principal executive officer.",
    ],
)
def test_rule_finds_departures(text):
    assert departure("Item 5.02. Departure of Directors.\n" + text)


@pytest.mark.parametrize(
    "text",
    [
        "Jane Roe resigned as Chief Financial Officer.",
        "The Board appointed Jane Roe as Chief Executive Officer.",
        "If the Chief Executive Officer is terminated for cause, no bonus is due.",
        "Under the severance agreement the CEO may retire at 65.",
        "Mr. Doe previously was Chief Executive Officer of Acme before he retired.",
        "A director will retire. The Chief Executive Officer thanked her.",
        "",
    ],
)
def test_rule_ignores_other_news(text):
    assert departure(text) is None


def test_page_text_keeps_blocks_apart():
    page = (
        "<style>CEO resigned</style><p>A director&nbsp;will <b>retire</b></p>"
        "<div>The CEO thanked her</div>"
    )
    assert plain_text(page) == "A director will retire\nThe CEO thanked her"
    assert departure(plain_text(page)) is None


SESSIONS = window(date(2024, 3, 28), 60)


@pytest.mark.parametrize(
    ("accepted", "expected"),
    [
        # Before the open on a Tuesday: trade that open, decide on Monday's close.
        ("2024-03-05T08:00:00.000Z", date(2024, 3, 4)),
        # Too close to the bell to read, during the day, and after the close.
        ("2024-03-05T09:20:00.000Z", date(2024, 3, 5)),
        ("2024-03-05T12:00:00.000Z", date(2024, 3, 5)),
        ("2024-03-05T17:30:00.000Z", date(2024, 3, 5)),
        # Friday evening and Saturday both wait for Monday's open.
        ("2024-03-08T18:00:00.000Z", date(2024, 3, 8)),
        ("2024-03-09T10:00:00.000Z", date(2024, 3, 8)),
        # No later open exists in the data.
        ("2024-03-28T18:00:00.000Z", None),
        ("2020-01-01T00:00:00.000Z", None),
    ],
)
def test_decision_uses_only_a_later_open(accepted, expected):
    # The cases are written in New York time. The feed is in UTC.
    local = datetime.fromisoformat(accepted.removesuffix("Z")).replace(tzinfo=NEW_YORK)
    feed = local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    assert decision_session(available(feed), SESSIONS) == expected


def test_clock_matches_a_real_filing():
    # Apple's release of November 2026 was accepted at 16:30:23 in New York.
    printed = datetime(2026, 11, 2, 16, 30, 23, tzinfo=NEW_YORK)
    assert available("2026-11-02T21:30:23.000Z") == printed


def filing(ticker, accepted, items=("5.02",), found="The CEO will retire."):
    return dict(ticker=ticker, accepted=accepted, items=list(items), departure=found)


def test_events_drop_repeats_and_earnings():
    rows = [
        filing("A", "2024-03-05T17:00:00.000Z"),
        filing("A", "2024-03-20T17:00:00.000Z"),
        filing("B", "2024-03-05T17:00:00.000Z", items=("2.02", "5.02")),
        filing("C", "2024-03-05T17:00:00.000Z", found=None),
    ]
    assert study.events(rows, SESSIONS) == {"A": [date(2024, 3, 5)]}


DAYS = window(date(2024, 12, 31), 1500)


def prices(seed, spread=0.01):
    rng = np.random.default_rng(seed)
    gap, move = rng.normal(0, spread / 2, len(DAYS)), rng.normal(0, spread, len(DAYS))
    close = 100 * np.exp((gap + move).cumsum())
    opened = close / np.exp(move)
    return pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close) * 1.001,
            "Low": np.minimum(opened, close) * 0.999,
            "Close": close,
            "Adj Close": close,
            "Volume": 1000000,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        },
        index=pd.DatetimeIndex(DAYS),
    )


def shift(frame, day, size, column_from="Close"):
    """Move every price from one point in a session onwards."""
    later = frame.index > pd.Timestamp(day)
    fields = ["Open", "High", "Low", "Close", "Adj Close"]
    frame.loc[later, fields] *= np.exp(size)
    same = frame.index == pd.Timestamp(day)
    if column_from == "Close":
        frame.loc[same, ["High", "Close", "Adj Close"]] *= np.exp(size)
    else:
        frame.loc[same, fields] *= np.exp(size)
    return frame


def test_overnight_jump_is_not_counted_and_later_drift_is():
    market = prices(1, 0.0005)
    event = DAYS[800]
    quiet = study.excess(prices(2, 0.0005), market, [event], 5).iloc[0]
    jump = shift(prices(2, 0.0005), DAYS[801], 0.2, "Open")
    assert study.excess(jump, market, [event], 5).iloc[0] == pytest.approx(quiet)
    drift = shift(prices(2, 0.0005), DAYS[803], 0.05)
    moved = study.excess(drift, market, [event], 5).iloc[0]
    assert moved == pytest.approx(quiet + 0.05, abs=1e-3)
    # A move after the window belongs to nobody.
    after = shift(prices(2, 0.0005), DAYS[806], 0.05)
    assert study.excess(after, market, [event], 5).iloc[0] == pytest.approx(quiet)


def test_a_stock_is_compared_with_itself():
    market = prices(1, 0.0005)
    winner = prices(2, 0.0005)
    growth = np.exp(0.002 * np.arange(len(DAYS)))
    winner[["Open", "High", "Low", "Close", "Adj Close"]] = winner[
        ["Open", "High", "Low", "Close", "Adj Close"]
    ].mul(growth, axis=0)
    # It rises 1% a week forever. That is not a reaction to the event.
    plain = study.excess(prices(2, 0.0005), market, [DAYS[800]], 5).iloc[0]
    rising = study.excess(winner, market, [DAYS[800]], 5).iloc[0]
    assert rising == pytest.approx(plain, abs=1e-6)


def part(low, mean, high):
    return dict(events=100, low_bp=low, mean_bp=mean, high_bp=high)


@pytest.mark.parametrize(
    ("whole", "early", "late", "expected"),
    [
        (part(31, 60, 90), 50, 70, "long"),
        (part(-90, -60, -31), -50, -70, "short"),
        (part(29, 60, 90), 50, 70, "inconclusive"),
        (part(31, 60, 90), -5, 90, "inconclusive"),
        (part(-29, 0, 29), 1, -1, "no effect worth trading"),
        (part(-40, 0, 29), 1, -1, "inconclusive"),
    ],
)
def test_verdict_follows_the_registered_rule(whole, early, late, expected):
    halves = [part(0, m, 0) for m in (early, late)]
    assert study.verdict(whole, *halves) == expected
    assert study.verdict(whole, {"events": 3}, halves[1]) == "inconclusive"


def test_study_finds_a_planted_drift_and_nothing_in_noise(tmp_path, monkeypatch):
    names = [f"{a}{chr(65 + i)}" for a in "ST" for i in range(20)]
    rng = np.random.default_rng(5)
    picks = {n: sorted(rng.choice(range(260, 1450), 4, replace=False)) for n in names}
    rows = [
        filing(n, f"{DAYS[i]}T17:00:00.000Z")
        for n, where in picks.items()
        for i in where
    ]
    (tmp_path / "filings.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(study, "START", DAYS[0])
    monkeypatch.setattr(study, "SPLIT", DAYS[850])
    size = {"drift": 0.03}

    def feed(symbols, sessions):
        frames = {s: prices(sum(map(ord, s)) * 7) for s in symbols if s != "TT"}
        for name in frames.keys() & picks.keys():
            for i in picks[name]:
                shift(frames[name], DAYS[i + 2], size["drift"])
        return frames

    monkeypatch.setattr(study, "download", feed)
    clock = lambda: datetime(2025, 1, 1, 12, tzinfo=UTC)  # noqa: E731
    found = study.measure(tmp_path, clock=clock)
    assert found["verdict"] == "long"
    assert found["horizons"]["5"]["all"]["mean_bp"] == pytest.approx(300, abs=80)
    # The move comes two sessions later, so the one-session window misses it.
    assert abs(found["horizons"]["1"]["all"]["mean_bp"]) < 60
    assert found["skipped"] == {"TT": "No provider data."}
    size["drift"] = 0.0
    assert study.measure(tmp_path, clock=clock)["verdict"] == "inconclusive"


class Reply:
    ok, status_code = True, 200

    def __init__(self, body):
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)


def table(*rows):
    keys = ("form", "accessionNumber", "acceptanceDateTime", "items", "primaryDocument")
    return {k: [r[i] for r in rows] for i, k in enumerate(keys)}


@pytest.fixture
def site(monkeypatch):
    recent = datetime.now(UTC).date().isoformat() + "T17:00:00.000Z"
    base = "https://www.sec.gov/Archives/edgar/data/1"
    pages = {
        "https://www.sec.gov/files/company_tickers.json": {
            "0": {"cik_str": 1, "ticker": "AAA", "title": "A"},
            "1": {"cik_str": 1, "ticker": "AAB", "title": "A again"},
            "2": {"cik_str": 2, "ticker": "FOR", "title": "Foreign"},
        },
        "https://data.sec.gov/submissions/CIK0000000001.json": {
            "filings": {
                "recent": table(
                    ("8-K", "0-1", recent, "5.02,9.01", "a.htm"),
                    ("8-K", "0-2", recent, "8.01", "b.htm"),
                    ("10-K", "0-3", recent, "", "c.htm"),
                ),
                "files": [{"name": "old.json"}],
            }
        },
        "https://data.sec.gov/submissions/old.json": table(
            ("8-K", "0-4", "2016-03-01T17:00:00.000Z", "5.02", "d.htm"),
            ("8-K", "0-5", "2009-03-01T17:00:00.000Z", "5.02", "e.htm"),
        ),
        "https://data.sec.gov/submissions/CIK0000000002.json": {
            "filings": {"recent": table(), "files": []}
        },
        f"{base}/01/a.htm": "<p>Our CEO will retire.</p>",
        f"{base}/04/d.htm": "<p>A director will retire.</p>",
        f"{base}/01/0-1-index-headers.html": "&lt;ACCEPTANCE-DATETIME&gt;"
        + recent[:10].replace("-", "")
        + "120000",
        f"{base}/04/0-4-index-headers.html": "<ACCEPTANCE-DATETIME>20160301170000",
    }
    calls = []

    def get(self, url, timeout):
        calls.append(url)
        return Reply(pages[url])

    monkeypatch.setattr(sec.requests.Session, "get", get)
    monkeypatch.setattr(sec.time, "sleep", lambda s: None)
    return calls


def test_collection_reads_old_pages_once_and_resumes(site, tmp_path):
    report = study.collect(Edgar("A b@c.d"), tmp_path, count=5)
    assert report == {"companies": 1, "filings": 2, "departures": 1}
    rows = read_rows(tmp_path / "filings.jsonl")
    assert [r["accession"] for r in rows] == ["0-1", "0-4"]
    before = len(site)
    assert study.collect(Edgar("A b@c.d"), tmp_path, count=5) == report
    assert len(site) == before + 1
    checks = study.clock_check(Edgar("A b@c.d"), rows)
    # The second filing prints 17:00 in New York, and its feed says 17:00 UTC.
    assert checks[1]["feed_ahead_hours"] == -5


def test_collection_can_skip_companies(site, tmp_path):
    start = date(2015, 1, 2)
    kwargs = dict(item="8.01", start=start, count=5)
    assert gather(Edgar("A b@c.d"), tmp_path, step=2, **kwargs) == 1
    assert [r["accession"] for r in read_rows(tmp_path / "filings.jsonl")] == ["0-2"]
    assert not any("CIK0000000002" in url for url in site)


def test_reader_must_identify_itself(monkeypatch):
    monkeypatch.delenv("SEC_CONTACT", raising=False)
    with pytest.raises(ValueError, match="SEC_CONTACT"):
        Edgar()


def test_busy_server_is_retried_and_refusal_is_not(monkeypatch):
    waits, codes = [], [503, 429, 200]

    class Answer(Reply):
        def __init__(self, code):
            super().__init__("fine")
            self.status_code, self.ok = code, code == 200

        def raise_for_status(self):
            raise sec.requests.HTTPError(str(self.status_code))

    monkeypatch.setattr(sec.time, "sleep", waits.append)
    monkeypatch.setattr(
        sec.requests.Session, "get", lambda *a, **k: Answer(codes.pop(0))
    )
    reader = Edgar("A b@c.d")
    assert reader._get("x").text == "fine"
    assert [w for w in waits if w != sec.PAUSE] == [2, 10]
    codes[:] = [403]
    with pytest.raises(sec.requests.HTTPError):
        reader._get("x")
    assert codes == []
    for code in (500, 502, 504):
        codes[:], waits[:] = [code, 200], []
        assert reader._get("x").text == "fine"
        assert [w for w in waits if w != sec.PAUSE] == [2]
    codes[:], waits[:] = [404], []
    with pytest.raises(sec.requests.HTTPError, match="404"):
        reader._get("x")
    assert waits == [sec.PAUSE]
    codes[:], waits[:] = [504] * 5, []
    with pytest.raises(sec.requests.HTTPError, match="504"):
        reader._get("x")
    assert codes == [] and [w for w in waits if w != sec.PAUSE] == [2, 10, 60, 180]


def test_sample_command_shows_both_kinds(tmp_path, monkeypatch, capsys):
    rows = [
        filing("A", "2024-03-05T17:00:00.000Z") | {"url": "u"},
        filing("B", "2024-03-05T17:00:00.000Z", found=None) | {"url": "u"},
    ]
    (tmp_path / "filings.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(sys, "argv", ["events", str(tmp_path), "sample"])
    cli.main()
    shown = json.loads(capsys.readouterr().out)
    assert [r["ticker"] for r in shown["flagged"]] == ["A"]
    assert [r["ticker"] for r in shown["not_flagged"]] == ["B"]


@pytest.mark.parametrize("status", [403, 404])
def test_a_missing_header_page_reads_the_full_text(monkeypatch, status):
    asked, statuses = [], {".html": status}

    def get(self, url, timeout):
        asked.append(url)
        response = requests.Response()
        response.status_code = statuses.get(url[url.rindex(".") :], 200)
        response._content = b"<TYPE>8-K\n<FILENAME>a.htm\n"
        return response

    monkeypatch.setattr(sec.requests.Session, "get", get)
    monkeypatch.setattr(sec.time, "sleep", lambda s: None)
    filing = sec.Filing(
        cik=1,
        ticker="A",
        accession="0-1",
        accepted="2016-03-01T17:00:00Z",
        items=(),
        url="https://www.sec.gov/Archives/edgar/data/1/01/a.htm",
    )
    assert Edgar("a@b.c").attachments(filing) == [("8-K", "a.htm")]
    assert [url[url.rindex("/") + 1 :] for url in asked] == [
        "0-1-index-headers.html",
        "0-1.txt",
    ]
    statuses[".txt"] = status
    with pytest.raises(requests.HTTPError, match=str(status)):
        Edgar("a@b.c").attachments(filing)
