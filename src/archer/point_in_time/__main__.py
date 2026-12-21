"""Run and audit a dated US equity universe without changing fixed-basket behavior."""

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from ..allocation import EqualWeight, InverseVolatility, TopTwo
from ..data.store import sha256_file, write_json_atomic
from ..portfolio import PortfolioStrategy
from ..sessions import advance
from .events import Tape, read_events
from .paper import Account, execute, propose
from .screen import Rules, screen


def prepare(path: Path, output: Path) -> tuple[Tape, str]:
    digest = sha256_file(path)
    tape = Tape(read_events(path))
    if sha256_file(path) != digest:
        raise ValueError("Input changed during read.")
    output.mkdir(parents=True, exist_ok=False)
    (output / ".gitignore").write_text("*\n", encoding="utf8")
    return tape, digest


def run(
    path: Path,
    output: Path,
    *,
    start: date,
    end: date,
    rules: Rules,
    policy: PortfolioStrategy,
    capital: float = 100000,
    cost_bp: float = 10,
    interval: int = 21,
) -> None:
    if not (
        start <= end
        and 0 < capital < float("inf")
        and 0 <= cost_bp < 10000
        and interval >= 1
    ):
        raise ValueError("Invalid simulation parameters.")
    advance(start, 0)
    advance(end, 0)
    tape, digest = prepare(path, output)
    day = 0
    fees = turnover = 0.0
    previous: tuple[str, ...] = ()
    account = Account(capital)
    session = start
    with (output / "journal.jsonl").open("x", encoding="utf8") as stream:

        def emit(record: dict[str, object]) -> None:
            stream.write(json.dumps(record, allow_nan=False) + "\n")
            stream.flush()

        while session <= end:
            view = screen(tape, session, rules)
            due = day % interval == 0 or view.eligible != previous
            try:
                order = propose(view, account, policy, due)
            except ValueError as exc:
                emit(
                    {
                        "blocked": str(exc),
                        "screen": view.model_dump(mode="json"),
                        "last_nav": account.nav,
                    }
                )
                raise
            emit(
                {
                    "screen": view.model_dump(mode="json"),
                    "rebalance": due,
                    "order": order.model_dump(mode="json")
                    if order is not None
                    else "cash",
                }
            )
            try:
                result = execute(tape, account, view, order, cost_bp)
            except ValueError as exc:
                emit(
                    {
                        "blocked": str(exc),
                        "trade_on": str(view.trade_on),
                        "last_nav": account.nav,
                    }
                )
                raise
            account = result.account
            fees += result.fee
            turnover += sum(map(abs, result.traded_usd.values()))
            emit(
                {
                    "session": str(view.trade_on),
                    "cash": account.cash,
                    "wealth": account.nav,
                    "positions": [x.model_dump() for x in account.holdings],
                    "trades": result.traded_usd,
                    "terminal_proceeds": result.proceeds,
                    "fee": result.fee,
                }
            )
            previous = view.eligible
            session = view.trade_on
            day += 1
    write_json_atomic(
        dict(
            start_decision=str(start),
            end_decision=str(end),
            last_mark=str(session),
            sessions=day,
            capital=capital,
            ending_wealth=account.nav,
            net_profit=account.nav - capital,
            fees=fees,
            traded_value=turnover,
            cost_bp=cost_bp,
            interval=interval,
            policy=type(policy).__name__,
            rules=rules.model_dump(),
            input_sha256=digest,
        ),
        output / "report.json",
    )


def main() -> None:
    policies: dict[str, PortfolioStrategy] = {
        "equal": EqualWeight(),
        "inverse_vol": InverseVolatility(),
        "top_two": TopTwo(),
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--end", type=date.fromisoformat)
    mode.add_argument("--screen-only", action="store_true")
    parser.add_argument(
        "--at",
        type=datetime.fromisoformat,
        help="Screen observation timestamp with offset",
    )
    parser.add_argument("--policy", choices=policies, default="equal")
    parser.add_argument("--order-usd", type=float, default=100000)
    parser.add_argument("--participation-bp", type=float, default=100)
    parser.add_argument("--min-closes", type=int, default=253)
    parser.add_argument("--cost-bp", type=float, default=10)
    args = parser.parse_args()
    rules = Rules(
        min_closes=args.min_closes,
        order_usd=args.order_usd,
        participation_bp=args.participation_bp,
    )
    if args.screen_only:
        tape, digest = prepare(args.events, args.output)
        view = screen(tape, args.start, rules, at=args.at)
        write_json_atomic(
            dict(
                input_sha256=digest,
                rules=rules.model_dump(),
                complete=view.complete,
                screen=view.model_dump(mode="json"),
            ),
            args.output / "screen.json",
        )
        return
    if args.at is not None:
        parser.error("--at requires --screen-only")
    run(
        args.events,
        args.output,
        start=args.start,
        end=args.end,
        rules=rules,
        policy=policies[args.policy],
        cost_bp=args.cost_bp,
    )


if __name__ == "__main__":
    main()
