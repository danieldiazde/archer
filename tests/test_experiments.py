import csv
import json
import sqlite3
from datetime import date

import pytest

from archer import experiments as lab
from archer.experiments.study import evaluate
from archer.sessions import advance


@pytest.fixture
def panel(tmp_path):
    path = tmp_path / "panel.csv"
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            "asset session open close split dividend_per_old_share cash_return_bp".split()
        )
        for i in range(7):
            day = advance(date(2025, 1, 2), i)
            writer.writerow(["A", day, 100, 100 if not i else 120, 1, 0, 0])
            writer.writerow(["B", day, 100, 100, 1, 0, 0])
    return path


def plan(key="weekly", **options):
    data = dict(
        experiment=key,
        family="cadence",
        source="synthetic",
        hypothesis="Daily rebalancing improves net return.",
        first_fill="2025-01-03",
        last_mark=str(advance(date(2025, 1, 2), 6)),
        control={"rule": "equal", "interval": 5},
        candidate={"rule": "equal", "interval": 1},
        cost_bp=10,
        stress_bp=30,
        hurdle_bp=20,
        drawdown_budget_pct=20,
        account={
            "initial_mxn": 20000,
            "fx_fee_bp": 0,
            "benchmark": {
                "kind": "scenario",
                "mxn_per_usd": 20,
                "annual_effective_pct": 7,
            },
            "expenses": [
                {"session": "2025-01-03", "book": "candidate", "amount_mxn": 100}
            ],
        },
        other_sizes_mxn=[100000],
    )
    return lab.Plan.model_validate_json(json.dumps(data | options))


def test_register_before_run_and_compare_percentage_layers(tmp_path, panel):
    root = tmp_path / "lab"
    with pytest.raises(ValueError):
        lab.run(root, "weekly")
    lab.register(root, plan(), panel)
    with pytest.raises(ValueError):
        lab.register(root, plan(hurdle_bp=999), panel)
    assert lab.history(root)[0]["state"] == "registered"
    panel.write_text("changed since registration")
    result = lab.run(root, "weekly")
    assert result["net"]["candidate_pct"] < result["frictionless"]["candidate_pct"]
    assert result["stress"]["candidate_pct"] < result["net"]["candidate_pct"]
    assert result["primary_bp"] == pytest.approx(
        100 * (result["net"]["candidate_pct"] - result["net"]["control_pct"])
    )
    small, large = result["accounts"]
    assert small["gap_bp"] == pytest.approx(result["primary_bp"] - 50)
    assert large["gap_bp"] == pytest.approx(result["primary_bp"] - 10)
    assert small["candidate_pct"] == pytest.approx(result["net"]["candidate_pct"] - 0.5)
    assert lab.history(root)[0]["result"] == result
    with pytest.raises(ValueError):
        lab.run(root, "weekly")


@pytest.fixture
def falling(tmp_path):
    """One asset keeps falling, so buying it back every day loses the most."""
    path = tmp_path / "falling.csv"
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            "asset session open close split dividend_per_old_share cash_return_bp".split()
        )
        for i in range(7):
            day = advance(date(2025, 1, 2), i)
            price = 100 * 0.8**i
            writer.writerow(["A", day, price, price, 1, 0, 0])
            writer.writerow(["B", day, 100, 100, 1, 0, 0])
    return path.read_bytes()


def test_a_tie_does_not_clear_the_hurdle(tmp_path, falling):
    arms = dict(
        control={"rule": "equal", "interval": 1},
        candidate={"rule": "equal", "interval": 5},
    )
    edge = evaluate(plan(**arms), falling, tmp_path / "edge")["primary_bp"]
    assert edge > 1
    tie = evaluate(plan(**arms, hurdle_bp=edge), falling, tmp_path / "tie")
    assert tie["primary_bp"] == edge
    assert tie["clears_hurdle"] is False
    below = evaluate(plan(**arms, hurdle_bp=edge - 0.01), falling, tmp_path / "below")
    assert below["clears_hurdle"] is True


def test_drawdown_budget_applies_to_the_candidate(tmp_path, falling):
    net = evaluate(plan(), falling, tmp_path / "first")["net"]
    low, high = net["control_drawdown_pct"], net["candidate_drawdown_pct"]
    assert high > low + 1
    between = plan(drawdown_budget_pct=(low + high) / 2)
    assert evaluate(between, falling, tmp_path / "second")["within_budget"] is False
    # Reaching the budget exactly is allowed. Exceeding it is not.
    exact = plan(drawdown_budget_pct=high)
    assert evaluate(exact, falling, tmp_path / "third")["within_budget"] is True


def test_research_memory_is_frozen_before_the_next_plan(tmp_path, panel):
    root = tmp_path / "lab"
    lab.register(root, plan("a"), panel)
    lab.register(root, plan("b"), panel)
    lab.run(root, "a")
    with pytest.raises(ValueError, match="evidence"):
        lab.register(root, plan("later", informed_by=["b"]), panel)
    lab.register(root, plan("c", informed_by=["a"]), panel)
    lab.register(root, plan("other", family="other"), panel)
    lab.run(root, "b")
    early = lab.history(root, before="b")
    assert [r["state"] for r in early] == ["registered"]
    assert "result" not in early[0]
    prior = lab.history(root, before="c")
    assert [r["state"] for r in prior] == ["completed", "registered"]
    current = lab.history(root, family="cadence")
    assert len(current) == 3
    assert current[2]["plan"]["informed_by"] == ["a"]
    assert current[2]["family_attempt"] == 3
    assert current[2]["panel_sha256"] == current[0]["panel_sha256"]
    assert current[0]["result"]["evidence"] == "historical_development"
    with pytest.raises(ValueError):
        lab.history(root, before="missing")


def test_failed_attempt_remains_in_memory(tmp_path, panel):
    root = tmp_path / "lab"
    # There is too little history for momentum.
    lab.register(root, plan(candidate={"rule": "top_two", "interval": 5}), panel)
    with pytest.raises(ValueError, match="252"):
        lab.run(root, "weekly")
    (trial,) = lab.history(root)
    assert trial["state"] == "failed" and "result" not in trial
    with pytest.raises(ValueError):
        lab.run(root, "weekly")
    lab.register(root, plan("retry", informed_by=["weekly"]), panel)
    assert lab.history(root)[1]["family_attempt"] == 2


@pytest.mark.parametrize(
    "invalid",
    [
        {"experiment": "../tmp"},
        {"stress_bp": 5},
        {"cost_bp": 0},
        {"other_sizes_mxn": [20000]},
        {"hurdle_bp": -1},
        {"first_fill": "2030-01-02"},
        {"candidate": {"rule": "equal", "interval": 5}},
        {"candidate": {"rule": "top_two", "interval": 1}},
        {"informed_by": ["a", "a"]},
        {"metric": "best_sharpe"},
    ],
)
def test_reject_ambiguous_design(invalid):
    with pytest.raises(ValueError):
        plan(**invalid)


def test_reused_dates_are_visible_even_across_families(tmp_path, panel):
    lab.register(tmp_path, plan("old"), panel)
    lab.register(tmp_path, plan("later", family="other"), panel)
    lab.register(
        tmp_path,
        plan("separate", first_fill="2025-02-03", last_mark="2025-02-04"),
        panel,
    )
    _, later, separate = lab.history(tmp_path)
    assert later["family_attempt"] == 1
    assert later["overlapping_windows"] == ["old"]
    assert separate["overlapping_windows"] == []


@pytest.mark.parametrize("table", ["panels", "events"])
def test_refuse_damaged_memory(tmp_path, panel, table):
    lab.register(tmp_path, plan(), panel)
    with sqlite3.connect(tmp_path / "experiments.sqlite") as db:
        if table == "panels":
            db.execute("UPDATE panels SET raw=?", (b"broken",))
        else:
            db.execute("UPDATE events SET raw='{}'")
    with pytest.raises(ValueError, match="[Dd]amaged"):
        lab.run(tmp_path, "weekly")
    assert not (tmp_path / "runs").exists()


def test_engine_change_and_crash_preserve_history(tmp_path, panel, monkeypatch):
    lab.register(tmp_path, plan(), panel)
    with monkeypatch.context() as m:
        m.setattr(lab, "_engine", lambda: "different")
        with pytest.raises(ValueError, match="engine"):
            lab.run(tmp_path, "weekly")
    assert lab.history(tmp_path)[0]["state"] == "registered"

    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(lab, "evaluate", interrupt)
    with pytest.raises(KeyboardInterrupt):
        lab.run(tmp_path, "weekly")
    with pytest.raises(ValueError):
        lab.run(tmp_path, "weekly")
    assert lab.history(tmp_path)[0]["state"] == "running"


def test_registered_cli(tmp_path, panel, monkeypatch, capsys):
    import sys
    from archer.experiments.__main__ import main

    def call(*args):
        monkeypatch.setattr(
            sys, "argv", ["experiments", str(tmp_path), *map(str, args)]
        )
        main()
        return capsys.readouterr().out

    cfg = tmp_path / "plan.json"
    cfg.write_text(plan().model_dump_json())
    digest = call("register", cfg, panel).strip()
    cfg.unlink()
    outcome = json.loads(call("run", "weekly"))
    (trial,) = json.loads(call("history", "--family", "cadence"))
    assert trial["registration_sha256"] == digest
    assert trial["result"] == outcome
    assert json.loads(call("history", "--before", "weekly")) == []


def test_documented_fee_reversal(tmp_path):
    from pathlib import Path

    guide = (Path(__file__).resolve().parents[1] / "docs" / "experiments.md").read_text(
        encoding="utf8"
    )
    panel = tmp_path / "panel.csv"
    panel.write_text(guide.split("```csv\n")[1].split("```")[0])
    spec = lab.Plan.model_validate_json(guide.split("```json\n")[1].split("```")[0])
    lab.register(tmp_path, spec, panel)
    result = lab.run(tmp_path, spec.experiment)
    assert result["frictionless"]["gap_bp"] == pytest.approx(0.75)
    assert result["primary_bp"] == pytest.approx(-0.249, abs=0.001)
    assert not result["clears_hurdle"]
    assert result["within_budget"]
    assert result["stress"]["gap_bp"] == pytest.approx(-2.24, abs=0.005)
    assert [r["gap_bp"] for r in result["accounts"]] == pytest.approx(
        [-50.25, -10.25], abs=0.005
    )


def test_synthetic_trials_never_count_as_market_evidence(tmp_path, panel):
    benchmark = lab.BenchmarkPlan(
        experiment="sim", seed=5, trials_per_world=2, budget=3
    )
    lab.register_benchmark(tmp_path, benchmark)
    lab.run(tmp_path, "sim")
    with pytest.raises(ValueError, match="evidence"):
        lab.register(tmp_path, plan("retry", informed_by=["sim"]), panel)
    lab.register(tmp_path, plan(), panel)
    (trial,) = lab.history(tmp_path)
    assert trial["family_attempt"] == 1 and trial["overlapping_windows"] == []
    with pytest.raises(ValueError):
        lab.register(tmp_path, plan("sim"), panel)
