"""Pay for each model call at most once, and never beyond a monthly limit."""

import hashlib
import json
import os
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Protocol

from pydantic import Field

from ..strategy import Identifier, _Contract

ATTEMPTS = 2
# A reply with one of these problems stays refused, however well it reads.
OTHER_MODEL, CUT_OFF = "Another model answered", "The answer was cut off or refused."


class ModelSpec(_Contract):
    """Everything about a model that can change its answers, and what it costs.

    Prices are dollars per million tokens.
    """

    provider: Identifier
    name: Identifier
    trained_through: date
    # Anything else sent to the provider, such as thinking effort or temperature.
    settings: dict[Identifier, str | int | float]
    # Raise this if a check shows that the same model now answers differently.
    revision: int = Field(default=1, ge=1)
    input_usd: float = Field(gt=0)
    output_usd: float = Field(gt=0)
    max_output: int = Field(default=3000, gt=0)

    def identity(self) -> str:
        """Two calls are comparable only if this is equal. Prices do not matter."""
        return json.dumps(
            self.model_dump(mode="json", exclude={"input_usd", "output_usd"}),
            sort_keys=True,
        )

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.input_usd + tokens_out * self.output_usd) / 1e6

    def worst(self, prompt: str) -> float:
        # A token is rarely shorter than two characters, even in tables of numbers.
        return self.cost(len(prompt) // 2 + 1, self.max_output)


class Reply(_Contract):
    text: str
    # The model that the provider says it used. It must be the one requested.
    model: Identifier
    # False if the answer was cut off or refused.
    finished: bool
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)


class Model(Protocol):
    spec: ModelSpec

    def __call__(self, system: str, user: str) -> Reply: ...


class BudgetReached(ValueError):
    pass


class NotCharged(Exception):
    """The provider turned the call away. It costs nothing and can be tried later."""


class Calls:
    """Every call is written down before it is made, at its highest possible cost.

    A crash in the middle therefore counts as spent. The file only grows, so it can be
    kept in version control. One process may write to it, from several threads.
    """

    def __init__(
        self,
        path: Path,
        *,
        monthly_usd: float | Callable[[str], float],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self.monthly_usd, self.clock = path, monthly_usd, clock
        self.lock = threading.Lock()
        self.rows: list[dict] = []
        if path.is_file():
            for line in path.read_text(encoding="utf8").splitlines():
                row = json.loads(line)
                if "key" in row:
                    self.rows.append(row)
                else:
                    self.rows[row["call"]] |= row

    def _write(self, row: dict) -> None:
        with self.path.open("a", encoding="utf8") as out:
            out.write(json.dumps(row) + "\n")
            out.flush()
            os.fsync(out.fileno())

    @staticmethod
    def key(spec: ModelSpec, system: str, user: str, occasion: str = "") -> str:
        """One name for one request. An equal request is paid for once."""
        parts = "\0".join((spec.identity(), system, user, occasion))
        return hashlib.sha256(parts.encode()).hexdigest()

    def saved(self, key: str) -> str | None:
        """The usable reply to a request, if one was ever received."""
        for row in self.rows:
            if row["key"] != key:
                continue
            if row.get("reply") is not None and row["problem"] is None:
                return row["reply"]
        return None

    def unfinished(self, call: int) -> bool:
        return "problem" not in self.rows[call]

    def _month(self) -> str:
        return self.clock().astimezone(UTC).strftime("%Y-%m")

    def limit(self, month: str) -> float:
        if callable(self.monthly_usd):
            return self.monthly_usd(month)
        return self.monthly_usd

    def spent(self, month: str | None = None) -> float:
        """Dollars used in a calendar month in UTC, by default the current one."""
        month = month or self._month()
        return sum(r["usd"] for r in self.rows if r["at"].startswith(month))

    def _start(self, key: str, spec: ModelSpec, prompt: str) -> str | int:
        """Return a saved reply, or the number of a newly reserved call."""
        with self.lock:
            saved = self.saved(key)
            if saved is not None:
                return saved
            earlier = [r for r in self.rows if r["key"] == key]
            tried = [r for r in earlier if r["usd"] > 0]
            if len(tried) >= ATTEMPTS:
                problem = tried[-1].get("problem") or "interrupted"
                raise ValueError(f"No usable reply: {problem}")
            worst = spec.worst(prompt)
            # One reading of the clock, so that a call at midnight has one month.
            now = self.clock().astimezone(UTC)
            month = now.strftime("%Y-%m")
            if self.spent(month) + worst > self.limit(month):
                raise BudgetReached("The monthly limit would be exceeded.")
            row = {
                "call": len(self.rows),
                "key": key,
                "at": now.isoformat(),
                "model": spec.identity(),
                "usd": worst,
            }
            self._write(row)
            self.rows.append(row)
            return row["call"]

    def _finish(self, call: int, usd: float, reply: str | None, problem: str | None):
        with self.lock:
            row = {"call": call, "usd": usd, "reply": reply, "problem": problem}
            self._write(row)
            self.rows[call] |= row

    def reserve(
        self, spec: ModelSpec, system: str, user: str, occasion: str = ""
    ) -> str | int:
        """Return a saved reply, or set money aside and return the call's number."""
        key = self.key(spec, system, user, occasion)
        return self._start(key, spec, system + user)

    def settle(
        self,
        call: int,
        spec: ModelSpec,
        answer: Reply | str | None,
        check: Callable[[str], object],
        worst: float,
    ) -> float:
        """Finish one reservation and return what it cost.

        A string says why the provider never processed the request, which is free.
        None means that nobody knows what happened, so the worst cost stands.
        """
        if isinstance(answer, str):
            self._finish(call, 0.0, None, answer[:300])
            return 0.0
        if answer is None:
            self._finish(call, worst, None, "No answer came back.")
            return worst
        usd, problem = spec.cost(answer.tokens_in, answer.tokens_out), None
        try:
            if answer.model != spec.name:
                raise ValueError(f"{OTHER_MODEL}: {answer.model}")
            if not answer.finished:
                raise ValueError(CUT_OFF)
            check(answer.text)
        except Exception as exc:
            problem = f"{type(exc).__name__}: {exc}"[:300]
        self._finish(call, usd, answer.text, problem)
        return usd

    def read_again(self, check: Callable[[str], object]) -> int:
        """Accept replies that only an earlier check could not read, and count them.

        They are paid for, so nothing is asked again. The old problem stays in the file.
        """
        final = tuple(f"ValueError: {problem}" for problem in (OTHER_MODEL, CUT_OFF))
        accepted = 0
        with self.lock:
            for row in self.rows:
                problem = row.get("problem")
                if row.get("reply") is None or problem is None:
                    continue
                if problem.startswith(final):
                    continue
                try:
                    check(row["reply"])
                except Exception:
                    continue
                change = {"call": row["call"], "usd": row["usd"], "problem": None}
                self._write(change)
                row.update(change)
                accepted += 1
        return accepted

    def ask(
        self,
        model: Model,
        system: str,
        user: str,
        check: Callable[[str], object],
        occasion: str = "",
    ) -> tuple[str, float]:
        """Return a reply that passes the check, and what this request cost now.

        Name an occasion to ask the same thing again on purpose.
        """
        spec = model.spec
        paid = 0.0
        while True:
            started = self.reserve(spec, system, user, occasion)
            if isinstance(started, str):
                return started, paid
            worst = spec.worst(system + user)
            try:
                answer = model(system, user)
            except NotCharged as exc:
                self.settle(started, spec, str(exc), check, worst)
                raise
            except Exception as exc:
                problem = f"{type(exc).__name__}: {exc}"[:300]
                self._finish(started, worst, None, problem)
                paid += worst
            else:
                paid += self.settle(started, spec, answer, check, worst)
