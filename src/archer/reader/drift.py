"""Notice if a model starts to answer the same releases differently.

A model name should always mean the same model. This checks that claim once a quarter,
on the first releases it ever read.
"""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import numpy as np
from scipy import stats

from ..events.files import append_row, read_rows
from .calls import BudgetReached, Calls, Model, NotCharged
from .earnings import read, series
from .release import Release

SAMPLES = 10
REPEATS = 5
FALSE_ALARM = 0.001
# Averages of whole scores can agree by chance, which would make any change look huge.
LEAST_NOISE = 0.02
WORKERS = 6


def keep(root: Path, release: Release, published: datetime) -> None:
    """Save the first releases ever read, for later checks."""
    path = root / "samples.jsonl"
    rows = read_rows(path)
    if len(rows) < SAMPLES and all(r["text"] != release.text for r in rows):
        append_row(path, {"published": published.isoformat(), "text": release.text})


def compare(first: list[list[float]], now: list[float]) -> dict:
    """Test new answers against the spread of repeated first answers."""
    base = [np.asarray(x, dtype=float) for x in first]
    free = sum(len(x) - 1 for x in base)
    noise = np.sqrt(sum(((x - x.mean()) ** 2).sum() for x in base) / free)
    used = max(float(noise), LEAST_NOISE)
    gaps = np.array(
        [
            (y - x.mean()) / np.sqrt(1 + 1 / len(x))
            for x, y in zip(base, now, strict=True)
        ]
    )
    size = stats.f.sf((gaps**2).mean() / used**2, len(gaps), free)
    shift = 2 * stats.t.sf(abs(gaps.mean()) * np.sqrt(len(gaps)) / used, free)
    return {
        "releases": len(gaps),
        "noise": round(float(noise), 4),
        "average_change": round(float(gaps.mean()), 4),
        "p_value": float(min(size, shift)),
        "changed": bool(min(size, shift) < FALSE_ALARM),
    }


def check(
    root: Path, model: Model, calls: Calls, *, clock: Callable[[], datetime]
) -> dict:
    """Do nothing if this quarter was already checked. Report a change once."""
    samples = read_rows(root / "samples.jsonl")
    if len(samples) < SAMPLES:
        return {"waiting_for_releases": SAMPLES - len(samples)}
    today: date = clock().date()
    quarter = f"{today.year}Q{(today.month + 2) // 3}"
    path, name = root / "checks.jsonl", series(model.spec)
    past = [r for r in read_rows(path) if r["series"] == name]
    if any(r["quarter"] == quarter for r in past):
        return {"already_checked": quarter}
    repeats = 1 if past else REPEATS

    def score(job: tuple[int, int]) -> float | None:
        sample = samples[job[0]]
        release = Release(text=sample["text"], hidden=0, orders=False)
        when = datetime.fromisoformat(sample["published"])
        occasion = f"check {quarter} {job[1]}"
        try:
            return read(release, when, model, calls, occasion).checklist
        except BudgetReached, NotCharged:
            raise
        except ValueError:
            return None

    jobs = [(i, j) for i in range(SAMPLES) for j in range(repeats)]
    try:
        with ThreadPoolExecutor(WORKERS) as pool:
            found = list(pool.map(score, jobs))
    except (BudgetReached, NotCharged) as exc:
        return {"postponed": str(exc)}
    scores = [found[i * repeats : (i + 1) * repeats] for i in range(SAMPLES)]
    row: dict = {"series": name, "quarter": quarter, "scores": scores}
    if past:
        pairs = [
            ([x for x in old if x is not None], new[0])
            for old, new in zip(past[0]["scores"], scores, strict=True)
        ]
        pairs = [(old, new) for old, new in pairs if len(old) > 1 and new is not None]
        if len(pairs) >= SAMPLES // 2:
            row |= compare(*map(list, zip(*pairs, strict=True)))
        else:
            row |= {"changed": True, "note": "Most releases can no longer be scored."}
    append_row(path, json.loads(json.dumps(row)))
    return {k: v for k, v in row.items() if k != "scores"} | {"baseline": not past}
