"""Project existing fixed-basket records into an inspectable, read-only timeline."""

import json
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from ..allocation import EqualWeight, InverseVolatility, TopTwo
from ..journal import load_object
from ..ledger import Bar
from ..portfolio import (
    Allocation,
    Portfolio,
    PortfolioSnapshot,
    Settlement,
    decide,
    settle,
)
from ..strategy import Abstain

_BARS = TypeAdapter(tuple[Bar, ...])
_ORDER = TypeAdapter(Allocation | Abstain)


def _checked(condition: bool) -> None:
    if not condition:
        raise ValueError("Basket report and decision journal disagree")


def timeline(folder: Path) -> dict[str, Any]:
    report = load_object((folder / "report.json").read_bytes())
    plans = report["plans"]
    days: list[dict[str, Any]] = []
    with (folder / "events.jsonl").open(encoding="utf8") as stream:

        def read() -> dict[str, Any]:
            raw = stream.readline()
            if not raw:
                raise ValueError("Truncated basket journal")
            return load_object(raw)

        header = read()
        opening = Portfolio.model_validate_json(json.dumps(header["opening"]))
        assets = [h.asset for h in opening.holdings]
        names = header["books"]
        _checked(
            assets == report["assets"]
            and names == list(plans)
            and {"cash", "equal", "buy_hold"} <= set(names)
            and report["execution"] in {"next_open", "next_adjusted_close_proxy"}
            and header["cost_bp"] == report["cost_bp"]
            and opening.nav == report["capital"]
        )
        states = dict.fromkeys(names, opening)
        for i in range(report["sessions"]):
            decisions = {}
            for name in names:
                interval = plans[name]["interval"]
                if i and (interval is None or i % interval):
                    continue
                record = read()
                view = PortfolioSnapshot.model_validate_json(
                    json.dumps(record["snapshot"])
                )
                order = _ORDER.validate_json(json.dumps(record["order"]))
                _checked(
                    record["book"] == name
                    and view.as_of == states[name].session
                    and view.snapshot_id == order.snapshot_id == f"{name}-{view.as_of}"
                    and [v.asset for v in view.assets] == assets
                )
                if isinstance(order, Allocation):
                    _checked({w.asset for w in order.weights} == set(assets))
                for asset, holding in zip(
                    view.assets, states[name].holdings, strict=True
                ):
                    actual = 10000 * (holding.shares * holding.close / states[name].nav)
                    _checked(asset.current_weight_bp == actual)
                # Recheck deterministic decisions before explaining their selection.
                strategy = plans[name]["strategy"]
                if strategy == "TopTwo":
                    _checked(order == decide(TopTwo(), view))
                elif strategy == "InverseVolatility":
                    _checked(order == decide(InverseVolatility(), view))
                elif strategy == "EqualWeight":
                    _checked(
                        order == decide(EqualWeight(plans[name]["budget_bp"]), view)
                    )
                decisions[name] = (view, order)
            bars = _BARS.validate_json(json.dumps(read()["market"]))
            books = {}
            decision_day = states[names[0]].session
            for name in names:
                before = states[name]
                row = read()
                snapshot_id = f"{name}-{before.session}"
                _checked(row["book"] == name and row["snapshot_id"] == snapshot_id)
                signal = None
                if name in decisions:
                    snapshot, proposal = decisions[name]
                    signal = snapshot.model_dump(mode="json")
                else:
                    proposal = Abstain(kind="abstain", snapshot_id=snapshot_id)
                fill = settle(before, proposal, bars, report["cost_bp"])
                _checked(
                    fill == Settlement.model_validate_json(json.dumps(row["fill"]))
                )
                states[name] = fill.after
                expense = (i + 1) * plans[name]["daily_expense"]
                books[name] = dict(
                    signal=signal,
                    order=proposal.model_dump(mode="json") if signal else None,
                    fee=fill.fee,
                    expense=expense,
                    wealth=fill.after.nav - expense,
                    cash=fill.after.cash,
                    trades=fill.traded_values,
                    shares=[h.shares for h in fill.after.holdings],
                )
            days.append(
                dict(
                    decision=str(decision_day),
                    session=str(bars[0].session),
                    opens=[b.open for b in bars],
                    closes=[b.close for b in bars],
                    books=books,
                )
            )
        _checked(
            not stream.read().strip()
            and bool(days)
            and days[0]["session"] == report["first_fill"]
            and days[-1]["session"] == report["last_mark"]
        )
        for name in names:
            _checked(
                days[-1]["books"][name]["wealth"]
                == report["scores"][name]["ending_wealth"]
            )
    return dict(
        assets=assets,
        days=days,
        plans=plans,
        capital=report["capital"],
        cost_bp=report["cost_bp"],
        execution=report["execution"],
        bar_sha256=report["bar_sha256"],
    )
