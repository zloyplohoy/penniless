"""Tests for the list service.

The tests use the in-memory adapter as a fake for the TransactionRepository
port.
"""

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.domain import (
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.services.list_service import ListService, MerchantCount


def test_list_transactions_gives_the_stored_transactions_in_order() -> None:
    """The service gives each stored transaction, in the order they were stored."""
    repository = InMemoryTransactionRepository()
    first = Transaction(
        account="revolut-main",
        started_on=date(2026, 10, 2),
        description="Transit",
        amount=Decimal("-38.00"),
        identity_key="key-1",
        source_row=SourceRow(sha256="a" * 64, line=2),
    )
    second = Transaction(
        account="revolut-main",
        started_on=date(2026, 10, 1),
        description="Salary",
        amount=Decimal("25000.00"),
        identity_key="key-2",
        source_row=SourceRow(sha256="a" * 64, line=3),
    )
    export = IngestedExport(
        sha256="a" * 64,
        name="export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    rows = (ExportRow(line=2, cells={}), ExportRow(line=3, cells={}))
    repository.add_export(export, rows, (first, second))

    assert ListService(repository).list_transactions() == (first, second)


def test_list_transactions_of_an_empty_repository_is_empty() -> None:
    """With nothing stored, the service gives an empty tuple."""
    assert ListService(InMemoryTransactionRepository()).list_transactions() == ()


def test_list_exports_gives_the_register_in_order() -> None:
    """The service gives each export once, in the order of first ingestion."""
    repository = InMemoryTransactionRepository()
    first = IngestedExport(
        sha256="b" * 64,
        name="october.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    second = IngestedExport(
        sha256="a" * 64,
        name="november.csv",
        ingested_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    repository.add_export(first, (), ())
    repository.add_export(second, (), ())
    repository.add_export(first, (), ())

    assert ListService(repository).list_exports() == (first, second)


def test_list_exports_of_an_empty_repository_is_empty() -> None:
    """With nothing ingested, the service gives an empty tuple."""
    assert ListService(InMemoryTransactionRepository()).list_exports() == ()


def test_list_rows_gives_the_rows_of_one_export() -> None:
    """The service gives the stored rows of the export with this hash."""
    repository = InMemoryTransactionRepository()
    export = IngestedExport(
        sha256="a" * 64,
        name="october.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    rows = (
        ExportRow(line=2, cells={"Description": "Transit"}),
        ExportRow(line=3, cells={"Description": "Salary"}),
    )
    repository.add_export(export, rows, ())

    service = ListService(repository)

    assert service.list_rows("a" * 64) == rows
    assert service.list_rows("b" * 64) == ()


def store(
    repository: InMemoryTransactionRepository,
    account: str,
    movements: list[tuple[str, str]],
) -> tuple[Transaction, ...]:
    """Store one export of the account with a transaction for each movement.

    Each movement is a description and an amount. All transactions are on one
    day, and the export hash comes from the account name.
    """
    sha256 = hashlib.sha256(account.encode()).hexdigest()
    transactions = tuple(
        Transaction(
            account=account,
            started_on=date(2026, 10, 1),
            description=description,
            amount=Decimal(amount),
            identity_key=f"key-{line}",
            source_row=SourceRow(sha256=sha256, line=line),
        )
        for line, (description, amount) in enumerate(movements, start=2)
    )
    repository.add_export(
        IngestedExport(
            sha256=sha256,
            name=f"{account}.csv",
            ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            account=account,
            source="Revolut CSV",
        ),
        tuple(ExportRow(line=t.source_row.line, cells={}) for t in transactions),
        transactions,
    )
    return transactions


def test_list_merchants_counts_the_transactions_of_each_merchant_key() -> None:
    """Spellings of one merchant count together, the largest count first.

    Merchant keys with the same count are sorted by the key.
    """
    repository = InMemoryTransactionRepository()
    store(
        repository,
        "account-a",
        [
            ("Cafe", "-30.00"),
            ("Zoo", "-100.00"),
            ("BAKERY 12", "-20.00"),
            ("CAFÉ", "-35.00"),
            ("Arcade 5", "-50.00"),
            ("Bakery", "-25.00"),
            ("arcade", "-60.00"),
        ],
    )
    store(repository, "account-b", [("Q*Bakery", "-15.00")])

    assert ListService(repository).list_merchants() == (
        MerchantCount(merchant_key="bakery", transactions=3),
        MerchantCount(merchant_key="arcade", transactions=2),
        MerchantCount(merchant_key="cafe", transactions=2),
        MerchantCount(merchant_key="zoo", transactions=1),
    )


def test_list_merchants_counts_transfers() -> None:
    """A transaction in a transfer pair still counts for its merchant key."""
    repository = InMemoryTransactionRepository()
    (outgoing,) = store(repository, "account-a", [("Card Bill", "-500.00")])
    (incoming,) = store(repository, "account-b", [("CARD BILL", "500.00")])
    repository.replace_transfers((TransferPair(outgoing, incoming),))

    assert ListService(repository).list_merchants() == (
        MerchantCount(merchant_key="card bill", transactions=2),
    )


def test_list_merchants_of_an_empty_repository_is_empty() -> None:
    """With nothing stored, the service gives an empty tuple."""
    assert ListService(InMemoryTransactionRepository()).list_merchants() == ()
