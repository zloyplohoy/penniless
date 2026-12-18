"""Tests for the Revolut adapter of the ExportReader port.

Each export is written as text and encoded to bytes in one helper, so a test
shows the rows as they look in the file. The header is line 1, and the first
data row is line 2.
"""

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO

import pytest

from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.domain import ExportRow, IngestedExport, SourceRow, Transaction
from penniless.ports import ExportReader, InvalidExportError

ACCOUNT = "revolut-a"
EXPORT = IngestedExport(
    sha256="a" * 64,
    name="revolut-export.csv",
    ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    account=ACCOUNT,
    source="Revolut CSV",
)
HEADER = (
    "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,"
    "Balance"
)
FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"
SEB_DEBIT_FIXTURE = Path(__file__).parent / "fixtures" / "seb-debit-export.csv"
XLSX_START = (
    b"PK\x03\x04\x14\x00\x06\x00\x08\x00\x00\x00!\x00b\xee\x9dh^\x01\x00\x00"
    b"\x90\x04\x00\x00\x13\x00\x08\x02[Content_Types].xml \xa2"
)


def row(
    *,
    type_: str = "Card Payment",
    product: str = "Current",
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
        f"{type_},{product},{started},{completed_date},{description},"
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


def read(reader: ExportReader, export: BinaryIO) -> tuple[Transaction, ...]:
    """Split the export into rows and convert the rows, as the ingest service does.

    The rows come from EXPORT.
    """
    return reader.transactions(reader.rows(export), EXPORT)


@pytest.fixture
def reader() -> ExportReader:
    """Build the adapter. The return type makes ty check that it fits the port."""
    return RevolutExportReader()


def test_reads_completed_row(reader: ExportReader) -> None:
    """A completed row gives one transaction. The account comes from the export.

    The started date gives started_on; its time is not used. The identity key
    is the started date, the type, the amount, the fee and the occurrence.
    """
    result = read(reader, export_of(row()))

    assert result == (
        Transaction(
            account=ACCOUNT,
            started_on=date(2026, 10, 1),
            description="Pizza Place",
            amount=Decimal("-237.00"),
            identity_key="2026-10-01 18:48:18|Card Payment|-237|0|1",
            source_row=SourceRow(sha256=EXPORT.sha256, line=2),
        ),
    )


def test_amount_includes_fee(reader: ExportReader) -> None:
    """The fee is taken from the balance, so the amount is Amount minus Fee."""
    (transaction,) = read(reader, export_of(row(amount="-153.21", fee="1.53")))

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

    result = read(reader, export)

    assert result == (
        Transaction(
            account=ACCOUNT,
            started_on=date(2026, 10, 12),
            description="Started later",
            amount=Decimal("-38.00"),
            identity_key="2026-10-12 08:02:11|Card Payment|-38|0|1",
            source_row=SourceRow(sha256=EXPORT.sha256, line=2),
        ),
        Transaction(
            account=ACCOUNT,
            started_on=date(2026, 10, 11),
            description="Started earlier",
            amount=Decimal("-154.74"),
            identity_key="2026-10-11 15:15:58|Card Payment|-153.21|1.53|1",
            source_row=SourceRow(sha256=EXPORT.sha256, line=3),
        ),
    )


def test_source_of_each_transaction_is_the_line_of_its_row(
    reader: ExportReader,
) -> None:
    """The source is the export and the line of the row that gave the transaction.

    A reverted row between the completed rows gives no transaction. The
    second transaction therefore comes from line 4, not line 3.
    """
    export = export_of(
        row(amount="-237.00", balance="4685.33"),
        row(state="REVERTED", amount="-1690.00"),
        row(amount="-38.00", balance="4647.33"),
    )

    result = read(reader, export)

    assert [t.source_row for t in result] == [
        SourceRow(sha256=EXPORT.sha256, line=2),
        SourceRow(sha256=EXPORT.sha256, line=4),
    ]


def test_header_only_export_gives_no_transactions(reader: ExportReader) -> None:
    """An export with no rows is valid and gives an empty tuple."""
    assert read(reader, export_of()) == ()


def test_does_not_close_the_stream(reader: ExportReader) -> None:
    """The caller owns the stream, so the adapter leaves it open."""
    export = export_of(row())

    read(reader, export)

    assert not export.closed


def test_reads_fixture_export(reader: ExportReader) -> None:
    """The synthetic fixture gives its five completed transactions.

    The fixture has a reverted row between completed rows, a pending row, a
    fee, and two equal purchases on one day. Its balances form a correct chain.
    """
    with FIXTURE.open("rb") as export:
        result = read(reader, export)

    assert len(result) == 5
    assert sum((t.amount for t in result), Decimal(0)) == Decimal("4532.26")


def keys(reader: ExportReader, export: BinaryIO) -> list[str]:
    """Read the export and give the identity key of each transaction."""
    return [t.identity_key for t in read(reader, export)]


def test_key_stays_the_same_when_revolut_changes_the_description(
    reader: ExportReader,
) -> None:
    """Revolut cleans merchant names in a later export of the same row.

    The completed date and the balance can also change, so they are not in
    the key either.
    """
    first = export_of(row(description="JOE & THE JUICE"))
    later = export_of(
        row(
            description="Joe & the Juice",
            completed="2026-10-03 09:00:00",
            balance="1000.00",
        )
    )

    assert keys(reader, first) == keys(reader, later)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("started", "2026-10-01 18:48:19", id="started-date"),
        pytest.param("amount", "-238.00", id="amount"),
        pytest.param("fee", "1.00", id="fee"),
    ],
)
def test_key_changes_with_an_identity_cell(
    reader: ExportReader, field: str, value: str
) -> None:
    """A different started date, amount or fee is a different transaction."""
    other = export_of(row(**{field: value}))

    assert keys(reader, export_of(row())) != keys(reader, other)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("started", "2026-10-1 18:48:18", id="started-date-padding"),
        pytest.param("amount", "-237.0", id="amount-decimals"),
        pytest.param("fee", "0", id="fee-decimals"),
        pytest.param("fee", "-0.00", id="fee-negative-zero"),
    ],
)
def test_key_stays_the_same_when_a_number_is_written_differently(
    reader: ExportReader, field: str, value: str
) -> None:
    """The key has the parsed values, not the text that Revolut writes."""
    other = export_of(row(**{field: value}))

    assert keys(reader, export_of(row())) == keys(reader, other)


def test_equal_rows_get_their_occurrence_number(reader: ExportReader) -> None:
    """Two equal tickets at the same second differ only in their occurrence.

    A reverted row with the same cells between them does not count.
    """
    export = export_of(
        row(amount="-38.00", balance="4647.33"),
        row(amount="-38.00", state="REVERTED"),
        row(amount="-38.00", balance="4609.33"),
    )

    assert keys(reader, export) == [
        "2026-10-01 18:48:18|Card Payment|-38|0|1",
        "2026-10-01 18:48:18|Card Payment|-38|0|2",
    ]


def test_an_overlapping_export_gives_the_same_keys(reader: ExportReader) -> None:
    """The rows of the overlap give the keys that the first export gave."""
    october_1 = row(started="2026-10-01 08:00:00", amount="-38.00", balance="962.00")
    october_2 = row(started="2026-10-02 08:00:00", amount="-38.00", balance="924.00")
    october_3 = row(started="2026-10-03 08:00:00", amount="-38.00", balance="886.00")

    first = keys(reader, export_of(october_1, october_2))
    overlapping = keys(reader, export_of(october_2, october_3))

    assert overlapping[0] == first[1]
    assert overlapping[1] not in first


def test_rows_of_the_fixture_are_its_lines_after_the_header(
    reader: ExportReader,
) -> None:
    """Each line after the header gives one row, also a reverted or pending row.

    The fixture has no quoted cells, so a split on commas gives the cells.
    """
    header, *lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    expected = tuple(
        ExportRow(
            line=number,
            cells=dict(zip(header.split(","), line.split(","), strict=True)),
        )
        for number, line in enumerate(lines, start=2)
    )

    with FIXTURE.open("rb") as export:
        rows = reader.rows(export)

    assert rows == expected
    assert {row.cells["State"] for row in rows} == {"COMPLETED", "REVERTED", "PENDING"}


def test_rows_keep_the_text_of_each_cell(reader: ExportReader) -> None:
    """A cell keeps its text after CSV unquoting. A number is not changed."""
    export = export_of(row(description='"Café ""Ö"", Söder"', amount="-237.0"))

    (only,) = reader.rows(export)

    assert only.cells["Description"] == 'Café "Ö", Söder'
    assert only.cells["Amount"] == "-237.0"


def test_rows_keep_a_column_that_is_not_a_revolut_column(
    reader: ExportReader,
) -> None:
    """A new column in the export stays in the rows and does not stop the read."""
    rows = reader.rows(export_of(row() + ",Lunch", header=HEADER + ",Note"))

    assert list(rows[0].cells.items())[-1] == ("Note", "Lunch")
    assert len(reader.transactions(rows, EXPORT)) == 1


def test_a_blank_line_is_not_a_row(reader: ExportReader) -> None:
    """A blank line gives no row. The next row keeps its own line."""
    rows = reader.rows(export_of(row(), "", row(state="PENDING")))

    assert [row.line for row in rows] == [2, 4]


def test_header_only_export_gives_no_rows(reader: ExportReader) -> None:
    """An export with only a header is valid and has no rows."""
    assert reader.rows(export_of()) == ()


def test_rows_rejects_a_column_two_times(reader: ExportReader) -> None:
    """Two columns with one name would lose a cell, so the header is bad."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(export_of(row() + ",0.00", header=HEADER + ",Fee"))

    assert excinfo.value.line is None
    assert "Fee" in excinfo.value.problem


@pytest.mark.parametrize("state", ["REVERTED", "PENDING"])
def test_skips_rows_that_are_not_completed(reader: ExportReader, state: str) -> None:
    """A reverted row moved no money. A pending row can still change."""
    assert read(reader, export_of(row(state=state))) == ()


def test_skips_reverted_row_in_other_currency(reader: ExportReader) -> None:
    """The state is decided first. A skipped row is not checked further."""
    export = export_of(row(state="REVERTED", currency="EUR"))

    assert read(reader, export) == ()


def test_rejects_unknown_state(reader: ExportReader) -> None:
    """A state with no rule stops the read, so no money is lost silently."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(row(state="DECLINED")))

    assert_line_error(excinfo.value, 2, "State", "'DECLINED'")


def test_rejects_other_currency(reader: ExportReader) -> None:
    """The core accepts only SEK."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(row(currency="EUR")))

    assert_line_error(excinfo.value, 2, "Currency", "'EUR'")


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
        read(reader, export_of(row(), header=header))

    assert excinfo.value.line is None
    assert missing in excinfo.value.problem


def test_rejects_empty_export(reader: ExportReader) -> None:
    """An export with no header at all is not a Revolut export."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, io.BytesIO(b""))

    assert excinfo.value.line is None


def test_rejects_export_that_is_not_utf8(reader: ExportReader) -> None:
    """Revolut exports are UTF-8. The text is decoded in blocks, so there is no line."""
    export = io.BytesIO("\n".join([HEADER, row(description="Café")]).encode("latin-1"))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert excinfo.value.line is None
    assert "UTF-8" in excinfo.value.problem


@pytest.mark.parametrize(
    ("field", "column", "value"),
    [
        pytest.param("amount", "Amount", "abc", id="amount-text"),
        pytest.param("amount", "Amount", "NaN", id="amount-nan"),
        pytest.param("amount", "Amount", "Infinity", id="amount-infinity"),
        pytest.param("amount", "Amount", "-237.001", id="amount-below-ore"),
        pytest.param("amount", "Amount", "-1E+16", id="amount-over-limit"),
        pytest.param("fee", "Fee", "0.005", id="fee-below-ore"),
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
        read(reader, export)

    assert_line_error(excinfo.value, 3, column, repr(value))


def test_rejects_an_amount_minus_fee_over_the_limit(reader: ExportReader) -> None:
    """Amount and Fee can each be below the limit while their difference is not."""
    export = export_of(row(amount="-9000000000000000.00", fee="9000000000000000.00"))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 2, "Amount minus Fee")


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
    """An empty field has its own message."""
    export = export_of(row(**{field: ""}))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 2, column, "empty")


@pytest.mark.parametrize(
    ("line", "cell_count"),
    [
        pytest.param(row().rsplit(",", 1)[0], "9", id="short"),
        pytest.param(row() + ",extra", "11", id="extra-cell"),
    ],
)
def test_rows_rejects_a_row_with_a_wrong_cell_count(
    reader: ExportReader, line: str, cell_count: str
) -> None:
    """Each row must have one cell for each column of the header."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(export_of(row(), line))

    assert_line_error(excinfo.value, 3, "row", cell_count)


def test_transactions_rejects_a_row_without_a_revolut_column(
    reader: ExportReader,
) -> None:
    """A row that does not come from this reader can lack a column.

    The error names the line of that row and the missing column.
    """
    (complete,) = reader.rows(export_of(row()))
    cells = {column: text for column, text in complete.cells.items() if column != "Fee"}

    with pytest.raises(InvalidExportError) as excinfo:
        reader.transactions((ExportRow(line=5, cells=cells),), EXPORT)

    assert_line_error(excinfo.value, 5, "Fee", "missing")


def test_rejects_row_that_is_not_valid_csv(reader: ExportReader) -> None:
    """The csv module raises csv.Error for a cell that is too long.

    The adapter must change it to InvalidExportError.
    """
    too_long = "x" * (csv.field_size_limit() + 1)
    export = export_of(row(), row(description=too_long))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 3, "row", "field larger than field limit")
    assert isinstance(excinfo.value.__cause__, csv.Error)


def test_keeps_library_error_as_cause(reader: ExportReader) -> None:
    """The adapter raises with "from err", so a traceback shows the first error."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(row(amount="abc")))

    assert excinfo.value.__cause__ is not None


def test_rejects_broken_balance_chain(reader: ExportReader) -> None:
    """The message names the row that does not agree, and both balances."""
    export = export_of(
        row(amount="-237.00", balance="4685.33"),
        row(amount="-38.00", balance="4600.00"),
    )

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 3, "Balance", "4647.33")
    assert "4600.00" in excinfo.value.problem


def test_source_is_the_source_of_its_errors(reader: ExportReader) -> None:
    """The name of the source is the name that the errors of the adapter give."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, io.BytesIO(b""))

    assert reader.source == excinfo.value.source == "Revolut CSV"


def test_recognizes_the_fixture_export(reader: ExportReader) -> None:
    """A real-looking Revolut export comes from the Revolut CSV."""
    with FIXTURE.open("rb") as export:
        assert reader.recognizes(export) is True


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(f"{HEADER},Note\r\n".encode(), id="extra-column-crlf"),
        pytest.param(
            "\n".join([HEADER, row(description="Café")]).encode("latin-1"),
            id="later-line-not-utf8",
        ),
    ],
)
def test_recognizes_a_header_that_rows_accepts(
    reader: ExportReader, content: bytes
) -> None:
    """Only the header decides. A bad later line is an error of rows."""
    assert reader.recognizes(io.BytesIO(content)) is True


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(SEB_DEBIT_FIXTURE.read_bytes(), id="seb-debit-export"),
        pytest.param(b"", id="empty"),
        pytest.param(HEADER.replace(",Fee", "").encode(), id="missing-column"),
        pytest.param(HEADER.encode("utf-16"), id="utf-16"),
        pytest.param(XLSX_START, id="xlsx"),
        pytest.param(b"x" * (csv.field_size_limit() + 1), id="too-long-line"),
    ],
)
def test_does_not_recognize_other_content(reader: ExportReader, content: bytes) -> None:
    """Content without the Revolut header gives False and no error."""
    assert reader.recognizes(io.BytesIO(content)) is False


def pocket_move(product: str, amount: str, balance: str) -> str:
    """Make one side of a move of 10.00 from Current to the Savings pocket."""
    return row(
        type_="Transfer",
        product=product,
        started="2026-10-01 14:18:13",
        description="To pocket SEK Savings from SEK",
        amount=amount,
        balance=balance,
    )


def test_a_move_to_a_pocket_is_not_a_transaction(reader: ExportReader) -> None:
    """The money stays in the account, so both sides of the move are skipped.

    Each product has its own balance chain. The Savings rows come after the
    Current rows, as in real exports.
    """
    rows = reader.rows(
        export_of(
            row(amount="-38.00", balance="1000.00"),
            pocket_move("Current", "-10.00", "990.00"),
            row(amount="-40.00", balance="950.00"),
            pocket_move("Savings", "10.00", "10.00"),
        )
    )

    transactions = reader.transactions(rows, EXPORT)

    assert [t.amount for t in transactions] == [Decimal("-38.00"), Decimal("-40.00")]


def test_a_move_back_from_a_pocket_is_not_a_transaction(
    reader: ExportReader,
) -> None:
    """Money that goes in to a pocket and later back out is never a transaction.

    The pocket keeps 5.00. Neither move changes the money of the account.
    """
    rows = reader.rows(
        export_of(
            pocket_move("Current", "-10.00", "990.00"),
            row(
                type_="Transfer",
                started="2026-10-05 09:00:00",
                description="From pocket SEK Savings to SEK",
                amount="5.00",
                balance="995.00",
            ),
            pocket_move("Savings", "10.00", "10.00"),
            row(
                type_="Transfer",
                product="Savings",
                started="2026-10-05 09:00:00",
                description="From pocket SEK Savings to SEK",
                amount="-5.00",
                balance="5.00",
            ),
        )
    )

    assert reader.transactions(rows, EXPORT) == ()


def test_a_pocket_row_that_is_not_a_move_is_a_transaction(
    reader: ExportReader,
) -> None:
    """Interest on a pocket is money that the account gets."""
    rows = reader.rows(
        export_of(
            row(
                type_="Interest",
                product="Savings",
                description="Interest earned",
                amount="0.12",
                balance="10.12",
            )
        )
    )

    (transaction,) = reader.transactions(rows, EXPORT)

    assert transaction.amount == Decimal("0.12")
    assert transaction.account == ACCOUNT


def test_a_transfer_without_an_opposite_row_on_a_pocket_is_a_transaction(
    reader: ExportReader,
) -> None:
    """A transfer to a different person has no other side in the export.

    The opposite row at the same second on the same product is not a move.
    """
    rows = reader.rows(
        export_of(
            pocket_move("Current", "-10.00", "990.00"),
            pocket_move("Current", "10.00", "1000.00"),
        )
    )

    transactions = reader.transactions(rows, EXPORT)

    assert [t.amount for t in transactions] == [Decimal("-10.00"), Decimal("10.00")]


def test_equal_moves_pair_one_to_one(reader: ExportReader) -> None:
    """Two equal moves at one second and a third Current side: one row stays."""
    rows = reader.rows(
        export_of(
            pocket_move("Current", "-10.00", "990.00"),
            pocket_move("Current", "-10.00", "980.00"),
            pocket_move("Current", "-10.00", "970.00"),
            pocket_move("Savings", "10.00", "10.00"),
            pocket_move("Savings", "10.00", "20.00"),
        )
    )

    (transaction,) = reader.transactions(rows, EXPORT)

    assert transaction.source_row == SourceRow(sha256=EXPORT.sha256, line=4)


def test_rejects_a_broken_balance_chain_of_a_pocket(reader: ExportReader) -> None:
    """The balance of a pocket row must follow the pocket row before it."""
    rows = reader.rows(
        export_of(
            pocket_move("Savings", "10.00", "10.00"),
            pocket_move("Savings", "10.00", "25.00"),
        )
    )

    with pytest.raises(InvalidExportError) as excinfo:
        reader.transactions(rows, EXPORT)

    assert_line_error(excinfo.value, 3, "Balance", "Savings")
