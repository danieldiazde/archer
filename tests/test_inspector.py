import json
from pathlib import Path

import pytest
from test_baskets import bar

from archer.allocation import EqualWeight
from archer.baskets import BasketPlan, compare_baskets
from archer.operations.__main__ import render
from archer.operations.replay import timeline
from archer.strategy import Abstain


class Skip:
    def decide(self, snapshot):
        return Abstain(kind="abstain", snapshot_id=snapshot.snapshot_id)


@pytest.fixture
def folder(tmp_path):
    panel = [bar(asset, i, price=10 + i) for i in range(5) for asset in ("A", "B")]
    out = tmp_path / "experiment"
    compare_baskets(
        panel,
        out,
        first_fill=panel[2].session,
        capital=1000,
        candidates={
            "occasionally": BasketPlan(Skip(), 2),
            "paid": BasketPlan(EqualWeight(), 1, daily_expense=1.0),
        },
    )
    return out


def test_scheduled_abstention_differs_from_no_review(folder):
    view = timeline(folder)
    first, second, *_ = view["days"]
    assert first["books"]["occasionally"]["order"]["kind"] == "abstain"
    assert second["books"]["occasionally"]["order"] is None
    assert first["books"]["paid"]["fee"] > 0
    assert second["books"]["paid"]["expense"] == 2
    assert second["books"]["paid"]["wealth"] == pytest.approx(
        second["books"]["equal"]["wealth"] - 2
    )
    assert first["session"] == second["decision"]


@pytest.mark.parametrize(
    "change", ["trade", "mismatch", "truncated", "extra", "inputs"]
)
def test_inconsistent_records_block_export(folder, change):
    path = folder / "events.jsonl"
    rows = list(map(json.loads, path.read_text().splitlines()))
    if change == "trade":
        next(r for r in rows if "fill" in r)["fill"]["fee"] += 1
    elif change == "mismatch":
        rows[1]["order"]["snapshot_id"] = "other"
    elif change == "inputs":
        rows[1]["snapshot"]["assets"][0]["current_weight_bp"] = 123
    elif change == "truncated":
        rows.pop()
    else:
        rows.append(rows[-1])
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(ValueError):
        render(folder / "out.html", {}, folder)
    assert not (folder / "out.html").exists()


def test_export_escapes_data_and_refuses_overwrite(folder: Path):
    path = folder / "out.html"
    payload = "</script><script>alert(1)</script>"
    render(path, {"version": payload}, folder)
    html = path.read_text()
    assert payload not in html and "__ARCHER_DATA__" not in html
    assert (
        json.loads(html.split('id="data">')[1].split("</script>")[0])["status"][
            "version"
        ]
        == payload
    )
    with pytest.raises(FileExistsError):
        render(path, {}, None)
