"""Tests for the SEB debit adapter of the ExportReader port.

Each export is written as text and encoded to bytes in one helper, so a test
shows the rows as they look in the file. The header is line 1, and the first
data row is line 2. SEB writes the rows newest first.
"""

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO

import pytest

from penniless.adapters.driven.seb_debit_export_reader import SebDebitExportReader
from penniless.domain import ExportRow, IngestedExport, SourceRow, Transaction
from penniless.ports import ExportReader, InvalidExportError

ACCOUNT = "seb-debit-a"
EXPORT = IngestedExport(
    sha256="b" * 64,
    name="kontoutdrag 20261101-0900.csv",
    ingested_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
    account=ACCOUNT,
    source="SEB debit CSV",
)
HEADER = "Booking date;Value date;Voucher number;Text;Amount;Balance"
BOM = "﻿"
FIXTURE = Path(__file__).parent / "fixtures" / "seb-debit-export.csv"
REVOLUT_FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"
XLSX_START = (
    b"PK\x03\x04\x14\x00\x06\x00\x08\x00\x00\x00!\x00b\xee\x9dh^\x01\x00\x00"
    b"\x90\x04\x00\x00\x13\x00\x08\x02[Content_Types].xml \xa2"
)
"""The first bytes of an XLSX file, which is a ZIP archive."""


def row(
    *,
    booking: str = "2026-10-26",
    value: str = "2026-10-23",
    voucher: str = "5490990789",
    text: str = "46700000000",
    amount: str = "-680.000",
    balance: str = "66157.210",
) -> str:
    """Make one row of an SEB debit export. Tests change single fields."""
    return f"{booking};{value};{voucher};{text};{amount};{balance}"


def export_of(*rows: str, header: str = HEADER, bom: str = BOM) -> io.BytesIO:
    """Make an export from text lines. SEB starts the file with a byte order mark."""
    return io.BytesIO((bom + "\n".join([header, *rows])).encode("utf-8"))


def assert_line_error(
    err: InvalidExportError, line: int, field: str, rest: str = ""
) -> None:
    """Check a row error through its attributes: the line, the field, a key word.

    The format of str(err) is tested once, in test_ports.py. These tests check
    only what the adapter decides, so a change to the format does not break them.
    """
    assert err.source == "SEB debit CSV"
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
    return SebDebitExportReader()


# Conversion to the core convention


def test_reads_row(reader: ExportReader) -> None:
    """A row gives one transaction. The account comes from the export.

    The identity key is the booking date, the value date, the voucher number,
    the amount and the occurrence.
    """
    result = read(reader, export_of(row()))

    assert result == (
        Transaction(
            account=ACCOUNT,
            started_on=date(2026, 10, 23),
            description="46700000000",
            amount=Decimal("-680.00"),
            identity_key="2026-10-26|2026-10-23|5490990789|-680|1",
            source_row=SourceRow(sha256=EXPORT.sha256, line=2),
        ),
    )


def test_started_on_is_the_value_date(reader: ExportReader) -> None:
    """A Swish payment on a Saturday is booked on the Monday after it.

    The transaction was made on the Saturday, so that is its started-on date.
    """
    export = export_of(row(booking="2026-10-26", value="2026-10-24"))

    (transaction,) = read(reader, export)

    assert transaction.started_on == date(2026, 10, 24)


def test_keeps_file_order_and_the_line_of_each_row(reader: ExportReader) -> None:
    """Transactions come back in the order of the rows, newest first.

    The source of each transaction is the export and the line of its row.
    """
    export = export_of(
        row(booking="2026-10-30", value="2026-10-30", amount="-849.000"),
        row(
            booking="2026-10-23",
            value="2026-10-23",
            text="LÖN",
            amount="53722.000",
            balance="67006.210",
        ),
    )

    result = read(reader, export)

    assert [(t.description, t.source_row) for t in result] == [
        ("46700000000", SourceRow(sha256=EXPORT.sha256, line=2)),
        ("LÖN", SourceRow(sha256=EXPORT.sha256, line=3)),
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
    """The synthetic fixture gives one transaction for each of its six rows.

    The fixture starts with a byte order mark. It has a weekend Swish payment
    and two equal Swish payments on one day. Its balances form a correct chain.
    """
    with FIXTURE.open("rb") as export:
        result = read(reader, export)

    assert [t.identity_key for t in result] == [
        "2026-10-30|2026-10-30|5490990825|-849|1",
        "2026-10-26|2026-10-24|5490990789|-100|2",
        "2026-10-26|2026-10-24|5490990789|-100|1",
        "2026-10-26|2026-10-23|5490990789|-680|1",
        "2026-10-23|2026-10-23|5490990543|53722|1",
        "2026-10-22|2026-10-22|6294900005|-12000|1",
    ]
    assert sum((t.amount for t in result), Decimal(0)) == Decimal("39993.00")


# Identity keys


def keys(reader: ExportReader, export: BinaryIO) -> list[str]:
    """Read the export and give the identity key of each transaction."""
    return [t.identity_key for t in read(reader, export)]


def test_key_stays_the_same_when_text_or_balance_changes(
    reader: ExportReader,
) -> None:
    """Text and Balance are not in the key.

    Nobody has verified that SEB keeps Text the same in a later export. The
    Balance changes when SEB orders the rows of one day differently.
    """
    first = export_of(row(text="SEB KORT BANK AB", balance="66157.210"))
    later = export_of(row(text="SEB KORT BANK", balance="1000.000"))

    assert keys(reader, first) == keys(reader, later)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("booking", "2026-10-27", id="booking-date"),
        pytest.param("value", "2026-10-22", id="value-date"),
        pytest.param("voucher", "5490990790", id="voucher-number"),
        pytest.param("amount", "-681.000", id="amount"),
    ],
)
def test_key_changes_with_an_identity_cell(
    reader: ExportReader, field: str, value: str
) -> None:
    """A change to one of the four key cells gives a different transaction.

    The four cells are the booking date, the value date, the voucher number
    and the amount.
    """
    other = export_of(row(**{field: value}))

    assert keys(reader, export_of(row())) != keys(reader, other)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("amount", "-680.00", id="amount-two-decimals"),
        pytest.param("amount", "-680", id="amount-no-decimals"),
    ],
)
def test_key_stays_the_same_when_a_number_is_written_differently(
    reader: ExportReader, field: str, value: str
) -> None:
    """The key has the parsed values, not the text that SEB writes."""
    other = export_of(row(**{field: value}))

    assert keys(reader, export_of(row())) == keys(reader, other)


def test_key_has_a_date_in_iso_form(reader: ExportReader) -> None:
    """A date without leading zeros gives the same key as the padded date."""
    padded = export_of(row(booking="2026-01-05", value="2026-01-05"))
    unpadded = export_of(row(booking="2026-1-5", value="2026-1-5"))

    assert keys(reader, unpadded) == keys(reader, padded)


def test_key_keeps_the_leading_zeros_of_the_voucher_number(
    reader: ExportReader,
) -> None:
    """The voucher number is text, not a number."""
    (key,) = keys(reader, export_of(row(voucher="0012345678")))

    assert key.split("|")[2] == "0012345678"


def test_equal_rows_get_their_occurrence_number_from_the_oldest(
    reader: ExportReader,
) -> None:
    """Two equal Swish payments on one day differ only in their occurrence.

    The oldest row is the last one in the file, and it gets number 1.
    """
    export = export_of(
        row(text="46700000001", balance="66157.210"),
        row(text="46700000002", balance="66837.210"),
    )

    assert keys(reader, export) == [
        "2026-10-26|2026-10-23|5490990789|-680|2",
        "2026-10-26|2026-10-23|5490990789|-680|1",
    ]


def test_a_new_equal_row_in_a_later_export_does_not_change_the_old_keys(
    reader: ExportReader,
) -> None:
    """SEB adds rows on the newest booking date while the day continues.

    A later export has a new row above the row that the first export had.
    The old row keeps its key, and the new row gets the next number.
    """
    old = row(text="46700000002", balance="66837.210")
    new = row(text="46700000001", balance="66157.210")

    first = keys(reader, export_of(old))
    later = keys(reader, export_of(new, old))

    assert later == [
        "2026-10-26|2026-10-23|5490990789|-680|2",
        first[0],
    ]


def test_an_overlapping_export_gives_the_same_keys(reader: ExportReader) -> None:
    """The rows of the overlap give the keys that the first export gave."""
    october_3 = row(booking="2026-10-03", value="2026-10-03", balance="886.000")
    october_2 = row(booking="2026-10-02", value="2026-10-02", balance="1566.000")
    october_1 = row(booking="2026-10-01", value="2026-10-01", balance="2246.000")

    first = keys(reader, export_of(october_2, october_1))
    overlapping = keys(reader, export_of(october_3, october_2))

    assert overlapping[1] == first[0]
    assert overlapping[0] not in first


# Rows: the text of the export, split into cells


def test_rows_of_the_fixture_are_its_lines_after_the_header(
    reader: ExportReader,
) -> None:
    """Each line after the header gives one row.

    The fixture has no quoted cells, so a split on ";" gives the cells. The
    utf-8-sig codec removes the byte order mark from the expected header.
    """
    header, *lines = FIXTURE.read_text(encoding="utf-8-sig").splitlines()
    expected = tuple(
        ExportRow(
            line=number,
            cells=dict(zip(header.split(";"), line.split(";"), strict=True)),
        )
        for number, line in enumerate(lines, start=2)
    )

    with FIXTURE.open("rb") as export:
        rows = reader.rows(export)

    assert rows == expected


@pytest.mark.parametrize(
    "bom", [pytest.param(BOM, id="with-bom"), pytest.param("", id="without-bom")]
)
def test_rows_name_the_first_column_without_the_byte_order_mark(
    reader: ExportReader, bom: str
) -> None:
    """The byte order mark is not part of the first column name."""
    (only,) = reader.rows(export_of(row(), bom=bom))

    assert next(iter(only.cells)) == "Booking date"


def test_rows_keep_the_text_of_each_cell(reader: ExportReader) -> None:
    """A cell keeps its text after CSV unquoting. A number is not changed."""
    export = export_of(row(text='"CAFÉ ""Ö""; SÖDER"', voucher="0012345678"))

    (only,) = reader.rows(export)

    assert only.cells["Text"] == 'CAFÉ "Ö"; SÖDER'
    assert only.cells["Voucher number"] == "0012345678"
    assert only.cells["Amount"] == "-680.000"


def test_rows_keep_a_column_that_is_not_an_seb_debit_column(
    reader: ExportReader,
) -> None:
    """A new column in the export stays in the rows and does not stop the read."""
    rows = reader.rows(export_of(row() + ";Lunch", header=HEADER + ";Note"))

    assert list(rows[0].cells.items())[-1] == ("Note", "Lunch")
    assert len(reader.transactions(rows, EXPORT)) == 1


def test_a_blank_line_is_not_a_row(reader: ExportReader) -> None:
    """A blank line gives no row. The next row keeps its own line."""
    rows = reader.rows(export_of(row(), "", row()))

    assert [row.line for row in rows] == [2, 4]


def test_header_only_export_gives_no_rows(reader: ExportReader) -> None:
    """An export with only a header is valid and has no rows."""
    assert reader.rows(export_of()) == ()


def test_rows_rejects_a_column_two_times(reader: ExportReader) -> None:
    """Two columns with one name would lose a cell, so the header is bad."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(export_of(row() + ";0.000", header=HEADER + ";Amount"))

    assert excinfo.value.line is None
    assert "Amount" in excinfo.value.problem


# Problems with the whole export: no line


@pytest.mark.parametrize(
    ("header", "missing"),
    [
        pytest.param(HEADER.replace(";Balance", ""), "Balance", id="missing-column"),
        pytest.param(HEADER.replace(";", ","), "Booking date", id="comma-delimiter"),
        pytest.param(
            "Type,Product,Started Date,Completed Date,Description,Amount,Fee,"
            "Currency,State,Balance",
            "Booking date",
            id="revolut-export",
        ),
    ],
)
def test_rejects_wrong_header(reader: ExportReader, header: str, missing: str) -> None:
    """The header must have all SEB debit columns. The message names a missing one."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(row(), header=header))

    assert excinfo.value.line is None
    assert missing in excinfo.value.problem


@pytest.mark.parametrize(
    "content",
    [pytest.param(b"", id="empty"), pytest.param(BOM.encode(), id="only-bom")],
)
def test_rejects_export_without_a_header(reader: ExportReader, content: bytes) -> None:
    """An export with no header at all is not an SEB debit export."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, io.BytesIO(content))

    assert excinfo.value.line is None
    assert "header" in excinfo.value.problem


def test_rejects_export_that_is_not_utf8(reader: ExportReader) -> None:
    """SEB debit exports are UTF-8. The text is decoded in blocks, so no line."""
    export = io.BytesIO("\n".join([HEADER, row(text="LÖN")]).encode("latin-1"))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert excinfo.value.line is None
    assert "UTF-8" in excinfo.value.problem


# Problems with one row: the message names the line and the field


@pytest.mark.parametrize(
    ("field", "column", "value"),
    [
        pytest.param("booking", "Booking date", "2026-13-01", id="booking-bad-month"),
        pytest.param("booking", "Booking date", "26-10-2026", id="booking-order"),
        pytest.param("value", "Value date", "2026-10-23 00:00", id="value-time"),
        pytest.param("amount", "Amount", "abc", id="amount-text"),
        pytest.param("amount", "Amount", "-680,000", id="amount-comma"),
        pytest.param("amount", "Amount", "NaN", id="amount-nan"),
        pytest.param("amount", "Amount", "Infinity", id="amount-infinity"),
        pytest.param("balance", "Balance", "abc", id="balance-text"),
    ],
)
def test_rejects_bad_value(
    reader: ExportReader, field: str, column: str, value: str
) -> None:
    """A field with bad content names the line, the column and the value.

    NaN and Infinity parse as Decimal, so the adapter must reject them itself.
    Otherwise the domain rejects them with a ValueError that has no line.
    """
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(row(**{field: value})))

    assert_line_error(excinfo.value, 2, column, repr(value))


@pytest.mark.parametrize(
    ("field", "column"),
    [
        ("booking", "Booking date"),
        ("value", "Value date"),
        ("voucher", "Voucher number"),
        ("text", "Text"),
        ("amount", "Amount"),
        ("balance", "Balance"),
    ],
)
def test_rejects_empty_value(reader: ExportReader, field: str, column: str) -> None:
    """An empty field has its own message."""
    export = export_of(row(**{field: ""}))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 2, column, "empty")


def test_accepts_three_decimals_that_are_a_whole_number_of_ore(
    reader: ExportReader,
) -> None:
    """SEB writes 3 decimals. The third decimal is 0 in a real amount."""
    (transaction,) = read(reader, export_of(row(amount="-1.010")))

    assert transaction.amount == Decimal("-1.01")


@pytest.mark.parametrize(
    ("amount", "rule"),
    [
        pytest.param("-1.005", "multiple of 0.01", id="part-of-an-ore"),
        pytest.param("1E+16", "less than", id="at-the-limit"),
        pytest.param("1E+30", "less than", id="far-above-the-limit"),
    ],
)
def test_rejects_amount_that_the_core_cannot_hold(
    reader: ExportReader, amount: str, rule: str
) -> None:
    """The error names the line. The domain would raise a ValueError without it."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(row(amount=amount)))

    assert_line_error(excinfo.value, 2, "Amount", rule)
    assert repr(amount) in excinfo.value.problem


@pytest.mark.parametrize(
    ("line", "cell_count"),
    [
        pytest.param(row().rsplit(";", 1)[0], "5", id="short"),
        pytest.param(row() + ";extra", "7", id="extra-cell"),
    ],
)
def test_rows_rejects_a_row_with_a_wrong_cell_count(
    reader: ExportReader, line: str, cell_count: str
) -> None:
    """Each row must have one cell for each column of the header."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(export_of(row(), line))

    assert_line_error(excinfo.value, 3, "row", cell_count)


def test_transactions_rejects_a_row_without_an_seb_debit_column(
    reader: ExportReader,
) -> None:
    """A row that does not come from this reader can lack a column.

    The error names the line of that row and the missing column.
    """
    (complete,) = reader.rows(export_of(row()))
    cells = {
        column: text for column, text in complete.cells.items() if column != "Text"
    }

    with pytest.raises(InvalidExportError) as excinfo:
        reader.transactions((ExportRow(line=5, cells=cells),), EXPORT)

    assert_line_error(excinfo.value, 5, "Text", "missing")


def test_rejects_row_that_is_not_valid_csv(reader: ExportReader) -> None:
    """The csv module raises csv.Error for a cell that is too long.

    The adapter must change it to InvalidExportError.
    """
    too_long = "x" * (csv.field_size_limit() + 1)
    export = export_of(row(), row(text=too_long))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 3, "row", "field larger than field limit")
    assert isinstance(excinfo.value.__cause__, csv.Error)


def test_keeps_library_error_as_cause(reader: ExportReader) -> None:
    """The adapter raises with "from err", so a traceback shows the first error."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(row(amount="abc")))

    assert excinfo.value.__cause__ is not None


# Balance chain: rows are newest first, so Balance = Amount + Balance of the next row


def test_rejects_broken_balance_chain(reader: ExportReader) -> None:
    """The message names the row that does not agree, and both balances.

    The first row has Balance 66157.210 after Amount -680.000, so the older
    row below it must have Balance 66837.210.
    """
    export = export_of(
        row(amount="-680.000", balance="66157.210"),
        row(amount="53722.000", balance="66800.000"),
    )

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 3, "Balance", "66837.210")
    assert "'66800.000'" in excinfo.value.problem


# Recognition of the source


def test_source_is_the_source_of_its_errors(reader: ExportReader) -> None:
    """The name of the source is the name that the errors of the adapter give."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, io.BytesIO(b""))

    assert reader.source == excinfo.value.source == "SEB debit CSV"


def test_recognizes_the_fixture_export(reader: ExportReader) -> None:
    """A real-looking SEB debit export comes from the SEB debit CSV."""
    with FIXTURE.open("rb") as export:
        assert reader.recognizes(export) is True


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(HEADER.encode(), id="no-bom"),
        pytest.param(f"{BOM}{HEADER};Note\r\n".encode(), id="extra-column-crlf"),
        pytest.param(
            "\n".join([HEADER, row(text="LÖN")]).encode("latin-1"),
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
        pytest.param(REVOLUT_FIXTURE.read_bytes(), id="revolut-export"),
        pytest.param(b"", id="empty"),
        pytest.param(BOM.encode(), id="only-bom"),
        pytest.param(HEADER.replace(";Text", "").encode(), id="missing-column"),
        pytest.param(HEADER.replace(";", ",").encode(), id="comma-separated"),
        pytest.param(HEADER.encode("utf-16"), id="utf-16"),
        pytest.param(XLSX_START, id="xlsx"),
        pytest.param(b"x" * (csv.field_size_limit() + 1), id="too-long-line"),
    ],
)
def test_does_not_recognize_other_content(reader: ExportReader, content: bytes) -> None:
    """Content without the SEB debit header gives False and no error."""
    assert reader.recognizes(io.BytesIO(content)) is False
