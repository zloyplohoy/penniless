"""Tests for the command line adapter.

The tests call the CLI with a list of arguments, not a shell, and check what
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
from typing import Never

import pytest
from cli_runner import NOW, OCTOBER, run_cli

from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    IngestedExport,
    SourceRow,
    Transaction,
)

ACCOUNT = "revolut-main"
FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"
OVERLAP_FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export-overlap.csv"


@pytest.fixture
def database(connection: sqlite3.Connection) -> sqlite3.Connection:
    """Give a database in memory that has only the registered ACCOUNT."""
    SQLiteTransactionRepository(connection).add_account(
        Account(ACCOUNT, AccountType.REVOLUT)
    )
    return connection


def test_ingest_prints_the_counts_and_the_total(
    database: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The export add command prints the report of the service and returns 0.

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
    run_cli(["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER], database)
    capsys.readouterr()

    exit_code = run_cli(
        ["export", "add", str(later), "--account", ACCOUNT, *OCTOBER], database
    )

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ingested: inserted 1 / updated 2 / skipped 3, total 4487.26, transfers 0\n"
    )


@pytest.mark.parametrize("missing", ["--account", "--from", "--to"])
def test_ingest_without_a_required_option_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    """The export add command requires the account and both days of the period.

    The name of the file has a period, and the command does not use it.
    """
    options = ["--account", ACCOUNT, *OCTOBER]
    start = options.index(missing)
    del options[start : start + 2]
    name = "account-statement_2026-10-01_2026-10-31_sv_a1.csv"

    with pytest.raises(SystemExit, match="2"):
        run_cli(["export", "add", name, *options], connection)

    assert f"required: {missing}\n" in capsys.readouterr().err


@pytest.mark.parametrize("day", ["2026-02-30", "31.10.2026", ""])
def test_ingest_with_a_day_that_is_not_a_date_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str], day: str
) -> None:
    """The error tells the form of a date."""
    argv = ["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER[:3], day]

    with pytest.raises(SystemExit, match="2"):
        run_cli(argv, connection)

    assert (
        f"argument --to: {day!r} is not a date of the form YYYY-MM-DD"
        in capsys.readouterr().err
    )


def test_ingest_with_a_reversed_period_opens_no_file_and_returns_2(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file does not exist, and the error is about the period."""
    days = ["--from", "2026-10-31", "--to", "2026-10-01"]

    exit_code = run_cli(
        ["export", "add", "missing.csv", "--account", ACCOUNT, *days], connection
    )

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "penniless: period must not end before it starts, got 2026-10-31 to"
        " 2026-10-01\n"
    )


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["account"],
        ["export"],
        ["transaction"],
        ["merchant"],
        ["category"],
        ["report"],
    ],
    ids=" ".join,
)
def test_a_missing_command_prints_the_help_and_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    """The exit code is 2, and stderr has the --help text of the same level."""
    with pytest.raises(SystemExit, match="0"):
        run_cli([*argv, "--help"], connection)
    help_text = capsys.readouterr().out

    with pytest.raises(SystemExit) as excinfo:
        run_cli(argv, connection)

    assert excinfo.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == help_text


def test_bad_export_prints_the_error_and_returns_1(
    database: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An InvalidExportError becomes one line on stderr and the exit code 1."""
    export_path = tmp_path / "bad.csv"
    export_path.write_text("Type,Product\nCard Payment\n")

    exit_code = run_cli(
        ["export", "add", str(export_path), "--account", ACCOUNT, *OCTOBER], database
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        f"penniless: failed to load {export_path}: revolut: header must have the"
        " columns Started Date, Completed Date, Description, Amount, Fee, Currency,"
        " State, Balance\n"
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

    exit_code = run_cli(
        ["export", "add", str(export_path), "--account", ACCOUNT, *OCTOBER], database
    )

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

    def exclusive_change(self) -> Never:
        """Raise an OSError.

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
            ["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER],
            database,
            FailingRepository(database),
        )


def test_a_storage_error_prints_the_error_and_returns_1(
    closed: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A StorageError gives one line on stderr and code 1.

    All commands share one handler, so one command shows it.
    """
    exit_code = run_cli(["transaction", "list"], closed)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: cannot read the transactions: Cannot operate on a closed"
        " database.\n"
    )


def test_rebuild_prints_the_counts(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command prints the count of transactions and of exports."""
    run_cli(["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER], database)
    capsys.readouterr()

    exit_code = run_cli(["transaction", "rebuild"], database)

    assert exit_code == 0
    assert (
        capsys.readouterr().out == "rebuilt 5 transactions from 1 export, transfers 0\n"
    )


def test_rebuild_with_a_bad_stored_export_prints_the_error_and_returns_1(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An InvalidExportError with a line becomes one line on stderr and code 1."""
    with SQLiteTransactionRepository(database).exclusive_change() as change:
        change.add_export(
            IngestedExport(
                sha256="a" * 64,
                name="export.csv",
                ingested_at=NOW,
                account=ACCOUNT,
                period=None,
            ),
            FIXTURE.read_bytes().replace(b"-237.00", b"abc"),
            (),
            (),
        )

    exit_code = run_cli(["transaction", "rebuild"], database)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to rebuild the transactions:"
        " cannot read the stored export 'export.csv': revolut,"
        " line 2: Amount must be a number, got 'abc'\n"
    )


def test_list_prints_each_stored_transaction_and_the_count(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command prints one line for each transaction, then the count."""
    with SQLiteTransactionRepository(database).exclusive_change() as change:
        change.add_export(
            IngestedExport(
                sha256="a" * 64,
                name="export.csv",
                ingested_at=NOW,
                account=ACCOUNT,
                period=None,
            ),
            b"export",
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
            (),
        )

    exit_code = run_cli(["transaction", "list"], database)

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

    The line has the time, the start of the hash, the account, the period and
    the file name. The name is the file name without its folder. An export
    from before periods were stored has none.
    """
    with SQLiteTransactionRepository(database).exclusive_change() as change:
        change.add_export(
            IngestedExport(
                sha256="a" * 64,
                name="old.csv",
                ingested_at=NOW,
                account=ACCOUNT,
                period=None,
            ),
            FIXTURE.read_bytes(),
            (),
            (),
        )
    run_cli(
        ["export", "add", str(OVERLAP_FIXTURE), "--account", ACCOUNT, *OCTOBER],
        database,
    )
    sha256 = hashlib.sha256(OVERLAP_FIXTURE.read_bytes()).hexdigest()
    capsys.readouterr()

    exit_code = run_cli(["export", "list"], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ingested at                sha256        account       from        to"
        "          name\n"
        f"2026-12-17 10:00:00+00:00  aaaaaaaaaaaa  {ACCOUNT}                        "
        "  old.csv\n"
        f"2026-12-17 10:00:00+00:00  {sha256[:12]}  {ACCOUNT}  2026-10-01  2026-10-31"
        "  revolut-export-overlap.csv\n"
    )


def test_report_with_an_unknown_name_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """Argparse rejects a report name that is not known, with code 2."""
    with pytest.raises(SystemExit) as excinfo:
        run_cli(["report", "yearly"], connection)

    assert excinfo.value.code == 2
    assert "by-account" in capsys.readouterr().err


def test_add_account_registers_the_account_one_time(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The second add of the same account tells that it is registered already."""
    command = ["account", "add", "seb-debit", "--type", "seb-debit"]

    exit_codes = [run_cli(command, connection) for _ in range(2)]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out == (
        "registered the account 'seb-debit'\n"
        "the account 'seb-debit' is registered already\n"
    )


def test_add_account_with_a_blank_name_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A blank name prints the rule of the service and returns 2."""
    exit_code = run_cli(["account", "add", " ", "--type", "revolut"], connection)

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "penniless: account must not be blank, got ' '\n"
    )


@pytest.mark.parametrize(
    ("repository", "method", "command"),
    [
        (
            SQLiteTransactionRepository,
            "add_account",
            ["account", "add", "seb", "--type", "seb-debit"],
        ),
        (
            SQLiteMerchantRepository,
            "add_alias",
            ["merchant", "add-alias", "Grocer", "GROCER 12"],
        ),
        (
            SQLiteMerchantRepository,
            "add_category",
            ["category", "add", "Food", "--kind", "expense"],
        ),
    ],
    ids=["account add", "merchant add-alias", "category add"],
)
def test_a_value_error_from_a_bug_is_not_caught(
    connection: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    repository: type,
    method: str,
    command: list[str],
) -> None:
    """The input is valid, so the CLI must not report a mistake of the owner."""

    def fail(*_: object) -> None:
        raise ValueError("a bug")

    monkeypatch.setattr(repository, method, fail)

    with pytest.raises(ValueError, match="a bug"):
        run_cli(command, connection)


def test_accounts_prints_each_registered_account_and_its_type(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The table has one line for each account with its type, sorted by name."""
    run_cli(["account", "add", "seb", "--type", "seb-debit"], database)
    capsys.readouterr()

    exit_code = run_cli(["account", "list"], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "account       type\nrevolut-main  revolut\nseb           seb-debit\n"
    )


def test_add_account_with_a_different_type_prints_the_error_and_returns_1(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The type of a registered account does not change."""
    exit_code = run_cli(["account", "add", ACCOUNT, "--type", "seb-debit"], database)

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "penniless: type of the account 'revolut-main' must stay 'revolut',"
        " got 'seb-debit'\n"
    )


def test_add_account_with_an_unknown_type_names_the_types(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """Argparse rejects a type that is not known, with code 2."""
    with pytest.raises(SystemExit) as excinfo:
        run_cli(["account", "add", "x", "--type", "swedbank"], connection)

    assert excinfo.value.code == 2
    error = capsys.readouterr().err
    assert all(account_type.value in error for account_type in AccountType)


def test_ingest_of_an_export_of_another_account_prints_that_account(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The error tells which account has the export already."""
    run_cli(["account", "add", "revolut-b", "--type", "revolut"], database)
    run_cli(["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER], database)
    capsys.readouterr()

    exit_code = run_cli(
        ["export", "add", str(FIXTURE), "--account", "revolut-b", *OCTOBER], database
    )

    assert exit_code == 1
    assert capsys.readouterr().err == (
        f"penniless: failed to ingest {FIXTURE}: account must be 'revolut-main',"
        " because the same export was ingested for it as 'revolut-export.csv',"
        " got 'revolut-b'\n"
    )


def test_ingest_of_an_account_that_is_not_registered_prints_the_accounts(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The error of a misspelled account tells how to fix it."""
    exit_code = run_cli(
        ["export", "add", str(FIXTURE), "--account", "revolut-mian", *OCTOBER], database
    )

    assert exit_code == 1
    assert capsys.readouterr().err == (
        f"penniless: failed to ingest {FIXTURE}: account must be a registered"
        f" account, got 'revolut-mian'. Registered accounts: {ACCOUNT}. To add"
        " one, use: penniless account add NAME --type TYPE\n"
    )


def test_ingest_without_registered_accounts_tells_that_there_are_none(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first ingest of a new database names no registered accounts."""
    run_cli(["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER], connection)

    assert "Registered accounts: none." in capsys.readouterr().err


def test_move_export_prints_both_accounts(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command takes the start of the hash that export list prints."""
    run_cli(["account", "add", "revolut-b", "--type", "revolut"], database)
    run_cli(["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER], database)
    start = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()[:12]
    capsys.readouterr()

    exit_code = run_cli(["export", "move", start, "revolut-b"], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f"moved the export 'revolut-export.csv' from {ACCOUNT!r} to 'revolut-b'\n"
    )


def test_remove_export_prints_the_removed_export(
    database: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """After the command, the list has no transactions."""
    run_cli(["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER], database)
    start = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()[:12]
    capsys.readouterr()

    exit_code = run_cli(["export", "remove", start], database)
    run_cli(["transaction", "list"], database)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f"removed the export 'revolut-export.csv' from {ACCOUNT!r}\n"
        "listed 0 transactions\n"
    )


@pytest.mark.parametrize(
    ("command", "message"),
    [
        pytest.param(
            ["export", "move", "START", "card"],
            "failed to move the export: cannot read the stored export"
            " 'revolut-export.csv': seb-credit: ",
            id="move-to-another-type",
        ),
        pytest.param(
            ["export", "move", "START", "nobody"],
            "failed to move the export: account must be a registered account, got"
            " 'nobody'. Registered accounts: card, revolut-main. To add one, use:"
            " penniless account add NAME --type TYPE",
            id="move-to-an-unknown-account",
        ),
        pytest.param(
            ["export", "move", "x", "card"],
            "failed to move the export: sha256 must be the start of the hash of"
            " exactly one stored export, got 'x', which matches 0",
            id="move-an-unknown-export",
        ),
        pytest.param(
            ["export", "remove", "x"],
            "failed to remove the export: sha256 must be the start of the hash of"
            " exactly one stored export, got 'x', which matches 0",
            id="remove-an-unknown-export",
        ),
    ],
)
def test_a_bad_move_or_removal_prints_the_error_and_returns_1(
    database: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
    message: str,
) -> None:
    """The error is one line on stderr. The export stays."""
    run_cli(["account", "add", "card", "--type", "seb-credit"], database)
    run_cli(["export", "add", str(FIXTURE), "--account", ACCOUNT, *OCTOBER], database)
    start = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()[:12]
    capsys.readouterr()

    exit_code = run_cli([start if a == "START" else a for a in command], database)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err.startswith(f"penniless: {message}")
    assert captured.err.count("\n") == 1
    (export,) = SQLiteTransactionRepository(database).list_exports()
    assert export.account == ACCOUNT


@pytest.mark.parametrize("port", ["0", "65536", "http"])
def test_server_rejects_an_invalid_port(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str], port: str
) -> None:
    """A port is a number from 1 to 65535."""
    with pytest.raises(SystemExit, match="2"):
        run_cli(["server", "--port", port], connection)

    assert f"'{port}' is not a port from 1 to 65535" in capsys.readouterr().err
