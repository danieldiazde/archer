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
        monthly_usd: float,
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

    def spent(self) -> float:
        """Dollars used in the current calendar month, in UTC."""
        month = self.clock().astimezone(UTC).strftime("%Y-%m")
        return sum(r["usd"] for r in self.rows if r["at"].startswith(month))

    def _start(self, key: str, spec: ModelSpec, prompt: str) -> str | int:
        """Return a saved reply, or the number of a newly reserved call."""
        with self.lock:
            earlier = [r for r in self.rows if r["key"] == key]
            for row in earlier:
                if row.get("reply") is not None and row["problem"] is None:
                    return row["reply"]
            tried = [r for r in earlier if r["usd"] > 0]
            if len(tried) >= ATTEMPTS:
                problem = tried[-1].get("problem") or "interrupted"
                raise ValueError(f"No usable reply: {problem}")
            worst = spec.worst(prompt)
            if self.spent() + worst > self.monthly_usd:
                raise BudgetReached("The monthly limit would be exceeded.")
            row = {
                "call": len(self.rows),
                "key": key,
                "at": self.clock().astimezone(UTC).isoformat(),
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
        prompt = "\0".join((spec.identity(), system, user, occasion))
        key = hashlib.sha256(prompt.encode()).hexdigest()
        paid = 0.0
        while True:
            started = self._start(key, spec, system + user)
            if isinstance(started, str):
                return started, paid
            text, problem, usd = None, None, spec.worst(system + user)
            try:
                answer = model(system, user)
                text = answer.text
                usd = spec.cost(answer.tokens_in, answer.tokens_out)
                if answer.model != spec.name:
                    raise ValueError(f"Another model answered: {answer.model}")
                if not answer.finished:
                    raise ValueError("The answer was cut off or refused.")
                check(text)
            except NotCharged as exc:
                self._finish(started, 0.0, None, str(exc)[:300])
                raise
            except Exception as exc:
                problem = f"{type(exc).__name__}: {exc}"[:300]
            self._finish(started, usd, text, problem)
            paid += usd
