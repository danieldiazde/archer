"""Paying for calls, talking to the provider and noticing a changed model."""

import random
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import numpy as np
import pytest
from test_reader import BODY, GOOD, NOW, RELEASE, SPEC, Fake, reply

from archer.reader import drift
from archer.reader.calls import BudgetReached, Calls, NotCharged, Reply
from archer.reader.client import Anthropic
from archer.reader.earnings import QUESTIONS, SYSTEM, read
from archer.reader.models import HAIKU
from archer.reader.release import Release


def another(text):
    return Release(text=BODY + text, hidden=0, orders=False)


@pytest.fixture
def calls(tmp_path):
    return Calls(tmp_path / "calls.jsonl", monthly_usd=1.0, clock=lambda: NOW)


def test_refused_call_is_free_and_can_be_tried_again(calls):
    for _ in range(5):
        with pytest.raises(NotCharged):
            read(RELEASE, NOW, Fake(NotCharged("The provider answered 529.")), calls)
    assert calls.spent() == 0
    assert read(RELEASE, NOW, Fake(reply()), calls).checklist == 1.0


def test_unfinished_answer_is_not_used(calls):
    model = Fake(reply(), reply())
    model.finished = False
    with pytest.raises(ValueError, match="cut off or refused"):
        read(RELEASE, NOW, model, calls)


def test_spending_record_survives_a_restart(calls):
    read(RELEASE, NOW, Fake("not json", reply()), calls)
    with pytest.raises(KeyboardInterrupt):
        read(another("Other."), NOW, Fake(KeyboardInterrupt()), calls)
    again = Calls(calls.path, monthly_usd=1.0, clock=lambda: NOW)
    assert again.rows == calls.rows
    assert again.spent() == pytest.approx(calls.spent())
    assert read(RELEASE, NOW, Fake(), again).cost_usd == 0


def test_parallel_calls_share_one_limit(tmp_path):
    worst = SPEC.worst(SYSTEM + BODY) * 1.1
    calls = Calls(tmp_path / "p.jsonl", monthly_usd=worst * 3, clock=lambda: NOW)
    # No call finishes, and so returns money, before all eight have tried to start.
    gate = threading.Barrier(8, timeout=60)

    class Slow(Fake):
        def __call__(self, system, user):
            gate.wait()
            return super().__call__(system, user)

    model = Slow(*[reply()] * 8)

    def one(i):
        try:
            return read(another(f"Number {i}."), NOW, model, calls).cost_usd
        except BudgetReached:
            gate.wait()
            return None

    with ThreadPoolExecutor(8) as pool:
        costs = list(pool.map(one, range(8)))
    assert sum(x is not None for x in costs) == 3 == len(model.prompts)


class Answer:
    def __init__(self, status, **data):
        self.status_code, self.data = status, data

    def json(self):
        return self.data


def served(**changes):
    data = {
        "model": HAIKU.name,
        "stop_reason": "end_turn",
        "content": [
            {"type": "thinking", "thinking": "hm"},
            {"type": "text", "text": reply()},
        ],
        "usage": {"input_tokens": 9000, "output_tokens": 1500},
    }
    return Answer(200, **data | changes)


def client(*answers):
    sent, waits, queue = [], [], list(answers)

    def post(url, **request):
        sent.append((url, request))
        return queue.pop(0)

    return Anthropic(HAIKU, "secret-key", post=post, sleep=waits.append), sent, waits


def test_client_sends_the_described_settings(calls):
    model, sent, _ = client(served())
    got = read(RELEASE, NOW, model, calls)
    assert got.checklist == 1.0
    assert got.cost_usd == pytest.approx((9000 * 0.10 + 1500 * 0.50) / 1e6)
    url, request = sent[0]
    assert url.startswith("https://api.anthropic.com/")
    assert request["headers"]["anthropic-version"] == HAIKU.settings["api_version"]
    body = request["json"]
    assert body["model"] == HAIKU.name
    assert body["output_config"] == {"effort": HAIKU.settings["effort"]}
    assert not {"temperature", "tools"} & set(body)
    assert "secret-key" not in calls.path.read_text()


def test_client_waits_when_busy_and_stops_when_refused(calls):
    model, sent, waits = client(Answer(529), Answer(429), served())
    assert read(RELEASE, NOW, model, calls).checklist == 1.0
    assert waits == [5, 20] and len(sent) == 3
    model, sent, waits = client(Answer(401))
    with pytest.raises(NotCharged, match="401"):
        read(another("Other."), NOW, model, calls)
    assert waits == [] and len(sent) == 1
    cut, refused = served(stop_reason="max_tokens"), served(stop_reason="refusal")
    model, _, _ = client(cut, refused)
    with pytest.raises(ValueError, match="cut off or refused"):
        read(another("Other."), NOW, model, calls)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        Anthropic(HAIKU, " ")


def test_answer_in_a_code_block_is_accepted(calls):
    fenced = f"```json\n{reply()}\n```"
    assert read(RELEASE, NOW, Fake(fenced), calls).checklist == 1.0


class Moody:
    """Scores wander a little. A new mood moves all of them."""

    def __init__(self):
        self.spec, self.rng, self.mood = SPEC, random.Random(1), 0

    def __call__(self, system, user):
        scores = {k: self.rng.choice([0, 1]) + self.mood for k in QUESTIONS}
        body = {k: {"score": v, "quote": GOOD["quote"]} for k, v in scores.items()}
        return Reply(
            text=reply(**body),
            model=self.spec.name,
            finished=True,
            tokens_in=1000,
            tokens_out=200,
        )


def test_model_is_checked_once_a_quarter(tmp_path):
    now = [NOW]
    calls = Calls(tmp_path / "c.jsonl", monthly_usd=9.0, clock=lambda: now[0])
    model = Moody()

    def check():
        return drift.check(tmp_path, model, calls, clock=lambda: now[0])

    for i in range(12):
        drift.keep(tmp_path, another(f"Release {i}."), NOW)
        if i < 9:
            assert check() == {"waiting_for_releases": 9 - i}
    first = check()
    assert first["baseline"] and len(calls.rows) == 50
    now[0] = datetime(2027, 3, 31, 22, tzinfo=UTC)
    assert check() == {"already_checked": "2027Q1"} and len(calls.rows) == 50
    now[0] = datetime(2027, 4, 1, 22, tzinfo=UTC)
    steady = check()
    assert not steady["changed"] and steady["noise"] > 0.02 and len(calls.rows) == 60
    now[0], model.mood = datetime(2027, 7, 1, 22, tzinfo=UTC), 1
    moved = check()
    assert moved["changed"] and moved["average_change"] > 0.3
    # Reported once. A raised revision then starts a new series and a new baseline.
    assert check() == {"already_checked": "2027Q3"}
    model.spec = SPEC.model_copy(update={"revision": 2})
    assert check()["baseline"]


def test_model_check_waits_for_money_without_failing(tmp_path):
    calls = Calls(tmp_path / "c.jsonl", monthly_usd=0.0, clock=lambda: NOW)
    for i in range(10):
        drift.keep(tmp_path, another(f"Release {i}."), NOW)
    got = drift.check(tmp_path, Moody(), calls, clock=lambda: NOW)
    assert "limit" in got["postponed"]
    assert not (tmp_path / "checks.jsonl").exists()


def test_model_check_seldom_raises_a_false_alarm():
    rng = np.random.default_rng(7)
    alarms = 0
    for _ in range(2000):
        base = rng.normal(0.2, 0.1, (10, 5)).tolist()
        alarms += drift.compare(base, rng.normal(0.2, 0.1, 10).tolist())["changed"]
    assert alarms <= 12
