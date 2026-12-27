"""Strict rules for everything that is saved."""

import pytest
from pydantic import ValidationError

from archer.records import Contract, Identifier, load_object


class Row(Contract):
    name: Identifier
    shares: int
    price: float


GOOD = {"name": "a", "shares": 1, "price": 2.0}


@pytest.mark.parametrize(
    "change",
    [
        {"shares": "1"},
        {"shares": 1.0},
        {"shares": True},
        {"price": float("nan")},
        {"price": float("inf")},
        {"name": ""},
        {"name": "  "},
        {"surprise": 1},
    ],
)
def test_nothing_is_guessed_or_ignored(change):
    Row(**GOOD)
    with pytest.raises(ValidationError):
        Row(**(GOOD | change))


def test_a_record_cannot_change_and_is_checked_again_when_reused():
    row = Row(**GOOD)
    with pytest.raises(ValidationError):
        row.shares = 2
    with pytest.raises(ValidationError):
        Row.model_validate(row.model_copy(update={"shares": "2"}))


def test_a_repeated_field_is_refused_at_any_depth():
    assert load_object('{"a": {"b": 1}}') == {"a": {"b": 1}}
    for raw in ('{"a": 1, "a": 2}', b'{"a": [{"b": 1, "b": 1}]}'):
        with pytest.raises(ValueError, match="Duplicate"):
            load_object(raw)
    with pytest.raises(ValueError, match="object"):
        load_object("[1]")
