"""Tests for the merchant and category commands of the command line.

The services run on the SQLite adapters of a database in memory, because only
the storage gives the merchant of a transaction. The fixture export has the
merchant keys transit (2 transactions), pizza place, software co and top up
by (1 transaction each).
"""

import sqlite3
from pathlib import Path

import pytest
from cli_runner import run_cli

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


@pytest.mark.parametrize(
    ("noun", "options"), [("merchant", []), ("category", ["--kind", "expense"])]
)
def test_add_adds_the_name_one_time(
    connection: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    noun: str,
    options: list[str],
) -> None:
    """The second add tells that the name exists, and succeeds."""
    assert succeed([f"add-{noun}", "Grocer", *options], connection, capsys) == (
        f"added the {noun} 'Grocer'\n"
    )
    assert succeed([f"add-{noun}", "Grocer", *options], connection, capsys) == (
        f"the {noun} 'Grocer' exists already\n"
    )


@pytest.mark.parametrize(
    ("command", "field"),
    [
        (["add-merchant", " "], "name"),
        (["add-category", " ", "--kind", "expense"], "category"),
    ],
)
def test_add_with_a_blank_name_is_a_usage_error(
    connection: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
    field: str,
) -> None:
    """A blank name gives the rule on stderr and code 2."""
    assert fail(command, connection, capsys, 2) == (
        f"penniless: {field} must not be blank, got ' '\n"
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
    succeed(["add-account", "revolut-main", "--type", "revolut"], connection, capsys)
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


def test_categorize_and_uncategorize_change_the_tables(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tables show the category of the transactions that are stored already.

    A merchant without a category has an empty category cell. The delete of a
    category tells that its merchants stay.
    """
    succeed(["add-account", "revolut-main", "--type", "revolut"], connection, capsys)
    succeed(["ingest", str(FIXTURE), "--account", "revolut-main"], connection, capsys)
    for name, text in (("Commute", "Transit"), ("Pizza", "Pizza Place")):
        succeed(["add-merchant", name], connection, capsys)
        succeed(["alias", name, text], connection, capsys)
    for name in ("Eating out", "Travel"):
        succeed(["add-category", name, "--kind", "expense"], connection, capsys)

    assert succeed(["categorize", "Commute", "Travel"], connection, capsys) == (
        "gave the category 'Travel' to 'Commute'\n"
    )
    succeed(["categorize", "Pizza", "Eating out"], connection, capsys)
    assert succeed(["uncategorize", "Pizza"], connection, capsys) == (
        "the merchant 'Pizza' has no category now\n"
    )
    assert succeed(["merchants"], connection, capsys) == (
        "merchant  category  aliases  transactions\n"
        "Commute   Travel          1             2\n"
        "Pizza                     1             1\n"
    )
    assert succeed(["categories"], connection, capsys) == (
        "category    kind     merchants  transactions\n"
        "Travel      expense          1             2\n"
        "Eating out  expense          0             0\n"
    )
    assert succeed(["report", "categories"], connection, capsys) == (
        "month    category   income  expense    total\n"
        "2026-10  Travel       0.00   -76.00   -76.00\n"
        "2026-10            5000.00  -391.74  4608.26\n"
    )
    assert succeed(["report", "uncategorized"], connection, capsys) == (
        "merchant  merchant key  transactions    total\n"
        "Pizza                              1  -237.00\n"
        "          software co              1  -154.74\n"
        "          top up by                1  5000.00\n"
    )
    assert succeed(["delete-category", "Travel"], connection, capsys) == (
        "deleted the category 'Travel'. Its merchants stay, without a category\n"
    )
    assert succeed(["categories"], connection, capsys) == (
        "category    kind     merchants  transactions\n"
        "Eating out  expense          0             0\n"
    )


def test_an_unknown_merchant_or_category_tells_how_to_add_it(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name gives code 1 and the command that adds it."""
    unknown_merchant = (
        "penniless: failed to set the category: name must be the name of a merchant,"
        " got 'Grocer'. To add the merchant, use: penniless add-merchant NAME\n"
    )
    succeed(["add-category", "Food", "--kind", "expense"], connection, capsys)
    assert fail(["categorize", "Grocer", "Food"], connection, capsys, 1) == (
        unknown_merchant
    )
    assert fail(["uncategorize", "Grocer"], connection, capsys, 1) == unknown_merchant

    succeed(["add-merchant", "Grocer"], connection, capsys)
    assert fail(["categorize", "Grocer", "Fod"], connection, capsys, 1) == (
        "penniless: failed to set the category: category must be the name of a"
        " category, got 'Fod'. To add the category, use: penniless add-category"
        " NAME --kind KIND\n"
    )


def test_add_category_without_a_kind_names_the_kinds(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The app does not guess a kind. A bad kind gives the three choices."""
    with pytest.raises(SystemExit, match="2"):
        run_cli(["add-category", "Salary"], connection)
    assert "required: --kind" in capsys.readouterr().err

    with pytest.raises(SystemExit, match="2"):
        run_cli(["add-category", "Salary", "--kind", "spend"], connection)
    error = capsys.readouterr().err
    assert all(kind in error for kind in ("income", "expense", "transfer"))


def test_set_kind_corrects_the_reports_of_stored_transactions(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The top-up has no other side, so first it counts as an expense by mistake.

    A second add with the right kind tells which command corrects it.
    """
    succeed(["add-account", "revolut-main", "--type", "revolut"], connection, capsys)
    succeed(["ingest", str(FIXTURE), "--account", "revolut-main"], connection, capsys)
    succeed(["add-merchant", "Bank"], connection, capsys)
    succeed(["alias", "Bank", "Top-up by"], connection, capsys)
    succeed(["add-category", "Own", "--kind", "expense"], connection, capsys)
    succeed(["categorize", "Bank", "Own"], connection, capsys)
    header = "month    account       income  expense  transfer\n"
    assert succeed(["report", "monthly"], connection, capsys) == (
        f"{header}2026-10  revolut-main    0.00  4532.26      0.00\n"
    )

    add_again = ["add-category", "Own", "--kind", "transfer"]
    assert fail(add_again, connection, capsys, 1) == (
        "penniless: the category 'Own' exists already with the kind 'expense', got"
        " 'transfer'. To change it, use: penniless set-kind CATEGORY KIND\n"
    )
    assert succeed(["set-kind", "Own", "transfer"], connection, capsys) == (
        "gave the kind 'transfer' to the category 'Own'\n"
    )

    assert succeed(["report", "monthly"], connection, capsys) == (
        f"{header}2026-10  revolut-main    0.00  -467.74   5000.00\n"
    )


def test_set_kind_of_an_unknown_category_tells_how_to_add_it(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name gives code 1 and the command that adds it."""
    assert fail(["set-kind", "Food", "expense"], connection, capsys, 1) == (
        "penniless: failed to set the kind: category must be the name of a category,"
        " got 'Food'. To add the category, use: penniless add-category NAME --kind"
        " KIND\n"
    )


def test_delete_of_an_unknown_category_fails(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name fails with code 1."""
    assert fail(["delete-category", "Food"], connection, capsys, 1) == (
        "penniless: failed to delete the category: no category has the name 'Food'\n"
    )


def test_the_lists_of_an_empty_database_print_only_the_header(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without stored data, each table has only its header."""
    assert succeed(["merchants"], connection, capsys) == (
        "merchant  category  aliases  transactions\n"
    )
    assert succeed(["categories"], connection, capsys) == (
        "category  kind  merchants  transactions\n"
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
        f"exported 0 categories and 1 merchant with 2 aliases to {backup}\n"
    )
    succeed(["export-merchants", str(new_file)], connection, capsys)
    assert backup.read_bytes() == new_file.read_bytes()


def test_a_count_of_one_takes_the_singular_noun(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One of each reads "1 category and 1 merchant with 1 alias"."""
    backup = tmp_path / "merchants.json"
    succeed(["add-category", "Food", "--kind", "expense"], connection, capsys)
    succeed(["add-merchant", "Grocer"], connection, capsys)
    succeed(["alias", "Grocer", "grocer"], connection, capsys)

    assert succeed(["export-merchants", str(backup)], connection, capsys) == (
        f"exported 1 category and 1 merchant with 1 alias to {backup}\n"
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
        f"penniless: failed to import {bad}: merchant list: alias must belong to"
        " one merchant, got 'grocer' in 'Grocer' and in 'Shop'\n"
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


def test_a_storage_error_of_an_export_keeps_the_older_backup(
    closed: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file is written only after the merchants are read."""
    backup = tmp_path / "merchants.json"
    backup.write_text("older backup")

    fail(["export-merchants", str(backup)], closed, capsys, 1)

    assert backup.read_text() == "older backup"
