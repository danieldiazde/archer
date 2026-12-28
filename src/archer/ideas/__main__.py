"""Check idea cards: python -m archer.ideas cards.json"""

import argparse
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from ..events.edgar import NEW_YORK
from ..records import load_object
from .check import Card, check, counted, describe

STUDIES = Path(__file__).parents[3] / "docs" / "studies"


def read(path: Path) -> list[Card]:
    """The cards of a file: {"cards": [...]}. A wrong card names its fields."""
    record = load_object(path.read_bytes())
    if set(record) != {"cards"} or not record["cards"]:
        raise SystemExit('The file must look like {"cards": [...]} with a card.')
    cards, wrong = [], []
    for number, raw in enumerate(record["cards"], start=1):
        try:
            cards.append(Card.model_validate(raw))
        except ValidationError as error:
            for one in error.errors():
                field = ".".join(map(str, one["loc"])) or "card"
                wrong.append(f"Card {number}, {field}: {one['msg']}")
    if wrong:
        raise SystemExit("\n".join(wrong))
    names = [card.name for card in cards]
    if repeated := sorted({name for name in names if names.count(name) > 1}):
        raise SystemExit(f"These names appear twice: {', '.join(repeated)}")
    return cards


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cards", type=Path)
    parser.add_argument(
        "--cases", type=Path, help="cases.json of the private runner, to count cases"
    )
    args = parser.parse_args()
    known = frozenset(p.stem for p in STUDIES.glob("*.md") if p.stem != "template")
    if not known:
        raise SystemExit("Run this from a copy of the repository, with its docs.")
    today = datetime.now(NEW_YORK).date()
    cards = read(args.cards)
    if args.cases:
        catalogue = load_object(args.cases.read_bytes())
        cards = [counted(card, catalogue) for card in cards]
        for card in cards:
            if card.filings:
                print(f"{card.name}: {card.cases_a_year:,.0f} cases a year counted.")
    print(describe([check(card, known, today) for card in cards]))


if __name__ == "__main__":
    main()
