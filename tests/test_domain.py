"""Tests for the core types."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from penniless.domain import ExportRow, IngestedExport, SourceRow, Transaction


def make_transaction() -> Transaction:
    """Build one valid transaction. Tests change single fields."""
    return Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="Transit",
        amount=Decimal("-38.00"),
        identity_key="2026-10-01 08:02:11|Card Payment|-38.00|0.00|1",
        source_row=SourceRow(sha256="a" * 64, line=2),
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
        pytest.param("identity_key", "", id="empty-identity-key"),
        pytest.param("identity_key", " \t", id="blank-identity-key"),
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


def test_transactions_from_different_sources_are_equal() -> None:
    """Equality ignores the source. Each other field still counts."""
    t = make_transaction()
    from_other_export = replace(t, source_row=SourceRow(sha256="b" * 64, line=7))

    assert from_other_export == t
    assert hash(from_other_export) == hash(t)
    assert replace(from_other_export, description="Transit SL") != t


# IngestedExport

SHA256_OF_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def make_export() -> IngestedExport:
    """Build one valid ingested export. Tests change single fields."""
    return IngestedExport(
        sha256=SHA256_OF_ABC,
        name="revolut-export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="revolut-a",
        source="Revolut CSV",
    )


def test_ingested_export_allows_a_time_zone_other_than_utc() -> None:
    """Any time zone is valid. The time stays the same."""
    stockholm_winter = timezone(timedelta(hours=1))
    ingested_at = datetime(2026, 12, 17, 11, 0, tzinfo=stockholm_winter)

    export = replace(make_export(), ingested_at=ingested_at)

    assert export.ingested_at == datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", b"ab" * 32, id="sha256-bytes"),
        pytest.param("name", None, id="name-none"),
        pytest.param("account", None, id="account-none"),
        pytest.param("source", None, id="source-none"),
        pytest.param("ingested_at", date(2026, 12, 17), id="ingested-at-date"),
        pytest.param("ingested_at", "2026-12-17T10:00:00+00:00", id="ingested-at-str"),
    ],
)
def test_ingested_export_rejects_wrong_kinds(field: str, value: object) -> None:
    """A value of the wrong type raises TypeError. The message names the field."""
    with pytest.raises(TypeError, match=field):
        replace(make_export(), **{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", "", id="empty-sha256"),
        pytest.param("sha256", SHA256_OF_ABC[:-1], id="sha256-too-short"),
        pytest.param("sha256", SHA256_OF_ABC + "0", id="sha256-too-long"),
        pytest.param("sha256", SHA256_OF_ABC.upper(), id="sha256-uppercase"),
        pytest.param("sha256", "g" * 64, id="sha256-not-hexadecimal"),
        pytest.param("sha256", SHA256_OF_ABC[:-1] + "\n", id="sha256-newline"),
        pytest.param("name", "", id="empty-name"),
        pytest.param("name", "   ", id="blank-name"),
        pytest.param("account", "", id="empty-account"),
        pytest.param("account", "   ", id="blank-account"),
        pytest.param("source", "", id="empty-source"),
        pytest.param("source", "   ", id="blank-source"),
        pytest.param(
            "ingested_at",
            datetime.fromisoformat("2026-12-17T10:00:00"),
            id="ingested-at-no-time-zone",
        ),
    ],
)
def test_ingested_export_rejects_bad_values(field: str, value: object) -> None:
    """A value of the correct type with bad content raises ValueError.

    The message names the field.
    """
    with pytest.raises(ValueError, match=field):
        replace(make_export(), **{field: value})


# ExportRow


def test_export_row_keeps_the_cells_in_column_order() -> None:
    """The cells keep their text and the order of the columns."""
    export_row = ExportRow(line=2, cells={"Type": "Deposit", "Amount": " 5000.00 "})

    assert export_row.line == 2
    assert list(export_row.cells.items()) == [
        ("Type", "Deposit"),
        ("Amount", " 5000.00 "),
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("line", True, id="line-bool"),
        pytest.param("line", 2.0, id="line-float"),
        pytest.param("line", "2", id="line-str"),
        pytest.param("cells", [("Type", "Deposit")], id="cells-list"),
        pytest.param("cells", {1: "Deposit"}, id="cells-column-int"),
        pytest.param("cells", {"Type": None}, id="cells-text-none"),
    ],
)
def test_export_row_rejects_wrong_kinds(field: str, value: object) -> None:
    """A value of the wrong type raises TypeError. The message names the field."""
    with pytest.raises(TypeError, match=field):
        replace(ExportRow(line=2, cells={}), **{field: value})


@pytest.mark.parametrize("line", [0, -1])
def test_export_row_rejects_a_line_before_the_first(line: int) -> None:
    """The first line of a file is line 1."""
    with pytest.raises(ValueError, match="line"):
        ExportRow(line=line, cells={})


# SourceRow


def test_source_row_keeps_its_export_and_line() -> None:
    """A source row names the export by its sha256 and the row by its line."""
    source = SourceRow(sha256=SHA256_OF_ABC, line=2)

    assert source.sha256 == SHA256_OF_ABC
    assert source.line == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", b"ab" * 32, id="sha256-bytes"),
        pytest.param("sha256", None, id="sha256-none"),
        pytest.param("line", True, id="line-bool"),
        pytest.param("line", 2.0, id="line-float"),
        pytest.param("line", "2", id="line-str"),
    ],
)
def test_source_row_rejects_wrong_kinds(field: str, value: object) -> None:
    """A value of the wrong type raises TypeError. The message names the field."""
    with pytest.raises(TypeError, match=field):
        replace(SourceRow(sha256=SHA256_OF_ABC, line=2), **{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", "", id="empty-sha256"),
        pytest.param("sha256", SHA256_OF_ABC[:-1], id="sha256-too-short"),
        pytest.param("sha256", SHA256_OF_ABC.upper(), id="sha256-uppercase"),
        pytest.param("line", 0, id="line-zero"),
        pytest.param("line", -1, id="line-negative"),
    ],
)
def test_source_row_rejects_bad_values(field: str, value: object) -> None:
    """A value of the correct type with bad content raises ValueError.

    The message names the field.
    """
    with pytest.raises(ValueError, match=field):
        replace(SourceRow(sha256=SHA256_OF_ABC, line=2), **{field: value})
