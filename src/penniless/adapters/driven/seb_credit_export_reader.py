"""An export reader for the SEB credit XLSX."""

import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import BinaryIO
from xml.etree.ElementTree import ParseError

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from penniless.domain import (
    AMOUNT_LIMIT,
    AMOUNT_QUANTUM,
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
)
from penniless.ports import InvalidExportError

_SOURCE = "SEB credit XLSX"
_SHEET_NAMES = ("Transaktioner", "Transactions")
_TITLES = ("Transaktionsexport", "Transactions Export")
_DATA_COLUMNS = "ABCDEFG"
_COLUMN_NAMES = dict(
    zip(
        _DATA_COLUMNS,
        ("Datum", "Bokfört", "Specifikation", "Ort", "Valuta", "Utl. belopp", "Belopp"),
        strict=True,
    )
)
_HEADER_ROWS = (
    _COLUMN_NAMES,
    dict(
        zip(
            _DATA_COLUMNS,
            (
                "Date",
                "Posted",
                "Specification",
                "City",
                "Currency",
                "Foreign amount",
                "Amount",
            ),
            strict=True,
        )
    ),
)
_CARD_NUMBER = re.compile(r"\d{6}\*+\d{4}")
_NOTE_PREFIXES = ("Valutakurs:", "Exchange Rate:")
_ACCOUNT_SECTION = "account"
_IDENTITY_SEPARATOR = "|"
_DATE_FORMAT = "%Y-%m-%d"
_FLOAT_TOLERANCE = Decimal("0.000001")
# openpyxl raises these errors for bytes that are not a valid workbook: not a
# ZIP archive, a ZIP archive without the parts of a workbook, XML that is not
# valid, or a number cell that is not a number.
_WORKBOOK_ERRORS = (zipfile.BadZipFile, KeyError, ParseError, ValueError)


class SebCreditExportReader:
    """Read an export of the SEB credit XLSX and give its rows and transactions.

    This class implements the `ExportReader` port. The export is a report
    with sections, not a table. The first section has the other events of the
    account, such as payments and fees. Then each card of the account has its
    own section with its purchases. A section starts with a section row and a
    column header row, and the data rows follow. A note row with the exchange
    rate can follow a data row. Total rows end the sections. SEB exports only
    posted rows, so each data row gives a transaction.

    The rows step does not know the sections. Thus each sheet row that is not
    blank is a row, also the title, section, column header, note and total
    rows. The transactions step needs these rows to find the section of each
    data row, and a rebuild has only the stored rows.

    Belopp is in SEK, and a positive Belopp is a purchase. Thus the amount of
    a transaction is Belopp with the opposite sign. Valuta is the currency of
    the purchase, not of Belopp. Thus a row in a different currency is
    accepted. The totals must agree with the data rows:

    - The Totalt belopp of a card section is the sum of Belopp of its rows.
    - Summa köp/uttag is the sum of the Totalt belopp of all card sections.
    - The first Totalt belopp is the sum of Belopp of the other events, plus
      Summa köp/uttag.

    The identity key of a transaction is made from the section, then the
    values of Datum, Bokfört, Specifikation, Ort, Valuta, Utl. belopp and
    Belopp, then the occurrence number of the row among the rows of the
    export with the same values. The section is the masked card number, or
    ``account`` for the other events. A "|" comes between the parts, for
    example ``541256******1111|2026-10-01|2026-10-02|GROCERY
    STORE|GOTEBORG|SEK|0|330|1``. SEB does not change these values in a later
    export. The occurrence numbers start at the first row in the file. The
    key has the parsed values, not the cell text. Thus ``330.0`` and ``330``
    give the same key. The name of the cardholder is not in the key.

    An export comes from the SEB credit XLSX if it is an XLSX workbook, its
    first sheet is ``Transaktioner`` or ``Transactions``, and its cell A1 is
    ``Transaktionsexport`` or ``Transactions Export``. SEB writes the labels
    in the language of its web page, and the reader accepts both languages.
    """

    source = _SOURCE

    @staticmethod
    def recognizes(export: BinaryIO) -> bool:
        """Tell if the export has the first sheet and the title of the SEB credit XLSX.

        Args:
            export: The export as a binary stream, at its start. The method
                reads the list of sheets and the first row of the first
                sheet. The caller owns the stream. This method does not
                close it.

        Returns:
            True if ``rows`` accepts the first sheet and its title, else
            False.
        """
        try:
            _check_title(_sheet_rows(export, max_row=1))
        except InvalidExportError:
            return False
        return True

    @staticmethod
    def rows(export: BinaryIO) -> tuple[ExportRow, ...]:
        """Split one SEB credit export into its rows.

        Args:
            export: The export as a binary stream of an XLSX workbook. The
                caller owns the stream. This method does not close it.

        Returns:
            One row for each row of the first sheet that has a cell with a
            value, in the order of the sheet. The line of a row is its row
            number in the sheet. The cells of a row are the cells with a
            value, by column letter (``"A"``, ``"B"`` and so on). A text cell
            keeps its text. A date cell gives the date as YYYY-MM-DD. A
            number cell gives the ``repr`` of the number, so no digit is
            lost, for example ``5595.030000000001``.

        Raises:
            InvalidExportError: If the export is not an XLSX workbook, its
                first sheet or its cell A1 is not that of the SEB credit
                XLSX, a date cell has a time, or a cell has a value that is
                not text, a number or a date.
        """
        sheet_rows = _sheet_rows(export)
        _check_title(sheet_rows)
        return tuple(
            ExportRow(
                line=line,
                cells={
                    column: _cell_text(value, line, column)
                    for column, value in values.items()
                },
            )
            for line, values in sheet_rows
        )

    @staticmethod
    def transactions(
        rows: tuple[ExportRow, ...], export: IngestedExport
    ) -> tuple[Transaction, ...]:
        """Convert the rows of one SEB credit export to transactions.

        Args:
            rows: The rows of one export, in the order of the sheet.
            export: The ingested export that the rows come from. Each
                transaction gets the account of the export.

        Returns:
            One transaction for each data row, in the order of the rows. The
            started-on date is Datum, because that is the date of the
            purchase. Bokfört can be later. The source of each transaction is
            the sha256 of the export and the line of its row.

        Raises:
            InvalidExportError: If the rows do not have the layout of the SEB
                credit XLSX, a data row has a cell that is empty or not
                valid, a Belopp is not a multiple of 0.01, or a total does
                not agree with its rows. The error gives the line of the row
                that is bad, or of the total that does not agree.
        """
        walk = _Walk(rows)
        walk.take(_Kind.TITLE)
        walk.take(_Kind.OTHER_EVENTS)
        data_rows = walk.section(_ACCOUNT_SECTION)
        purchase_sum_row = walk.take(_Kind.PURCHASE_SUM)
        purchase_sum = _Row(purchase_sum_row).amount("G", "Summa köp/uttag")
        _check_total(
            walk.take(_Kind.TOTAL),
            _sum_of(data_rows) + purchase_sum,
            "the Belopp of the other events plus Summa köp/uttag",
        )
        card_totals = Decimal(0)
        while not walk.at_end():
            card_number = walk.take(_Kind.CARD).cells["A"]
            walk.take(_Kind.PURCHASES)
            card_rows = walk.section(card_number)
            card_totals += _check_total(
                walk.take(_Kind.TOTAL),
                _sum_of(card_rows),
                f"the Belopp of the rows of card {card_number}",
            )
            data_rows += card_rows
        if purchase_sum != card_totals:
            raise _Row(purchase_sum_row).error(
                f"Summa köp/uttag must be {card_totals} (the Totalt belopp of all"
                f" cards), got {purchase_sum_row.cells['G']!r}"
            )

        seen: Counter[tuple[str, ...]] = Counter()
        transactions = []
        for row in data_rows:
            seen[row.identity] += 1
            transactions.append(
                Transaction(
                    account=export.account,
                    started_on=row.started_on,
                    description=row.description,
                    amount=-row.belopp,
                    identity_key=_IDENTITY_SEPARATOR.join(
                        (*row.identity, str(seen[row.identity]))
                    ),
                    source_row=SourceRow(sha256=export.sha256, line=row.line),
                )
            )
        return tuple(transactions)


def _sheet_rows(
    export: BinaryIO, max_row: int | None = None
) -> list[tuple[int, dict[str, object]]]:
    # All calls to openpyxl are here, so this function alone converts its
    # errors. The function gives the values of the first sheet, as read.
    try:
        workbook = load_workbook(export, read_only=True, data_only=True)
        try:
            sheet_name = workbook.sheetnames[0]
            if sheet_name not in _SHEET_NAMES:
                raise InvalidExportError(
                    _SOURCE,
                    f"first sheet must be named {' or '.join(map(repr, _SHEET_NAMES))},"
                    f" got {sheet_name!r}",
                )
            sheet = workbook[sheet_name]
            # Read-only mode trusts the size of the sheet that the file
            # states. The reset makes openpyxl read all cells of the file.
            sheet.reset_dimensions()
            # openpyxl gives an empty row for each row that the file does not
            # have. Thus the count is the row number in the sheet.
            sheet_rows = []
            for line, values in enumerate(
                sheet.iter_rows(max_row=max_row, values_only=True), start=1
            ):
                cells = {
                    get_column_letter(column): value
                    for column, value in enumerate(values, start=1)
                    if value not in (None, "")
                }
                if cells:
                    sheet_rows.append((line, cells))
            return sheet_rows
        finally:
            workbook.close()
    except _WORKBOOK_ERRORS as err:
        raise InvalidExportError(
            _SOURCE, f"export must be an XLSX workbook, got the error {str(err)!r}"
        ) from err


def _check_title(sheet_rows: list[tuple[int, dict[str, object]]]) -> None:
    first_line, first_cells = sheet_rows[0] if sheet_rows else (1, {})
    title = first_cells.get("A", "") if first_line == 1 else ""
    if title not in _TITLES:
        raise InvalidExportError(
            _SOURCE,
            f"cell A1 must be {' or '.join(map(repr, _TITLES))}, got {title!r}",
        )


def _cell_text(value: object, line: int, column: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.time() != time.min:
            raise InvalidExportError(
                _SOURCE,
                f"cell {column} must be a date without a time, got"
                f" {value.isoformat(sep=' ')!r}",
                line=line,
            )
        return value.date().isoformat()
    if isinstance(value, int | float):
        return repr(value)
    raise InvalidExportError(
        _SOURCE,
        f"cell {column} must be text, a number or a date, got {type(value).__name__}",
        line=line,
    )


class _Kind(Enum):
    # The value of each kind is its name in error messages.
    TITLE = "the title row"
    OTHER_EVENTS = "the Totalt övriga händelser row"
    PURCHASE_SUM = "the Summa köp/uttag row"
    TOTAL = "a Totalt belopp row"
    CARD = "a card row"
    PURCHASES = "a Köp/uttag row"
    HEADER = "a column header row"
    DATA = "a data row"
    NOTE = "a note row"
    UNKNOWN = "a row that is not part of the layout"


_LABELS = {
    "Transaktionsexport": _Kind.TITLE,
    "Transactions Export": _Kind.TITLE,
    "Totalt övriga händelser": _Kind.OTHER_EVENTS,
    "Total other events": _Kind.OTHER_EVENTS,
    "Köp/uttag": _Kind.PURCHASES,
    "Purchases/withdrawals": _Kind.PURCHASES,
    "Summa köp/uttag": _Kind.PURCHASE_SUM,
    "Total purchases/withdrawal": _Kind.PURCHASE_SUM,
    "Totalt belopp": _Kind.TOTAL,
    "Total sum": _Kind.TOTAL,
}
# A label row has one label and a value in G or not. The title has the time
# of the export in G, and a total row has the total in G.
_G_ALLOWED = {
    _Kind.TITLE: {False, True},
    _Kind.OTHER_EVENTS: {False},
    _Kind.PURCHASES: {False},
    _Kind.PURCHASE_SUM: {True},
    _Kind.TOTAL: {True},
}


def _kind(cells: dict[str, str]) -> _Kind:
    first = cells.get("A", "")
    if _parsed_date(first) is not None:
        return _Kind.DATA
    if _CARD_NUMBER.fullmatch(first) and cells.keys() <= {"A", "B"}:
        return _Kind.CARD
    if cells in _HEADER_ROWS:
        return _Kind.HEADER
    if first.startswith(_NOTE_PREFIXES) and cells.keys() == {"A"}:
        return _Kind.NOTE
    labels = [text for column, text in cells.items() if column != "G"]
    kind = _LABELS.get(labels[0]) if len(labels) == 1 else None
    if kind is not None and ("G" in cells) in _G_ALLOWED[kind]:
        return kind
    return _Kind.UNKNOWN


def _parsed_date(text: str) -> date | None:
    try:
        return date.strptime(text, _DATE_FORMAT)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class _DataRow:
    line: int
    started_on: date
    description: str
    belopp: Decimal
    identity: tuple[str, ...]


class _Walk:
    """Go through the rows in order, and check the kind of each row."""

    def __init__(self, rows: tuple[ExportRow, ...]) -> None:
        self._rows = rows
        self._kinds = [_kind(row.cells) for row in rows]
        self._next = 0

    def at_end(self) -> bool:
        return self._next == len(self._rows)

    def _next_is(self, kind: _Kind) -> bool:
        return not self.at_end() and self._kinds[self._next] is kind

    def take(self, kind: _Kind) -> ExportRow:
        if self.at_end():
            raise InvalidExportError(
                _SOURCE, f"export must continue with {kind.value}, got no more rows"
            )
        row = self._rows[self._next]
        found = self._kinds[self._next]
        if found is not kind:
            # The message names only the columns, not the values. A row can
            # have the name of a cardholder.
            raise _Row(row).error(
                f"row must be {kind.value}, got {found.value} with cells in"
                f" {', '.join(row.cells)}"
            )
        self._next += 1
        return row

    def section(self, section: str) -> list[_DataRow]:
        self.take(_Kind.HEADER)
        data_rows = []
        while self._next_is(_Kind.DATA):
            data_rows.append(_Row(self.take(_Kind.DATA)).data_row(section))
            if self._next_is(_Kind.NOTE):
                self.take(_Kind.NOTE)
        return data_rows


def _sum_of(data_rows: list[_DataRow]) -> Decimal:
    return sum((row.belopp for row in data_rows), start=Decimal(0))


def _check_total(total_row: ExportRow, expected: Decimal, meaning: str) -> Decimal:
    total = _Row(total_row).amount("G", "Totalt belopp")
    if total != expected:
        raise _Row(total_row).error(
            f"Totalt belopp must be {expected} ({meaning}), got"
            f" {total_row.cells['G']!r}"
        )
    return total


def _identity_number(number: Decimal) -> str:
    # Equal numbers give the same text, whatever their trailing zeros.
    # Adding 0 turns -0 into 0.
    return format((number + 0).normalize(), "f")


class _Row:
    def __init__(self, export_row: ExportRow) -> None:
        self.line = export_row.line
        self._cells = export_row.cells

    def error(self, problem: str) -> InvalidExportError:
        return InvalidExportError(_SOURCE, problem, line=self.line)

    def data_row(self, section: str) -> _DataRow:
        extra_columns = [
            column for column in self._cells if column not in _COLUMN_NAMES
        ]
        if extra_columns:
            raise self.error(
                f"row must have cells only in columns A to G, got cells in"
                f" {', '.join(extra_columns)}"
            )
        started_on = self.date_of("A")
        posted_on = self.date_of("B")
        description = self.non_empty_cell("C")
        city = self._cells.get("D", "")
        currency = self.non_empty_cell("E")
        foreign_amount = self.decimal("F", _COLUMN_NAMES["F"])
        belopp = self.amount("G", _COLUMN_NAMES["G"])
        return _DataRow(
            line=self.line,
            started_on=started_on,
            description=description,
            belopp=belopp,
            identity=(
                section,
                started_on.isoformat(),
                posted_on.isoformat(),
                description,
                city,
                currency,
                _identity_number(foreign_amount),
                _identity_number(belopp),
            ),
        )

    def non_empty_cell(self, column: str, field: str | None = None) -> str:
        cell_text = self._cells.get(column, "")
        if cell_text == "":
            raise self.error(f"{field or _COLUMN_NAMES[column]} must not be empty")
        return cell_text

    def date_of(self, column: str) -> date:
        cell_text = self.non_empty_cell(column)
        parsed = _parsed_date(cell_text)
        if parsed is None:
            raise self.error(
                f"{_COLUMN_NAMES[column]} must be YYYY-MM-DD, got {cell_text!r}"
            )
        return parsed

    def decimal(self, column: str, field: str) -> Decimal:
        cell_text = self.non_empty_cell(column, field)
        try:
            number = Decimal(cell_text)
        except InvalidOperation as err:
            raise self.error(f"{field} must be a number, got {cell_text!r}") from err
        if not number.is_finite():
            raise self.error(f"{field} must be finite, got {cell_text!r}")
        return number

    def amount(self, column: str, field: str) -> Decimal:
        cell_text = self._cells.get(column, "")
        number = self.decimal(column, field)
        # The limit check comes first. Then quantize cannot fail, because
        # the result has fewer digits than the decimal context allows.
        if not abs(number) < AMOUNT_LIMIT:
            raise self.error(
                f"{field} must be less than {AMOUNT_LIMIT} in absolute value,"
                f" got {cell_text!r}"
            )
        # Excel keeps numbers as floats, so a number such as 5595.03 can
        # come back as 5595.030000000001. Rounding removes this small error,
        # but a larger difference is a real part of an öre.
        rounded = number.quantize(AMOUNT_QUANTUM)
        if abs(rounded - number) > _FLOAT_TOLERANCE:
            raise self.error(
                f"{field} must be a multiple of {AMOUNT_QUANTUM}, got {cell_text!r}"
            )
        return rounded
