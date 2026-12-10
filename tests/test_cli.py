"""Tests for the command line adapter.

The tests call cli.run with a list of arguments, not a shell. The service
uses the real Revolut export reader, the fixture export and the in-memory
repository. The fixture has 5 completed transactions with a total of 4532.26.
"""

from pathlib import Path

import pytest

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driving import cli
from penniless.domain import Transaction
from penniless.ports import StorageError, TransactionRepository
from penniless.services.ingest_service import IngestService

ACCOUNT = "revolut-main"
FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"


# Fixtures. They are the composition root of these tests.


@pytest.fixture
def repository() -> TransactionRepository:
    """Build a new, empty in-memory repository."""
    return InMemoryTransactionRepository()


@pytest.fixture
def service(repository: TransactionRepository) -> IngestService:
    """Build the service with the Revolut export reader and the in-memory repository."""
    return IngestService(RevolutExportReader(), repository)


def test_ingest_prints_count_and_total(
    service: IngestService, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ingest command prints the report of the service and returns 0."""
    exit_code = cli.run(["ingest", str(FIXTURE), "--account", ACCOUNT], service)

    assert exit_code == 0
    assert capsys.readouterr().out == "ingested 5 transactions, total 4532.26\n"


def test_ingest_gives_the_account_to_the_transactions(
    service: IngestService, repository: TransactionRepository
) -> None:
    """The value of --account becomes the account of each stored transaction."""
    cli.run(["ingest", str(FIXTURE), "--account", ACCOUNT], service)

    stored = repository.list_all()
    assert stored
    assert {transaction.account for transaction in stored} == {ACCOUNT}


def test_ingest_without_account_is_a_usage_error(
    service: IngestService, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ingest command requires --account. Argparse exits with code 2."""
    with pytest.raises(SystemExit) as excinfo:
        cli.run(["ingest", str(FIXTURE)], service)

    assert excinfo.value.code == 2
    assert "--account" in capsys.readouterr().err


def test_no_command_is_a_usage_error(service: IngestService) -> None:
    """A call without a command exits with code 2 and does not succeed silently."""
    with pytest.raises(SystemExit) as excinfo:
        cli.run([], service)

    assert excinfo.value.code == 2


# Errors


def test_bad_export_prints_the_error_and_returns_1(
    service: IngestService, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An InvalidExportError becomes one line on stderr and the exit code 1."""
    export_path = tmp_path / "bad.csv"
    export_path.write_text("not,a,revolut,header\n")

    exit_code = cli.run(["ingest", str(export_path), "--account", ACCOUNT], service)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err.startswith("penniless: ")
    assert "Revolut CSV" in captured.err


@pytest.mark.parametrize(
    "name", ["missing.csv", "folder"], ids=["missing", "directory"]
)
def test_path_that_cannot_be_opened_prints_cannot_open_and_returns_2(
    service: IngestService,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """Each OSError from opening the export, not only a missing file, gives code 2."""
    (tmp_path / "folder").mkdir()
    export_path = tmp_path / name

    exit_code = cli.run(["ingest", str(export_path), "--account", ACCOUNT], service)

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err.startswith("penniless: cannot open ")
    assert name in captured.err


class FailingRepository(InMemoryTransactionRepository):
    """Raise an OSError when it stores, as storage on a full disk can do.

    The class gets the other methods of the port from the in-memory
    repository. Thus a new method in the port does not change this class.
    """

    def add_all(self, transactions: tuple[Transaction, ...]) -> None:
        """Raise an OSError.

        Args:
            transactions: The transactions. The stub does not store them.

        Raises:
            OSError: Always.
        """
        raise OSError("disk full")


def test_oserror_after_the_open_is_not_caught() -> None:
    """An OSError from the repository is a bug, so the CLI does not catch it.

    The port does not define OSError. The CLI must not report it as a file
    that it cannot open.
    """
    service = IngestService(RevolutExportReader(), FailingRepository())

    with pytest.raises(OSError, match="disk full"):
        cli.run(["ingest", str(FIXTURE), "--account", ACCOUNT], service)


class StorageErrorRepository(InMemoryTransactionRepository):
    """Raise a StorageError when it stores, as a full disk can cause.

    The class gets the other methods of the port from the in-memory
    repository. Thus a new method in the port does not change this class.
    """

    def add_all(self, transactions: tuple[Transaction, ...]) -> None:
        """Raise a StorageError.

        Args:
            transactions: The transactions. The stub does not store them.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot store the transactions: disk full")


def test_storage_error_prints_the_error_and_returns_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A StorageError becomes one line on stderr and the exit code 1."""
    service = IngestService(RevolutExportReader(), StorageErrorRepository())

    exit_code = cli.run(["ingest", str(FIXTURE), "--account", ACCOUNT], service)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        f"penniless: failed to ingest {FIXTURE}: "
        "cannot store the transactions: disk full\n"
    )
