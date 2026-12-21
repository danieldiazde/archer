import json
from dataclasses import asdict, replace

import pytest

from archer import experiments as registry
from archer.experiments import research as lab


def spec(**options):
    return lab.BenchmarkPlan(
        **(dict(experiment="pilot", seed=19, trials_per_world=4, budget=6) | options)
    )


def test_truth_and_costs_are_separate_from_the_observation():
    for world in lab.WORLDS:
        episode = lab.generate(world, seed=1)
        assert len(episode.candidates) == 12
        assert set(episode.truth) == set(episode.development)
        for c in episode.candidates:
            assert episode.truth[c.key] == pytest.approx(
                episode.gross[c.key] - 10 * c.turnover
            )
        if world == "null":
            assert max(episode.truth.values()) < 0
        else:
            assert max(episode.truth.values()) > 0
        if world == "fee_trap":
            assert episode.truth[max(episode.gross, key=episode.gross.get)] < 0


def test_score_uses_hidden_expectation_and_respects_incumbent():
    board = lab.generate("persistent", seed=41)
    winner = max(board.truth, key=board.truth.get)
    assert lab.grade(board, winner)["regret_bp"] == 0
    assert lab.grade(board, None)["regret_bp"] == max(board.truth.values())
    assert lab.grade(board, None)["holdout_bp"] == 0
    null = lab.generate("null", seed=41)
    assert lab.grade(null, None)["regret_bp"] == 0
    assert lab.grade(null, null.candidates[0].key)["bad_change"]


def test_budget_and_replay_are_paired():
    for world in lab.WORLDS:
        board = lab.generate(world, seed=456)
        assert board == lab.generate(world, seed=456)
        for name, policy in lab.POLICIES.items():
            run = lab.play(board, policy, 6)
            assert run == lab.play(board, policy, 6)
            assert len(run.tests) + int(run.confirmation is not None) <= 6
            keys = [q.key for q in run.tests]
            assert len(keys) == len(set(keys))
            assert all(board.development[q.key] == q.net_bp for q in run.tests)
            if run.choice:
                assert run.choice in keys
                if policy.confirm:
                    assert run.confirmation.key == run.choice
                    assert run.confirmation.net_bp == board.confirm[run.choice]
            if name == "keep":
                assert not run.tests and run.choice is None


def test_hidden_scores_cannot_change_research_and_current_evidence_is_incremental():
    board = lab.generate("persistent", seed=123)
    hidden = replace(board, truth={}, gross={}, holdout={})
    for p in lab.POLICIES.values():
        assert lab.play(board, p, 5) == lab.play(hidden, p, 5)
    views = []

    def probe(view):
        views.append(view)
        assert set(asdict(view)) == {"candidates", "tested", "archive", "remaining"}
        return view.available[0].key

    lab.play(board, lab.Scheduler(probe, archive="none", confirm=True), 5)
    assert [len(v.tested) for v in views] == [0, 1, 2, 3]
    assert all(not v.archive for v in views)
    assert [v.remaining for v in views] == [4, 3, 2, 1]
    for key in ["unknown", board.candidates[0].key]:
        with pytest.raises(ValueError, match="unavailable"):
            lab.play(board, lab.Scheduler(lambda v, k=key: k), 5)


def test_prior_memory_can_be_stale_and_sham_preserves_its_values():
    steady = lab.generate("persistent", seed=8)
    shift = lab.generate("shift", seed=8)
    assert steady.archive == shift.archive
    assert max(steady.truth, key=steady.truth.get) != max(
        shift.truth, key=shift.truth.get
    )
    assert sorted(steady.archive.values()) == sorted(steady.sham.values())
    assert steady.archive != steady.sham


def test_confirmation_failure_cannot_promote_runner_up():
    episode = lab.generate("persistent", seed=1)
    all_win = dict.fromkeys(episode.truth, 12)
    episode = replace(episode, development=all_win, confirm=dict.fromkeys(all_win, -1))
    run = lab.play(episode, lab.POLICIES["random_confirm"], 6)
    assert len(run.tests) == 5 and run.confirmation.net_bp < 0
    assert run.choice is None
    assert lab.play(episode, lab.POLICIES["random"], 6).choice is not None


@pytest.mark.parametrize(
    "options",
    [
        {"budget": 1},
        {"budget": 13},
        {"seed": -1},
        {"trials_per_world": 0},
        {"seed": True},
        {"experiment": "../bad"},
    ],
)
def test_invalid_design(options):
    with pytest.raises(ValueError):
        spec(**options)


def test_diversity_and_follow_up_obey_their_policies():
    episode = lab.generate("shift", 10)
    candidates = {c.key: c.family for c in episode.candidates}
    for p in ("diverse", "diverse_memory"):
        d = lab.play(episode, lab.POLICIES[p], 6)
        assert len({candidates[t.key] for t in d.tests[:4]}) == 4
    d = lab.play(
        replace(episode, development=dict.fromkeys(candidates, 10)),
        lab.POLICIES["follow_up"],
        6,
    )
    assert len({candidates[t.key] for t in d.tests[:3]}) == 1


def test_only_one_nominee_can_clear_the_confirmation_threshold():
    episode = lab.generate("null", seed=2)
    positive = dict.fromkeys(episode.truth, 1)
    episode = replace(episode, development=positive, confirm=positive)
    assert lab.play(episode, lab.POLICIES["memory"], 6).choice
    assert not lab.play(episode, lab.POLICIES["strict_memory"], 6).choice
    with pytest.raises(ValueError):
        lab.play(episode, lab.POLICIES["memory"], 0)


def test_synthetic_registry_preserves_frozen_inputs_and_replays(tmp_path):
    one, two = tmp_path / "a", tmp_path / "b"
    registry.register_benchmark(one, spec())
    registry.register_benchmark(two, spec())
    assert registry.history(one) == []
    assert registry.history(one, synthetic=True)[0]["state"] == "registered"
    result = registry.run(one, "pilot")
    assert result == registry.run(two, "pilot")
    assert result["evidence"] == "synthetic_only"
    assert set(result["worlds"]) == set(lab.WORLDS)
    assert registry.history(one, synthetic=True)[0]["result"] == result
    assert registry.history(one, synthetic=True, before="pilot") == []
    assert registry.history(one) == []
    with pytest.raises(ValueError):
        registry.register_benchmark(one, spec(seed=4321))
    with pytest.raises(ValueError):
        registry.run(one, "pilot")
    for world, summary in result["worlds"].items():
        assert set(summary) == set(lab.POLICIES)
        assert summary["random_confirm"]["paired_delta_bp"] == 0
        assert summary["random_confirm"]["paired_se_bp"] == 0
        assert summary["keep"]["regret_bp"] == (0 if world == "null" else 16)
        assert summary["keep"]["keep_pct"] == 100
    for name in ("choices.jsonl", "grades.jsonl"):
        file = one / "runs" / "pilot" / name
        assert file.read_bytes() == (two / "runs" / "pilot" / name).read_bytes()
        rows = [json.loads(line) for line in file.read_text().splitlines()]
        assert len(rows) == spec().trials_per_world * len(lab.WORLDS)
        assert all(("truth" in r) == (name == "grades.jsonl") for r in rows)


def test_synthetic_cli(tmp_path, monkeypatch, capsys):
    import sys
    from archer.experiments.__main__ import main

    def call(*args):
        monkeypatch.setattr(
            sys, "argv", ["experiments", str(tmp_path), *map(str, args)]
        )
        main()
        return capsys.readouterr().out

    cfg = tmp_path / "design.json"
    cfg.write_text(spec().model_dump_json())
    digest = call("register-benchmark", cfg).strip()
    cfg.unlink()
    result = json.loads(call("run", "pilot"))
    (record,) = json.loads(call("history", "--synthetic"))
    assert digest == record["registration_sha256"] and result == record["result"]
    assert json.loads(call("history")) == []
