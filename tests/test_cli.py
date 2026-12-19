"""Tests for the command line adapter.

The tests call cli.run with a list of arguments, not a shell, and check what
it prints and its exit code. The services use the real export readers and the
SQLite adapters on a database in memory. The fixture has 5 completed
transactions with a total of 4532.26. The overlap fixture repeats 2 of them,
and has 2 new transactions with a total of -650.24.
"""

import hashlib
import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from cli_runner import NOW, STORAGE_FAILURE, run_cli

from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import ExportRow, IngestedExport, SourceRow, Transaction
from penniless.ports import StorageError, StoredCounts

ACCOUNT = "revolut-main"
FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"
OVERLAP_FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export-overlap.csv"


@pytest.fixture
def database(connection: sqlite3.Connection) -> sqlite3.Connection:
    """Give a database in memory that has only the registered ACCOUNT."""
    SQLiteTransactionRepository(connection).add_account(ACCOUNT)
    return connection


def test_ingest_prints_the_counts_and_the_total(
    database: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ingest command prints the report of the service and returns 0.

    A later export of the fixture renames the 2 Transit transactions and adds
    one new transaction, so each count has a different number.
    """
    later = tmp_path / "later.csv"
    later.write_text(
        FIXTURE.read_text(encoding="utf-8").replace("Transit", "SL Transit")
        + "Card Payment,Current,2026-11-03 07:45:00,2026-11-03 07:45:00,Coffee Bar,"
        "-45.00,0.00,SEK,COMPLETED,9409.59\n",
        encoding="utf-8",
    )
    run_cli(["ingest", str(FIXTURE), "--account", ACCOUNT], database)
    capsys.readouterr()

    exit_code = run_cli(["ingest", str(later), "--account", ACCOUNT], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ingested: inserted 1 / updated 2 / skipped 3, total 4487.26, transfers 0\n"
    )


def test_ingest_without_account_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ingest command requires --account. Argparse exits with code 2."""
    with pytest.raises(SystemExit) as excinfo:
        run_cli(["ingest", str(FIXTURE)], connection)

    assert excinfo.value.code == 2
    assert "--account" in capsys.readouterr().err


def test_no_command_is_a_usage_error(connection: sqlite3.Connection) -> None:
    """A call without a command exits with code 2 and does not succeed silently."""
    with pytest.raises(SystemExit) as excinfo:
        run_cli([], connection)

    assert excinfo.value.code == 2


def test_bad_export_prints_the_error_and_returns_1(
    database: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An InvalidExportError becomes one line on stderr and the exit code 1."""
    export_path = tmp_path / "bad.csv"
    export_path.write_text("Type,Product\nCard Payment\n")

    exit_code = run_cli(["ingest", str(export_path), "--account", ACCOUNT], database)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        f"penniless: failed to load {export_path}: Unknown source: export must be"
        " from one of the sources Revolut CSV, SEB debit CSV, got none of them\n"
    )


@pytest.mark.parametrize(
    "name", ["missing.csv", "folder"], ids=["missing", "directory"]
)
def test_path_that_cannot_be_opened_prints_cannot_open_and_returns_2(
    database: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """Each OSError from opening the export, not only a missing file, gives code 2."""
    (tmp_path / "folder").mkdir()
    export_path = tmp_path / name

    exit_code = run_cli(["ingest", str(export_path), "--account", ACCOUNT], database)

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err.startswith("penniless: cannot open ")
    assert name in captured.err


class FailingRepository(SQLiteTransactionRepository):
    """Raise an OSError when it stores, as storage on a full disk can do.

    The class gets the other methods of the port from the SQLite
    repository. Thus a new method in the port does not change this class.
    """

    def add_export(
        self,
        export: IngestedExport,
        rows: tuple[ExportRow, ...],
        transactions: tuple[Transaction, ...],
    ) -> StoredCounts:
        """Raise an OSError.

        Args:
            export: The export. The stub does not store it.
            rows: The rows. The stub does not store them.
            transactions: The transactions. The stub does not store them.

        Raises:
            OSError: Always.
        """
        raise OSError("disk full")


def test_oserror_after_the_open_is_not_caught(database: sqlite3.Connection) -> None:
    """An OSError from the repository is a bug, so the CLI does not catch it.

    The port does not define OSError. The CLI must not report it as a file
    that it cannot open.
    """
    with pytest.raises(OSError, match="disk full"):
        run_cli(
            ["ingest", str(FIXTURE), "--account", ACCOUNT],
            database,
            FailingRepository(database),
        )


@pytest.mark.parametrize(
    ("argv", "action"),
    [
        (["ingest", str(FIXTURE), "--account", ACCOUNT], f"ingest {FIXTURE}"),
        (["rebuild"], "rebuild the transactions"),
        (["list"], "list the transactions"),
        (["exports"], "list the exports"),
        (["report", "monthly"], "make the monthly report"),
        (["add-account", "seb-debit"], "register the account"),
        (["accounts"], "list the accounts"),
        (["add-merchant", "Grocer"], "add the merchant"),
        (["delete-merchant", "Grocer"], "delete the merchant"),
        (["alias", "Grocer", "grocer"], "add the alias"),
        (["unalias", "grocer"], "remove the alias"),
        (["add-category", "Food"], "add the category"),
        (["delete-category", "Food"], "delete the category"),
        (["categorize", "Grocer", "Food"], "set the category"),
        (["categories"], "list the categories"),
        (["merchants"], "list the merchants"),
        (["merchant-keys"], "list the merchant keys"),
        (["export-merchants", "merchants.json"], "export the merchants"),
    ],
    ids=lambda value: value[0] if isinstance(value, list) else None,
)
def test_a_storage_error_prints_the_error_and_returns_1(
    closed: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    action: str,
) -> None:
    """A StorageError gives one line on stderr and code 1."""
    exit_code = run_cli(argv, closed)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err.startswith(f"penniless: failed to {action}: cannot ")
    assert captured.err.endswith(f"{STORAGE_FAILURE}\n")


class UnreadableRowsRepository(SQLiteTransactionRepository):
    """Raise a StorageError when it reads rows, as a locked database can cause.

    The class gets the other methods of the port from the SQLite
    repository. Thus a new method in the port does not change this class.
    """

    def list_rows(self, sha256: str) -> tuple[ExportRow, ...]:
        """Raise a StorageError.

        Args:
            sha256: The hash of the export. The stub does not use it.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot read the rows: database is locked")


def test_exports_rows_storage_error_prints_the_error_and_returns_1(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A StorageError from the rows of an export prints no table, only the error.

    A closed database fails at the list of exports already, before any rows.
    """
    run_cli(["ingest", str(FIXTURE), "--account", ACCOUNT], database)
    capsys.readouterr()

    exit_code = run_cli(["exports"], database, UnreadableRowsRepository(database))

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to list the exports: "
        "cannot read the rows: database is locked\n"
    )


def test_rebuild_prints_the_counts(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The rebuild command prints the count of transactions and of exports."""
    run_cli(["ingest", str(FIXTURE), "--account", ACCOUNT], database)
    capsys.readouterr()

    exit_code = run_cli(["rebuild"], database)

    assert exit_code == 0
    assert (
        capsys.readouterr().out == "rebuilt 5 transactions from 1 export, transfers 0\n"
    )


def test_rebuild_with_a_bad_stored_row_prints_the_error_and_returns_1(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An InvalidExportError with a line becomes one line on stderr and code 1."""
    SQLiteTransactionRepository(database).add_export(
        IngestedExport(
            sha256="a" * 64,
            name="export.csv",
            ingested_at=NOW,
            account=ACCOUNT,
            source="Revolut CSV",
        ),
        (ExportRow(line=2, cells={"Amount": "-38.00"}),),
        (),
    )

    exit_code = run_cli(["rebuild"], database)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to rebuild the transactions:"
        " Revolut CSV, line 2: Type is missing\n"
    )


def test_list_prints_each_stored_transaction_and_the_count(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The list command prints one line for each transaction, then the count."""
    SQLiteTransactionRepository(database).add_export(
        IngestedExport(
            sha256="a" * 64,
            name="export.csv",
            ingested_at=NOW,
            account=ACCOUNT,
            source="Revolut CSV",
        ),
        (ExportRow(line=2, cells={}), ExportRow(line=3, cells={})),
        (
            Transaction(
                account=ACCOUNT,
                started_on=date(2026, 10, 1),
                description="Transit",
                amount=Decimal("-38.00"),
                identity_key="key-1",
                source_row=SourceRow(sha256="a" * 64, line=2),
            ),
            Transaction(
                account=ACCOUNT,
                started_on=date(2026, 10, 2),
                description="Salary",
                amount=Decimal("25000.00"),
                identity_key="key-2",
                source_row=SourceRow(sha256="a" * 64, line=3),
            ),
        ),
    )

    exit_code = run_cli(["list"], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f"2026-10-01\t{ACCOUNT}\t-38.00\tTransit\n"
        f"2026-10-02\t{ACCOUNT}\t25000.00\tSalary\n"
        "listed 2 transactions\n"
    )


def test_exports_prints_each_ingested_file_once(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The table of exports has one line for each export, in the order of ingestion.

    The line has the time, the start of the hash, the source, the file name
    and the row count. The name is the file name without its folder. The
    fixture has 7 rows after its header, and the overlap fixture 4.
    """
    hashes = [
        hashlib.sha256(export.read_bytes()).hexdigest()[:12]
        for export in (FIXTURE, OVERLAP_FIXTURE)
    ]
    for export in (FIXTURE, OVERLAP_FIXTURE):
        run_cli(["ingest", str(export), "--account", ACCOUNT], database)
    capsys.readouterr()

    exit_code = run_cli(["exports"], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ingested at                sha256        source       name"
        "                        rows\n"
        f"2026-12-17 10:00:00+00:00  {hashes[0]}  Revolut CSV  revolut-export.csv"
        "             7\n"
        f"2026-12-17 10:00:00+00:00  {hashes[1]}  Revolut CSV"
        "  revolut-export-overlap.csv     4\n"
    )


def test_report_with_an_unknown_name_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """Argparse rejects a report name that is not known, with code 2."""
    with pytest.raises(SystemExit) as excinfo:
        run_cli(["report", "yearly"], connection)

    assert excinfo.value.code == 2
    assert "monthly" in capsys.readouterr().err


def test_add_account_registers_the_account_one_time(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The second add of the same account tells that it is registered already."""
    exit_codes = [run_cli(["add-account", "seb-debit"], connection) for _ in range(2)]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out == (
        "registered the account 'seb-debit'\n"
        "the account 'seb-debit' is registered already\n"
    )


def test_add_account_with_a_blank_name_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A blank name prints the rule of the service and returns 2."""
    exit_code = run_cli(["add-account", " "], connection)

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "penniless: account must not be blank, got ' '\n"
    )


def test_accounts_prints_each_registered_account_and_the_count(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The accounts command prints one name on each line, sorted."""
    run_cli(["add-account", "seb-debit"], database)
    capsys.readouterr()

    exit_code = run_cli(["accounts"], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (f"{ACCOUNT}\nseb-debit\nlisted 2 accounts\n")


def test_ingest_of_an_account_that_is_not_registered_prints_the_accounts(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The error of a misspelled account tells how to fix it."""
    exit_code = run_cli(["ingest", str(FIXTURE), "--account", "revolut-mian"], database)

    assert exit_code == 1
    assert capsys.readouterr().err == (
        f"penniless: failed to ingest {FIXTURE}: account must be a registered"
        f" account, got 'revolut-mian'. Registered accounts: {ACCOUNT}. To add"
        " one, use: penniless add-account NAME\n"
    )


def test_ingest_without_registered_accounts_tells_that_there_are_none(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first ingest of a new database names no registered accounts."""
    run_cli(["ingest", str(FIXTURE), "--account", ACCOUNT], connection)

    assert "Registered accounts: none." in capsys.readouterr().err
