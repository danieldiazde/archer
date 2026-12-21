"""A single durable local store. Each retry either commits one attempt or none."""

import hashlib
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from ..data.daily import completed_sessions
from ..investable import Universe
from .feeds import NY, FeedError, Get, Provider, collect, get_json


def due(source: Provider, now: datetime) -> date:
    """Operational deadline in New York. Keep the previous session until then."""
    if now.utcoffset() is None or source not in ("alpaca", "massive"):
        raise ValueError("Invalid observation time or provider")
    local = now.astimezone(NY)
    deadline = time(20, 30) if source == "massive" else time(16, 30)
    sessions = completed_sessions(local.date() - timedelta(days=20), now)
    return (
        sessions[-2]
        if sessions[-1] == local.date() and local.time() < deadline
        else sessions[-1]
    )


def _scope(source: Provider, universe: Universe) -> str:
    return (
        source + "-" + hashlib.sha256(universe.model_dump_json().encode()).hexdigest()
    )


def _decode(row: tuple[str, str]) -> dict[str, Any]:
    raw, digest = row
    if hashlib.sha256(raw.encode()).hexdigest() != digest:
        raise ValueError("Damaged collection record")
    return dict(json.loads(raw), sha256=digest)


def refresh(
    root: Path,
    source: Provider,
    universe: Universe,
    *,
    get: Get = get_json,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    session: date | None = None,
) -> dict[str, Any]:
    """Record receipt time even on a historical retry. Reuse only a complete day."""
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    scope = _scope(source, universe)
    with closing(sqlite3.connect(root / "market.sqlite", timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS attempts(
              id INTEGER PRIMARY KEY, scope TEXT NOT NULL, session TEXT NOT NULL,
              payload TEXT NOT NULL, digest TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS lookup ON attempts(scope,session,id)")
        # One writer per host. Readers can still inspect the last committed run.
        db.execute("BEGIN IMMEDIATE")
        started = clock()
        expected = due(source, started)
        target = session or expected
        if target > expected or completed_sessions(target, started)[:1] != (target,):
            raise ValueError(
                "Expected a completed exchange session past its release window"
            )
        key = (scope, str(target))
        row = db.execute(
            "SELECT payload,digest FROM attempts WHERE scope=? AND session=? ORDER BY id DESC LIMIT 1",
            key,
        ).fetchone()
        if row:
            previous = _decode(row)
            if (
                previous["scope"] != scope
                or previous["session"] != str(target)
                or datetime.fromisoformat(previous["received_at"]) > started
            ):
                raise ValueError("Unexpected record or clock moved backwards")
            if previous["state"] == "complete":
                return dict(previous, reused=True)
        data = {}
        error = None
        try:
            data = collect(source, target, tuple(universe.assets), get)
        except FeedError as exc:
            error = str(exc)
        observed = clock()
        if observed.utcoffset() is None or observed < started:
            raise ValueError("Invalid receipt time")
        missing = sorted(universe.assets.keys() - data.keys())
        state = "failed" if error else "partial" if missing else "complete"
        payload = dict(
            source=source,
            scope=scope,
            session=str(target),
            started_at=started.astimezone(UTC).isoformat(),
            received_at=observed.astimezone(UTC).isoformat(),
            state=state,
            error=error,
            missing=missing,
            expected=len(universe.assets),
            bars={k: data[k].model_dump(mode="json") for k in sorted(data)},
        )
        raw = json.dumps(payload, sort_keys=True, allow_nan=False)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        db.execute(
            "INSERT INTO attempts(scope,session,payload,digest) VALUES(?,?,?,?)",
            (*key, raw, digest),
        )
        return dict(payload, sha256=digest, reused=False)


def inspect(
    root: Path, source: Provider, universe: Universe, now: datetime
) -> dict[str, Any]:
    """A watchdog can read this independently, even if the scheduled worker never ran."""
    expected = due(source, now)
    scope = _scope(source, universe)
    current = None
    history: list[dict[str, Any]] = []
    successes = set()
    path = root / "market.sqlite"
    if path.exists():
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            for item in db.execute(
                "SELECT payload,digest FROM attempts WHERE scope=? ORDER BY id DESC",
                (scope,),
            ):
                rec = _decode(item)
                day = date.fromisoformat(rec["session"])
                if (
                    rec["scope"] != scope
                    or datetime.fromisoformat(rec["received_at"]) > now
                ):
                    raise ValueError("Mismatched scope or future observation")
                if day == expected and current is None:
                    current = rec
                if rec["state"] == "complete":
                    successes.add(day)
                if len(history) < 12:
                    history.append(
                        {
                            k: rec[k]
                            for k in (
                                "session",
                                "received_at",
                                "state",
                                "error",
                                "sha256",
                            )
                        }
                    )
    state = current["state"] if current else "missed" if history else "not_started"
    missing = len(current["missing"]) if current else len(universe.assets)
    detail = current["error"] if current and current["error"] else state
    count = f"{len(universe.assets) - missing}/{len(universe.assets)}"
    notice = dict(
        level="info" if state == "complete" else "attention",
        key=f"{scope}/{expected}/{detail}/{missing}",
        message=f"{source.title()} · {expected} · {detail.replace('_', ' ')} · {count} bars validated",
    )
    return dict(
        notice=notice,
        source=source,
        version=universe.version,
        scope=scope,
        as_of=now.astimezone(UTC).isoformat(),
        due=str(expected),
        state=state,
        total=len(universe.assets),
        current=current,
        last_complete=str(max(successes)) if successes else None,
        history=history,
    )
