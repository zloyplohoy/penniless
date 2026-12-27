"""The command line. It is a driving adapter: it calls the core.

The transaction list, account list and export list commands read the repository
port. The other commands call a service.
"""

import argparse
import getpass
import io
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from penniless.domain import AccountType, Kind, MerchantList, Period
from penniless.ports import (
    BackupStorageError,
    BackupStorageLogin,
    InvalidBackupError,
    InvalidExportError,
    InvalidMerchantListError,
    InvalidPrivateKeyError,
    MerchantExistsError,
    RemovedAlias,
    StorageError,
    TooManyCategoriesError,
    TransactionRepository,
    UnknownCategoryError,
)
from penniless.services.backup_service import BackupService, UnknownBackupError
from penniless.services.ingest_service import (
    AccountTypeError,
    ExportAccountError,
    IngestService,
    StoredExportError,
    UnknownAccountError,
    UnknownExportError,
)
from penniless.services.invalid_input import InvalidInputError
from penniless.services.merchant_service import (
    CategoryKindError,
    MerchantService,
    UnknownMerchantError,
)
from penniless.services.report_service import ReportService

_ADD_CATEGORY = "To add the category, use: penniless category add NAME --kind KIND"
_LIST_MERCHANTS = "To see the merchants, use: penniless merchant list"


def _port(text: str) -> int:
    if text.isdecimal() and 1 <= int(text) <= 65535:
        return int(text)
    raise argparse.ArgumentTypeError(f"{text!r} is not a port from 1 to 65535")


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a date of the form YYYY-MM-DD"
        ) from None


type _Commands = argparse._SubParsersAction[argparse.ArgumentParser]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="penniless",
        description="Penniless is a personal finance app.",
        suggest_on_error=True,
    )
    commands = _add_commands(parser)

    account = _add_group(commands, "account", "Register accounts and see them.")
    _build_account_commands(account)
    export = _add_group(commands, "export", "Ingest and manage the files of a bank.")
    _build_export_commands(export)
    transaction = _add_group(
        commands, "transaction", "See the transactions, or make them again."
    )
    _build_transaction_commands(transaction)
    merchant = _add_group(
        commands, "merchant", "Manage merchants, their aliases and their categories."
    )
    _build_merchant_commands(merchant)
    category = _add_group(commands, "category", "Manage categories and their kinds.")
    _build_category_commands(category)
    report = _add_group(commands, "report", "Print a table of totals.")
    _build_report_commands(report)
    backup = _add_group(
        commands, "backup", "Keep encrypted backups of the database on Google Drive."
    )
    _build_backup_commands(backup)

    server = _add_command(
        commands, "server", "Start the web app on this computer. Ctrl+C stops it."
    )
    server.add_argument(
        "--port",
        type=_port,
        default=8000,
        help="The port of the web app. The default is %(default)s.",
    )
    server.add_argument(
        "--reload",
        action="store_true",
        help="Start the web app again after each change of its code.",
    )
    return parser


def _add_commands(parser: argparse.ArgumentParser) -> _Commands:
    # argparse must accept a missing command, so that parse can print the help
    # of the parser that misses it.
    parser.set_defaults(command=None, incomplete=parser)
    return parser.add_subparsers(
        title="commands",
        metavar="COMMAND",
        help="To see more about a command, add --help after it.",
    )


def _add_group(commands: _Commands, name: str, summary: str) -> _Commands:
    return _add_commands(
        commands.add_parser(
            name, help=summary, description=summary, suggest_on_error=True
        )
    )


def _add_command(
    commands: _Commands, name: str, summary: str
) -> argparse.ArgumentParser:
    command = commands.add_parser(name, help=summary, description=summary)
    # The name of the program is first in prog. The rest is the full command,
    # such as "merchant remove".
    command.set_defaults(command=command.prog.removeprefix("penniless "))
    return command


def _build_account_commands(account: _Commands) -> None:
    add = _add_command(
        account,
        "add",
        "Register an account, so that exports of that account can be ingested.",
    )
    add.add_argument("account", help="The name of the account.")
    add.add_argument(
        "--type",
        required=True,
        choices=[account_type.value for account_type in AccountType],
        help="The type of the account. It decides which exports the account"
        " gets, and it cannot change later.",
    )
    _add_command(
        account, "list", "Print the registered accounts and their types as a table."
    )


def _build_export_commands(export: _Commands) -> None:
    add = _add_command(export, "add", "Read an export and store its transactions.")
    add.add_argument("export", type=Path, help="The path of the export file.")
    add.add_argument(
        "--account",
        required=True,
        help="The account of the transactions in the export. It must be"
        " registered with account add.",
    )
    add.add_argument(
        "--from",
        required=True,
        type=_day,
        dest="first_day",
        metavar="YYYY-MM-DD",
        help="The first day of the period that the export covers.",
    )
    add.add_argument(
        "--to",
        required=True,
        type=_day,
        dest="last_day",
        metavar="YYYY-MM-DD",
        help="The last day of that period. To correct the period of an ingested"
        " export, add the export again.",
    )
    _add_command(
        export,
        "list",
        "Print the ingested exports, their accounts and their periods as a table.",
    )
    move = _add_command(
        export,
        "move",
        "Give an ingested export to a different account of the same type, and"
        " make all transactions again.",
    )
    move.add_argument(
        "sha256", help="The hash of the export, or its start as export list prints it."
    )
    move.add_argument("account", help="The name of the new account.")
    remove = _add_command(
        export,
        "remove",
        "Remove an ingested export and the transactions that only it gave.",
    )
    remove.add_argument(
        "sha256", help="The hash of the export, or its start as export list prints it."
    )


def _build_transaction_commands(transaction: _Commands) -> None:
    _add_command(transaction, "list", "Print all stored transactions.")
    _add_command(
        transaction,
        "rebuild",
        "Read all stored exports again, and replace the stored transactions.",
    )


def _build_merchant_commands(merchant: _Commands) -> None:
    _add_command(
        merchant,
        "list",
        "Print each merchant, its category, its number of aliases and its"
        " number of transactions as a table.",
    )
    rename = _add_command(
        merchant,
        "rename",
        "Give a merchant a new name. It keeps its aliases, its category and its"
        " transactions.",
    )
    rename.add_argument("name", help="The name of the merchant.")
    rename.add_argument("new_name", help="The new name.")
    remove = _add_command(merchant, "remove", "Remove a merchant and its aliases.")
    remove.add_argument("name", help="The name of the merchant.")
    add_alias = _add_command(
        merchant,
        "add-alias",
        "Give a description to a merchant. A new name adds a merchant. A"
        " description of a different merchant moves.",
    )
    add_alias.add_argument("name", help="The name of the merchant.")
    add_alias.add_argument("alias", help="The description, in upper or lower case.")
    remove_alias = _add_command(
        merchant,
        "remove-alias",
        "Take a description from its merchant. A merchant without descriptions"
        " is removed.",
    )
    remove_alias.add_argument("alias", help="The description.")
    set_category = _add_command(
        merchant,
        "set-category",
        "Give a merchant a category. It replaces the category that the merchant has.",
    )
    set_category.add_argument("merchant", help="The name of the merchant.")
    set_category.add_argument("category", help="The name of the category.")
    unset_category = _add_command(
        merchant, "unset-category", "Take the category from a merchant."
    )
    unset_category.add_argument("merchant", help="The name of the merchant.")
    export = _add_command(
        merchant,
        "export",
        "Write the categories, and the merchants with their aliases, to a backup file.",
    )
    export.add_argument(
        "file", type=Path, help="The path of the file. An existing file is replaced."
    )
    import_ = _add_command(
        merchant,
        "import",
        "Replace all categories, merchants and aliases with those of a backup file.",
    )
    import_.add_argument("file", type=Path, help="The path of the file.")


def _build_category_commands(category: _Commands) -> None:
    add = _add_command(category, "add", "Add a category.")
    add.add_argument("name", help="The name of the category.")
    add.add_argument(
        "--kind",
        required=True,
        choices=[kind.value for kind in Kind],
        help="The kind of the transactions of the category. A refund in an expense"
        " category makes the expense smaller.",
    )
    _add_command(
        category,
        "list",
        "Print each category, its number of merchants and its number of"
        " transactions as a table.",
    )
    set_kind = _add_command(
        category,
        "set-kind",
        "Give a category a kind. It replaces the kind that the category has.",
    )
    set_kind.add_argument("category", help="The name of the category.")
    set_kind.add_argument(
        "kind",
        choices=[kind.value for kind in Kind],
        help="The kind of the transactions of the category.",
    )
    remove = _add_command(
        category,
        "remove",
        "Remove a category. Its merchants stay, without a category.",
    )
    remove.add_argument("name", help="The name of the category.")


def _build_report_commands(report: _Commands) -> None:
    _add_command(
        report,
        "by-account",
        "Print the income, the expense and the transfers of each account in each"
        " month.",
    )
    _add_command(
        report,
        "by-category",
        "Print the income, the expense and their total for each category in each"
        " month, without transfers.",
    )
    _add_command(
        report,
        "uncategorized-merchants",
        "Print the merchants without a category, the largest spend first, without"
        " transfers.",
    )


def _build_backup_commands(backup: _Commands) -> None:
    _add_command(
        backup, "key", "Make the private key that opens the backups, or use your own."
    )
    _add_command(
        backup,
        "login",
        "Log in to Google Drive, and print the login. The login is a secret.",
    )
    _add_command(backup, "create", "Back up the database now.")
    _add_command(backup, "list", "List the backups, oldest first. The times are UTC.")
    restore = _add_command(
        backup,
        "restore",
        "Replace the database with a backup. The previous database is kept.",
    )
    restore.add_argument(
        "timestamp",
        nargs="?",
        help="The backup, as backup list prints it. The default is the newest one.",
    )


def _print_error(message: str) -> None:
    print(f"penniless: {message}", file=sys.stderr)


def parse(argv: Sequence[str]) -> argparse.Namespace:
    """Read the arguments of the command line.

    Args:
        argv: The arguments of the command line, without the program name.

    Returns:
        The command and its arguments, for run.

    Raises:
        SystemExit: If the arguments are not valid, with the exit code 2,
            or after the help text, with the exit code 0. argparse prints
            the message. If a command is missing, the help text goes to
            stderr and the exit code is 2.
    """
    args = _build_parser().parse_args(argv)
    if args.command is None:
        args.incomplete.print_help(sys.stderr)
        args.incomplete.exit(2)
    return args


def run(
    args: argparse.Namespace,
    *,
    ingest_service: IngestService,
    transaction_repository: TransactionRepository,
    report_service: ReportService,
    merchant_service: MerchantService,
) -> int:
    """Run one command of the command line and return its exit code.

    The command prints its result to stdout. The server command does not run
    here, because it starts a different driving adapter. The composition root
    runs it.

    Args:
        args: The command and its arguments, from parse.
        ingest_service: The service that the commands that change accounts,
            exports or transactions use.
        transaction_repository: The repository that the transaction list, export
            list and account list commands read.
        report_service: The service that the report, merchant list and category
            list commands use.
        merchant_service: The service that the commands that change or back up
            the merchant list use.

    Returns:
        The exit code. 0 tells that the command was successful.
    """
    try:
        if args.command == "account add":
            return _add_account(args.account, AccountType(args.type), ingest_service)
        if args.command == "account list":
            return _accounts(transaction_repository)
        if args.command == "transaction rebuild":
            return _rebuild(ingest_service)
        if args.command == "transaction list":
            return _list(transaction_repository)
        if args.command == "export list":
            return _exports(transaction_repository)
        if args.command == "export move":
            return _move_export(args.sha256, args.account, ingest_service)
        if args.command == "export remove":
            return _remove_export(args.sha256, ingest_service)
        if args.command == "merchant rename":
            return _rename_merchant(args.name, args.new_name, merchant_service)
        if args.command == "merchant remove":
            return _remove_merchant(args.name, merchant_service)
        if args.command == "merchant add-alias":
            return _add_alias(args.name, args.alias, merchant_service)
        if args.command == "merchant remove-alias":
            return _remove_alias(args.alias, merchant_service)
        if args.command == "category add":
            return _add_category(args.name, Kind(args.kind), merchant_service)
        if args.command == "category set-kind":
            return _set_kind(args.category, Kind(args.kind), merchant_service)
        if args.command == "category remove":
            return _remove_category(args.name, merchant_service)
        if args.command == "merchant set-category":
            return _categorize(args.merchant, args.category, merchant_service)
        if args.command == "merchant unset-category":
            return _categorize(args.merchant, None, merchant_service)
        if args.command == "category list":
            return _categories(report_service)
        if args.command == "merchant list":
            return _merchants(report_service)
        if args.command == "merchant export":
            return _export_merchants(args.file, merchant_service)
        if args.command == "merchant import":
            return _import_merchants(args.file, merchant_service)
        if args.command == "report by-category":
            return _report_by_category(report_service)
        if args.command == "report uncategorized-merchants":
            return _report_uncategorized_merchants(report_service)
        if args.command == "report by-account":
            return _report_by_account(report_service)
        return _ingest(
            args.export, args.account, args.first_day, args.last_day, ingest_service
        )
    except StorageError as err:
        _print_error(str(err))
        return 1


def run_backup(
    args: argparse.Namespace,
    *,
    backup_service: BackupService,
    storage_login: BackupStorageLogin,
) -> int:
    """Run one backup command and return its exit code.

    These commands are not in run, because they work on the whole database file
    while the app has no connection to it.

    Args:
        args: The command and its arguments, from parse.
        backup_service: The service that all these commands except login use.
        storage_login: Gets the login for the backup storage.

    Returns:
        The exit code. 0 tells that the command was successful.
    """
    try:
        if args.command == "backup key":
            return _set_key(backup_service)
        if args.command == "backup login":
            return _log_in(storage_login)
        if args.command == "backup create":
            print(f"stored the backup {backup_service.create()}")
            return 0
        if args.command == "backup list":
            for timestamp in backup_service.timestamps():
                print(timestamp)
            return 0
        return _restore(args.timestamp, backup_service)
    except (
        BackupStorageError,
        InvalidBackupError,
        InvalidPrivateKeyError,
        StorageError,
        UnknownBackupError,
    ) as err:
        _print_error(str(err))
        return 1


def _set_key(backup_service: BackupService) -> int:
    print("If you have a private key already, paste it. It does not show.")
    private_key = getpass.getpass("Press Enter to make a new one: ").strip()
    if not private_key:
        private_key = backup_service.new_private_key()
        print(f"\nSave this private key in your password manager:\n\n{private_key}\n")
        if getpass.getpass("Paste it here to check it: ").strip() != private_key:
            _print_error("the two keys are different, so nothing changed. Try again")
            return 1
    backup_service.use_private_key(private_key)
    print("the next backups use this key")
    return 0


def _log_in(storage_login: BackupStorageLogin) -> int:
    # stdout has only the login, so that a different program can store it
    print("Google client ID:", file=sys.stderr)
    client_id = input().strip()
    client_secret = getpass.getpass("Google client secret (it does not show): ")

    def show(address: str, code: str) -> None:
        print(f"\nOpen {address}\nand enter the code {code}\n", file=sys.stderr)

    print(storage_login.log_in(client_id, client_secret.strip(), show))
    return 0


def _restore(timestamp: str | None, backup_service: BackupService) -> int:
    private_key = getpass.getpass("Private key (it does not show): ").strip()
    restored = backup_service.restore(private_key, timestamp)
    print(f"restored the backup {restored.timestamp}")
    if restored.previous:
        print(f"the previous database is {restored.previous}")
    return 0


def _add_account(
    account: str, account_type: AccountType, ingest_service: IngestService
) -> int:
    try:
        added = ingest_service.add_account(account, account_type)
    except InvalidInputError as err:
        _print_error(str(err))
        return 2
    except AccountTypeError as err:
        _print_error(str(err))
        return 1

    print(
        f"registered the account {account!r}"
        if added
        else f"the account {account!r} is registered already"
    )
    return 0


def _accounts(transaction_repository: TransactionRepository) -> int:
    lines = [
        (account.name, account.type)
        for account in transaction_repository.list_accounts()
    ]

    print(_table(("account", "type"), lines, left_columns=2))
    return 0


def _rebuild(ingest_service: IngestService) -> int:
    try:
        report = ingest_service.rebuild()
    except StoredExportError as err:
        _print_error(f"failed to rebuild the transactions: {err}")
        return 1

    print(
        f"rebuilt {_count(report.transactions, 'transaction')}"
        f" from {_count(report.exports, 'export')},"
        f" transfers {report.transfers}"
    )
    return 0


def _list(transaction_repository: TransactionRepository) -> int:
    transactions = transaction_repository.list_all()

    for transaction in transactions:
        print(
            f"{transaction.started_on}\t{transaction.account}\t"
            f"{transaction.amount}\t{transaction.description}"
        )
    print(f"listed {_count(len(transactions), 'transaction')}")
    return 0


def _exports(transaction_repository: TransactionRepository) -> int:
    lines = [
        (
            export.ingested_at.isoformat(sep=" ", timespec="seconds"),
            export.sha256[:12],
            export.account,
            str(export.period.first_day) if export.period else "",
            str(export.period.last_day) if export.period else "",
            export.name,
        )
        for export in transaction_repository.list_exports()
    ]

    header = ("ingested at", "sha256", "account", "from", "to", "name")
    print(_table(header, lines, left_columns=6))
    return 0


def _move_export(sha256: str, account: str, ingest_service: IngestService) -> int:
    try:
        export = ingest_service.move_export(sha256, account)
    except UnknownAccountError as err:
        _print_error(f"failed to move the export: {_unknown_account(err)}")
        return 1
    except (UnknownExportError, StoredExportError) as err:
        _print_error(f"failed to move the export: {err}")
        return 1

    print(f"moved the export {export.name!r} from {export.account!r} to {account!r}")
    return 0


def _remove_export(sha256: str, ingest_service: IngestService) -> int:
    try:
        export = ingest_service.remove_export(sha256)
    except (UnknownExportError, StoredExportError) as err:
        _print_error(f"failed to remove the export: {err}")
        return 1

    print(f"removed the export {export.name!r} from {export.account!r}")
    return 0


def _unknown_account(err: UnknownAccountError) -> str:
    registered = ", ".join(err.registered) or "none"
    return (
        f"{err}. Registered accounts: {registered}."
        " To add one, use: penniless account add NAME --type TYPE"
    )


def _rename_merchant(
    name: str, new_name: str, merchant_service: MerchantService
) -> int:
    try:
        merchant_service.rename_merchant(name, new_name)
    except InvalidInputError as err:
        _print_error(str(err))
        return 2
    except UnknownMerchantError as err:
        _print_error(f"failed to rename the merchant: {err}. {_LIST_MERCHANTS}")
        return 1
    except MerchantExistsError as err:
        _print_error(
            f"failed to rename the merchant: {err}. To move a description to it,"
            " use: penniless merchant add-alias NAME ALIAS"
        )
        return 1

    print(f"renamed the merchant {name!r} to {new_name!r}")
    return 0


def _remove_merchant(name: str, merchant_service: MerchantService) -> int:
    deleted = merchant_service.delete_merchant(name)

    if not deleted:
        _print_error(
            f"failed to remove the merchant: no merchant has the name {name!r}"
        )
        return 1
    print(f"removed the merchant {name!r} and its aliases")
    return 0


def _add_alias(name: str, alias: str, merchant_service: MerchantService) -> int:
    try:
        moved = merchant_service.add_alias(name, alias)
    except InvalidInputError as err:
        _print_error(str(err))
        return 2

    source = "" if moved is None else f", moved from {moved.merchant!r}"
    print(f"gave the alias {alias!r} to {name!r}{source}{_deleted(moved)}")
    return 0


def _remove_alias(alias: str, merchant_service: MerchantService) -> int:
    removed = merchant_service.remove_alias(alias)

    if removed is None:
        _print_error(f"failed to remove the alias: no merchant has the alias {alias!r}")
        return 1
    print(f"removed the alias {alias!r} from {removed.merchant!r}{_deleted(removed)}")
    return 0


def _deleted(removed: RemovedAlias | None) -> str:
    if removed is None or not removed.merchant_deleted:
        return ""
    return f". Removed the merchant {removed.merchant!r}, which has no more aliases"


def _add_category(name: str, kind: Kind, merchant_service: MerchantService) -> int:
    try:
        added = merchant_service.add_category(name, kind)
    except InvalidInputError as err:
        _print_error(str(err))
        return 2
    except CategoryKindError as err:
        _print_error(
            f"{err}. To change it, use: penniless category set-kind CATEGORY KIND"
        )
        return 1
    except TooManyCategoriesError as err:
        _print_error(f"{err}. To delete one, use: penniless category remove CATEGORY")
        return 1

    print(
        f"added the category {name!r}"
        if added
        else f"the category {name!r} exists already"
    )
    return 0


def _set_kind(name: str, kind: Kind, merchant_service: MerchantService) -> int:
    try:
        merchant_service.set_category_kind(name, kind)
    except UnknownCategoryError as err:
        _print_error(f"failed to set the kind: {err}. {_ADD_CATEGORY}")
        return 1

    print(f"gave the kind {kind.value!r} to the category {name!r}")
    return 0


def _remove_category(name: str, merchant_service: MerchantService) -> int:
    deleted = merchant_service.delete_category(name)

    if not deleted:
        _print_error(
            f"failed to remove the category: no category has the name {name!r}"
        )
        return 1
    print(f"removed the category {name!r}. Its merchants stay, without a category")
    return 0


def _categorize(
    merchant: str, category: str | None, merchant_service: MerchantService
) -> int:
    try:
        merchant_service.set_category(merchant, category)
    except UnknownMerchantError as err:
        _print_error(f"failed to set the category: {err}. {_LIST_MERCHANTS}")
        return 1
    except UnknownCategoryError as err:
        _print_error(f"failed to set the category: {err}. {_ADD_CATEGORY}")
        return 1

    print(
        f"the merchant {merchant!r} has no category now"
        if category is None
        else f"gave the category {category!r} to {merchant!r}"
    )
    return 0


def _categories(report_service: ReportService) -> int:
    categories = report_service.category_counts()

    rows = [
        (item.category, item.kind, str(item.merchants), str(item.transactions))
        for item in categories
    ]
    print(
        _table(("category", "kind", "merchants", "transactions"), rows, left_columns=2)
    )
    return 0


def _merchants(report_service: ReportService) -> int:
    merchants = report_service.merchant_counts()

    rows = [
        (
            item.merchant,
            item.category or "",
            str(item.aliases),
            str(item.transactions),
        )
        for item in merchants
    ]
    print(
        _table(
            ("merchant", "category", "aliases", "transactions"), rows, left_columns=2
        )
    )
    return 0


def _export_merchants(path: Path, merchant_service: MerchantService) -> int:
    # The file is written only after the service gives the whole list, so a
    # storage failure does not empty an earlier backup.
    content = io.BytesIO()
    merchant_list = merchant_service.export_merchants(content)
    try:
        path.write_bytes(content.getvalue())
    except OSError as err:
        _print_error(f"cannot write {path}: {err.strerror}")
        return 2

    print(f"exported {_merchant_list_size(merchant_list)} to {path}")
    return 0


def _import_merchants(path: Path, merchant_service: MerchantService) -> int:
    try:
        merchant_file = path.open("rb")
    except OSError as err:
        _print_error(f"cannot open {path}: {err.strerror}")
        return 2

    try:
        with merchant_file:
            merchant_list = merchant_service.import_merchants(merchant_file)
    except InvalidMerchantListError as err:
        _print_error(f"failed to import {path}: {err}")
        return 1

    print(f"imported {path}: now {_merchant_list_size(merchant_list)}")
    return 0


def _merchant_list_size(merchant_list: MerchantList) -> str:
    aliases = sum(len(merchant.aliases) for merchant in merchant_list.merchants)
    return (
        f"{_count(len(merchant_list.categories), 'category', 'categories')} and"
        f" {_count(len(merchant_list.merchants), 'merchant')}"
        f" with {_count(aliases, 'alias', 'aliases')}"
    )


def _count(number: int, noun: str, plural: str | None = None) -> str:
    if number == 1:
        return f"{number} {noun}"
    return f"{number} {plural or noun + 's'}"


def _report_by_account(report_service: ReportService) -> int:
    monthly_totals = report_service.monthly_totals()

    rows = [
        (
            f"{item.month:%Y-%m}",
            item.account,
            str(item.income),
            str(item.expense),
            str(item.transfer),
        )
        for item in monthly_totals
    ]
    print(
        _table(
            ("month", "account", "income", "expense", "transfer"),
            rows,
            left_columns=2,
        )
    )
    return 0


def _report_by_category(report_service: ReportService) -> int:
    rows = [
        (
            f"{item.month:%Y-%m}",
            item.category or "",
            str(item.income),
            str(item.expense),
            str(item.total),
        )
        for item in report_service.category_totals()
    ]
    print(
        _table(
            ("month", "category", "income", "expense", "total"), rows, left_columns=2
        )
    )
    return 0


def _report_uncategorized_merchants(report_service: ReportService) -> int:
    rows = [
        (
            item.merchant,
            str(item.transactions),
            str(item.total),
        )
        for item in report_service.uncategorized_totals()
    ]
    print(_table(("merchant", "transactions", "total"), rows, left_columns=1))
    return 0


def _table(
    header: tuple[str, ...], rows: Sequence[tuple[str, ...]], *, left_columns: int
) -> str:
    lines = [header, *rows]
    widths = [max(len(line[i]) for line in lines) for i in range(len(header))]
    return "\n".join(
        "  ".join(
            cell.ljust(width) if i < left_columns else cell.rjust(width)
            for i, (cell, width) in enumerate(zip(line, widths, strict=True))
        ).rstrip()
        for line in lines
    )


def _ingest(
    export_path: Path,
    account_name: str,
    first_day: date,
    last_day: date,
    ingest_service: IngestService,
) -> int:
    try:
        period = Period(first_day, last_day)
    except ValueError as err:
        _print_error(str(err))
        return 2

    try:
        export_file = export_path.open("rb")
    except OSError as err:
        _print_error(f"cannot open {export_path}: {err.strerror}")
        return 2

    try:
        with export_file:
            report = ingest_service.ingest(
                export_file, export_path.name, account_name, period
            )
    except UnknownAccountError as err:
        _print_error(f"failed to ingest {export_path}: {_unknown_account(err)}")
        return 1
    except (ExportAccountError, StoredExportError) as err:
        _print_error(f"failed to ingest {export_path}: {err}")
        return 1
    except InvalidExportError as err:
        _print_error(f"failed to load {export_path}: {err}")
        return 1

    print(
        f"ingested: inserted {report.inserted} / updated {report.updated}"
        f" / skipped {report.skipped}, total {report.total},"
        f" transfers {report.transfers}"
    )
    return 0
