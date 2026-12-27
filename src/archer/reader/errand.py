"""Ask one fixed question about many releases, in batches that survive interruptions.

Two files hold the state: the calls file (money and replies) and `batches.jsonl`. The
errand calls `save` whenever the copy outside this machine must be brought up to date,
above all before a batch is sent. Replies are large, but each arrives only once, when
its batch is collected.
"""

import json
import os
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from ..events.files import read_rows
from .batch import (
    MOST_BYTES,
    MOST_REQUESTS,
    Listed,
    Unavailable,
    Uncertain,
    item,
)
from .calls import BudgetReached, Calls, ModelSpec, NotCharged, Reply

# A request with this error may be wrong in itself. A spending limit set at the
# provider gives the same error, so it takes two batches to believe it.
HOPELESS = "errored: invalid_request_error"
FREE_RETRIES = 3
HELD = "It may already have been sent. It is not sent again while that is unknown."
NEVER_ARRIVED = "The send never arrived."
# How long to wait before the list of batches is trusted to show a send.
SETTLING = timedelta(minutes=10)
# Where the provider's creation time may lie around our send time.
EARLIEST, LATEST = timedelta(minutes=5), timedelta(minutes=60)
# The provider ends a batch after 24 hours.
OVERDUE = timedelta(hours=30)
# A reader that is broken from the start should cost the price of FIRST releases, not of
# thousands. One that works reads nearly every reply: 99.8% in season 1.
FIRST = 25
READABLE = 0.9
# The provider bills when it processes, so a late batch would cost next month's money.
CLOSING = timedelta(hours=25)


class Provider(Protocol):
    spec: ModelSpec

    def submit(self, requests: list[tuple[str, str, str]]) -> str: ...

    def collect(self, batch: str) -> dict[str, Reply | str | None] | None: ...

    def recent(self) -> list[Listed]: ...


class NotSaved(Exception):
    pass


@dataclass(frozen=True)
class Report:
    # "waiting", "sent", "done", "limit" or "problem".
    state: str
    sent: int = 0
    collected: int = 0
    problems: tuple[str, ...] = ()
    # Another step before this time, in UTC, is useless.
    not_before: str | None = None


def _free_failure(row: dict) -> bool:
    """The provider took the request in a batch and gave it back unprocessed."""
    problem = row.get("problem") or ""
    return row["usd"] == 0 and (
        problem in ("expired", "canceled") or problem.startswith("errored: ")
    )


class Errand:
    """Ask one fixed question about many releases, a batch at a time.

    Safe to stop and repeat. `save` must copy both state files off this machine and
    raise if that fails.
    """

    def __init__(
        self,
        root: Path,
        *,
        provider: Provider,
        calls: Calls,
        check: Callable[[str], object],
        save: Callable[[], None],
        most_bytes: int = 100_000_000,
    ) -> None:
        if not 0 < most_bytes <= MOST_BYTES:
            raise ValueError("A batch holds at most 256 MB.")
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "batches.jsonl"
        self.provider, self.calls, self.check = provider, calls, check
        self.save, self.most_bytes = save, most_bytes
        self.names: dict[str, str] = {}
        self.closed: dict[str, str] = {}
        self.batches: list[dict] = []
        # (number, id) pairs where the batch turned out not to be that one.
        self.rejected: set[tuple[int, str]] = set()
        # Free failures before this call number no longer count.
        self.retried = 0
        for row in read_rows(self.path):
            self._apply(row)

    def _apply(self, row: dict) -> None:
        event = row["event"]
        if event == "named":
            self.names |= row["names"]
        elif event == "refused":
            self.closed[row["key"]] = row["reason"]
        elif event == "retried":
            self.retried = row["after"]
            self.closed.clear()
        elif event == "sending":
            self.batches.append(row | {"state": "sending"})
        else:
            state = {"adopted": "sent", "rejected": "uncertain"}.get(event, event)
            self.batches[row["number"]] |= row | {"state": state}
            if event == "rejected":
                self.rejected.add((row["number"], row["id"]))

    def _write(self, row: dict) -> None:
        with self.path.open("a", encoding="utf8") as out:
            out.write(json.dumps(row) + "\n")
            out.flush()
            os.fsync(out.fileno())
        self._apply(row)

    def _save(self) -> None:
        try:
            self.save()
        except Exception as exc:
            # The message of a failed push can hold a token.
            kind = type(exc).__name__
            raise NotSaved(f"The state could not be saved: {kind}.") from exc

    def _now(self) -> datetime:
        return self.calls.clock().astimezone(UTC)

    def _in(self, state: str) -> list[dict]:
        return [b for b in self.batches if b["state"] == state]

    def _held(self) -> set[str]:
        return {key for b in self._in("uncertain") for _, key, _ in b["calls"]}

    def _worn_out(self) -> dict[str, str]:
        """Requests that came back unprocessed too often, and the last reason."""
        rows = [r for r in self.calls.rows[self.retried :] if _free_failure(r)]
        times = Counter(r["key"] for r in rows)
        return {
            r["key"]: f"Never processed: {r['problem']}"
            for r in rows
            if times[r["key"]] > FREE_RETRIES
        }

    def answers(self) -> dict[str, str]:
        """The usable raw replies so far, by release name."""
        found = ((name, self.calls.saved(key)) for name, key in self.names.items())
        return {name: text for name, text in found if text is not None}

    def refused(self) -> dict[str, str]:
        """Releases that are not being sent, and why."""
        reasons = self._worn_out() | self.closed | dict.fromkeys(self._held(), HELD)
        return {
            name: reasons[key]
            for name, key in self.names.items()
            if key in reasons and self.calls.saved(key) is None
        }

    def _uncertain(self, number: int) -> None:
        batch = self.batches[number]
        # A person can also have named the wrong batch.
        if batch["state"] != "uncertain" and batch["event"] != "adopted":
            raise ValueError("This is only for an uncertain batch.")

    def adopt(self, number: int, batch: str) -> None:
        """Take over a batch that a person found at the provider."""
        self._uncertain(number)
        self._write({"event": "adopted", "number": number, "id": batch})
        self._save()

    def send_again(self, number: int) -> None:
        """Free the requests of an uncertain batch. The old money stays spent.

        Only for a person who has checked that the provider holds no such batch.
        """
        self._uncertain(number)
        self._write({"event": "released", "number": number})
        self._save()

    def try_again(self) -> None:
        """Send worn out requests once more, after a person has fixed the cause."""
        self._write({"event": "retried", "after": len(self.calls.rows)})
        self._save()

    def step(self, wanted: Iterable[tuple[str, str, str]]) -> Report:
        """Collect what has finished, then send the next batch if none is open."""
        try:
            return self._step(wanted)
        except NotSaved as exc:
            return Report("problem", problems=(str(exc),))

    def _step(self, wanted: Iterable[tuple[str, str, str]]) -> Report:
        problems: list[str] = []
        if self.calls.read_again(self.check):
            self._save()
        self._free_unsent()
        for batch in self._in("sending"):
            # The last run stopped during the send, so the batch may exist.
            self._hold(batch["number"], "The run stopped while sending.")
        self._recover(problems)
        collected, running = 0, False
        for batch in self._in("sent"):
            try:
                results = self.provider.collect(batch["id"])
            except Unavailable as exc:
                problems.append(str(exc))
                return Report("problem", 0, collected, tuple(problems))
            if results is None:
                running = True
                if self._now() - datetime.fromisoformat(batch["at"]) >= OVERDUE:
                    problems.append(f"Batch {batch['number']} is overdue.")
                continue
            collected += self._settle(batch, results, problems)
            self._save()
        if running:
            state = "problem" if problems or self._in("uncertain") else "waiting"
            return Report(state, 0, collected, tuple(problems))
        return self._send(wanted, collected, problems)

    def _free_unsent(self) -> None:
        """Free money set aside by a run that stopped before it noted the send."""
        noted = {call for b in self.batches for call, _, _ in b["calls"]}
        for row in list(self.calls.rows):
            call, spec = row["call"], self.provider.spec
            if call not in noted and self.calls.unfinished(call):
                self.calls.settle(call, spec, "Never sent.", self.check, row["usd"])

    def _hold(self, number: int, reason: str) -> None:
        row = {"event": "uncertain", "number": number, "reason": reason}
        # A send can take longer than SETTLING, so the wait starts only now.
        self._write(row | {"since": self._now().isoformat()})

    def _recover(self, problems: list[str]) -> None:
        """Find out from the provider's list what became of each uncertain send."""
        old = [
            b
            for b in self._in("uncertain")
            if self._now() - datetime.fromisoformat(b["since"]) >= SETTLING
        ]
        listed: list[Listed] = []
        if old:
            try:
                listed = self.provider.recent()
            except Unavailable as exc:
                problems.append(str(exc))
                old = []
        for batch in old:
            number, at = batch["number"], datetime.fromisoformat(batch["at"])
            # Only ids that are surely ours. Two uncertain sends may try the same
            # batch, and its answers show which of them it is.
            owned = {
                b["id"] for b in self.batches if b["event"] in ("sent", "collected")
            }
            fits = [
                x.id
                for x in listed
                if x.id not in owned
                and (number, x.id) not in self.rejected
                and at - EARLIEST <= x.created <= at + LATEST
                and x.requests == len(batch["calls"])
            ]
            if len(fits) == 1:
                self._write({"event": "adopted", "number": number, "id": fits[0]})
            elif not fits:
                self._release(number, batch["calls"], NEVER_ARRIVED)
            else:
                problems.append(f"Batch {number} could be any of {', '.join(fits)}.")
                continue
            self._save()
        for batch in self._in("uncertain"):
            problems.append(f"Batch {batch['number']}: {HELD}")

    def _release(self, number: int, reserved: list, reason: str) -> None:
        # Noted first: a stop here leaves money counted, never a request held.
        self._write({"event": "released", "number": number})
        for call, _, worst in reserved:
            if self.calls.unfinished(call):
                spec = self.provider.spec
                self.calls.settle(call, spec, reason, self.check, worst)

    def _settle(self, batch: dict, results: dict, problems: list[str]) -> int:
        spec, number = self.provider.spec, batch["number"]
        if batch["model"] != spec.identity():
            raise ValueError("The open batch was sent with another model description.")
        ours = {f"c{call}" for call, _, _ in batch["calls"]}
        if batch["event"] == "adopted" and not set(results) <= ours:
            self._write({"event": "rejected", "number": number, "id": batch["id"]})
            problems.append(f"Batch {number}: {batch['id']} belongs to others.")
            return 0
        count = 0
        for call, key, worst in batch["calls"]:
            # A run that stopped while collecting has settled some of them already.
            if not self.calls.unfinished(call):
                continue
            answer = results.get(f"c{call}")
            if answer == HOPELESS and any(
                r["key"] == key and r.get("problem") == HOPELESS
                for r in self.calls.rows[self.retried :]
            ):
                self._write({"event": "refused", "key": key, "reason": answer})
            self.calls.settle(call, spec, answer, self.check, worst)
            row = self.calls.rows[call]
            if row["problem"] is not None:
                problems.append(f"c{call}: {row['problem']}")
            count += 1
        self._write({"event": "collected", "number": number})
        return count

    def _send(
        self,
        wanted: Iterable[tuple[str, str, str]],
        collected: int,
        problems: list[str],
    ) -> Report:
        spec = self.provider.spec
        texts: dict[str, tuple[str, str]] = {}
        names: dict[str, str] = {}
        for name, system, user in wanted:
            key = self.calls.key(spec, system, user)
            texts[key] = (system, user)
            if self.names.get(name) != key:
                names[name] = key
        if names:
            self._write({"event": "named", "names": names})

        held, worn = self._held(), self._worn_out()
        # Whether each request that is over has a reply that can be read. One that was
        # refused, or came back unprocessed too often, has none.
        over = {key: False for key in texts if key in worn or key in self.closed}
        for row in self.calls.rows:
            key = row["key"]
            if key in texts and row.get("reply") is not None:
                over[key] = over.get(key, False) or row["problem"] is None
        readable = sum(over.values())
        blocked = held | worn.keys() | self.closed.keys()
        # With nothing left to send there is nothing to stop.
        more = any(not over.get(key) and key not in blocked for key in texts)
        if more and len(over) >= FIRST and readable / len(over) < READABLE:
            why = (
                f"Only {readable} of {len(over)} requests have a readable reply. "
                "Nothing more is sent until the cause is repaired."
            )
            # It comes before the single failures, because a caller shows only a few.
            return Report("problem", 0, collected, (why, *problems))

        size, full, room = 0, False, MOST_REQUESTS
        if len(over) < FIRST:
            # A held request may have been sent, so it takes its place among the first.
            room = min(room, FIRST - len(over.keys() | (held & texts.keys())))
        now = self._now()
        closing = (now + CLOSING).strftime("%Y-%m") != now.strftime("%Y-%m")
        reserved: list[tuple[int, str, float]] = []
        requests: list[tuple[str, str, str]] = []
        for key, (system, user) in texts.items():
            if self.calls.saved(key) is not None:
                continue
            if key in blocked:
                continue
            if closing:
                full = True
                break
            # The call number is not known yet, so leave room for a long one.
            sample = item(spec, "c" * 20, system, user)
            # Two more bytes for the comma and space between requests.
            length = len(json.dumps(sample).encode()) + 2
            if length > self.most_bytes:
                raise ValueError("One request is larger than a whole batch may be.")
            if size + length > self.most_bytes or len(requests) >= room:
                break
            try:
                call = self.calls.reserve(spec, system, user)
            except BudgetReached:
                full = True
                break
            except ValueError as exc:
                self._write({"event": "refused", "key": key, "reason": str(exc)})
                continue
            size += length
            reserved.append((call, key, spec.worst(system + user)))
            requests.append((f"c{call}", system, user))

        if requests:
            return self._submit(reserved, requests, collected, problems)
        stuck = [k for k in texts if k in worn and self.calls.saved(k) is None]
        if stuck:
            problems.append(f"{len(stuck)} requests failed too often: {worn[stuck[0]]}")
        later = []
        if full:
            month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            later.append((month + timedelta(days=32)).replace(day=1))
        for batch in self._in("uncertain"):
            ready = datetime.fromisoformat(batch["since"]) + SETTLING
            later.append(max(ready, now))
        state = "limit" if full else "done"
        if stuck or self._in("uncertain"):
            state = "problem"
        not_before = min(later).isoformat() if later else None
        return Report(state, 0, collected, tuple(problems), not_before)

    def _submit(
        self, reserved: list, requests: list, collected: int, problems: list[str]
    ) -> Report:
        number = len(self.batches)
        self._write(
            {
                "event": "sending",
                "number": number,
                "model": self.provider.spec.identity(),
                "at": self._now().isoformat(),
                "calls": reserved,
            }
        )
        # Nothing may be sent before the note of it is safe outside this machine.
        try:
            self._save()
        except NotSaved:
            self._release(number, reserved, "Never sent.")
            raise
        sent = 0
        try:
            batch = self.provider.submit(requests)
        except NotCharged as exc:
            self._release(number, reserved, str(exc))
            problems.append(str(exc))
        except Uncertain as exc:
            self._hold(number, str(exc))
            problems.append(f"Batch {number}: {exc} {HELD}")
        else:
            self._write({"event": "sent", "number": number, "id": batch})
            sent = len(requests)
        self._save()
        state = "sent" if sent and not self._in("uncertain") else "problem"
        return Report(state, sent, collected, tuple(problems))
