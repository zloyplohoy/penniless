"""Tests for the merchant commands of the command line.

The services run on the SQLite adapters of a database in memory, because only
the storage gives the merchant of a transaction. The fixture export has the
merchant keys transit (2 transactions), pizza place, software co and top up
by (1 transaction each).
"""

import sqlite3
from pathlib import Path

import pytest
from conftest import STORAGE_FAILURE, run_cli

FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"


def succeed(
    argv: list[str],
    connection: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> str:
    """Run one command that must succeed, and return what it printed."""
    capsys.readouterr()
    assert run_cli(argv, connection) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    return captured.out


def fail(
    argv: list[str],
    connection: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    exit_code: int,
) -> str:
    """Run one command that must fail with the exit code, and return stderr."""
    capsys.readouterr()
    assert run_cli(argv, connection) == exit_code
    captured = capsys.readouterr()
    assert captured.out == ""
    return captured.err


def test_add_merchant_adds_the_name_one_time(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The second add tells that the merchant exists, and succeeds."""
    assert succeed(["add-merchant", "Grocer"], connection, capsys) == (
        "added the merchant 'Grocer'\n"
    )
    assert succeed(["add-merchant", "Grocer"], connection, capsys) == (
        "the merchant 'Grocer' exists already\n"
    )


def test_add_merchant_with_a_blank_name_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A blank name gives the rule on stderr and code 2."""
    assert fail(["add-merchant", " "], connection, capsys, 2) == (
        "penniless: name must not be blank, got ' '\n"
    )


def test_delete_merchant_deletes_a_known_merchant(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A known merchant is deleted. An unknown name fails with code 1."""
    succeed(["add-merchant", "Grocer"], connection, capsys)

    assert succeed(["delete-merchant", "Grocer"], connection, capsys) == (
        "deleted the merchant 'Grocer' and its aliases\n"
    )
    assert fail(["delete-merchant", "Grocer"], connection, capsys, 1) == (
        "penniless: failed to delete the merchant: no merchant has the name 'Grocer'\n"
    )


def test_alias_prints_the_key_and_the_merchant_it_moved_from(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command makes the key from the text, and tells a move."""
    succeed(["add-merchant", "Grocer"], connection, capsys)
    succeed(["add-merchant", "Shop"], connection, capsys)

    assert succeed(["alias", "Shop", "GROCER 12"], connection, capsys) == (
        "gave the merchant key 'grocer' to 'Shop'\n"
    )
    assert succeed(["alias", "Grocer", "grocer"], connection, capsys) == (
        "gave the merchant key 'grocer' to 'Grocer', moved from 'Shop'\n"
    )


def test_alias_to_an_unknown_merchant_tells_how_to_add_it(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name gives code 1 and the command that adds a merchant."""
    assert fail(["alias", "Grocer", "grocer"], connection, capsys, 1) == (
        "penniless: failed to add the alias: name must be the name of a merchant,"
        " got 'Grocer'. To add the merchant, use: penniless add-merchant NAME\n"
    )


@pytest.mark.parametrize(
    "argv", [["alias", "Grocer", "***"], ["unalias", "***"]], ids=["alias", "unalias"]
)
def test_a_text_without_a_merchant_key_is_a_usage_error(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    """A text that gives an empty merchant key gives the rule and code 2."""
    succeed(["add-merchant", "Grocer"], connection, capsys)

    assert fail(argv, connection, capsys, 2) == (
        "penniless: alias must have a merchant key that is not empty, got '***'\n"
    )


def test_unalias_removes_the_key_of_the_text(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The key is removed once. A key that no merchant has fails with code 1."""
    succeed(["add-merchant", "Grocer"], connection, capsys)
    succeed(["alias", "Grocer", "grocer"], connection, capsys)

    assert succeed(["unalias", "GROCER 12"], connection, capsys) == (
        "removed the alias 'grocer'\n"
    )
    assert fail(["unalias", "GROCER 12"], connection, capsys, 1) == (
        "penniless: failed to remove the alias: no merchant has the merchant key"
        " 'grocer'\n"
    )


def test_merchant_keys_prints_each_key_with_its_merchant(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A key without a merchant has an empty merchant cell."""
    succeed(["add-account", "revolut-main"], connection, capsys)
    succeed(["ingest", str(FIXTURE), "--account", "revolut-main"], connection, capsys)
    succeed(["add-merchant", "Commute"], connection, capsys)
    succeed(["alias", "Commute", "Transit"], connection, capsys)

    assert succeed(["merchant-keys"], connection, capsys) == (
        "merchant key  merchant  transactions\n"
        "transit       Commute              2\n"
        "pizza place                        1\n"
        "software co                        1\n"
        "top up by                          1\n"
    )


def test_the_lists_of_an_empty_database_print_only_the_header(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without merchants and transactions, each table has only its header."""
    assert succeed(["merchants"], connection, capsys) == (
        "merchant  aliases  transactions\n"
    )
    assert succeed(["merchant-keys"], connection, capsys) == (
        "merchant key  merchant  transactions\n"
    )


def test_export_replaces_a_longer_file(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An export to an existing file leaves nothing of the older content."""
    backup = tmp_path / "merchants.json"
    backup.write_text("an older backup that is longer than the new one" * 10)
    new_file = tmp_path / "new.json"
    succeed(["add-merchant", "Grocer"], connection, capsys)
    succeed(["alias", "Grocer", "grocer"], connection, capsys)
    succeed(["alias", "Grocer", "grocer northside"], connection, capsys)

    assert succeed(["export-merchants", str(backup)], connection, capsys) == (
        f"exported 1 merchant with 2 aliases to {backup}\n"
    )
    succeed(["export-merchants", str(new_file)], connection, capsys)
    assert backup.read_bytes() == new_file.read_bytes()


def test_a_count_of_one_takes_the_singular_noun(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One merchant with one alias reads "1 merchant with 1 alias"."""
    backup = tmp_path / "merchants.json"
    succeed(["add-merchant", "Grocer"], connection, capsys)
    succeed(["alias", "Grocer", "grocer"], connection, capsys)

    assert succeed(["export-merchants", str(backup)], connection, capsys) == (
        f"exported 1 merchant with 1 alias to {backup}\n"
    )


def test_import_of_a_bad_file_prints_the_problem_and_returns_1(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bad file gives the problem on stderr and code 1."""
    bad = tmp_path / "merchants.json"
    bad.write_text(
        '{"format": "penniless merchant list", "version": 1, "merchants":'
        ' [{"name": "Grocer", "aliases": ["grocer"]},'
        ' {"name": "Shop", "aliases": ["grocer"]}]}'
    )

    assert fail(["import-merchants", str(bad)], connection, capsys, 1) == (
        f"penniless: failed to import {bad}: merchants: alias must belong to one"
        " merchant, got 'grocer' in 'Grocer' and in 'Shop'\n"
    )


def test_a_file_path_that_cannot_be_used_is_a_usage_error(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing file to import, and a folder to export to, give code 2."""
    missing = tmp_path / "missing.json"

    assert fail(["import-merchants", str(missing)], connection, capsys, 2) == (
        f"penniless: cannot open {missing}: No such file or directory\n"
    )
    assert fail(["export-merchants", str(tmp_path)], connection, capsys, 2) == (
        f"penniless: cannot write {tmp_path}: Is a directory\n"
    )


@pytest.mark.parametrize(
    ("argv", "action"),
    [
        (["add-merchant", "Grocer"], "add the merchant"),
        (["delete-merchant", "Grocer"], "delete the merchant"),
        (["alias", "Grocer", "grocer"], "add the alias"),
        (["unalias", "grocer"], "remove the alias"),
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
    err = fail(argv, closed, capsys, 1)

    assert err.startswith(f"penniless: failed to {action}: cannot ")
    assert err.endswith(f"{STORAGE_FAILURE}\n")


def test_a_storage_error_of_an_export_keeps_the_older_backup(
    closed: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file is written only after the merchants are read."""
    backup = tmp_path / "merchants.json"
    backup.write_text("older backup")

    fail(["export-merchants", str(backup)], closed, capsys, 1)

    assert backup.read_text() == "older backup"


def test_a_storage_error_of_an_import_prints_the_error_and_returns_1(
    connection: sqlite3.Connection,
    closed: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The file is valid, but the merchants cannot be stored."""
    backup = tmp_path / "merchants.json"
    succeed(["export-merchants", str(backup)], connection, capsys)

    err = fail(["import-merchants", str(backup)], closed, capsys, 1)

    assert err == (
        f"penniless: failed to import {backup}: cannot replace the merchants:"
        f" {STORAGE_FAILURE}\n"
    )
