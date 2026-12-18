"""Tests for the SEB credit adapter of the ExportReader port.

Each export is a workbook that the tests build in memory from sheet rows (see
seb_credit_workbook.py). The line of a row is its row number in the sheet.
The fixture export has these lines:

-  1 title, 3 Totalt övriga händelser, 4 column header
-  5 payment, 6 fee, 7 Summa köp/uttag, 8 Totalt belopp
- 10 card 1, 11 Köp/uttag, 12 column header, 13 to 18 data rows with a note
  row on line 16, 19 Totalt belopp
- 21 card 2, 22 Köp/uttag, 23 column header, 24 and 25 data rows,
  26 Totalt belopp

Lines 2, 9, 20 and 27 are blank.
"""

import io
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO
from xml.etree.ElementTree import ParseError

import pytest
from seb_credit_workbook import (
    BLANK,
    CARD_1,
    CARD_1_ROWS,
    CARD_2,
    CARDHOLDER_1,
    FIXTURE_ROWS,
    Cell,
    SheetRow,
    data,
    export_rows,
    in_english,
    label,
    note,
    xlsx,
)

from penniless.adapters.driven.seb_credit_export_reader import SebCreditExportReader
from penniless.domain import ExportRow, IngestedExport, Transaction
from penniless.ports import ExportReader, InvalidExportError

ACCOUNT = "seb-credit"
EXPORT = IngestedExport(
    sha256="c" * 64,
    name="transactions-2026-11-22-to-2026-10-01.xlsx",
    ingested_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
    account=ACCOUNT,
    source="SEB credit XLSX",
)
FIXTURES = Path(__file__).parent / "fixtures"
SHEET = "xl/worksheets/sheet1.xml"


def export_of(rows: list[SheetRow], *, sheet_name: str = "Transaktioner") -> BinaryIO:
    """Make an export from sheet rows."""
    return io.BytesIO(xlsx(rows, sheet_name=sheet_name))


def changed(line: int, row: SheetRow, rows: list[SheetRow] = FIXTURE_ROWS) -> BinaryIO:
    """Make an export from the rows, with a different row on one line."""
    return export_of([*rows[: line - 1], row, *rows[line:]])


def changed_cell(line: int, column: int, value: Cell) -> BinaryIO:
    """Make the fixture export with a different value in one cell."""
    row = list(FIXTURE_ROWS[line - 1])
    row[column] = value
    return changed(line, row)


def with_part(name: str, change: Callable[[bytes], bytes]) -> BinaryIO:
    """Make the fixture export with one part of its ZIP archive changed."""
    content = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(xlsx(FIXTURE_ROWS))) as source,
        zipfile.ZipFile(content, "w") as target,
    ):
        for part in source.namelist():
            part_bytes = source.read(part)
            target.writestr(part, change(part_bytes) if part == name else part_bytes)
    content.seek(0)
    return content


def zip_of(parts: dict[str, str]) -> bytes:
    """Make a ZIP archive with these text parts."""
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return content.getvalue()


def assert_line_error(
    err: InvalidExportError, line: int | None, field: str, rest: str = ""
) -> None:
    """Check an error through its attributes: the line, the field, a key word.

    The format of str(err) is tested once, in test_ports.py.
    """
    assert err.source == "SEB credit XLSX"
    assert err.line == line
    assert err.problem.startswith(f"{field} ")
    assert rest in err.problem


def read(reader: ExportReader, export: BinaryIO) -> tuple[Transaction, ...]:
    """Split the export into rows and convert the rows, as the ingest service does."""
    return reader.transactions(reader.rows(export), EXPORT)


def keys(reader: ExportReader, export: BinaryIO) -> list[str]:
    """Read the export and give the identity key of each transaction."""
    return [t.identity_key for t in read(reader, export)]


@pytest.fixture
def reader() -> ExportReader:
    """Build the adapter. The return type makes ty check that it fits the port."""
    return SebCreditExportReader()


# Conversion to the core convention


def test_reads_the_fixture_export(reader: ExportReader) -> None:
    """Each data row gives one transaction, in the order of the sheet.

    The started-on date is Datum. The amount is Belopp with the opposite sign.
    The note row gives no transaction. The source row is the sheet row.
    """
    result = read(reader, export_of(FIXTURE_ROWS))

    assert [
        (t.started_on, t.description, t.amount, t.source_row.line) for t in result
    ] == [
        (date(2026, 10, 22), "INBETALNING", Decimal("12000.00"), 5),
        (date(2026, 10, 25), "ÅRSAVGIFT", Decimal("-250.00"), 6),
        (date(2026, 10, 1), "GROCERY STORE 12", Decimal("-330.00"), 13),
        (date(2026, 10, 2), "GROCERY STORE 12", Decimal("24.80"), 14),
        (date(2026, 10, 5), "MUSEUM SHOP", Decimal("-147.38"), 15),
        (date(2026, 10, 7), "UBER   *TRIP", Decimal("-89.00"), 17),
        (date(2026, 10, 7), "UBER   *TRIP", Decimal("-89.00"), 18),
        (date(2026, 10, 3), "HOTEL BOOKING", Decimal("-5595.03"), 24),
        (date(2026, 10, 9), "PHARMACY", Decimal("-67.23"), 25),
    ]
    assert all(t.account == ACCOUNT for t in result)
    assert all(t.source_row.sha256 == EXPORT.sha256 for t in result)
    assert sum((t.amount for t in result), Decimal(0)) == Decimal("5457.16")


@pytest.mark.parametrize(
    ("belopp", "amount"),
    [
        pytest.param(330, Decimal("-330.00"), id="purchase"),
        pytest.param(-24.8, Decimal("24.80"), id="refund"),
        pytest.param(0.1 + 0.2, Decimal("-0.30"), id="float-error"),
        pytest.param(5595.030000000001, Decimal("-5595.03"), id="float-error-up"),
    ],
)
def test_amount_is_belopp_with_the_opposite_sign(
    reader: ExportReader, belopp: float, amount: Decimal
) -> None:
    """A positive Belopp is a purchase, so it is money out.

    Excel keeps numbers as floats. A float error smaller than 0.000001 goes
    away when the reader rounds to 0.01.
    """
    rows = export_rows(
        cards=[(CARD_1, CARDHOLDER_1, [data("2026-10-01", "2026-10-02", "X", belopp)])]
    )

    (transaction,) = read(reader, export_of(rows))

    assert transaction.amount == amount


def test_a_purchase_in_a_different_currency_has_its_amount_in_sek(
    reader: ExportReader,
) -> None:
    """Belopp is in SEK. Valuta and Utl. belopp tell the currency of the purchase."""
    rows = export_rows(cards=[(CARD_1, CARDHOLDER_1, CARD_1_ROWS[2:4])])

    (transaction,) = read(reader, export_of(rows))

    assert transaction.amount == Decimal("-147.38")
    assert transaction.identity_key.split("|")[5:8] == ["EUR", "12.5", "147.38"]


def test_a_note_row_is_optional(reader: ExportReader) -> None:
    """A row in a different currency without a note row is also valid."""
    rows = export_rows(cards=[(CARD_1, CARDHOLDER_1, CARD_1_ROWS[2:3])])

    assert len(read(reader, export_of(rows))) == 1


def test_an_export_without_data_rows_gives_no_transactions(
    reader: ExportReader,
) -> None:
    """The other events can be empty, and an export can have no card section."""
    assert read(reader, export_of(export_rows())) == ()


def test_an_export_in_english_gives_the_same_transactions(
    reader: ExportReader,
) -> None:
    """SEB writes the labels in the language of its web page.

    The transactions and their identity keys do not depend on the language.
    """
    english = export_of(in_english(FIXTURE_ROWS), sheet_name="Transactions")

    assert read(reader, english) == read(reader, export_of(FIXTURE_ROWS))


# Identity keys


def test_key_has_the_section_and_all_cells_of_the_data_row(
    reader: ExportReader,
) -> None:
    """The section is the masked card number, or "account" for the other events.

    Belopp is rounded, so a float error does not change the key.
    """
    result = keys(reader, export_of(FIXTURE_ROWS))

    assert result[0] == "account|2026-10-22|2026-10-22|INBETALNING||SEK|0|-12000|1"
    assert result[2] == (
        f"{CARD_1}|2026-10-01|2026-10-02|GROCERY STORE 12|GOTEBORG|SEK|0|330|1"
    )
    assert result[7] == (
        f"{CARD_2}|2026-10-03|2026-10-04|HOTEL BOOKING|AMSTERDAM|SEK|0|5595.03|1"
    )


def test_equal_rows_get_their_occurrence_number_in_file_order(
    reader: ExportReader,
) -> None:
    """Two equal rows differ only in their occurrence number."""
    result = keys(reader, export_of(FIXTURE_ROWS))

    assert result[5].endswith("|UBER   *TRIP||SEK|0|89|1")
    assert result[6] == result[5].removesuffix("1") + "2"


def test_an_overlapping_export_of_one_card_gives_the_same_keys(
    reader: ExportReader,
) -> None:
    """An export of one card, for fewer days, gives the keys of the full export.

    It has no other events, and its Summa köp/uttag is the total of the card.
    """
    first = keys(reader, export_of(FIXTURE_ROWS))
    overlapping = export_rows(cards=[(CARD_1, CARDHOLDER_1, CARD_1_ROWS[1:])])

    assert keys(reader, export_of(overlapping)) == first[3:7]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        pytest.param(0, datetime.fromisoformat("2026-10-02"), id="datum"),
        pytest.param(1, datetime.fromisoformat("2026-10-03"), id="bokfort"),
        pytest.param(2, "GROCERY STORE 13", id="specifikation"),
        pytest.param(3, "GOETEBORG", id="ort"),
        pytest.param(4, "EUR", id="valuta"),
        pytest.param(5, 28.5, id="utl-belopp"),
        pytest.param(6, 331, id="belopp"),
    ],
)
def test_key_changes_with_each_cell_of_the_data_row(
    reader: ExportReader, column: int, value: Cell
) -> None:
    """A change to one cell gives a different transaction."""
    row = list(CARD_1_ROWS[0])
    row[column] = value
    rows = export_rows(cards=[(CARD_1, CARDHOLDER_1, [row])])
    original = export_rows(cards=[(CARD_1, CARDHOLDER_1, CARD_1_ROWS[:1])])

    assert keys(reader, export_of(rows)) != keys(reader, export_of(original))


def test_key_changes_with_the_card(reader: ExportReader) -> None:
    """The same purchase on a different card is a different transaction."""
    on_card_1 = export_rows(cards=[(CARD_1, CARDHOLDER_1, CARD_1_ROWS[:1])])
    on_card_2 = export_rows(cards=[(CARD_2, CARDHOLDER_1, CARD_1_ROWS[:1])])

    assert keys(reader, export_of(on_card_1)) != keys(reader, export_of(on_card_2))


def test_the_cardholder_is_not_in_a_key_or_a_description(
    reader: ExportReader,
) -> None:
    """The name of a person stays only in the stored row."""
    result = read(reader, export_of(FIXTURE_ROWS))

    assert not any(
        "Exempel" in t.identity_key or "Exempel" in t.description for t in result
    )


# Totals: the reader checks each total against the rows


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param(19, "630.58", id="card-1"),
        pytest.param(26, "5662.26", id="card-2"),
        pytest.param(8, "-5457.16", id="other-events-plus-summa"),
    ],
)
def test_rejects_a_totalt_belopp_that_does_not_agree(
    reader: ExportReader, line: int, expected: str
) -> None:
    """The error names the line of the total, the expected sum and the cell."""
    export = changed_cell(line, 6, 1000.5)

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, line, "Totalt belopp", expected)
    assert "'1000.5'" in excinfo.value.problem


def test_rejects_a_summa_that_does_not_agree_with_the_cards(
    reader: ExportReader,
) -> None:
    """Summa köp/uttag must be the sum of the card totals.

    The first Totalt belopp agrees with the changed Summa, so only the Summa
    is wrong.
    """
    rows = list(FIXTURE_ROWS)
    rows[6] = label("Summa köp/uttag", 6300, column=2)
    rows[7] = label("Totalt belopp", -5450)

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(rows))

    assert_line_error(excinfo.value, 7, "Summa köp/uttag", "6292.84")


@pytest.mark.parametrize(
    ("line", "field"),
    [
        pytest.param(7, "Summa köp/uttag", id="summa"),
        pytest.param(19, "Totalt belopp", id="card-total"),
    ],
)
def test_rejects_a_total_that_is_not_a_number(
    reader: ExportReader, line: int, field: str
) -> None:
    """A total must be a number."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, changed_cell(line, 6, "abc"))

    assert_line_error(excinfo.value, line, field, "'abc'")


# Layout: each row must be the row that the layout has at its place


@pytest.mark.parametrize(
    ("line", "row", "error_line", "wanted", "found"),
    [
        pytest.param(4, BLANK, 5, "column header", "data", id="no-header"),
        pytest.param(7, BLANK, 8, "Summa", "Totalt belopp", id="no-summa"),
        pytest.param(11, BLANK, 12, "Köp/uttag", "column header", id="no-kop"),
        pytest.param(19, BLANK, 21, "Totalt belopp", "card", id="no-card-total"),
        pytest.param(
            19, label("Totalt belopp"), 19, "Totalt belopp", "not part", id="no-g"
        ),
        pytest.param(20, note("x"), 20, "card", "not part", id="between-cards"),
        pytest.param(27, note("x"), 27, "card", "not part", id="after-last-card"),
        pytest.param(17, note("Valutakurs: 1"), 17, "Totalt", "note", id="two-notes"),
        pytest.param(5, note("Valutakurs: 1"), 5, "Summa", "note", id="note-first"),
        pytest.param(
            3, label("Köp/uttag"), 3, "the Totalt övriga", "Köp", id="wrong-section"
        ),
        pytest.param(
            3,
            label("Totalt övriga händelser", 5),
            3,
            "the Totalt övriga",
            "not part",
            id="section-with-g",
        ),
    ],
)
def test_rejects_a_row_out_of_place(
    reader: ExportReader,
    line: int,
    row: SheetRow,
    error_line: int,
    wanted: str,
    found: str,
) -> None:
    """The error names the line of the first row that does not fit the layout.

    A blank row is not a row. Thus if a row is missing, the error is on the
    next row. A row that does not have the form of any row is not skipped.
    """
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, changed(line, row))

    rule, got = excinfo.value.problem.split(", got ", 1)
    assert_line_error(excinfo.value, error_line, "row", wanted)
    assert wanted in rule
    assert found in got


def test_rejects_a_row_between_data_rows(reader: ExportReader) -> None:
    """A row that is not a data row or a note row ends the data rows.

    Then the layout must have the total, and the row is an error.
    """
    rows = [*FIXTURE_ROWS[:13], label("Something"), *FIXTURE_ROWS[13:]]

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export_of(rows))

    assert_line_error(excinfo.value, 14, "row", "Totalt belopp")


def test_an_error_does_not_show_the_cardholder(reader: ExportReader) -> None:
    """A card row with a cell too many is not a card row.

    The error names the columns of the row, not its values.
    """
    export = changed(10, [CARD_1, CARDHOLDER_1, "x", "", "", "", "", ""])

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 10, "row", "cells in A, B, C")
    assert "Exempel" not in str(excinfo.value)


@pytest.mark.parametrize(
    ("rows", "wanted"),
    [
        pytest.param(0, "the title row", id="no-rows"),
        pytest.param(18, "Totalt belopp", id="ends-in-a-section"),
        pytest.param(21, "Köp/uttag", id="ends-after-a-card-row"),
    ],
)
def test_rejects_rows_that_end_too_early(
    reader: ExportReader, rows: int, wanted: str
) -> None:
    """Stored rows that end before the layout is complete have no line."""
    all_rows = reader.rows(export_of(FIXTURE_ROWS))
    first_rows = tuple(row for row in all_rows if row.line <= rows)

    with pytest.raises(InvalidExportError) as excinfo:
        reader.transactions(first_rows, EXPORT)

    assert_line_error(excinfo.value, None, "export", wanted)


def test_rejects_rows_without_the_title(reader: ExportReader) -> None:
    """The stored rows of an export must start with the title row."""
    rows = reader.rows(export_of(FIXTURE_ROWS))

    with pytest.raises(InvalidExportError) as excinfo:
        reader.transactions(rows[1:], EXPORT)

    assert_line_error(excinfo.value, 3, "row", "the title row")


# Data rows: the message names the line and the field


@pytest.mark.parametrize(
    ("column", "value", "field", "rule"),
    [
        pytest.param(1, "", "Bokfört", "empty", id="bokfort-empty"),
        pytest.param(1, "2026-13-01", "Bokfört", "'2026-13-01'", id="bokfort-text"),
        pytest.param(2, "", "Specifikation", "empty", id="specifikation-empty"),
        pytest.param(4, "", "Valuta", "empty", id="valuta-empty"),
        pytest.param(5, "", "Utl. belopp", "empty", id="utl-belopp-empty"),
        pytest.param(5, "abc", "Utl. belopp", "number", id="utl-belopp-text"),
        pytest.param(6, "", "Belopp", "empty", id="belopp-empty"),
        pytest.param(6, "330,00", "Belopp", "'330,00'", id="belopp-comma"),
        pytest.param(6, 1e16, "Belopp", "less than", id="belopp-at-the-limit"),
        pytest.param(6, 330.005, "Belopp", "multiple of 0.01", id="belopp-ore-part"),
        pytest.param(6, 330.00001, "Belopp", "multiple of 0.01", id="belopp-small"),
    ],
)
def test_rejects_a_bad_cell_in_a_data_row(
    reader: ExportReader, column: int, value: Cell, field: str, rule: str
) -> None:
    """A bad cell in a data row names the line, the field and the rule."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, changed_cell(13, column, value))

    assert_line_error(excinfo.value, 13, field, rule)


def test_rejects_an_infinite_belopp(reader: ExportReader) -> None:
    """A number that is too large for a float gives infinity in openpyxl."""
    export = with_part(SHEET, lambda xml: xml.replace(b"<v>330</v>", b"<v>1e999</v>"))

    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, export)

    assert_line_error(excinfo.value, 13, "Belopp", "finite, got 'inf'")


def test_rejects_a_data_row_with_a_cell_after_g(reader: ExportReader) -> None:
    """Column H of a data row is empty. A value there has no meaning."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, changed_cell(13, 7, "x"))

    assert_line_error(excinfo.value, 13, "row", "cells in H")


def test_city_can_be_empty(reader: ExportReader) -> None:
    """SEB leaves Ort empty for some rows, for example for a fee."""
    (transaction,) = read(
        reader,
        export_of(export_rows(other_events=[data("2026-10-25", "2026-10-26", "F", 5)])),
    )

    assert transaction.identity_key.split("|")[4] == ""


def test_keeps_library_error_as_cause(reader: ExportReader) -> None:
    """The adapter raises with "from err", so a traceback shows the first error."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, changed_cell(13, 6, "abc"))

    assert excinfo.value.__cause__ is not None


# Rows: the cells of the sheet, as text


def test_rows_are_the_sheet_rows_that_are_not_blank(reader: ExportReader) -> None:
    """Each sheet row with a value gives a row. Its line is the row number."""
    rows = reader.rows(export_of(FIXTURE_ROWS))

    assert [row.line for row in rows] == [
        line for line in range(1, 28) if line not in (2, 9, 20, 27)
    ]


def test_rows_keep_the_cells_with_a_value_by_column_letter(
    reader: ExportReader,
) -> None:
    """A date gives YYYY-MM-DD. A number gives its repr, with all its digits."""
    rows = {row.line: row for row in reader.rows(export_of(FIXTURE_ROWS))}

    assert rows[7] == ExportRow(line=7, cells={"C": "Summa köp/uttag", "G": "6292.84"})
    assert rows[10].cells == {"A": CARD_1, "B": CARDHOLDER_1}
    assert rows[24].cells == {
        "A": "2026-10-03",
        "B": "2026-10-04",
        "C": "HOTEL BOOKING",
        "D": "AMSTERDAM",
        "E": "SEK",
        "F": "0",
        "G": "5595.030000000001",
    }


def test_rows_keep_a_cell_in_any_column(reader: ExportReader) -> None:
    """The rows step does not know the layout, so it keeps all cells."""
    row = [*FIXTURE_ROWS[26], "", "late"]

    (*_, last) = reader.rows(changed(27, row))

    assert last == ExportRow(line=27, cells={"J": "late"})


def test_a_missing_sheet_row_keeps_the_line_of_the_next_row(
    reader: ExportReader,
) -> None:
    """Openpyxl does not write a row without cells. The row after it keeps its line."""
    rows = reader.rows(export_of([*FIXTURE_ROWS[:3], [], [], *FIXTURE_ROWS[3:]]))

    assert [row.line for row in rows][:4] == [1, 3, 6, 7]


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        pytest.param(
            datetime.fromisoformat("2026-10-01 12:30"),
            "a date without a time, got '2026-10-01 12:30:00'",
            id="date-with-time",
        ),
        pytest.param(time(12, 30), "text, a number or a date, got time", id="time"),
    ],
)
def test_rows_rejects_a_cell_that_is_not_text_a_number_or_a_date(
    reader: ExportReader, value: Cell, rule: str
) -> None:
    """The error names the line and the cell. Another type would lose its meaning."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(changed_cell(13, 0, value))

    assert_line_error(excinfo.value, 13, "cell A", rule)


def test_does_not_close_the_stream(reader: ExportReader) -> None:
    """The caller owns the stream, so the adapter leaves it open."""
    export = export_of(FIXTURE_ROWS)

    read(reader, export)

    assert not export.closed


# Problems with the whole export: no line


@pytest.mark.parametrize(
    ("export", "cause"),
    [
        pytest.param(io.BytesIO(b""), zipfile.BadZipFile, id="empty"),
        pytest.param(
            io.BytesIO((FIXTURES / "seb-debit-export.csv").read_bytes()),
            zipfile.BadZipFile,
            id="csv",
        ),
        pytest.param(
            io.BytesIO(xlsx(FIXTURE_ROWS)[:500]), zipfile.BadZipFile, id="truncated"
        ),
        pytest.param(io.BytesIO(zip_of({"a.txt": "a"})), KeyError, id="not-workbook"),
        pytest.param(with_part(SHEET, lambda _: b"<oops"), ParseError, id="bad-xml"),
        pytest.param(
            with_part(SHEET, lambda xml: xml.replace(b"<v>330</v>", b"<v>abc</v>")),
            ValueError,
            id="bad-number",
        ),
    ],
)
def test_rows_rejects_an_export_that_is_not_a_workbook(
    reader: ExportReader, export: BinaryIO, cause: type[Exception]
) -> None:
    """The error of openpyxl becomes the cause of an InvalidExportError."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(export)

    assert_line_error(excinfo.value, None, "export", "XLSX workbook")
    assert isinstance(excinfo.value.__cause__, cause)


def test_rows_rejects_a_different_first_sheet(reader: ExportReader) -> None:
    """The first sheet must have the name that SEB gives it."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(export_of(FIXTURE_ROWS, sheet_name="Sheet"))

    assert_line_error(excinfo.value, None, "first sheet", "'Sheet'")


@pytest.mark.parametrize(
    ("rows", "got"),
    [
        pytest.param(FIXTURE_ROWS[1:], "''", id="title-not-in-row-1"),
        pytest.param([], "''", id="empty-sheet"),
        pytest.param([label("Kontoutdrag")], "'Kontoutdrag'", id="other-title"),
    ],
)
def test_rows_rejects_a_sheet_without_the_title_in_a1(
    reader: ExportReader, rows: list[SheetRow], got: str
) -> None:
    """Cell A1 must be the title of the export."""
    with pytest.raises(InvalidExportError) as excinfo:
        reader.rows(export_of(rows))

    assert_line_error(excinfo.value, None, "cell A1", got)


# Recognition of the source


def test_source_is_the_source_of_its_errors(reader: ExportReader) -> None:
    """The name of the source is the name that the errors of the adapter give."""
    with pytest.raises(InvalidExportError) as excinfo:
        read(reader, io.BytesIO(b""))

    assert reader.source == excinfo.value.source == "SEB credit XLSX"


@pytest.mark.parametrize(
    "export",
    [
        pytest.param(export_of(FIXTURE_ROWS), id="swedish"),
        pytest.param(
            export_of(in_english(FIXTURE_ROWS), sheet_name="Transactions"),
            id="english",
        ),
        pytest.param(changed_cell(13, 0, time(12, 30)), id="bad-later-cell"),
        pytest.param(export_of(FIXTURE_ROWS[:1]), id="only-the-title"),
    ],
)
def test_recognizes_the_first_sheet_and_its_title(
    reader: ExportReader, export: BinaryIO
) -> None:
    """Only the name of the first sheet and cell A1 decide.

    A bad cell after the title is an error of rows.
    """
    assert reader.recognizes(export) is True


@pytest.mark.parametrize(
    "content",
    [
        pytest.param((FIXTURES / "revolut-export.csv").read_bytes(), id="revolut"),
        pytest.param((FIXTURES / "seb-debit-export.csv").read_bytes(), id="seb-debit"),
        pytest.param(b"", id="empty"),
        pytest.param(bytes(range(256)), id="binary"),
        pytest.param(xlsx(FIXTURE_ROWS)[:500], id="truncated-xlsx"),
        pytest.param(zip_of({"a.txt": "a"}), id="zip-that-is-not-a-workbook"),
        pytest.param(with_part(SHEET, lambda _: b"<oops").read(), id="bad-xml"),
        pytest.param(xlsx(FIXTURE_ROWS, sheet_name="Sheet"), id="other-sheet-name"),
        pytest.param(xlsx([label("Kontoutdrag")]), id="other-title"),
        pytest.param(xlsx([BLANK, *FIXTURE_ROWS]), id="title-in-row-2"),
    ],
)
def test_does_not_recognize_other_content(reader: ExportReader, content: bytes) -> None:
    """Content without the sheet and the title of the SEB credit XLSX gives False."""
    assert reader.recognizes(io.BytesIO(content)) is False
