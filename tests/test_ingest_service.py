"""Tests for the ingest service.

The tests use a stub for the ExportReader port and the in-memory adapter as a
fake for the TransactionRepository port. They read no files.
"""

import io
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import BinaryIO

import pytest

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.domain import IngestedExport, Transaction
from penniless.ports import InvalidExportError, TransactionRepository
from penniless.services.ingest_service import IngestService

ACCOUNT = "revolut-a"
NAME = "revolut-export.csv"
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
SHA256_OF_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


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
    `transactions` or `error` before it calls the service. The stub records
    the bytes of the export, but does not parse them.
    """

    def __init__(self) -> None:
        """Make a stub that gives no transactions."""
        self.transactions: tuple[Transaction, ...] = ()
        self.error: InvalidExportError | None = None
        self.received: list[tuple[bytes, str]] = []

    def read(self, export: BinaryIO, account: str) -> tuple[Transaction, ...]:
        """Record the call. Then raise the error, if set, or give the transactions.

        Args:
            export: The export. The stub reads it and records its bytes.
            account: The account. The stub only records it.

        Returns:
            The transactions that the test set.

        Raises:
            InvalidExportError: If the test set an error.
        """
        self.received.append((export.read(), account))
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
    """Build the service with the stub reader, the in-memory repository and a clock.

    The clock always gives NOW.
    """
    return IngestService(reader, repository, lambda: NOW)


def test_stores_the_transactions_and_reports_how_many(
    service: IngestService,
    reader: StubExportReader,
    repository: TransactionRepository,
) -> None:
    """The service stores the transactions in order and counts them."""
    first = make_transaction()
    second = replace(first, description="Coffee")
    reader.transactions = (first, second)

    report = service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert repository.list_all() == (first, second)
    assert report.inserted == 2


def test_gives_the_bytes_of_the_export_and_the_account_to_the_reader(
    service: IngestService, reader: StubExportReader
) -> None:
    """The export reader gets all bytes of the export and the account, once."""
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert reader.received == [(b"abc", ACCOUNT)]


def test_registers_the_export_with_its_hash_name_and_time(
    service: IngestService, repository: TransactionRepository
) -> None:
    """The register gets the SHA-256 hash of the bytes, the name and the clock time."""
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert repository.list_exports() == (
        IngestedExport(sha256=SHA256_OF_ABC, name=NAME, ingested_at=NOW),
    )


def test_registers_an_export_without_transactions(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """An export with no transactions, for example only a header, is registered."""
    reader.transactions = ()

    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert [export.sha256 for export in repository.list_exports()] == [SHA256_OF_ABC]


def test_each_ingest_reports_only_its_own_count(
    service: IngestService, reader: StubExportReader
) -> None:
    """A second ingest does not count the transactions of the first ingest."""
    transaction = make_transaction()

    reader.transactions = (transaction, transaction)
    first_report = service.ingest(io.BytesIO(), NAME, ACCOUNT)
    reader.transactions = (transaction,)
    second_report = service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert (first_report.inserted, second_report.inserted) == (2, 1)


def test_reports_the_total_of_the_export(
    service: IngestService, reader: StubExportReader
) -> None:
    """The total is the exact sum of the amounts of all transactions in the export."""
    payment = make_transaction()
    top_up = replace(payment, description="Top-up", amount=Decimal("5000.00"))
    reader.transactions = (payment, top_up)

    report = service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert report.total == Decimal("4763.00")


def test_total_of_an_empty_export_is_a_decimal_zero(
    service: IngestService, reader: StubExportReader
) -> None:
    """An export without transactions gives a total of Decimal zero, not the int 0.

    Decimal(0) == 0 is True, so only the type check finds an int total.
    """
    reader.transactions = ()

    report = service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert report.total == Decimal(0)
    assert type(report.total) is Decimal


def test_bad_export_error_reaches_the_caller_unchanged(
    service: IngestService, reader: StubExportReader
) -> None:
    """The service does not catch, replace or wrap the error of the export reader."""
    error = InvalidExportError("Revolut CSV", "Amount must not be empty", line=3)
    reader.error = error

    with pytest.raises(InvalidExportError) as excinfo:
        service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert excinfo.value is error


def test_bad_export_stores_nothing(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """A bad export stores no transactions and does not go in the register."""
    reader.error = InvalidExportError("Revolut CSV", "Amount must not be empty", line=3)

    with pytest.raises(InvalidExportError):
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert repository.list_all() == ()
    assert repository.list_exports() == ()
