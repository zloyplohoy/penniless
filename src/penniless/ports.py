"""Ports. The core uses them, and driven adapters implement them."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import BinaryIO, Protocol

from penniless.domain import Transaction


class TransactionRepository(Protocol):
    """Store transactions and give them back.

    The core uses only this port. A storage adapter, such as one for SQLite,
    supplies the implementation.
    """

    def add_all(self, transactions: tuple[Transaction, ...]) -> None:
        """Store all the transactions, or store none of them.

        If the method cannot store one of the transactions, it stores none of
        them. Thus a failure does not leave part of the transactions in the
        repository.

        Args:
            transactions: The transactions to store, in the order to store
                them. ``list_all`` gives them back in this order.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a full disk or a database file that a different
                process uses. Then the method stores none of the transactions.
        """
        ...

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were added.
            The result is a tuple, so a caller cannot change the stored
            transactions through it.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...


@dataclass(frozen=True, slots=True)
class MonthlyTotals:
    """The money in and the money out of one account in one month.

    Attributes:
        account: The account.
        month: The first day of the month. The month of a transaction is the
            month of its started-on date.
        money_in: The sum of the positive amounts. It is 0 or more.
        money_out: The sum of the negative amounts. It is 0 or less.
    """

    account: str
    month: date
    money_in: Decimal
    money_out: Decimal


class ReportQueries(Protocol):
    """Give reports that the storage calculates from the stored transactions.

    The core uses only this port. A storage adapter, such as one for SQLite,
    supplies the implementation.
    """

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Return the money in and the money out of each account in each month.

        Returns:
            One item for each account and month that has a transaction,
            ordered by month, then by account.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...


class StorageError(Exception):
    """Tell that the storage failed for a reason outside the app.

    The core defines this error. A ``TransactionRepository`` and a
    ``ReportQueries`` raise only this error when their storage fails.
    Examples are a full disk, a database file that a different process uses,
    or a COMMIT that fails. An adapter converts the errors of its libraries to
    this error with ``raise ... from err``, so the original error stays
    available as ``__cause__``. Callers catch this error and not the errors of
    the libraries.

    An error that comes from a bug, for example SQL that does not fit the
    schema, is not a ``StorageError``. The adapter does not convert it.
    """


class ExportReader(Protocol):
    """Read an export from one source and give its transactions.

    The core uses only this port. Each source, such as the Revolut CSV,
    has its own adapter. The adapter knows the rules of the source (encoding,
    columns, signs, fees and row states) and converts each row to the core
    convention.
    """

    def read(self, export: BinaryIO, account: str) -> tuple[Transaction, ...]:
        """Read all rows of one export and return its transactions.

        The caller owns the stream: the caller opens it before the call and
        closes it after the call. This method only reads the stream. It does
        not close it.

        Args:
            export: The export as a binary stream, for example a file opened
                with ``open(path, "rb")`` or an ``io.BytesIO``. The adapter
                decodes the bytes, because the encoding is a rule of the source.
            account: The account that all transactions of this export belong
                to. The caller gives it, because an export does not always
                name its account.

        Returns:
            The transactions in the core convention, in the order of the rows
            in the export. Rows that moved no money, or that are not complete,
            give no transaction. The read is all or nothing: the tuple is
            complete before the method returns.

        Raises:
            InvalidExportError: If the export is bad. Then the method returns
                no transactions.
        """
        ...


class InvalidExportError(Exception):
    """Tell that an export is bad and where the problem is.

    The core defines this error, and an ``ExportReader`` raises only this
    error for a bad export. An adapter converts the errors of its
    libraries to this error with ``raise ... from err``, so the original error
    stays available as ``__cause__``. Callers catch this error and not the
    errors of the libraries.

    ``str(error)`` is ``"<source>, line <line>: <problem>"``, or
    ``"<source>: <problem>"`` if the problem is not on one line.

    Attributes:
        source: The name of the source, for example ``"Revolut CSV"``.
        problem: What is wrong, for example
            ``"header must be present, got an empty file"``.
        line: The line in the export file where the problem is. The header is
            line 1. ``None`` if the problem is in the whole export, for
            example a wrong header or a wrong encoding.
    """

    def __init__(self, source: str, problem: str, line: int | None = None) -> None:
        """Make the error and its message.

        Args:
            source: The name of the source, for example ``"Revolut CSV"``.
            problem: What is wrong.
            line: The line in the export file where the problem is, or
                ``None`` if the problem is in the whole export.
        """
        location = source if line is None else f"{source}, line {line}"
        super().__init__(f"{location}: {problem}")
        self.source = source
        self.problem = problem
        self.line = line
