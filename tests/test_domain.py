"""Tests for the Transaction type."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from penniless.domain import Transaction


def make_transaction() -> Transaction:
    """Build one valid transaction. Tests change single fields."""
    return Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="Transit",
        amount=Decimal("-38.00"),
    )


# Rules that the constructor enforces


def test_rejects_datetime_as_started_on() -> None:
    """A datetime is a kind of date, but the constructor raises TypeError."""
    with pytest.raises(TypeError, match="started_on"):
        replace(
            make_transaction(), started_on=datetime(2026, 10, 1, 18, 48, 18, tzinfo=UTC)
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("amount", Decimal("NaN"), id="nan"),
        pytest.param("amount", Decimal("Infinity"), id="infinity"),
        pytest.param("amount", Decimal("1.005"), id="three-decimal-places"),
        pytest.param("amount", Decimal("1E+16"), id="amount-at-limit"),
        pytest.param("amount", Decimal("-1E+16"), id="negative-amount-at-limit"),
        pytest.param("amount", Decimal("1E+30"), id="amount-above-precision"),
        pytest.param("account", "", id="empty-account"),
        pytest.param("account", "   ", id="blank-account"),
    ],
)
def test_rejects_bad_values(field: str, value: object) -> None:
    """A value of the correct type with bad content raises ValueError.

    The message names the field.
    """
    with pytest.raises(ValueError, match=field):
        replace(make_transaction(), **{field: value})


def test_allows_zero_amount_and_empty_description() -> None:
    """A zero amount and an empty description are valid."""
    t = replace(make_transaction(), amount=Decimal(0), description="")

    assert t.amount == Decimal(0)
    assert t.description == ""


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        pytest.param(Decimal("12.3"), "12.30", id="one-decimal-place"),
        pytest.param(Decimal(5000), "5000.00", id="no-decimal-places"),
        pytest.param(Decimal("1.000"), "1.00", id="trailing-zero"),
        pytest.param(Decimal("1E+2"), "100.00", id="positive-exponent"),
        pytest.param(
            Decimal("1234567890123456.78" + "0" * 25),
            "1234567890123456.78",
            id="many-trailing-zeros",
        ),
    ],
)
def test_stores_amount_with_two_decimal_places(amount: Decimal, expected: str) -> None:
    """An amount is valid if its value has at most 2 decimal places.

    The text of the amount can show fewer decimal places, or more decimal
    places if they are zeros. The constructor stores the same value with
    exactly 2 decimal places.
    """
    t = replace(make_transaction(), amount=amount)

    assert str(t.amount) == expected
    assert t.amount.as_tuple().exponent == -2


@pytest.mark.parametrize(
    "amount",
    [
        pytest.param(Decimal("9999999999999999.99"), id="largest"),
        pytest.param(Decimal("-9999999999999999.99"), id="smallest"),
    ],
)
def test_allows_amount_just_below_limit(amount: Decimal) -> None:
    """An amount is valid if its absolute value is less than 10^16."""
    t = replace(make_transaction(), amount=amount)

    assert t.amount == amount
