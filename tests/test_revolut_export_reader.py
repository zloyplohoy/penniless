"""Tests for the Revolut adapter of the ExportReader port.

Each export is written as text and encoded to bytes in one helper, so a test
shows the rows as they look in the file. The header is line 1, and the first
data row is line 2.
"""

import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.revolut_export_reader import RevolutExportReader
from penniless.domain import Transaction
from penniless.ports import ExportReader, InvalidExportError

ACCOUNT = "revolut-a"
HEADER = (
    "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,"
    "Balance"
)
FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"


def row(
    *,
    started: str = "2026-10-01 18:48:18",
    completed: str = "2026-10-02 13:50:16",
    description: str = "Pizza Place",
    amount: str = "-237.00",
    fee: str = "0.00",
    currency: str = "SEK",
    state: str = "COMPLETED",
    balance: str | None = None,
) -> str:
    """Make one row of a Revolut export. Tests change single fields.

    A completed row gets a completed date and a balance. Other rows get none,
    as in real exports.
    """
    is_completed = state == "COMPLETED"
    if balance is None:
        balance = "4685.33" if is_completed else ""
    completed_date = completed if is_completed else ""
    return (
        f"Card Payment,Current,{started},{completed_date},{description},"
        f"{amount},{fee},{currency},{state},{balance}"
    )


def export_of(*rows: str, header: str = HEADER) -> io.BytesIO:
    """Make an export from text lines."""
    return io.BytesIO("\n".join([header, *rows]).encode("utf-8"))


def assert_line_error(
    err: InvalidExportError, line: int, field: str, rest: str = ""
) -> None:
    """Check a row error through its attributes: the line, the field, a key word.

    The format of str(err) is tested once, in test_ports.py. These tests check
    only what the adapter decides, so a change to the format does not break them.
    """
    assert err.source == "Revolut CSV"
    assert err.line == line
    assert err.problem.startswith(f"{field} ")
    assert rest in err.problem


@pytest.fixture
def reader() -> ExportReader:
    """Build the adapter. The return type makes ty check that it fits the port."""
    return RevolutExportReader()


# Conversion to the core convention


def test_reads_completed_row(reader: ExportReader) -> None:
    """A completed row gives one transaction. The account comes from the caller.

    The started date gives started_on; its time is not used.
    """
    result = reader.read(export_of(row()), ACCOUNT)

    assert result == (
        Transaction(
            account=ACCOUNT,
            started_on=date(2026, 10, 1),
            description="Pizza Place",
            amount=Decimal("-237.00"),
        ),
    )


def test_amount_includes_fee(reader: ExportReader) -> None:
    """The fee is taken from the balance, so the amount is Amount minus Fee."""
    (transaction,) = reader.read(export_of(row(amount="-153.21", fee="1.53")), ACCOUNT)

    assert transaction.amount == Decimal("-154.74")


def test_keeps_file_order(reader: ExportReader) -> None:
    """Transactions come back in the order of the rows in the file.

    Revolut orders completed rows by completion time, not by started time
    (see docs/data-sources.md). Here the first row started later than the
    second row but completed first. The adapter must not sort the rows by
    started date, and the balance chain must follow the file order.
    """
    export = export_of(
        row(
            started="2026-10-12 08:02:11",
            description="Started later",
            amount="-38.00",
            balance="4647.33",
            completed="2026-10-12 08:02:11",
        ),
        row(
            started="2026-10-11 15:15:58",
            description="Started earlier",
            amount="-153.21",
            fee="1.53",
            balance="4492.59",
            completed="2026-10-14 11:06:23",
        ),
    )

    result = reader.read(export, ACCOUNT)

    assert result == (
        Transaction(
            account=ACCOUNT,
            started_on=date(2026, 10, 12),
            description="Started later",
            amount=Decimal("-38.00"),
        ),
        Transaction(
            account=ACCOUNT,
            started_on=date(2026, 10, 11),
            description="Started earlier",
            amount=Decimal("-154.74"),
        ),
    )


def test_header_only_export_gives_no_transactions(reader: ExportReader) -> None:
    """An export with no rows is valid and gives an empty tuple."""
    assert reader.read(export_of(), ACCOUNT) == ()


def test_does_not_close_the_stream(reader: ExportReader) -> None:
    """The caller owns the stream, so the adapter leaves it open."""
    export = export_of(row())

    reader.read(export, ACCOUNT)

    assert not export.closed


def test_reads_fixture_export(reader: ExportReader) -> None:
    """The synthetic fixture gives its five completed transactions.

    The fixture has a reverted row between completed rows, a pending row, a
    fee, and two equal purchases on one day. Its balances form a correct chain.
    """
    with FIXTURE.open("rb") as export:
        result = reader.read(export, ACCOUNT)

    assert len(result) == 5
    assert sum((t.amount for t in result), Decimal(0)) == Decimal("4532.26")


# Rules for row states and currency


@pytest.mark.parametrize("state", ["REVERTED", "PENDING"])
def test_skips_rows_that_are_not_completed(reader: ExportReader, state: str) -> None:
    """A reverted row moved no money. A pending row can still change."""
    assert reader.read(export_of(row(state=state)), ACCOUNT) == ()


def test_skips_reverted_row_in_other_currency(reader: ExportReader) -> None:
    """The state is decided first. A skipped row is not checked further."""
    export = export_of(row(state="REVERTED", currency="EUR"))

    assert reader.read(export, ACCOUNT) == ()


def test_rejects_unknown_state(reader: ExportReader) -> None:
    """A state with no rule stops the read, so no money is lost silently."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export_of(row(state="DECLINED")), ACCOUNT)

    assert_line_error(excinfo.value, 2, "State", "'DECLINED'")


def test_rejects_other_currency(reader: ExportReader) -> None:
    """The core accepts only SEK (D8)."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export_of(row(currency="EUR")), ACCOUNT)

    assert_line_error(excinfo.value, 2, "Currency", "'EUR'")


# Problems with the whole export: no line


@pytest.mark.parametrize(
    ("header", "missing"),
    [
        pytest.param(HEADER.replace(",Fee", ""), "Fee", id="missing-column"),
        pytest.param("﻿" + HEADER, "Type", id="bom-before-header"),
        pytest.param(
            "Booking date;Value date;Voucher number;Text;Amount;Balance",
            "Started Date",
            id="seb-debit-export",
        ),
    ],
)
def test_rejects_wrong_header(reader: ExportReader, header: str, missing: str) -> None:
    """The header must have all Revolut columns. The message names a missing one."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export_of(row(), header=header), ACCOUNT)

    assert excinfo.value.line is None
    assert missing in excinfo.value.problem


def test_rejects_empty_export(reader: ExportReader) -> None:
    """An export with no header at all is not a Revolut export."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(io.BytesIO(b""), ACCOUNT)

    assert excinfo.value.line is None


def test_rejects_export_that_is_not_utf8(reader: ExportReader) -> None:
    """Revolut exports are UTF-8. The text is decoded in blocks, so there is no line."""
    export = io.BytesIO("\n".join([HEADER, row(description="Café")]).encode("latin-1"))

    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export, ACCOUNT)

    assert excinfo.value.line is None
    assert "UTF-8" in excinfo.value.problem


# Problems with one row: the message names the line and the field (D9)


@pytest.mark.parametrize(
    ("field", "column", "value"),
    [
        pytest.param("amount", "Amount", "abc", id="amount-text"),
        pytest.param("amount", "Amount", "NaN", id="amount-nan"),
        pytest.param("amount", "Amount", "Infinity", id="amount-infinity"),
        pytest.param("fee", "Fee", "abc", id="fee-text"),
        pytest.param("started", "Started Date", "2026-10-01", id="started-no-time"),
        pytest.param(
            "started", "Started Date", "2026-13-01 00:00:00", id="started-bad-month"
        ),
        pytest.param("balance", "Balance", "abc", id="balance-text"),
    ],
)
def test_rejects_bad_value(
    reader: ExportReader, field: str, column: str, value: str
) -> None:
    """A field with bad content names the line, the column and the value.

    NaN and Infinity parse as Decimal, so the adapter must reject them itself.
    Otherwise the domain rejects them with a ValueError that has no line.

    The first row is reverted, so the bad row is the first one in the balance
    chain, and only its own field can be wrong.
    """
    export = export_of(row(state="REVERTED"), row(**{field: value}))

    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export, ACCOUNT)

    assert_line_error(excinfo.value, 3, column, repr(value))


@pytest.mark.parametrize(
    ("field", "column"),
    [
        ("amount", "Amount"),
        ("fee", "Fee"),
        ("started", "Started Date"),
        ("balance", "Balance"),
        ("description", "Description"),
    ],
)
def test_rejects_empty_value(reader: ExportReader, field: str, column: str) -> None:
    """An empty field has its own message (D9)."""
    export = export_of(row(**{field: ""}))

    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export, ACCOUNT)

    assert_line_error(excinfo.value, 2, column, "empty")


def test_rejects_short_row(reader: ExportReader) -> None:
    """The csv module gives None for a missing field. The adapter must reject it."""
    short = row().rsplit(",", 1)[0]

    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export_of(short), ACCOUNT)

    assert_line_error(excinfo.value, 2, "Balance", "missing")


def test_rejects_extra_field(reader: ExportReader) -> None:
    """The csv module keeps an extra field under the key None, with no error.

    The adapter must reject the row.
    """
    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export_of(row() + ",extra"), ACCOUNT)

    assert excinfo.value.line == 2


def test_rejects_row_that_is_not_valid_csv(reader: ExportReader) -> None:
    """The csv module raises csv.Error for a cell that is too long.

    The adapter must change it to InvalidExportError (D10).
    """
    too_long = "x" * (csv.field_size_limit() + 1)
    export = export_of(row(), row(description=too_long))

    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export, ACCOUNT)

    assert_line_error(excinfo.value, 3, "row", "field larger than field limit")
    assert isinstance(excinfo.value.__cause__, csv.Error)


def test_keeps_library_error_as_cause(reader: ExportReader) -> None:
    """The adapter raises with "from err", so a traceback shows the first error."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export_of(row(amount="abc")), ACCOUNT)

    assert excinfo.value.__cause__ is not None


def test_blank_account_is_not_an_export_error(reader: ExportReader) -> None:
    """The account comes from the caller, not from the export.

    The domain rejects a blank account with a ValueError. The adapter must not
    report it as a bad line of the export.
    """
    with pytest.raises(ValueError, match="account"):
        reader.read(export_of(row()), "   ")


# Balance chain: balance = previous balance + Amount - Fee, for completed rows


def test_rejects_broken_balance_chain(reader: ExportReader) -> None:
    """The message names the row that does not agree, and both balances."""
    export = export_of(
        row(amount="-237.00", balance="4685.33"),
        row(amount="-38.00", balance="4600.00"),
    )

    with pytest.raises(InvalidExportError) as excinfo:
        reader.read(export, ACCOUNT)

    assert_line_error(excinfo.value, 3, "Balance", "4647.33")
    assert "4600.00" in excinfo.value.problem
