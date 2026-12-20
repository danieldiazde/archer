from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest

from archer.risk import Feedback, RiskReview, review
from archer.strategy import Abstain, Snapshot, Target

CASE = Snapshot(
    snapshot_id="s1",
    as_of=date(2026, 12, 18),
    asset="SPY",
    current_weight_bp=1000,
    forecast_daily_variance=0.0002,
)
PASS = Abstain(kind="abstain", snapshot_id="s1")


def target(bp: int) -> Target:
    return Target(
        kind="target",
        snapshot_id="s1",
        target_weight_bp=bp,
        evidence=("forecast_daily_variance",),
    )


@pytest.mark.parametrize(
    "revision,final", [(0, 0), (1500, 1500), (2000, 2000), (3500, 2000), (7000, 2000)]
)
def test_one_revision_then_hard_cap(revision: int, final: int) -> None:
    agent = Mock(return_value=target(revision))
    result = review(CASE, target(7000), cap_bp=2000, reconsider=agent)
    agent.assert_called_once_with(CASE, target(7000), result.feedback)
    assert isinstance(result.feedback, Feedback)
    assert result.feedback.cap_bp == 2000
    assert result.original == target(7000)
    assert result.revision == target(revision)
    assert result.final_weight_bp == final
    assert result.direct_cap_bp == 2000


def test_no_retry_at_limit_or_on_abstention() -> None:
    agent = Mock()
    for original in (target(0), target(2000), PASS):
        result = review(CASE, original, cap_bp=2000, reconsider=agent)
        assert result.feedback is None
        assert result.final_weight_bp == result.direct_cap_bp
    agent.assert_not_called()


def test_direct_cap_control() -> None:
    result = review(CASE, target(7000), cap_bp=2000)
    assert result.final_weight_bp == result.direct_cap_bp == 2000
    assert result.feedback is None


def test_abstention_is_not_an_exit() -> None:
    result = review(CASE, target(7000), cap_bp=2000, reconsider=Mock(return_value=PASS))
    assert result.revision == PASS
    assert result.error is None
    assert result.final_weight_bp == 1000


@pytest.mark.parametrize(
    "agent",
    [
        Mock(return_value=target(1000).model_copy(update={"target_weight_bp": -1})),
        Mock(return_value=Abstain(kind="abstain", snapshot_id="old")),
        Mock(side_effect=TimeoutError()),
        Mock(side_effect=RuntimeError()),
    ],
)
def test_failed_revision_cannot_increase_exposure(agent: Mock) -> None:
    result = review(CASE, target(7000), cap_bp=2000, reconsider=agent)
    assert result.error is not None
    assert result.revision is None
    assert result.final_weight_bp == 1000


def test_overweight_holdings_still_capped_on_abstention() -> None:
    overweight = CASE.model_copy(update={"current_weight_bp": 3000})
    assert review(overweight, PASS, cap_bp=2000).final_weight_bp == 2000


def test_bad_inputs_rejected_before_feedback() -> None:
    agent = Mock()
    with pytest.raises(ValueError):
        review(CASE, target(7000), cap_bp=-1, reconsider=agent)
    with pytest.raises(ValueError):
        review(
            CASE,
            Abstain(kind="abstain", snapshot_id="old"),
            cap_bp=2000,
            reconsider=agent,
        )
    agent.assert_not_called()


def test_journal_replays_without_agent_and_detects_changed_result(
    tmp_path: Path,
) -> None:
    journal = tmp_path / "reviews.jsonl"
    result = review(
        CASE, target(7000), cap_bp=2000, reconsider=Mock(return_value=target(1500))
    )
    control = review(CASE, target(7000), cap_bp=2000)
    result.append_to(journal)
    control.append_to(journal)
    lines = journal.read_text().splitlines()
    assert [RiskReview.replay(line) for line in lines] == [result, control]
    with pytest.raises(ValueError):
        RiskReview.replay(
            lines[0].replace('"final_weight_bp":1500', '"final_weight_bp":7000')
        )
