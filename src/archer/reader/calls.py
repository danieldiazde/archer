"""Pay for each model call at most once, and never beyond a monthly limit."""

import hashlib
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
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
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)


class Model(Protocol):
    spec: ModelSpec

    def __call__(self, system: str, user: str) -> Reply: ...


class BudgetReached(ValueError):
    pass


class Calls:
    """Every call is written down before it is made, at its highest possible cost.

    A crash in the middle therefore counts as spent.
    """

    def __init__(
        self,
        path: Path,
        *,
        monthly_usd: float,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path, self.monthly_usd, self.clock = path, monthly_usd, clock
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, "
                "key TEXT NOT NULL, at TEXT NOT NULL, model TEXT NOT NULL, "
                "usd REAL NOT NULL, reply TEXT, problem TEXT)"
            )

    def spent(self) -> float:
        """Dollars used in the current calendar month, in UTC."""
        with closing(sqlite3.connect(self.path)) as db:
            return self._spent(db, self.clock())

    @staticmethod
    def _spent(db: sqlite3.Connection, now: datetime) -> float:
        month = now.astimezone(UTC).strftime("%Y-%m")
        found = db.execute(
            "SELECT COALESCE(SUM(usd), 0) FROM calls WHERE substr(at, 1, 7) = ?",
            (month,),
        )
        return float(found.fetchone()[0])

    def ask(
        self, model: Model, system: str, user: str, check: Callable[[str], object]
    ) -> tuple[str, float]:
        """Return a reply that passes the check, and what this request cost now."""
        spec = model.spec
        prompt = "\0".join((spec.identity(), system, user))
        key = hashlib.sha256(prompt.encode()).hexdigest()
        paid = 0.0
        while True:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                rows = db.execute(
                    "SELECT reply, problem FROM calls WHERE key = ? ORDER BY id", (key,)
                ).fetchall()
                for reply, problem in rows:
                    if reply is not None and problem is None:
                        return reply, paid
                if len(rows) >= ATTEMPTS:
                    raise ValueError(f"No usable reply: {rows[-1][1] or 'interrupted'}")
                now = self.clock()
                worst = spec.worst(system + user)
                if self._spent(db, now) + worst > self.monthly_usd:
                    raise BudgetReached("The monthly limit would be exceeded.")
                row = db.execute(
                    "INSERT INTO calls(key, at, model, usd) VALUES(?,?,?,?)",
                    (key, now.astimezone(UTC).isoformat(), spec.identity(), worst),
                ).lastrowid
            answer, problem, usd = None, None, worst
            try:
                answer = model(system, user)
                usd = spec.cost(answer.tokens_in, answer.tokens_out)
                if answer.model != spec.name:
                    raise ValueError(f"Another model answered: {answer.model}")
                check(answer.text)
            except Exception as exc:
                problem = f"{type(exc).__name__}: {exc}"[:500]
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "UPDATE calls SET usd = ?, reply = ?, problem = ? WHERE id = ?",
                    (usd, answer.text if answer else None, problem, row),
                )
            paid += usd
