import csv
import json
import sys
from datetime import date
from pathlib import Path

import pytest

from archer.baselines import FixedWeight, Reversal, Trend
from archer.compare import Plan, compare, main
from archer.ledger import Bar
from archer.sessions import advance
from archer.strategy import Snapshot, Target, validate_decision


def test_only_available_evidence_can_be_cited() -> None:
    s = Snapshot(
        snapshot_id="abc", asset="X", as_of=date(2020, 1, 2), current_weight_bp=0
    )
    for evidence in ("forecast_daily_variance", "return_21", "return_252"):
        with pytest.raises(ValueError, match="absent"):
            validate_decision(
                Target(
                    kind="target",
                    snapshot_id="abc",
                    target_weight_bp=5000,
                    evidence=(evidence,),
                ),
                s,
            )
    with pytest.raises(ValueError):
        Snapshot.model_validate(s.model_copy(update={"forecast_daily_variance": 0.0}))


def bars(n: int = 3) -> list[Bar]:
    return [
        Bar(asset="X", session=advance(date(2023, 1, 3), i), open=100, close=100)
        for i in range(n)
    ]


def test_no_overnight_gain_before_first_fill_and_fees_once(tmp_path: Path) -> None:
    tape = bars()
    tape[1] = tape[1].model_copy(update={"open": 200.0, "close": 220.0})
    tape[2] = tape[2].model_copy(update={"open": 180.0, "close": 180.0})
    dest = tmp_path / "trial"
    results = compare(
        tape,
        dest,
        first_fill=tape[1].session,
        capital=10000,
        cost_bp=10,
        candidates={
            "clone": Plan(FixedWeight(), None, fixed_weight_bp=10000),
            "paid": Plan(FixedWeight(), None, daily_expense=2, fixed_weight_bp=10000),
        },
    )
    assert results["buy_hold"]["ending_wealth"] == pytest.approx(
        10000 / 1.001 * 180 / 200
    )
    assert results["buy_hold"]["fees"] == pytest.approx(10 / 1.001)
    assert results["buy_hold"]["max_drawdown_pct"] == pytest.approx(
        100 * (1 - 180 / 220)
    )
    assert results["clone"] == results["buy_hold"]
    assert results["paid"]["vs_buy_hold"] == pytest.approx(-4)
    assert results["paid"]["operating_expenses"] == 4
    assert results["cash"]["net_profit"] == 0
    assert json.loads((dest / "report.json").read_text())["scores"] == results
    with (dest / "wealth.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 and all(r["clone"] == r["buy_hold"] for r in rows)
    with pytest.raises(FileExistsError):
        compare(tape, dest, first_fill=tape[1].session, candidates={})


def test_no_lookahead_in_signals_or_trade_schedule(tmp_path: Path) -> None:
    tape = bars(276)
    tape[252] = tape[252].model_copy(update={"close": 110.0})
    for label, shock in [("crash", 10.0), ("rally", 200.0)]:
        tape[253] = tape[253].model_copy(update={"close": shock})
        compare(
            tape,
            tmp_path / label,
            first_fill=tape[253].session,
            cost_bp=0,
            candidates={"trend": Plan(Trend()), "reverse": Plan(Reversal())},
        )

    def decisions(run: str, name: str) -> list[dict]:
        lines = (tmp_path / run / f"{name}.jsonl").read_text().splitlines()
        return [json.loads(x)["decision"] for x in lines[1::2]]

    rising = decisions("rally", "trend")
    assert rising[0] == decisions("crash", "trend")[0]
    assert rising[0]["snapshot"]["return_252"] == pytest.approx(0.1)
    assert rising[0]["final_weight_bp"] == 10000
    assert decisions("rally", "reverse")[0]["final_weight_bp"] == 0
    assert [i for i, d in enumerate(rising) if d["original"]["kind"] == "target"] == [
        0,
        21,
    ]


def test_corporate_actions_and_cash_are_separate(tmp_path: Path) -> None:
    tape = bars(24)
    for i in range(1, len(tape)):
        tape[i] = tape[i].model_copy(update={"open": 49.0, "close": 49.0})
    tape[1] = tape[1].model_copy(update={"split": 2.0, "dividend_per_old_share": 2.0})
    tape[-1] = tape[-1].model_copy(update={"cash_return_bp": 100.0})
    scores = compare(
        tape,
        tmp_path / "trial",
        first_fill=tape[22].session,
        capital=10000,
        cost_bp=0,
        candidates={"reverse": Plan(Reversal())},
    )
    assert scores["cash"]["net_profit"] == pytest.approx(100)
    assert scores["reverse"]["traded_value"] == 0
    assert scores["fixed60"]["net_profit"] == pytest.approx(40)
    assert scores["buy_hold"]["net_profit"] == 0


@pytest.mark.parametrize(
    "problem", ["gap", "asset", "duplicate", "unavailable", "collision", "invalid_path"]
)
def test_reject_invalid_comparisons(tmp_path: Path, problem: str) -> None:
    tape = bars(4)
    candidates = {}
    if problem == "gap":
        del tape[2]
    elif problem == "asset":
        tape[2] = tape[2].model_copy(update={"asset": "Y"})
    elif problem == "duplicate":
        tape[2] = tape[1]
    elif problem == "unavailable":
        candidates = {"early": Plan(Trend())}
    else:
        candidates = {"cash" if problem == "collision" else "../oops": Plan(Trend())}
    with pytest.raises(ValueError):
        compare(
            tape, tmp_path / "bad", first_fill=tape[1].session, candidates=candidates
        )
    assert not (tmp_path / "bad" / "report.json").exists()


def test_cli_on_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tape = bars(255)
    file = tmp_path / "bars.csv"
    with file.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "asset",
                "session",
                "open",
                "close",
                "split",
                "dividend_per_old_share",
                "cash_return_bp",
            ]
        )
        for bar in tape:
            writer.writerow(["X", bar.session, 100, 100, 1, 0, 0])
    dest = tmp_path / "output"
    monkeypatch.setattr(
        sys,
        "argv",
        ["compare", str(file), str(dest), "--first-fill", str(tape[253].session)],
    )
    main()
    report = json.loads((dest / "report.json").read_text())
    assert report["sessions"] == 2
    assert report["scores"]["trend"]["net_profit"] == 0
    assert report["scores"]["buy_hold"]["net_profit"] < 0


def test_cer_contrast_includes_both_variances(tmp_path: Path) -> None:
    tape = bars()
    tape[1] = tape[1].model_copy(update={"close": 110.0})
    tape[2] = tape[2].model_copy(update={"close": 99.0})
    scores = compare(
        tape, tmp_path / "cer", first_fill=tape[1].session, cost_bp=0, candidates={}
    )
    # Returns of +10% and -10% have zero mean and sample variance 0.02.
    assert scores["buy_hold"]["cer_vs_cash_bp"] == pytest.approx(
        -1.5 * 0.02 * 252 * 10000
    )
    assert scores["fixed60"]["cer_vs_buy_hold_bp"] == pytest.approx(
        -scores["buy_hold"]["cer_vs_fixed60_bp"]
    )
