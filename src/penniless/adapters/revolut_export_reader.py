"""An export reader for the account statement CSV from Revolut."""

import csv
from collections.abc import Iterator, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from io import TextIOWrapper
from typing import Any, BinaryIO
from zoneinfo import ZoneInfo

from penniless.domain import Transaction
from penniless.ports import InvalidExportError

_SOURCE = "Revolut export"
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
_TZINFO = ZoneInfo("Europe/Stockholm")
_STARTED_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class RevolutExportReader:
    """Read a Revolut account statement CSV and give its transactions.

    This class implements the `ExportReader` port. It uses only completed
    rows. It skips reverted and pending rows, because they moved no money or
    can still change. The core accepts only SEK, so a row in a different
    currency stops the read. The balance of each completed row must agree
    with the balance of the completed row before it.
    """

    @staticmethod
    def read(export: BinaryIO, account: str) -> tuple[Transaction, ...]:
        """Read all rows of one Revolut export and return its transactions.

        Args:
            export: The export as a binary stream of UTF-8 text. The caller
                owns the stream. This method does not close it.
            account: The account that all transactions of this export
                belong to.

        Returns:
            The transactions of the completed rows, in the order of the rows
            in the export. The amount of each transaction includes its fee.

        Raises:
            InvalidExportError: If the export is not UTF-8 or not valid CSV,
                if a column is missing from the header, or if a row is bad.
                A row is bad if it has too few or too many cells, an unknown
                state, a currency that is not SEK, a cell that is empty or
                not valid, or a balance that does not agree with the balance
                before it.
        """
        export_text = TextIOWrapper(export, encoding="utf-8", newline="")
        csv_reader = csv.DictReader(export_text)
        try:
            _check_header(csv_reader.fieldnames)
            return tuple(_transactions(csv_reader, account))
        except UnicodeDecodeError as err:
            raise InvalidExportError(_SOURCE, "the export must be UTF-8") from err
        except csv.Error as err:
            # line_num counts only the lines that the reader completed, so
            # the line with the error is the next one.
            raise InvalidExportError(
                _SOURCE,
                f"row must be valid CSV, got the error {str(err)!r}",
                line=csv_reader.line_num + 1,
            ) from err
        finally:
            export_text.detach()


def _check_header(header: Sequence[str] | None) -> None:
    if header is None:
        raise InvalidExportError(_SOURCE, "header must be present, got an empty file")
    missing_columns = [column for column in _REQUIRED_COLUMNS if column not in header]
    if missing_columns:
        raise InvalidExportError(
            _SOURCE, f"header must have the columns {', '.join(missing_columns)}"
        )


def _transactions(
    csv_reader: csv.DictReader[str], account: str
) -> Iterator[Transaction]:
    previous_balance: Decimal | None = None
    for cells in csv_reader:
        row = _ExportRow(cells, csv_reader.line_num)

        if row.state() is not _State.COMPLETED:
            continue
        currency = row.cell("Currency")
        if currency != "SEK":
            raise row.error(f"Currency must be SEK, got {currency!r}")

        amount = row.decimal("Amount") - row.decimal("Fee")
        balance = row.decimal("Balance")
        if previous_balance is not None:
            expected_balance = previous_balance + amount
            if balance != expected_balance:
                raise row.error(
                    f"Balance must be {expected_balance} (previous balance "
                    f"plus Amount minus Fee), got {row.cell('Balance')!r}"
                )
        previous_balance = balance

        yield Transaction(
            account=account,
            started_on=row.started_on(),
            description=row.cell("Description"),
            amount=amount,
        )


class _State(StrEnum):
    COMPLETED = "COMPLETED"
    REVERTED = "REVERTED"
    PENDING = "PENDING"


class _ExportRow:
    def __init__(self, cells: dict[str | Any, str | Any], line_number: int) -> None:
        self.line_number = line_number
        if None in cells:
            cell_count = len(_REQUIRED_COLUMNS) + len(cells[None])
            raise self.error(
                f"row must have {len(_REQUIRED_COLUMNS)} cells, got {cell_count}"
            )
        for column in _REQUIRED_COLUMNS:
            if cells[column] is None:
                raise self.error(f"{column} is missing")
        self._cells: dict[str, str] = cells

    def error(self, problem: str) -> InvalidExportError:
        return InvalidExportError(_SOURCE, problem, line=self.line_number)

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

    def started_on(self) -> date:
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
        return started_at.date()
