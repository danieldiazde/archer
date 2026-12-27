"""Half-price batches: the same question, the same money rules, safe to interrupt."""

import json
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
import requests
from test_reader import BODY, NOW, RELEASE, SPEC, Fake, reply

from archer.reader.batch import (
    BATCHES,
    AnthropicBatch,
    Listed,
    Uncertain,
    Unavailable,
    item,
)
from archer.reader.calls import BudgetReached, Calls, NotCharged
from archer.reader.client import Anthropic, headers
from archer.reader.client import reply as parsed
from archer.reader.earnings import SYSTEM, parse, prompt, read, score, series
from archer.reader.errand import HELD, Errand
from archer.reader.models import HAIKU, HAIKU_BATCH
from archer.reader.release import Release

# 9,000 tokens in at USD 0.05 and 1,500 out at USD 0.25, per million.
ONE = (9000 * 0.05 + 1500 * 0.25) / 1e6


def release(i):
    return Release(text=f"{BODY}Release number {i}.", hidden=0, orders=False)


def wanted(*numbers):
    return [(f"r{i}", SYSTEM, prompt(release(i), NOW, HAIKU_BATCH)) for i in numbers]


class Response:
    def __init__(self, status=200, data=None, content=b""):
        self.status_code, self.data, self.content = status, data, content

    def json(self):
        if self.data is None:
            raise ValueError("not JSON")
        return self.data


class Server:
    """Keeps batches in memory and can be told to misbehave."""

    def __init__(self):
        self.batches, self.posts, self.gets, self.headers = [], [], [], []
        self.slow = 0
        self.refuse = self.break_after = None
        self.outcome, self.model, self.stop = "succeeded", HAIKU.name, "end_turn"
        self.text, self.reverse, self.forget = reply(), False, 0
        self.expiring = 0
        # Release numbers: replies that cannot be read, and requests that the first
        # batch gives back unprocessed.
        self.garbled, self.lost, self.fetched = set(), set(), []
        self.now, self.created, self.short = [NOW], [], 0

    def post(self, url, *, json, headers, timeout, allow_redirects):
        assert url == BATCHES and not allow_redirects
        # The first number also limits the upload.
        assert timeout == (300, 600)
        self.posts.append(json)
        self.headers.append(headers)
        if self.refuse:
            return Response(self.refuse, {"error": "echo of the request"})
        self.batches.append(json["requests"])
        self.created.append(self.now[0])
        if self.break_after:
            raise self.break_after
        return Response(data={"id": f"msgbatch_{len(self.batches) - 1}"})

    def get(self, url, *, headers, timeout, allow_redirects):
        assert not allow_redirects
        self.gets.append(url)
        if url.startswith(f"{BATCHES}?"):
            return self._list()
        number = int(url.removeprefix(f"{BATCHES}/msgbatch_").split("/")[0])
        if url.endswith("/results"):
            return Response(content=self._lines(number))
        if self.slow:
            self.slow -= 1
            return Response(data={"processing_status": "in_progress"})
        done = {"processing_status": "ended", "results_url": f"{url}/results"}
        return Response(data=done | {"request_counts": self._counts(number)})

    def _counts(self, number):
        return {"succeeded": len(self.batches[number]) - self.forget, "errored": 0}

    def _list(self):
        rows = [
            {
                "id": f"msgbatch_{i}",
                "created_at": self.created[i].isoformat(),
                "request_counts": {"processing": len(batch), "succeeded": 0},
            }
            for i, batch in enumerate(self.batches)
        ]
        page = {"data": rows[::-1], "has_more": False, "last_id": None}
        return Response(data=page)

    def _lines(self, number):
        rows = []
        self.fetched.append(number)
        for sent in self.batches[number][self.forget + self.short :]:
            outcome = "expired" if number < self.expiring else self.outcome
            if number == 0 and release_number(sent) in self.lost:
                outcome = "expired"
            text = "no" if release_number(sent) in self.garbled else self.text
            result = {"type": outcome}
            if outcome == "succeeded":
                result["message"] = {
                    "model": self.model,
                    "stop_reason": self.stop,
                    "content": [{"type": "text", "text": text}],
                    "usage": {"input_tokens": 9000, "output_tokens": 1500},
                }
            elif outcome.startswith("errored"):
                kind = outcome.split(":")[1]
                error = {"type": kind, "message": "echo of the request"}
                result = {"type": "errored", "error": {"type": "error", "error": error}}
            rows.append({"custom_id": sent["custom_id"], "result": result})
        if self.reverse:
            rows.reverse()
        return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()

    def times_accepted(self):
        users = [r["params"]["messages"][0]["content"] for b in self.batches for r in b]
        return {u: users.count(u) for u in users}


def release_number(sent):
    """Which release a sent request holds. None for a made up one."""
    if "params" not in sent:
        return None
    text = sent["params"]["messages"][0]["content"]
    return int(text.split("Release number ")[1].split(".")[0])


def sent_numbers(server):
    return [[release_number(sent) for sent in batch] for batch in server.batches]


def adapter(server, waits=None):
    sleep = (waits if waits is not None else []).append
    return AnthropicBatch(
        HAIKU_BATCH, "secret-key", post=server.post, get=server.get, sleep=sleep
    )


def build(root, server, *, limit=1.0, save=lambda: None, **options):
    calls = Calls(root / "calls.jsonl", monthly_usd=limit, clock=lambda: server.now[0])
    errand = Errand(
        root,
        provider=adapter(server),
        calls=calls,
        check=parse,
        save=save,
        **options,
    )
    return errand, calls


def worst(i):
    return HAIKU_BATCH.worst(SYSTEM + wanted(i)[0][2])


def later(server, **delta):
    server.now[0] += timedelta(**delta)


def size(i):
    sample = item(HAIKU_BATCH, "c" * 20, SYSTEM, wanted(i)[0][2])
    return len(json.dumps(sample)) + 2


def test_batch_prices_are_half_and_the_series_is_the_same():
    assert HAIKU_BATCH.input_usd == 0.05 == HAIKU.input_usd / 2
    assert HAIKU_BATCH.output_usd == 0.25 == HAIKU.output_usd / 2
    assert HAIKU_BATCH.identity() == HAIKU.identity()
    assert series(HAIKU_BATCH) == series(HAIKU)


def test_batch_request_is_the_normal_request_wrapped(tmp_path):
    normal = {}

    def post(url, **request):
        normal.update(request)
        return Response(401)

    calls = Calls(tmp_path / "n.jsonl", monthly_usd=1.0, clock=lambda: NOW)
    with pytest.raises(NotCharged):
        read(release(1), NOW, Anthropic(HAIKU, "secret-key", post=post), calls)
    assert normal["allow_redirects"] is False
    server = Server()
    errand, _ = build(tmp_path / "b", server)
    errand.step(wanted(1))
    assert server.posts == [
        {"requests": [{"custom_id": "c0", "params": normal["json"]}]}
    ]
    assert server.headers == [normal["headers"]]


def test_errand_sends_waits_collects_and_charges_by_hand(tmp_path):
    server = Server()
    server.slow, server.reverse = 1, True
    errand, calls = build(tmp_path, server)
    got = errand.step(wanted(1, 2, 3))
    assert (got.state, got.sent) == ("sent", 3)
    assert calls.spent() == pytest.approx(worst(1) + worst(2) + worst(3))
    assert errand.step(wanted(1, 2, 3)).state == "waiting"
    assert len(server.posts) == 1 and errand.answers() == {}
    got = errand.step(wanted(1, 2, 3))
    assert (got.state, got.collected, got.problems) == ("done", 3, ())
    assert calls.spent() == pytest.approx(0.000825 * 3)
    assert errand.answers() == {f"r{i}": reply() for i in (1, 2, 3)}
    assert errand.refused() == {}
    again, _ = build(tmp_path, server)
    assert again.answers() == errand.answers()
    assert again.step(wanted(1, 2, 3)).state == "done" and len(server.posts) == 1
    assert "secret-key" not in errand.path.read_text() + calls.path.read_text()


def test_results_are_matched_by_id_not_by_order(tmp_path):
    server = Server()
    server.reverse = True
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1, 2))
    lines = server._lines

    def told_apart(number):
        rows = [json.loads(x) for x in lines(number).decode().split("\n") if x]
        for row in rows:
            block = row["result"]["message"]["content"][0]
            block["text"] = reply() + " " * int(row["custom_id"][1:])
        return "".join(json.dumps(r) + "\n" for r in rows).encode()

    server._lines = told_apart
    errand.step(wanted(1, 2))
    assert errand.answers() == {"r1": reply(), "r2": reply() + " "}


def test_both_paths_give_the_same_reading(tmp_path):
    server = Server()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    errand.step(wanted(1))
    batched = score(errand.answers()["r1"], release(1), HAIKU_BATCH, ONE)
    model = Fake(reply(), spec=HAIKU)
    other = Calls(tmp_path / "n.jsonl", monthly_usd=1.0, clock=lambda: NOW)
    normal = read(release(1), NOW, model, other)
    ignored = {"cost_usd", "model"}
    assert batched.model_dump(exclude=ignored) == normal.model_dump(exclude=ignored)
    # The nightly reader reuses the batch's reply and pays nothing.
    night = read(release(1), NOW, Fake(spec=HAIKU), calls)
    assert night.cost_usd == 0 and night.answers == batched.answers


def test_prompt_refuses_what_read_refuses():
    with pytest.raises(ValueError, match="too short"):
        prompt(Release(text="x" * 499, hidden=0, orders=False), NOW, SPEC)
    assert prompt(Release(text="x" * 500, hidden=0, orders=False), NOW, SPEC)
    with pytest.raises(ValueError, match="written for a model"):
        prompt(Release(text=BODY, hidden=0, orders=True), NOW, SPEC)
    with pytest.raises(ValueError, match="already know"):
        prompt(RELEASE, NOW.replace(year=2026, month=6, day=30), SPEC)


def test_equal_requests_are_asked_once_and_shared(tmp_path):
    server = Server()
    errand, calls = build(tmp_path, server)
    twice = wanted(1) + [("copy", SYSTEM, wanted(1)[0][2])]
    assert errand.step(twice).sent == 1
    errand.step(twice)
    assert errand.answers() == {"r1": reply(), "copy": reply()}
    # A name that turns up later shares the saved reply.
    assert errand.step([("late", SYSTEM, wanted(1)[0][2])]).state == "done"
    assert build(tmp_path, server)[0].answers()["late"] == reply()
    assert len(server.posts) == 1


@pytest.mark.parametrize(("spare", "sent"), [(0.0, 2), (-1e-12, 1)])
def test_limit_counts_reservations_at_their_worst(tmp_path, spare, sent):
    server = Server()
    limit = worst(1) + worst(2) + spare
    errand, calls = build(tmp_path, server, limit=limit)
    got = errand.step(wanted(1, 2, 3))
    assert (got.state, got.sent) == ("sent", sent)
    assert calls.spent() <= limit


def test_limit_reached_with_work_left(tmp_path):
    server = Server()
    errand, calls = build(tmp_path, server, limit=worst(1) / 2)
    assert errand.step(wanted(1)).state == "limit"
    assert server.posts == [] and calls.spent() == 0
    with pytest.raises(BudgetReached):
        calls.reserve(HAIKU_BATCH, SYSTEM, wanted(1)[0][2])


@pytest.mark.parametrize(("spare", "sent"), [(0, 2), (-1, 1)])
def test_a_batch_holds_only_so_many_bytes(tmp_path, spare, sent):
    server = Server()
    errand, _ = build(tmp_path, server, most_bytes=size(1) + size(2) + spare)
    assert errand.step(wanted(1, 2, 3)).sent == sent


def test_impossible_sizes_fail_loudly(tmp_path):
    with pytest.raises(ValueError, match="256 MB"):
        build(tmp_path, Server(), most_bytes=256_000_001)
    errand, calls = build(tmp_path, Server(), most_bytes=100)
    with pytest.raises(ValueError, match="larger than a whole batch"):
        errand.step(wanted(1))
    assert calls.spent() == 0


def test_a_batch_holds_only_so_many_requests(tmp_path, monkeypatch):
    monkeypatch.setattr("archer.reader.errand.MOST_REQUESTS", 2)
    errand, _ = build(tmp_path, Server())
    assert errand.step(wanted(1, 2, 3)).sent == 2


@pytest.mark.parametrize("status", [400, 401, 413, 429, 503, 529])
def test_refused_send_is_free_and_tried_again(tmp_path, status):
    server = Server()
    server.refuse = status
    errand, calls = build(tmp_path, server)
    for _ in range(3):
        got = errand.step(wanted(1))
        assert got.state == "problem" and str(status) in got.problems[0]
        assert "echo" not in got.problems[0]
    assert calls.spent() == 0 and len(server.posts) == 3
    server.refuse = None
    assert errand.step(wanted(1)).state == "sent"


@pytest.mark.parametrize(
    "broke",
    [
        requests.ReadTimeout("secret-key"),
        requests.ConnectionError("secret-key"),
        302,
        500,
        502,
        504,
    ],
)
def test_unsure_send_is_held_and_not_repeated(tmp_path, broke):
    server = Server()
    if isinstance(broke, int):
        server.refuse = broke
    else:
        server.break_after = broke
    errand, calls = build(tmp_path, server)
    got = errand.step(wanted(1))
    assert got.state == "problem" and HELD in got.problems[0]
    assert "secret-key" not in got.problems[0] + errand.path.read_text()
    server.refuse = server.break_after = None
    later(server, minutes=10, seconds=-1)
    for current in (errand, build(tmp_path, server)[0]):
        again = current.step(wanted(1))
        assert again.state == "problem" and HELD in again.problems[0]
        assert again.not_before == (NOW + timedelta(minutes=10)).isoformat()
        assert current.refused() == {"r1": HELD}
    assert len(server.posts) == 1 and server.gets == []
    assert calls.spent() == pytest.approx(worst(1))


def test_a_send_that_arrived_is_found_and_collected(tmp_path):
    server = Server()
    server.break_after = requests.ReadTimeout()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1, 2))
    server.break_after = None
    later(server, minutes=10)
    got = errand.step(wanted(1, 2))
    assert (got.state, got.collected) == ("done", 2)
    assert set(errand.answers()) == {"r1", "r2"} and len(server.posts) == 1
    assert calls.spent() == pytest.approx(2 * ONE)


def test_a_slow_send_that_breaks_off_is_still_paid_once(tmp_path):
    server = Server()
    real = server.post

    def slow(url, **request):
        real(url, **request)
        # The provider lists the batch two minutes after our wait of 11 ends.
        later(server, minutes=11)
        server.created[-1] = server.now[0]
        raise requests.ReadTimeout

    server.post = slow
    errand, calls = build(tmp_path, server)
    found = errand.provider.recent
    errand.step(wanted(1, 2))
    errand.provider._post = real
    seen = server.now[0] + timedelta(minutes=2)
    errand.provider.recent = lambda: found() if server.now[0] >= seen else []
    for _ in range(30):
        later(server, minutes=1)
        if errand.step(wanted(1, 2)).state == "done":
            break
    assert set(errand.answers()) == {"r1", "r2"}
    assert set(server.times_accepted().values()) == {1}
    assert calls.spent() == pytest.approx(2 * ONE)


def test_a_send_that_never_arrived_is_released_and_sent(tmp_path):
    server = Server()
    server.refuse = 504
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    server.refuse = None
    later(server, minutes=10)
    got = errand.step(wanted(1))
    assert (got.state, got.sent) == ("sent", 1)
    assert calls.spent() == pytest.approx(worst(1))
    assert calls.rows[0]["usd"] == 0


def listed(*batches):
    return lambda: [Listed(*b) for b in batches]


def unsure(tmp_path):
    server = Server()
    server.refuse = 504
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    server.refuse = None
    later(server, minutes=10)
    return server, errand, calls


@pytest.mark.parametrize(
    ("minutes", "count_", "ours"),
    [
        (-5, 1, True),
        (60, 1, True),
        (-5.01, 1, False),
        (60.01, 1, False),
        (0, 2, False),
    ],
)
def test_only_a_batch_that_fits_is_taken_over(tmp_path, minutes, count_, ours):
    server, errand, _ = unsure(tmp_path)
    when = NOW + timedelta(minutes=minutes)
    errand.provider.recent = listed(("msgbatch_9", when, count_))
    errand.provider.collect = lambda batch: None
    errand.step(wanted(1))
    # Ours is waited for. Otherwise the send never arrived and goes out again.
    assert len(server.posts) == (1 if ours else 2)


def test_two_possible_batches_need_a_person(tmp_path):
    server, errand, _ = unsure(tmp_path)
    errand.provider.recent = listed(("a", NOW, 1), ("b", NOW, 1))
    got = errand.step(wanted(1))
    assert got.state == "problem" and "a, b" in got.problems[0]
    assert len(server.posts) == 1 and errand.refused() == {"r1": HELD}
    server.batches.append([{"custom_id": "c0"}])
    errand.adopt(0, "msgbatch_0")
    assert errand.step(wanted(1)).collected == 1
    assert errand.answers() == {"r1": reply()}
    with pytest.raises(ValueError, match="uncertain"):
        errand.adopt(0, "msgbatch_0")


def test_an_unreadable_list_releases_nothing(tmp_path):
    server, errand, calls = unsure(tmp_path)

    def down():
        raise Unavailable("No list.")

    errand.provider.recent = down
    got = errand.step(wanted(1))
    assert got.state == "problem" and "No list." in got.problems
    assert len(server.posts) == 1 and calls.spent() == pytest.approx(worst(1))


def test_a_wrong_take_over_is_undone(tmp_path):
    server, errand, calls = unsure(tmp_path)
    server.batches.append([{"custom_id": "c77"}])
    server.created.append(NOW)
    got = errand.step(wanted(1))
    assert got.state == "problem" and "belongs to others" in " ".join(got.problems)
    assert calls.spent() == pytest.approx(worst(1)) and errand.answers() == {}
    assert errand.refused() == {"r1": HELD}
    # The same batch is never taken again, also after a restart.
    errand, calls = build(tmp_path, server)
    got = errand.step(wanted(1))
    assert (got.state, got.sent) == ("sent", 1)
    errand.step(wanted(1))
    assert errand.answers() == {"r1": reply()} and calls.spent() == pytest.approx(ONE)


def test_a_mistyped_batch_can_be_corrected(tmp_path):
    server, errand, calls = unsure(tmp_path)
    server.batches.append([{"custom_id": "c0"}])
    errand.adopt(0, "msgbatch_7")
    errand.adopt(0, "msgbatch_0")
    assert errand.step(wanted(1)).collected == 1
    assert errand.answers() == {"r1": reply()} and len(server.posts) == 1


def test_a_person_can_free_an_unsure_batch(tmp_path):
    server, errand, calls = unsure(tmp_path)
    errand.send_again(0)
    with pytest.raises(ValueError, match="uncertain"):
        errand.send_again(0)
    assert errand.step(wanted(1)).state == "sent"
    errand.step(wanted(1))
    assert errand.answers() == {"r1": reply()}
    # The unsure send stays counted, next to the real one.
    assert calls.spent() == pytest.approx(worst(1) + ONE)


def posting_to(url):
    session = requests.Session()
    session.trust_env = False
    return lambda _, **request: session.post(url, **request)


@pytest.mark.parametrize("url", ["http://127.0.0.1:1/", "http://nobody.invalid/"])
def test_a_request_that_never_left_is_free_on_both_paths(tmp_path, url):
    post = posting_to(url)
    with pytest.raises(NotCharged):
        AnthropicBatch(HAIKU_BATCH, "k", post=post).submit([("c0", "s", "u")])
    calls = Calls(tmp_path / "n.jsonl", monthly_usd=1.0, clock=lambda: NOW)
    for _ in range(3):
        with pytest.raises(NotCharged):
            read(release(1), NOW, Anthropic(HAIKU, "k", post=post), calls)
    assert calls.spent() == 0


def test_a_header_that_cannot_be_built_is_free_and_silent():
    def post(url, **request):
        raise requests.exceptions.InvalidHeader("secret-key")

    with pytest.raises(NotCharged) as caught:
        AnthropicBatch(HAIKU_BATCH, "k", post=post).submit([("c0", "s", "u")])
    assert "secret-key" not in str(caught.value)
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("key", ["secret\nkey", "secret\rkey", "secret\u00e9", " "])
def test_a_malformed_key_is_refused_without_showing_it(key):
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY") as caught:
        headers(HAIKU, key)
    assert "secret" not in str(caught.value)
    assert headers(HAIKU, " secret-key\n")["x-api-key"] == "secret-key"


def test_connection_that_never_opened_is_free():
    def post(url, **request):
        raise requests.ConnectTimeout()

    with pytest.raises(NotCharged):
        AnthropicBatch(HAIKU_BATCH, "k", post=post).submit([("c0", "s", "u")])


@pytest.mark.parametrize("data", [None, {}, {"id": ""}, {"id": 3}, []])
def test_accepted_without_an_id_is_unsure(data):
    provider = AnthropicBatch(
        HAIKU_BATCH, "k", post=lambda url, **r: Response(200, data)
    )
    with pytest.raises(Uncertain):
        provider.submit([("c0", "s", "u")])


@pytest.mark.parametrize("outcome", ["expired", "canceled", "errored:api_error"])
def test_unprocessed_request_is_free_and_sent_again(tmp_path, outcome):
    server = Server()
    server.outcome = outcome
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    for _ in range(3):
        got = errand.step(wanted(1))
        assert got.state == "sent" and "echo" not in " ".join(got.problems)
    server.outcome = "succeeded"
    errand.step(wanted(1))
    assert errand.answers() == {"r1": reply()}
    assert calls.spent() == pytest.approx(ONE)


@pytest.mark.parametrize(
    "outcome", ["expired", "errored:billing_error", "errored:not_found_error"]
)
def test_free_failures_stop_after_three_retries(tmp_path, outcome):
    server = Server()
    server.outcome = outcome
    errand, calls = build(tmp_path, server)
    for _ in range(4):
        assert errand.step(wanted(1)).state == "sent"
    for current in (errand, build(tmp_path, server)[0]):
        got = current.step(wanted(1))
        assert got.state == "problem" and "failed too often" in got.problems[-1]
        assert "r1" in current.refused()
    assert len(server.posts) == 4 and calls.spent() == 0
    server.outcome = "succeeded"
    build(tmp_path, server)[0].try_again()
    errand = build(tmp_path, server)[0]
    assert errand.step(wanted(1)).state == "sent"
    errand.step(wanted(1))
    assert errand.answers() == {"r1": reply()}


def test_refused_sends_do_not_use_up_retries(tmp_path):
    server = Server()
    server.refuse = 529
    errand, _ = build(tmp_path, server)
    for _ in range(6):
        errand.step(wanted(1))
    server.refuse = None
    assert errand.step(wanted(1)).state == "sent"


def test_invalid_request_is_refused_after_two_batches(tmp_path):
    server = Server()
    server.outcome = "errored:invalid_request_error"
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    got = errand.step(wanted(1))
    assert got.state == "sent" and errand.refused() == {}
    assert errand.step(wanted(1)).state == "done"
    reason = {"r1": "errored: invalid_request_error"}
    assert errand.refused() == reason == build(tmp_path, server)[0].refused()
    assert calls.spent() == 0 and len(server.posts) == 2


def test_requests_refused_by_a_spending_limit_can_be_reopened(tmp_path):
    server = Server()
    server.outcome = "errored:invalid_request_error"
    errand, calls = build(tmp_path, server)
    for _ in range(3):
        errand.step(wanted(1, 2))
    assert set(errand.refused()) == {"r1", "r2"}
    # A person raises the limit at the provider.
    server.outcome = "succeeded"
    errand.try_again()
    errand = build(tmp_path, server)[0]
    assert errand.refused() == {} and errand.step(wanted(1, 2)).sent == 2
    errand.step(wanted(1, 2))
    assert set(errand.answers()) == {"r1", "r2"}


@pytest.mark.parametrize(
    ("change", "problem", "cost"),
    [
        ({"model": "other-model"}, "Another model answered", ONE),
        ({"stop": "max_tokens"}, "cut off or refused", ONE),
        ({"text": "not json"}, "JSONDecodeError", ONE),
        ({"forget": 1}, "No answer came back", None),
        ({"outcome": "something new"}, "No answer came back", None),
    ],
)
def test_charged_but_unusable_is_tried_twice(tmp_path, change, problem, cost):
    server = Server()
    vars(server).update(change)
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    got = errand.step(wanted(1))
    assert got.state == "sent" and problem in got.problems[0]
    got = errand.step(wanted(1))
    assert got.state == "done"
    assert problem in errand.refused()["r1"]
    assert errand.answers() == {} and len(server.posts) == 2
    assert calls.spent() == pytest.approx(2 * (cost or worst(1)))


def refusing(errand):
    """The errand as it was when a bare null could not be read."""

    def strict(raw):
        if None in json.loads(raw).values():
            raise ValueError("Input should be an object")
        return parse(raw)

    errand.check = strict
    return errand


def test_replies_that_an_older_check_refused_are_read_again(tmp_path):
    server = Server()
    first, second = reply(debt=None), reply(cash=None)
    server.text = first
    errand, calls = build(tmp_path, server)
    refusing(errand).step(wanted(1, 2))
    errand.step(wanted(1, 2))
    server.text = second
    assert errand.step(wanted(1, 2)).state == "done"
    assert errand.answers() == {} and set(errand.refused()) == {"r1", "r2"}

    saved = []
    errand, calls = build(tmp_path, server, save=lambda: saved.append(1))
    got = errand.step(wanted(1, 2))
    assert (got.state, got.sent, got.problems) == ("done", 0, ())
    # The first reply of a request counts. Nothing is asked or paid again.
    assert errand.answers() == {"r1": first, "r2": first} and errand.refused() == {}
    assert len(server.posts) == 2 and calls.spent() == pytest.approx(4 * ONE)
    assert saved == [1]

    # The file only grows, and once is enough.
    content = (tmp_path / "calls.jsonl").read_text()
    assert content.count("Input should be an object") == 4
    errand, calls = build(tmp_path, server)
    assert errand.answers() == {"r1": first, "r2": first}
    assert calls.spent() == pytest.approx(4 * ONE)
    errand.step(wanted(1, 2))
    assert (tmp_path / "calls.jsonl").read_text() == content


@pytest.mark.parametrize("change", [{"model": "other-model"}, {"stop": "max_tokens"}])
def test_a_reply_of_another_model_or_cut_off_stays_refused(tmp_path, change):
    server = Server()
    vars(server).update(change)
    errand, _ = build(tmp_path, server)
    for _ in range(3):
        errand.step(wanted(1))
    assert set(errand.refused()) == {"r1"}
    errand, calls = build(tmp_path, server)
    assert parse(server.text) and errand.step(wanted(1)).state == "done"
    assert calls.read_again(parse) == 0
    assert errand.answers() == {} and set(errand.refused()) == {"r1"}


def test_forgetting_one_request_leaves_the_others(tmp_path):
    server = Server()
    server.forget = 1
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1, 2))
    errand.step(wanted(1, 2))
    assert errand.answers() == {"r2": reply()}
    assert calls.spent() == pytest.approx(ONE + 2 * worst(1))


def test_open_batch_needs_the_same_model_description(tmp_path):
    server = Server()
    build(tmp_path, server)[0].step(wanted(1))
    errand, _ = build(tmp_path, server)
    errand.provider.spec = HAIKU_BATCH.model_copy(update={"revision": 2})
    with pytest.raises(ValueError, match="another model description"):
        errand.step(wanted(1))


class Killed(BaseException):
    pass


class Remote:
    """What survives a machine: only what was saved."""

    def __init__(self):
        self.files = {}

    def save_from(self, root):
        def save():
            self.files = {
                name: (root / name).read_bytes()
                for name in ("calls.jsonl", "batches.jsonl")
                if (root / name).is_file()
            }

        return save

    def fresh(self, root):
        root.mkdir(parents=True)
        for name, content in self.files.items():
            (root / name).write_bytes(content)
        return root


def interrupted(monkeypatch, root, server, remote, at, limit, most_bytes):
    """Stop the run before or after a write, a request or a save."""
    points = count()

    def around(real):
        def wrapped(*args, **kwargs):
            if next(points) == at:
                raise Killed
            result = real(*args, **kwargs)
            if next(points) == at:
                raise Killed
            return result

        return wrapped

    with monkeypatch.context() as patch:
        patch.setattr(Calls, "_write", around(Calls._write))
        patch.setattr(Errand, "_write", around(Errand._write))
        patch.setattr(server, "post", around(server.post))
        patch.setattr(server, "get", around(server.get))
        try:
            errand, _ = build(
                root,
                server,
                limit=limit,
                most_bytes=most_bytes,
                save=around(remote.save_from(root)),
            )
            finish(errand, server)
        except Killed:
            return True
    return False


def finish(errand, server):
    for _ in range(12):
        state = errand.step(wanted(1, 2, 3)).state
        later(server, minutes=11)
        if state == "done":
            return
    raise AssertionError("The errand never finished.")


def look_first(server, first):
    """Fail if a third request goes out before the first two have their replies."""
    post = server.post

    def watched(url, **request):
        if 3 in [release_number(sent) for sent in request["json"]["requests"]]:
            read = {
                release_number(sent)
                for number in server.fetched
                if number >= server.expiring
                for sent in server.batches[number]
            }
            assert len(read) >= first, "Sent before the first replies were there."
        return post(url, **request)

    server.post = watched


# With room for all three in one batch, only the rule about the first replies holds
# the third back.
@pytest.mark.parametrize(("first", "room"), [(25, 2), (2, 3)])
@pytest.mark.parametrize("expiring", [0, 1])
def test_stopping_anywhere_never_pays_twice(
    tmp_path, monkeypatch, expiring, first, room
):
    monkeypatch.setattr("archer.reader.errand.FIRST", first)
    limit = sum(worst(i) for i in (1, 2, 3)) * 1.5
    most_bytes = size(1) * room
    for at in count():
        root, server, remote = tmp_path / str(at), Server(), Remote()
        server.expiring, server.slow = expiring, 1
        if first == 2:
            look_first(server, first)
        if not interrupted(monkeypatch, root, server, remote, at, limit, most_bytes):
            break
        # A new machine has only what was saved.
        root = remote.fresh(tmp_path / f"{at}-fresh")
        errand, calls = build(
            root,
            server,
            limit=limit,
            most_bytes=most_bytes,
            save=remote.save_from(root),
        )
        finish(errand, server)
        assert set(errand.answers()) == {"r1", "r2", "r3"}, at
        # Expired requests may be sent again. Nothing else ever is.
        answered = [
            r["params"]["messages"][0]["content"]
            for batch in server.batches[expiring:]
            for r in batch
        ]
        assert len(answered) == len(set(answered)), at
        assert len(answered) * ONE - 1e-12 <= calls.spent() <= limit, at
    assert at >= 50


def test_money_set_aside_for_nothing_is_freed(tmp_path, monkeypatch):
    server = Server()
    limit = (worst(1) + worst(2)) * 1.1
    errand, calls = build(tmp_path, server, limit=limit)

    def stop(self, row):
        # Both requests are reserved, and the note of the send is not written yet.
        if row["event"] == "sending":
            raise Killed
        Errand.real(self, row)

    monkeypatch.setattr(Errand, "real", Errand._write, raising=False)
    with monkeypatch.context() as patch:
        patch.setattr(Errand, "_write", stop)
        with pytest.raises(Killed):
            errand.step(wanted(1, 2))
    assert calls.spent() == pytest.approx(worst(1) + worst(2))
    errand, calls = build(tmp_path, server, limit=limit)
    assert errand.step(wanted(1, 2)).sent == 2
    errand.step(wanted(1, 2))
    assert calls.spent() == pytest.approx(2 * ONE)


def test_nothing_is_sent_if_the_first_save_fails(tmp_path):
    def broken():
        raise RuntimeError("push failed with secret-key")

    server = Server()
    errand, calls = build(tmp_path, server, save=broken)
    got = errand.step(wanted(1))
    assert got.state == "problem" and "could not be saved" in got.problems[0]
    assert "secret-key" not in got.problems[0]
    assert server.posts == [] and calls.spent() == 0


def test_state_is_saved_before_the_send_and_after_each_change(tmp_path):
    server, remote, seen = Server(), Remote(), []
    real = remote.save_from(tmp_path)

    def save():
        real()
        text = remote.files["batches.jsonl"].decode()
        events = [json.loads(x)["event"] for x in text.splitlines()]
        seen.append((len(server.posts), events[-1]))

    errand, _ = build(tmp_path, server, save=save)
    errand.step(wanted(1))
    errand.step(wanted(1))
    assert seen == [(0, "sending"), (1, "sent"), (1, "collected")]


def test_stop_between_send_and_id_is_healed(tmp_path):
    server = Server()
    server.break_after = Killed()
    errand, _ = build(tmp_path, server)
    with pytest.raises(Killed):
        errand.step(wanted(1))
    server.break_after = None
    errand, calls = build(tmp_path, server)
    got = errand.step(wanted(1, 2))
    assert (got.state, got.sent) == ("problem", 1) and HELD in got.problems[0]
    assert errand.refused() == {"r1": HELD}
    later(server, minutes=10)
    for _ in range(3):
        errand.step(wanted(1, 2))
    assert set(errand.answers()) == {"r1", "r2"}
    assert set(server.times_accepted().values()) == {1}
    assert calls.spent() == pytest.approx(2 * ONE)


def test_fetching_waits_when_busy_and_gives_up_when_refused():
    waits, answers = [], [Response(529), Response(429)]

    def get(url, **request):
        if answers:
            return answers.pop(0)
        return Response(data={"processing_status": "canceling"})

    provider = AnthropicBatch(HAIKU_BATCH, "k", get=get, sleep=waits.append)
    assert provider.collect("x") is None and waits == [5, 20]
    for response, expected in ((Response(401), []), (Response(503), [5, 20, 60])):
        waits.clear()
        answers[:] = [response] * 4
        with pytest.raises(Unavailable, match=str(response.status_code)):
            provider.collect("x")
        assert waits == expected


@pytest.mark.parametrize(
    "status",
    [
        {"processing_status": "paused"},
        {"processing_status": "ended", "results_url": None},
        {
            "processing_status": "ended",
            "results_url": "https://evil.example/r",
            "request_counts": {"succeeded": 1},
        },
        {},
    ],
)
def test_strange_status_is_not_trusted(status):
    asked = []

    def get(url, **request):
        asked.append(url)
        return Response(data=status)

    with pytest.raises(Unavailable):
        AnthropicBatch(HAIKU_BATCH, "k", get=get).collect("x")
    assert asked == [f"{BATCHES}/x"]


def test_deleted_answers_count_as_charged(tmp_path):
    server = Server()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    gone = {
        "processing_status": "ended",
        "results_url": f"{BATCHES}/x/results",
        "archived_at": "x",
    }
    asked = []

    def get(url, **request):
        asked.append(url)
        return Response(data=gone)

    errand.provider._get = get
    errand.step(wanted(1))
    assert calls.rows[0]["usd"] == pytest.approx(worst(1))
    assert calls.rows[0]["problem"] == "No answer came back."
    assert asked[0] == f"{BATCHES}/msgbatch_0" and f"{BATCHES}/x/results" not in asked


def test_failed_fetch_changes_nothing(tmp_path):
    server = Server()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    real = server.get

    def cut(url, **request):
        if url.endswith("/results"):
            return Response(content=real(url, **request).content[:-20])
        return real(url, **request)

    errand.provider._get = cut
    before = calls.path.read_text()
    got = errand.step(wanted(1))
    assert got.state == "problem" and calls.path.read_text() == before
    errand.provider._get = real
    assert errand.step(wanted(1)).state == "done"


def test_other_line_separators_stay_inside_an_answer(tmp_path):
    server = Server()
    server.text = reply(results={"score": 1, "quote": "Revenue\u2028grew"}).replace(
        "\\u2028", "\u2028"
    )
    assert "\u2028" in server.text
    errand, _ = build(tmp_path, server)
    errand.step(wanted(1))
    errand.step(wanted(1))
    assert errand.answers() == {"r1": server.text}


def test_stop_while_collecting_keeps_what_was_settled(tmp_path, monkeypatch):
    server = Server()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1, 2))
    real, writes = Calls._write, []

    def stop_at_second(self, row):
        if writes:
            raise Killed
        writes.append(row)
        real(self, row)

    with monkeypatch.context() as patch:
        patch.setattr(Calls, "_write", stop_at_second)
        with pytest.raises(Killed):
            errand.step(wanted(1, 2))
    # By the next run the provider has deleted the answers.
    errand, calls = build(tmp_path, server)
    errand.provider.collect = lambda batch: {}
    errand.step(wanted(1, 2))
    assert errand.answers() == {"r1": reply()}
    assert calls.rows[0]["usd"] == pytest.approx(ONE)
    assert calls.rows[1]["usd"] == pytest.approx(worst(2))


def test_a_name_with_new_text_is_asked_again(tmp_path):
    server = Server()
    errand, _ = build(tmp_path, server)
    errand.step(wanted(1))
    errand.step(wanted(1))
    revised = [("r1", SYSTEM, wanted(2)[0][2])]
    assert errand.step(revised).state == "sent"
    assert errand.answers() == {}
    errand.step(revised)
    assert build(tmp_path, server)[0].answers() == {"r1": reply()}


def test_a_held_release_answered_elsewhere_is_not_refused(tmp_path):
    server = Server()
    server.refuse = 504
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    read(release(1), NOW, Fake(reply(), spec=HAIKU), calls)
    assert errand.refused() == {} and errand.answers() == {"r1": reply()}


def month_end(**delta):
    return datetime(2027, 2, 1, tzinfo=UTC) - timedelta(**delta)


@pytest.mark.parametrize(
    ("now", "state"),
    [
        (month_end(hours=25, seconds=1), "sent"),
        (month_end(hours=25), "limit"),
        (month_end(seconds=1), "limit"),
    ],
)
def test_nothing_is_sent_at_the_end_of_a_month(tmp_path, now, state):
    server = Server()
    server.now[0] = now
    errand, _ = build(tmp_path, server)
    got = errand.step(wanted(1))
    assert got.state == state
    if state == "limit":
        assert got.not_before == "2027-02-01T00:00:00+00:00" and not server.posts


def test_an_unsure_send_is_looked_up_before_next_month(tmp_path):
    server = Server()
    server.refuse = 504
    errand, calls = build(tmp_path, server, limit=worst(1) * 1.5)
    errand.step(wanted(1))
    got = errand.step(wanted(1, 2))
    assert got.state == "problem"
    assert got.not_before == (NOW + timedelta(minutes=10)).isoformat()


def test_limit_says_when_to_come_back(tmp_path):
    errand, _ = build(tmp_path, Server(), limit=0.0)
    got = errand.step(wanted(1))
    assert (got.state, got.not_before) == ("limit", "2027-02-01T00:00:00+00:00")


def test_each_month_has_its_own_limit_and_keeps_its_money(tmp_path):
    now = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    limits = {"2026-12": worst(1) * 1.5, "2027-01": 0.0}
    calls = Calls(
        tmp_path / "c.jsonl", monthly_usd=limits.__getitem__, clock=lambda: now[0]
    )
    call = calls.reserve(HAIKU_BATCH, SYSTEM, wanted(1)[0][2])
    with pytest.raises(BudgetReached):
        calls.reserve(HAIKU_BATCH, SYSTEM, wanted(2)[0][2])
    now[0] = datetime(2027, 1, 1, tzinfo=UTC)
    with pytest.raises(BudgetReached):
        calls.reserve(HAIKU_BATCH, SYSTEM, wanted(2)[0][2])
    limits["2027-01"] = 1.0
    calls.reserve(HAIKU_BATCH, SYSTEM, wanted(2)[0][2])
    calls.settle(call, HAIKU_BATCH, None, parse, worst(1))
    again = Calls(calls.path, monthly_usd=1.0, clock=lambda: now[0])
    assert again.spent("2026-12") == pytest.approx(worst(1))
    assert again.spent() == pytest.approx(worst(2))


@pytest.mark.parametrize(("hours", "state"), [(29.999, "waiting"), (30, "problem")])
def test_a_batch_that_runs_too_long_is_a_problem(tmp_path, hours, state):
    server = Server()
    server.slow = 9
    errand, _ = build(tmp_path, server)
    errand.step(wanted(1))
    later(server, hours=hours)
    assert errand.step(wanted(1)).state == state


@pytest.mark.parametrize("fault", ["short", "twice", "no result", "broken"])
def test_a_doubtful_file_settles_nothing(tmp_path, fault):
    server = Server()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1, 2))
    lines = server._lines

    def spoiled(number):
        rows = lines(number).split(b"\n")[:-1]
        if fault == "short":
            rows = rows[:1]
        elif fault == "twice":
            rows.append(rows[0])
        elif fault == "no result":
            rows[1] = b'{"custom_id": "c1"}'
        else:
            rows[1] = rows[1][:-9]
        return b"\n".join(rows)

    server._lines = spoiled
    before = calls.path.read_text()
    got = errand.step(wanted(1, 2))
    assert got.state == "problem" and calls.path.read_text() == before
    server._lines = lines
    assert errand.step(wanted(1, 2)).collected == 2


@pytest.mark.parametrize(
    "message",
    [{}, {"content": "?"}, {"content": [], "model": HAIKU.name}, None],
)
def test_an_unreadable_paid_answer_counts_at_the_worst_cost(tmp_path, message):
    server = Server()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(1))
    row = {"custom_id": "c0", "result": {"type": "succeeded", "message": message}}
    server._lines = lambda number: json.dumps(row).encode()
    errand.step(wanted(1))
    assert calls.rows[0]["usd"] == pytest.approx(worst(1))


def test_cached_tokens_are_counted_at_full_price():
    usage = {
        "input_tokens": 10,
        "output_tokens": 1,
        "cache_creation_input_tokens": 200,
        "cache_read_input_tokens": 3000,
    }
    message = {"content": [], "model": "m", "stop_reason": "end_turn", "usage": usage}
    assert parsed(message).tokens_in == 3210
    usage["cache_read_input_tokens"] = None
    assert parsed(message).tokens_in == 210


def test_size_is_counted_as_it_is_sent(tmp_path):
    server = Server()
    texts = [(f"r{i}", SYSTEM, f"{i}" + "\u00e9" * 5000) for i in range(3)]
    sizes = [
        len(json.dumps(item(HAIKU_BATCH, "c" * 20, SYSTEM, user))) + 2
        for _, _, user in texts
    ]
    # Unescaped, all three would fit in the room that two need.
    errand, _ = build(tmp_path, server, most_bytes=sizes[0] + sizes[1])
    assert errand.step(texts).sent == 2
    assert len(json.dumps(server.posts[0]["requests"])) <= errand.most_bytes


def test_the_list_is_read_to_its_end():
    row = {"id": "a", "created_at": "2027-01-28T22:00:00.5Z"}
    row |= {"request_counts": {"processing": 2, "succeeded": 1}}
    pages = [
        {"data": [row], "has_more": True, "last_id": "a"},
        {"data": [row | {"id": "b"}], "has_more": False, "last_id": "b"},
    ]
    urls = []

    def get(url, **request):
        urls.append(url)
        return Response(data=pages.pop(0))

    found = AnthropicBatch(HAIKU_BATCH, "k", get=get).recent()
    assert [(x.id, x.requests) for x in found] == [("a", 3), ("b", 3)]
    assert urls == [f"{BATCHES}?limit=100", f"{BATCHES}?limit=100&after_id=a"]


@pytest.mark.parametrize(
    "page",
    [
        {},
        {"data": [{"id": "a"}], "has_more": False},
        None,
        {"data": []},
        {
            "data": [
                {"id": "a", "created_at": "2027-01-28T22:00:00", "request_counts": {}}
            ],
            "has_more": False,
        },
    ],
)
def test_a_strange_list_is_not_trusted(page):
    provider = AnthropicBatch(HAIKU_BATCH, "k", get=lambda u, **r: Response(data=page))
    with pytest.raises(Unavailable):
        provider.recent()


@pytest.mark.parametrize("arrived", [0, 1])
def test_two_unsure_sends_of_one_size_never_pay_twice(tmp_path, arrived):
    server = Server()
    errand, calls = build(tmp_path, server)
    for i in (1, 2):
        server.refuse = None if i - 1 == arrived else 504
        server.break_after = requests.ReadTimeout() if i - 1 == arrived else None
        errand.step(wanted(1, 2)[:i] if i == 1 else wanted(1, 2))
    server.refuse = server.break_after = None
    later(server, minutes=10)
    for _ in range(5):
        errand.step(wanted(1, 2))
    assert set(errand.answers()) == {"r1", "r2"}
    assert set(server.times_accepted().values()) == {1}
    assert calls.spent() == pytest.approx(2 * ONE)


def stopped(readable, requests):
    return (
        f"Only {readable} of {requests} requests have a readable reply. "
        "Nothing more is sent until the cause is repaired."
    )


def test_the_first_batch_holds_25_in_the_order_asked(tmp_path):
    server = Server()
    errand, calls = build(tmp_path, server)
    asked = wanted(*range(59, -1, -1))
    assert errand.step(asked).sent == 25
    got = errand.step(asked)
    assert (got.state, got.collected, got.sent) == ("sent", 25, 35)
    assert errand.step(asked).state == "done"
    assert sent_numbers(server) == [list(range(59, 34, -1)), list(range(34, -1, -1))]
    assert set(server.times_accepted().values()) == {1}
    assert calls.spent() == pytest.approx(60 * ONE)


@pytest.mark.parametrize(("bad", "goes_on"), [(3, False), (2, True)])
def test_nine_in_ten_of_the_first_replies_must_be_readable(tmp_path, bad, goes_on):
    server = Server()
    server.garbled = set(range(bad))
    errand, calls = build(tmp_path, server)
    errand.step(wanted(*range(40)))
    if goes_on:
        # 23 of 25 is 92%. The two get their second try.
        assert errand.step(wanted(*range(40))).sent == 17
        return
    # 22 of 25 is 88%.
    for current in (errand, errand, build(tmp_path, server)[0]):
        got = current.step(wanted(*range(40)))
        assert (got.state, got.sent, got.not_before) == ("problem", 0, None)
        assert got.problems[0] == stopped(22, 25)
    assert len(server.posts) == 1 and len(calls.rows) == 25
    assert build(tmp_path, server)[1].spent() == pytest.approx(25 * ONE)


@pytest.mark.parametrize(("bad", "sent"), [(1, 6), (2, 0)])
def test_exactly_nine_in_ten_is_enough(tmp_path, monkeypatch, bad, sent):
    monkeypatch.setattr("archer.reader.errand.FIRST", 10)
    server = Server()
    server.garbled = set(range(bad))
    errand, _ = build(tmp_path, server)
    errand.step(wanted(*range(15)))
    assert errand.step(wanted(*range(15))).sent == sent


def test_a_repaired_check_lets_the_errand_go_on_by_itself(tmp_path):
    server = Server()
    server.text = reply(debt=None)
    errand, _ = build(tmp_path, server)
    refusing(errand)
    errand.step(wanted(*range(40)))
    assert errand.step(wanted(*range(40))).problems[0] == stopped(0, 25)
    errand, calls = build(tmp_path, server)
    got = errand.step(wanted(*range(40)))
    assert (got.state, got.sent, got.problems) == ("sent", 15, ())
    assert errand.step(wanted(*range(40))).state == "done"
    assert len(errand.answers()) == 40
    assert set(server.times_accepted().values()) == {1}
    assert calls.spent() == pytest.approx(40 * ONE)


def test_one_readable_reply_is_enough_for_a_request(tmp_path, monkeypatch):
    monkeypatch.setattr("archer.reader.errand.FIRST", 2)
    server = Server()
    server.text = reply(debt=None)
    errand, _ = build(tmp_path, server)
    refusing(errand).step(wanted(1, 2))
    # The first replies are collected, and no second try goes out.
    assert errand.step(wanted(1, 2)).problems[0] == stopped(0, 2)
    server.garbled = {1, 2}
    # A second try that was paid before this rule existed. One goes out per step.
    monkeypatch.setattr("archer.reader.errand.FIRST", 3)
    for _ in range(3):
        errand.step(wanted(1, 2))
    monkeypatch.setattr("archer.reader.errand.FIRST", 2)
    errand, calls = build(tmp_path, server)
    assert [r["problem"] is None for r in calls.rows] == [False] * 4
    assert errand.step(wanted(1, 2, 3)).sent == 1
    assert [r["problem"] is None for r in calls.rows[:4]] == [True, True, False, False]


def test_requests_that_came_back_unprocessed_do_not_count(tmp_path):
    server = Server()
    server.lost = set(range(10))
    errand, calls = build(tmp_path, server)
    for _ in range(4):
        got = errand.step(wanted(*range(60)))
    assert got.state == "done"
    first, second, third = sent_numbers(server)
    assert first == list(range(25))
    assert second == list(range(10)) and third == list(range(25, 60))
    assert calls.spent() == pytest.approx(60 * ONE)


def test_a_provider_that_never_answers_stops_the_errand(tmp_path):
    server = Server()
    server.expiring = 100
    errand, calls = build(tmp_path, server)
    for _ in range(8):
        got = errand.step(wanted(*range(60)))
        # One reading of the files must say the same as the errand that wrote them.
        errand, calls = build(tmp_path, server)
    assert (got.state, got.sent, got.problems[0]) == ("problem", 0, stopped(0, 25))
    assert sent_numbers(server) == [list(range(25))] * 4 and calls.spent() == 0
    # A person has found the cause, and the first batch is small again.
    server.expiring = 0
    errand.try_again()
    assert errand.step(wanted(*range(60))).sent == 25
    assert errand.step(wanted(*range(60))).sent == 35


def test_answers_that_get_lost_stop_the_errand(tmp_path):
    server = Server()
    server.forget = 25
    errand, calls = build(tmp_path, server)
    for _ in range(6):
        got = errand.step(wanted(*range(100)))
    assert (got.state, got.sent, got.problems[0]) == ("problem", 0, stopped(0, 25))
    # Each request gets two tries, because a lost one may have been paid for.
    first, second, third = sent_numbers(server)
    assert first == second == list(range(25)) and third == list(range(25, 50))


def test_a_finished_errand_is_done_whatever_the_share(tmp_path, monkeypatch):
    # The study has a rule of its own for how many releases need a score.
    server = Server()
    server.garbled = set(range(4))
    errand, _ = build(tmp_path, server)
    asked = wanted(*range(30))
    with monkeypatch.context() as patch:
        patch.setattr("archer.reader.errand.READABLE", 0.0)
        for _ in range(3):
            errand.step(asked)
    assert errand.step(asked).state == "done"
    assert len(errand.answers()) == 26 and len(errand.refused()) == 4
    assert errand.step([*asked, *wanted(99)]).problems[0] == stopped(26, 30)


def test_below_25_wanted_a_bad_reply_still_gets_its_second_try(tmp_path):
    server = Server()
    server.garbled = {3}
    errand, calls = build(tmp_path, server)
    assert errand.step(wanted(*range(10))).sent == 10
    assert errand.step(wanted(*range(10))).sent == 1
    assert errand.step(wanted(*range(10))).state == "done"
    assert set(errand.refused()) == {"r3"} and len(errand.answers()) == 9
    assert calls.spent() == pytest.approx(11 * ONE)


def test_a_later_batch_of_unreadable_replies_is_not_repeated(tmp_path):
    server = Server()
    server.garbled = set(range(25, 60))
    errand, calls = build(tmp_path, server)
    errand.step(wanted(*range(60)))
    assert errand.step(wanted(*range(60))).sent == 35
    for _ in range(3):
        got = errand.step(wanted(*range(60)))
        assert (got.state, got.problems[0]) == ("problem", stopped(25, 60))
    assert len(server.posts) == 2 and calls.spent() == pytest.approx(60 * ONE)


def test_a_held_first_batch_lets_nothing_else_out(tmp_path):
    server = Server()
    server.break_after = requests.ReadTimeout()
    errand, calls = build(tmp_path, server)
    errand.step(wanted(*range(60)))
    server.break_after = None
    # Nobody knows yet whether the 25 arrived.
    got = errand.step(wanted(*range(60)))
    assert (got.state, got.sent) == ("problem", 0) and HELD in got.problems[0]
    assert got.not_before == (NOW + timedelta(minutes=10)).isoformat()
    assert len(server.posts) == 1 and len(calls.rows) == 25
    later(server, minutes=10)
    got = errand.step(wanted(*range(60)))
    assert (got.collected, got.sent) == (25, 35)


def test_held_requests_take_only_their_own_places(tmp_path):
    server = Server()
    server.break_after = requests.ReadTimeout()
    errand, _ = build(tmp_path, server)
    errand.step(wanted(*range(10)))
    server.break_after = None
    assert errand.step(wanted(*range(60))).sent == 15


@pytest.mark.parametrize("garbled", [set(), set(range(30))])
def test_replies_of_another_season_do_not_count(tmp_path, garbled):
    server = Server()
    server.garbled = garbled
    errand, _ = build(tmp_path, server)
    first = wanted(*range(30))
    errand.step(first)
    errand.step(first)
    errand.step(first)
    before = len(server.posts)
    errand, _ = build(tmp_path, server)
    server.garbled = set(range(100, 160))
    second = wanted(*range(100, 160))
    # Good replies of the first season open no door, and bad ones close none.
    assert errand.step(second).sent == 25
    assert errand.step(second).problems[0] == stopped(0, 25)
    assert len(server.posts) == before + 1


def test_more_than_25_held_requests_let_nothing_out(tmp_path, monkeypatch):
    server = Server()
    server.break_after = requests.ReadTimeout()
    errand, _ = build(tmp_path, server)
    # A large batch that was sent before this rule existed, and may have arrived.
    with monkeypatch.context() as patch:
        patch.setattr("archer.reader.errand.FIRST", 30)
        errand.step(wanted(*range(30)))
    server.break_after = None
    assert errand.step(wanted(*range(60))).sent == 0
    # Held requests of another season take no place.
    assert errand.step(wanted(*range(100, 160))).sent == 25
