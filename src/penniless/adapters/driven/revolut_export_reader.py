"""An export reader for the Revolut CSV."""

import csv
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from io import TextIOWrapper
from typing import BinaryIO
from zoneinfo import ZoneInfo

from penniless.domain import ExportRow, IngestedExport, SourceRow, Transaction
from penniless.ports import InvalidExportError

_SOURCE = "Revolut CSV"
_ENCODING = "utf-8"
_REQUIRED_COLUMNS = (
    "Type",
    "Product",
    "Started Date",
    "Completed Date",
    "Description",
    "Amount",
    "Fee",
    "Currency",
    "State",
    "Balance",
)
_IDENTITY_SEPARATOR = "|"
_TZINFO = ZoneInfo("Europe/Stockholm")
_STARTED_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class RevolutExportReader:
    """Read an export of the Revolut CSV and give its rows and transactions.

    This class implements the `ExportReader` port. It gives all rows, but it
    converts only completed rows to transactions. It skips reverted and
    pending rows, because they moved no money or can still change. The core
    accepts only SEK, so a row in a different currency stops the conversion.
    The balance of each completed row must agree with the balance of the
    completed row before it.

    The identity key of a transaction is made from the values of Started
    Date, Type, Amount and Fee, then the occurrence number of the row among
    the completed rows of the export with the same four values. A "|" comes
    between the parts, for example
    ``2026-10-12 08:02:11|Card Payment|-38|0|1``. The key has the parsed
    values, not the cell text. Thus ``-38.00`` and ``-38.0`` give the same
    key, and ``2026-10-12 8:02:11`` and ``2026-10-12 08:02:11`` give the
    same key. Description, Balance and Completed Date are not in the key,
    because Revolut can change them in a later export.

    An export comes from the Revolut CSV if its first line is a
    comma-separated UTF-8 header with all Revolut columns.
    """

    source = _SOURCE

    @staticmethod
    def recognizes(export: BinaryIO) -> bool:
        """Tell if the export has the header of the Revolut CSV.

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
        """Split one Revolut export into its rows.

        Args:
            export: The export as a binary stream of UTF-8 text. The caller
                owns the stream. This method does not close it.

        Returns:
            All rows of the export, in the order of the file. Each row has a
            cell for each column of the header. A blank line is not a row.

        Raises:
            InvalidExportError: If the export is not UTF-8 or not valid CSV,
                if the header is missing, has a column two times, or does not
                have a Revolut column, or if a row has too few or too many
                cells.
        """
        header = _checked_header(export)
        export_text = TextIOWrapper(export, encoding=_ENCODING, newline="")
        csv_reader = csv.reader(export_text)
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
        """Convert the rows of one Revolut export to transactions.

        Args:
            rows: The rows of one export, in the order of the file.
            export: The ingested export that the rows come from. Each
                transaction gets the account of the export.

        Returns:
            The transactions of the completed rows, in the order of the rows.
            The amount of each transaction includes its fee. The source of
            each transaction is the sha256 of the export and the line of its
            row.

        Raises:
            InvalidExportError: If a row is bad. A row is bad if it does not
                have a Revolut column, has an unknown state, a currency that
                is not SEK, a cell that is empty or not valid, or a balance
                that does not agree with the balance before it.
        """
        return tuple(_transactions(rows, export))


def _checked_header(export: BinaryIO) -> list[str]:
    # rows and recognizes both use this function, so they cannot disagree
    # about the header. The function reads only the first line. Thus a bad
    # byte in a later line does not change the result.
    try:
        header_text = export.readline().decode(_ENCODING)
    except UnicodeDecodeError as err:
        raise InvalidExportError(_SOURCE, "the export must be UTF-8") from err
    if header_text == "":
        raise InvalidExportError(_SOURCE, "header must be present, got an empty file")
    try:
        header = next(csv.reader([header_text]))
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


def _transactions(
    rows: tuple[ExportRow, ...], export: IngestedExport
) -> Iterator[Transaction]:
    previous_balance: Decimal | None = None
    occurrences: Counter[tuple[str, ...]] = Counter()
    for export_row in rows:
        row = _Row(export_row)

        if row.state() is not _State.COMPLETED:
            continue
        currency = row.cell("Currency")
        if currency != "SEK":
            raise row.error(f"Currency must be SEK, got {currency!r}")

        started_at = row.started_at()
        amount_cell = row.decimal("Amount")
        fee = row.decimal("Fee")
        amount = amount_cell - fee
        balance = row.decimal("Balance")
        if previous_balance is not None:
            expected_balance = previous_balance + amount
            if balance != expected_balance:
                raise row.error(
                    f"Balance must be {expected_balance} (previous balance "
                    f"plus Amount minus Fee), got {row.cell('Balance')!r}"
                )
        previous_balance = balance

        identity = (
            started_at.strftime(_STARTED_DATE_FORMAT),
            row.cell("Type"),
            _identity_number(amount_cell),
            _identity_number(fee),
        )
        occurrences[identity] += 1
        yield Transaction(
            account=export.account,
            started_on=started_at.date(),
            description=row.non_empty_cell("Description"),
            amount=amount,
            identity_key=_IDENTITY_SEPARATOR.join(
                (*identity, str(occurrences[identity]))
            ),
            source_row=SourceRow(sha256=export.sha256, line=export_row.line),
        )


def _identity_number(number: Decimal) -> str:
    # Equal numbers give the same text, whatever their trailing zeros.
    # Adding 0 turns -0 into 0.
    return format((number + 0).normalize(), "f")


class _State(StrEnum):
    COMPLETED = "COMPLETED"
    REVERTED = "REVERTED"
    PENDING = "PENDING"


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

    def state(self) -> _State:
        cell_text = self.cell("State")
        try:
            return _State(cell_text)
        except ValueError as err:
            raise self.error(
                f"State must be one of {', '.join(_State)}, got {cell_text!r}"
            ) from err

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

    def started_at(self) -> datetime:
        cell_text = self.non_empty_cell("Started Date")
        try:
            # The replace call does not convert the time. Revolut writes the
            # time without a zone, and the time is already Swedish local time.
            # The call states that zone, and it satisfies the ruff check
            # DTZ007, which does not accept a datetime without a zone.
            started_at = datetime.strptime(cell_text, _STARTED_DATE_FORMAT).replace(
                tzinfo=_TZINFO
            )
        except ValueError as err:
            raise self.error(
                f"Started Date must be YYYY-MM-DD HH:MM:SS, got {cell_text!r}"
            ) from err
        return started_at
