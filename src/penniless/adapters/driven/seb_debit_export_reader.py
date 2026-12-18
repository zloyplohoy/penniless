"""An export reader for the SEB debit CSV."""

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from io import TextIOWrapper
from typing import BinaryIO

from penniless.domain import (
    AMOUNT_LIMIT,
    AMOUNT_QUANTUM,
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
)
from penniless.ports import InvalidExportError

_SOURCE = "SEB debit CSV"
_REQUIRED_COLUMNS = (
    "Booking date",
    "Value date",
    "Voucher number",
    "Text",
    "Amount",
    "Balance",
)
_DELIMITER = ";"
_IDENTITY_SEPARATOR = "|"
_DATE_FORMAT = "%Y-%m-%d"


class SebDebitExportReader:
    """Read an export of the SEB debit CSV and give its rows and transactions.

    This class implements the `ExportReader` port. SEB exports only booked
    rows, and their values are final, so each row gives a transaction. The
    account is in SEK, and the export has no currency column. The rows are
    newest first. The Balance of each row must be its Amount plus the Balance
    of the next row, which is older.

    The identity key of a transaction is made from the values of Booking
    date, Value date, Voucher number and Amount, then the occurrence number
    of the row among the rows of the export with the same four values. A "|"
    comes between the parts, for example
    ``2026-10-26|2026-10-23|5490990789|-680|1``. The key has the parsed
    values, not the cell text. Thus ``-680.000`` and ``-680.00`` give the
    same key.

    The occurrence numbers start at the oldest row, at the end of the file.
    SEB adds a row to an export when it books the row. Thus, for the same
    dates, a later export can have more rows than an earlier export only on
    the newest booking date of the earlier export. These new rows are newer,
    so they get the next occurrence numbers, and the rows that the earlier
    export had keep their numbers.

    Text is not in the key, because nobody has verified that SEB keeps it
    the same across exports. Balance is not in the key, because it depends
    on the order of the rows in one day, and that order can change.

    An export comes from the SEB debit CSV if its first line is a
    semicolon-separated UTF-8 header with all SEB debit columns. A byte order
    mark before the header is optional.
    """

    source = _SOURCE

    @staticmethod
    def recognizes(export: BinaryIO) -> bool:
        """Tell if the export has the header of the SEB debit CSV.

        Args:
            export: The export as a binary stream, at its start. The method
                reads only its first line. The caller owns the stream. This
                method does not close it.

        Returns:
            True if ``rows`` accepts the header of the export, else False.
        """
        try:
            _checked_header(export)
        except InvalidExportError:
            return False
        return True

    @staticmethod
    def rows(export: BinaryIO) -> tuple[ExportRow, ...]:
        """Split one SEB debit export into its rows.

        Args:
            export: The export as a binary stream of UTF-8 text, with or
                without a byte order mark. The caller owns the stream. This
                method does not close it.

        Returns:
            All rows of the export, in the order of the file. Each row has a
            cell for each column of the header. A blank line is not a row.

        Raises:
            InvalidExportError: If the export is not UTF-8 or not valid CSV,
                if the header is missing, has a column two times, or does not
                have an SEB debit column, or if a row has too few or too many
                cells.
        """
        header = _checked_header(export)
        export_text = TextIOWrapper(export, encoding="utf-8", newline="")
        csv_reader = csv.reader(export_text, delimiter=_DELIMITER)
        try:
            # line_num counts the lines that csv_reader has read, also the
            # line with an error. The header is line 1, and csv_reader starts
            # after it.
            rows = (
                _export_row(header, cells, csv_reader.line_num + 1)
                for cells in csv_reader
                if cells
            )
            return tuple(rows)
        except UnicodeDecodeError as err:
            raise InvalidExportError(_SOURCE, "the export must be UTF-8") from err
        except csv.Error as err:
            raise InvalidExportError(
                _SOURCE,
                f"row must be valid CSV, got the error {str(err)!r}",
                line=csv_reader.line_num + 1,
            ) from err
        finally:
            export_text.detach()

    @staticmethod
    def transactions(
        rows: tuple[ExportRow, ...], export: IngestedExport
    ) -> tuple[Transaction, ...]:
        """Convert the rows of one SEB debit export to transactions.

        Args:
            rows: The rows of one export, in the order of the file.
            export: The ingested export that the rows come from. Each
                transaction gets the account of the export.

        Returns:
            One transaction for each row, in the order of the rows. The
            started-on date is the Value date, because that is the date the
            transaction was made. The Booking date can be later. The source
            of each transaction is the sha256 of the export and the line of
            its row.

        Raises:
            InvalidExportError: If a row is bad. A row is bad if it does not
                have an SEB debit column, has a cell that is empty or not
                valid, an Amount that is not a multiple of 0.01, or a Balance
                that does not agree with the row before it.
        """
        parsed_rows = _parsed_rows(rows)
        identity_counts = Counter(row.identity for row in parsed_rows)
        seen: Counter[tuple[str, ...]] = Counter()
        transactions = []
        for row in parsed_rows:
            seen[row.identity] += 1
            # The oldest of the equal rows is the last one in the file, and
            # it gets occurrence number 1.
            occurrence = identity_counts[row.identity] - seen[row.identity] + 1
            transactions.append(
                Transaction(
                    account=export.account,
                    started_on=row.value_date,
                    description=row.text,
                    amount=row.amount,
                    identity_key=_IDENTITY_SEPARATOR.join(
                        (*row.identity, str(occurrence))
                    ),
                    source_row=SourceRow(sha256=export.sha256, line=row.line),
                )
            )
        return tuple(transactions)


def _checked_header(export: BinaryIO) -> list[str]:
    # rows and recognizes both use this function, so they cannot disagree
    # about the header. The function reads only the first line. Thus a bad
    # byte in a later line does not change the result.
    try:
        # The utf-8-sig codec removes the byte order mark if the export has
        # one. Thus the mark does not become part of the first column name.
        header_text = export.readline().decode("utf-8-sig")
    except UnicodeDecodeError as err:
        raise InvalidExportError(_SOURCE, "the export must be UTF-8") from err
    if header_text == "":
        raise InvalidExportError(_SOURCE, "header must be present, got an empty file")
    try:
        header = next(csv.reader([header_text], delimiter=_DELIMITER))
    except csv.Error as err:
        raise InvalidExportError(
            _SOURCE, f"header must be valid CSV, got the error {str(err)!r}", line=1
        ) from err
    repeated_columns = sorted({column for column in header if header.count(column) > 1})
    if repeated_columns:
        raise InvalidExportError(
            _SOURCE,
            f"header must have each column one time, got {', '.join(repeated_columns)}"
            " two or more times",
        )
    missing_columns = [column for column in _REQUIRED_COLUMNS if column not in header]
    if missing_columns:
        raise InvalidExportError(
            _SOURCE, f"header must have the columns {', '.join(missing_columns)}"
        )
    return header


def _export_row(header: list[str], cells: list[str], line: int) -> ExportRow:
    if len(cells) != len(header):
        raise InvalidExportError(
            _SOURCE,
            f"row must have {len(header)} cells, got {len(cells)}",
            line=line,
        )
    return ExportRow(line=line, cells=dict(zip(header, cells, strict=True)))


@dataclass(frozen=True, slots=True)
class _ParsedRow:
    line: int
    value_date: date
    text: str
    amount: Decimal
    identity: tuple[str, ...]


def _parsed_rows(rows: tuple[ExportRow, ...]) -> list[_ParsedRow]:
    parsed_rows = []
    older_balance: Decimal | None = None
    for export_row in rows:
        row = _Row(export_row)

        booking_date = row.date_of("Booking date")
        value_date = row.date_of("Value date")
        voucher_number = row.non_empty_cell("Voucher number")
        text = row.non_empty_cell("Text")
        amount = row.amount()
        balance = row.decimal("Balance")
        if older_balance is not None and balance != older_balance:
            raise row.error(
                f"Balance must be {older_balance} (Balance minus Amount of the "
                f"row before), got {row.cell('Balance')!r}"
            )
        # The next row is older, so its Balance is the Balance before this
        # Amount.
        older_balance = balance - amount

        parsed_rows.append(
            _ParsedRow(
                line=export_row.line,
                value_date=value_date,
                text=text,
                amount=amount,
                identity=(
                    booking_date.isoformat(),
                    value_date.isoformat(),
                    voucher_number,
                    _identity_number(amount),
                ),
            )
        )
    return parsed_rows


def _identity_number(number: Decimal) -> str:
    # Equal numbers give the same text, whatever their trailing zeros.
    # Adding 0 turns -0 into 0.
    return format((number + 0).normalize(), "f")


class _Row:
    def __init__(self, export_row: ExportRow) -> None:
        self.line = export_row.line
        for column in _REQUIRED_COLUMNS:
            if column not in export_row.cells:
                raise self.error(f"{column} is missing")
        self._cells = export_row.cells

    def error(self, problem: str) -> InvalidExportError:
        return InvalidExportError(_SOURCE, problem, line=self.line)

    def cell(self, column: str) -> str:
        return self._cells[column]

    def non_empty_cell(self, column: str) -> str:
        cell_text = self.cell(column)
        if cell_text == "":
            raise self.error(f"{column} must not be empty")
        return cell_text

    def decimal(self, column: str) -> Decimal:
        cell_text = self.non_empty_cell(column)
        try:
            number = Decimal(cell_text)
        except InvalidOperation as err:
            raise self.error(f"{column} must be a number, got {cell_text!r}") from err
        if not number.is_finite():
            raise self.error(f"{column} must be finite, got {cell_text!r}")
        return number

    def amount(self) -> Decimal:
        cell_text = self.cell("Amount")
        amount = self.decimal("Amount")
        # The limit check comes first. Then quantize cannot fail, because
        # the result has fewer digits than the decimal context allows.
        if not abs(amount) < AMOUNT_LIMIT:
            raise self.error(
                f"Amount must be less than {AMOUNT_LIMIT} in absolute value,"
                f" got {cell_text!r}"
            )
        if amount.quantize(AMOUNT_QUANTUM) != amount:
            raise self.error(
                f"Amount must be a multiple of {AMOUNT_QUANTUM}, got {cell_text!r}"
            )
        return amount

    def date_of(self, column: str) -> date:
        cell_text = self.non_empty_cell(column)
        try:
            return date.strptime(cell_text, _DATE_FORMAT)
        except ValueError as err:
            raise self.error(f"{column} must be YYYY-MM-DD, got {cell_text!r}") from err
