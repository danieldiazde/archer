"""Local research memory. One registration, one attempt, at most one outcome."""

import hashlib
import json
import platform
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from .research import BenchmarkPlan, benchmark
from .study import Plan, evaluate


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _engine() -> str:
    package = Path(__file__).resolve().parents[1]
    files = {
        str(p.relative_to(package)): _digest(p.read_bytes())
        for p in sorted(package.rglob("*.py"))
    }
    deps = {k: version(k) for k in ("pydantic", "pandas", "pandas-market-calendars")}
    return _digest(json.dumps([platform.python_version(), deps, files]).encode())


@contextmanager
def _transaction(root: Path):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(root / "experiments.sqlite")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS panels (digest TEXT PRIMARY KEY, raw BLOB NOT NULL)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY, experiment TEXT NOT NULL, phase TEXT NOT NULL,
            raw TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(experiment, phase))""")
        yield db


def _append(db, key: str, phase: str, **fields) -> str:
    previous = db.execute(
        "SELECT digest FROM events ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    raw = json.dumps(
        dict(
            experiment=key,
            phase=phase,
            at=datetime.now(UTC).isoformat(),
            previous=previous[0] if previous else None,
            **fields,
        ),
        sort_keys=True,
        allow_nan=False,
    )
    digest = _digest(raw.encode())
    db.execute(
        "INSERT INTO events(experiment,phase,raw,digest) VALUES(?,?,?,?)",
        (key, phase, raw, digest),
    )
    return digest


def _memory(db, before: str | None = None) -> dict[str, dict]:
    """Replay in commit order. A later result never fills in an earlier memory."""
    trials = {}
    previous = None
    for key, phase, raw, digest in db.execute(
        "SELECT experiment,phase,raw,digest FROM events ORDER BY seq"
    ):
        if _digest(raw.encode()) != digest:
            raise ValueError("Damaged research memory.")
        event = json.loads(raw)
        if (event["previous"], event["experiment"], event["phase"]) != (
            previous,
            key,
            phase,
        ):
            raise ValueError("Broken research history.")
        previous = digest
        if phase == "register":
            if key == before:
                return trials
            event.pop("phase")
            trials[key] = dict(**event, registration_sha256=digest, state="registered")
        elif phase == "start":
            trials[key].update(state="running", started_at=event["at"])
        elif phase == "finish":
            trials[key].update(state=event["state"], finished_at=event["at"])
            if event["state"] == "completed":
                trials[key]["result"] = event["result"]
            else:
                trials[key]["error"] = event["error"]
        else:
            raise ValueError("Unknown registry event.")
    if before is not None:
        raise ValueError("Unknown memory cutoff.")
    return trials


def history(
    root: Path,
    *,
    family: str | None = None,
    before: str | None = None,
    synthetic: bool = False,
) -> list[dict]:
    """Research-only history, optionally frozen just before a registration."""
    with _transaction(root) as db:
        trials = _memory(db, before)
        return [
            t
            for t in trials.values()
            if t.get("synthetic", False) == synthetic
            and (family is None or t["plan"]["family"] == family)
        ]


def register_benchmark(root: Path, plan: BenchmarkPlan) -> str:
    """Store one paired comparison of research policies, never a market observation."""
    plan = BenchmarkPlan.model_validate(plan)
    with _transaction(root) as db:
        trials = _memory(db)
        if plan.experiment in trials:
            raise ValueError("Already registered. Use a new ID for a revision.")
        return _append(
            db,
            plan.experiment,
            "register",
            synthetic=True,
            plan=plan.model_dump(mode="json"),
            engine_sha256=_engine(),
            primary="mean_simple_regret_bp_by_world",
            family_attempt=1 + sum(t.get("synthetic", False) for t in trials.values()),
        )


def register(root: Path, plan: Plan, panel: Path) -> str:
    """Freeze one plan and its CSV bytes before any comparison can start."""
    plan = Plan.model_validate(plan)
    raw = panel.read_bytes()
    digest = _digest(raw)
    with _transaction(root) as db:
        trials = _memory(db)
        if plan.experiment in trials:
            raise ValueError("Already registered. Use a new ID for a revision.")
        trials = {k: t for k, t in trials.items() if not t.get("synthetic", False)}
        for key in plan.informed_by:
            if key not in trials or trials[key]["state"] not in ("completed", "failed"):
                raise ValueError("Cited evidence must already have an outcome.")
        attempts = sum(t["plan"]["family"] == plan.family for t in trials.values())
        # Flag any reuse of evaluation dates, even if someone changed the family.
        # Check dates, not data hashes. Extending a panel changes its hash.
        overlaps = [
            key
            for key, t in trials.items()
            if t["plan"]["first_fill"] <= plan.last_mark.isoformat()
            and t["plan"]["last_mark"] >= plan.first_fill.isoformat()
        ]
        db.execute("INSERT OR IGNORE INTO panels VALUES (?,?)", (digest, raw))
        return _append(
            db,
            plan.experiment,
            "register",
            plan=plan.model_dump(mode="json"),
            family_attempt=attempts + 1,
            overlapping_windows=overlaps,
            panel_sha256=digest,
            engine_sha256=_engine(),
            primary="candidate_minus_control_net_usd_bp_over_window",
        )


def run(root: Path, experiment: str) -> dict:
    """Claim atomically before the first replay. A crash leaves a visible running attempt."""
    with _transaction(root) as db:
        trial = _memory(db).get(experiment)
        if not trial or trial["state"] != "registered":
            raise ValueError("Expected a registered, unstarted experiment.")
        if trial["engine_sha256"] != _engine():
            raise ValueError("Restore the registered engine before starting.")
        raw = json.dumps(trial["plan"])
        if trial.get("synthetic", False):
            plan = BenchmarkPlan.model_validate_json(raw)
        else:
            plan = Plan.model_validate_json(raw)
            row = db.execute(
                "SELECT raw FROM panels WHERE digest=?", (trial["panel_sha256"],)
            ).fetchone()
            if not row or _digest(row[0]) != trial["panel_sha256"]:
                raise ValueError("Missing or damaged frozen panel.")
        _append(db, experiment, "start")
    try:
        output = root / "runs" / experiment
        output.mkdir(parents=True, exist_ok=False)
        if isinstance(plan, BenchmarkPlan):
            result = benchmark(plan, output)
        else:
            result = evaluate(plan, row[0], output)
    except Exception as exc:
        with _transaction(root) as db:
            _append(
                db,
                experiment,
                "finish",
                state="failed",
                error=f"{type(exc).__name__}: {exc}",
            )
        raise
    with _transaction(root) as db:
        _append(db, experiment, "finish", state="completed", result=result)
    return result
