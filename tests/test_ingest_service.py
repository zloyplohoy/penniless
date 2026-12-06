"""Tests for the ingest service.

The tests use a stub for the ExportReader port and the in-memory adapter as a
fake for the TransactionRepository port. They read no files.
"""

import io
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import BinaryIO

import pytest

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.domain import Transaction
from penniless.ports import InvalidExportError, TransactionRepository
from penniless.services.ingest_service import IngestService

ACCOUNT = "revolut-a"


def make_transaction() -> Transaction:
    """Build one valid transaction. Tests change single fields."""
    return Transaction(
        account=ACCOUNT,
        started_on=date(2026, 10, 1),
        description="Pizza Place",
        amount=Decimal("-237.00"),
    )


class StubExportReader:
    """Give fixed transactions or raise a fixed error, and record each call.

    This class implements the `ExportReader` port. A test sets
    `transactions` or `error` before it calls the service. The stub does not
    read the export.
    """

    def __init__(self) -> None:
        """Make a stub that gives no transactions."""
        self.transactions: tuple[Transaction, ...] = ()
        self.error: InvalidExportError | None = None
        self.received: list[tuple[BinaryIO, str]] = []

    def read(self, export: BinaryIO, account: str) -> tuple[Transaction, ...]:
        """Record the call. Then raise the error, if set, or give the transactions.

        Args:
            export: The export. The stub only records it.
            account: The account. The stub only records it.

        Returns:
            The transactions that the test set.

        Raises:
            InvalidExportError: If the test set an error.
        """
        self.received.append((export, account))
        if self.error is not None:
            raise self.error
        return self.transactions


# Fixtures. They are the composition root of these tests. The IngestService
# constructor declares the ports, so ty checks that the stub fits ExportReader.


@pytest.fixture
def reader() -> StubExportReader:
    """Build a stub export reader that gives no transactions."""
    return StubExportReader()


@pytest.fixture
def repository() -> TransactionRepository:
    """Build a new, empty in-memory repository."""
    return InMemoryTransactionRepository()


@pytest.fixture
def service(
    reader: StubExportReader, repository: TransactionRepository
) -> IngestService:
    """Build the service with the stub export reader and the in-memory repository."""
    return IngestService(reader, repository)


def test_stores_the_transactions_and_reports_how_many(
    service: IngestService,
    reader: StubExportReader,
    repository: TransactionRepository,
) -> None:
    """The service stores the transactions in order and counts them."""
    first = make_transaction()
    second = replace(first, description="Coffee")
    reader.transactions = (first, second)

    report = service.ingest(io.BytesIO(), ACCOUNT)

    assert repository.list_all() == (first, second)
    assert report.inserted == 2


def test_gives_the_export_and_account_to_the_reader(
    service: IngestService, reader: StubExportReader
) -> None:
    """The export reader gets the same stream object and the account, once."""
    export = io.BytesIO()

    service.ingest(export, ACCOUNT)

    assert reader.received == [(export, ACCOUNT)]


def test_each_ingest_reports_only_its_own_count(
    service: IngestService, reader: StubExportReader
) -> None:
    """A second ingest does not count the transactions of the first ingest."""
    transaction = make_transaction()

    reader.transactions = (transaction, transaction)
    first_report = service.ingest(io.BytesIO(), ACCOUNT)
    reader.transactions = (transaction,)
    second_report = service.ingest(io.BytesIO(), ACCOUNT)

    assert (first_report.inserted, second_report.inserted) == (2, 1)


def test_reports_the_total_of_the_export(
    service: IngestService, reader: StubExportReader
) -> None:
    """The total is the exact sum of the amounts of all transactions in the export."""
    payment = make_transaction()
    top_up = replace(payment, description="Top-up", amount=Decimal("5000.00"))
    reader.transactions = (payment, top_up)

    report = service.ingest(io.BytesIO(), ACCOUNT)

    assert report.total == Decimal("4763.00")


def test_total_of_an_empty_export_is_a_decimal_zero(
    service: IngestService, reader: StubExportReader
) -> None:
    """An export without transactions gives a total of Decimal zero, not the int 0.

    Decimal(0) == 0 is True, so only the type check finds an int total.
    """
    reader.transactions = ()

    report = service.ingest(io.BytesIO(), ACCOUNT)

    assert report.total == Decimal(0)
    assert type(report.total) is Decimal


def test_bad_export_error_reaches_the_caller_unchanged(
    service: IngestService, reader: StubExportReader
) -> None:
    """The service does not catch, replace or wrap the error of the export reader."""
    error = InvalidExportError("Revolut CSV", "Amount must not be empty", line=3)
    reader.error = error

    with pytest.raises(InvalidExportError) as excinfo:
        service.ingest(io.BytesIO(), ACCOUNT)

    assert excinfo.value is error
