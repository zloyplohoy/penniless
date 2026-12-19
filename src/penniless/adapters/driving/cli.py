"""The command line. It is a driving adapter: it calls the services of the core."""

import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path

from penniless.domain import AccountType, Kind, MerchantList
from penniless.ports import (
    InvalidExportError,
    InvalidMerchantListError,
    StorageError,
    UnknownCategoryError,
    UnknownMerchantError,
)
from penniless.services.ingest_service import (
    AccountTypeError,
    ExportAccountError,
    IngestService,
    StoredExportError,
    UnknownAccountError,
    UnknownExportError,
)
from penniless.services.list_service import ListService
from penniless.services.merchant_service import CategoryKindError, MerchantService
from penniless.services.report_service import ReportService

_ADD_CATEGORY = "To add the category, use: penniless add-category NAME --kind KIND"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="penniless",
        description="Penniless is a personal finance app.",
        suggest_on_error=True,
    )
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser(
        "ingest", help="Read an export and store its transactions."
    )
    ingest.add_argument("export", type=Path, help="The path of the export file.")
    ingest.add_argument(
        "--account",
        required=True,
        help="The account of the transactions in the export. It must be"
        " registered with add-account.",
    )

    add_account = commands.add_parser(
        "add-account",
        help="Register an account, so that exports of that account can be ingested.",
    )
    add_account.add_argument("account", help="The name of the account.")
    add_account.add_argument(
        "--type",
        required=True,
        choices=[account_type.value for account_type in AccountType],
        help="The type of the account. It decides which exports the account"
        " gets, and it cannot change later.",
    )
    commands.add_parser(
        "accounts", help="Print the registered accounts and their types as a table."
    )

    commands.add_parser(
        "rebuild",
        help="Read all stored exports again, and replace the stored transactions.",
    )
    commands.add_parser("list", help="Print all stored transactions.")
    commands.add_parser(
        "exports",
        help="Print the ingested exports and their accounts as a table.",
    )
    move_export = commands.add_parser(
        "move-export",
        help="Give an ingested export to a different account of the same type, and"
        " make all transactions again.",
    )
    move_export.add_argument(
        "sha256", help="The hash of the export, or its start as exports prints it."
    )
    move_export.add_argument("account", help="The name of the new account.")
    remove_export = commands.add_parser(
        "remove-export",
        help="Delete an ingested export and the transactions that only it gave.",
    )
    remove_export.add_argument(
        "sha256", help="The hash of the export, or its start as exports prints it."
    )
    add_merchant = commands.add_parser("add-merchant", help="Add a merchant.")
    add_merchant.add_argument("name", help="The name of the merchant.")
    delete_merchant = commands.add_parser(
        "delete-merchant", help="Delete a merchant and its aliases."
    )
    delete_merchant.add_argument("name", help="The name of the merchant.")
    alias = commands.add_parser(
        "alias",
        help="Give the merchant key of a text to a merchant. A key of a different"
        " merchant moves.",
    )
    alias.add_argument("name", help="The name of the merchant.")
    alias.add_argument("text", help="A description or a merchant key.")
    unalias = commands.add_parser(
        "unalias", help="Take the merchant key of a text from its merchant."
    )
    unalias.add_argument("text", help="A description or a merchant key.")
    add_category = commands.add_parser("add-category", help="Add a category.")
    add_category.add_argument("name", help="The name of the category.")
    add_category.add_argument(
        "--kind",
        required=True,
        choices=[kind.value for kind in Kind],
        help="The kind of the transactions of the category. A refund in an expense"
        " category makes the expense smaller.",
    )
    set_kind = commands.add_parser(
        "set-kind",
        help="Give a category a kind. It replaces the kind that the category has.",
    )
    set_kind.add_argument("category", help="The name of the category.")
    set_kind.add_argument(
        "kind",
        choices=[kind.value for kind in Kind],
        help="The kind of the transactions of the category.",
    )
    delete_category = commands.add_parser(
        "delete-category",
        help="Delete a category. Its merchants stay, without a category.",
    )
    delete_category.add_argument("name", help="The name of the category.")
    categorize = commands.add_parser(
        "categorize",
        help="Give a merchant a category. It replaces the category that the"
        " merchant has.",
    )
    categorize.add_argument("merchant", help="The name of the merchant.")
    categorize.add_argument("category", help="The name of the category.")
    uncategorize = commands.add_parser(
        "uncategorize", help="Take the category from a merchant."
    )
    uncategorize.add_argument("merchant", help="The name of the merchant.")
    commands.add_parser(
        "categories",
        help="Print each category, its number of merchants and its number of"
        " transactions as a table.",
    )
    commands.add_parser(
        "merchants",
        help="Print each merchant, its category, its number of aliases and its"
        " number of transactions as a table.",
    )
    commands.add_parser(
        "merchant-keys",
        help="Print each merchant key of the stored transactions, its merchant and"
        " its number of transactions as a table.",
    )
    export_merchants = commands.add_parser(
        "export-merchants",
        help="Write the categories, and the merchants with their aliases, to a"
        " backup file.",
    )
    export_merchants.add_argument(
        "file", type=Path, help="The path of the file. An existing file is replaced."
    )
    import_merchants = commands.add_parser(
        "import-merchants",
        help="Replace all categories, merchants and aliases with those of a"
        " backup file.",
    )
    import_merchants.add_argument("file", type=Path, help="The path of the file.")

    report = commands.add_parser("report", help="Print a report as a table.")
    report.add_argument(
        "report",
        choices=["monthly", "categories", "uncategorized"],
        help="monthly: the income, the expense and the transfers of each account"
        " in each month. categories: the income, the expense and their total for"
        " each category in each month, without transfers. uncategorized: the"
        " merchants without a category and the merchant keys without a merchant,"
        " the largest spend first, without transfers.",
    )
    return parser


def _print_error(message: str) -> None:
    print(f"penniless: {message}", file=sys.stderr)


def run(
    argv: Sequence[str],
    *,
    ingest_service: IngestService,
    list_service: ListService,
    report_service: ReportService,
    merchant_service: MerchantService,
) -> int:
    """Run one command of the command line and return its exit code.

    The command prints its result to stdout.

    Args:
        argv: The arguments of the command line, without the program name.
        ingest_service: The service that the ingest, rebuild, add-account,
            move-export and remove-export commands use.
        list_service: The service that the list, exports and accounts
            commands use.
        report_service: The service that the report, merchants, categories and
            merchant-keys commands use.
        merchant_service: The service that the commands that change or back up
            the merchant list use.

    Returns:
        The exit code. 0 tells that the command was successful.

    Raises:
        SystemExit: If the arguments are not valid, with the exit code 2,
            or after the help text, with the exit code 0. argparse prints
            the message.
    """
    args = _build_parser().parse_args(argv)

    try:
        if args.command == "add-account":
            return _add_account(args.account, AccountType(args.type), ingest_service)
        if args.command == "accounts":
            return _accounts(list_service)
        if args.command == "rebuild":
            return _rebuild(ingest_service)
        if args.command == "list":
            return _list(list_service)
        if args.command == "exports":
            return _exports(list_service)
        if args.command == "move-export":
            return _move_export(args.sha256, args.account, ingest_service)
        if args.command == "remove-export":
            return _remove_export(args.sha256, ingest_service)
        if args.command == "add-merchant":
            return _add_merchant(args.name, merchant_service)
        if args.command == "delete-merchant":
            return _delete_merchant(args.name, merchant_service)
        if args.command == "alias":
            return _alias(args.name, args.text, merchant_service)
        if args.command == "unalias":
            return _unalias(args.text, merchant_service)
        if args.command == "add-category":
            return _add_category(args.name, Kind(args.kind), merchant_service)
        if args.command == "set-kind":
            return _set_kind(args.category, Kind(args.kind), merchant_service)
        if args.command == "delete-category":
            return _delete_category(args.name, merchant_service)
        if args.command == "categorize":
            return _categorize(args.merchant, args.category, merchant_service)
        if args.command == "uncategorize":
            return _categorize(args.merchant, None, merchant_service)
        if args.command == "categories":
            return _categories(report_service)
        if args.command == "merchants":
            return _merchants(report_service)
        if args.command == "merchant-keys":
            return _merchant_keys(report_service)
        if args.command == "export-merchants":
            return _export_merchants(args.file, merchant_service)
        if args.command == "import-merchants":
            return _import_merchants(args.file, merchant_service)
        if args.command == "report" and args.report == "categories":
            return _report_categories(report_service)
        if args.command == "report" and args.report == "uncategorized":
            return _report_uncategorized(report_service)
        if args.command == "report":
            return _report_monthly(report_service)
        return _ingest(args.export, args.account, ingest_service)
    except StorageError as err:
        _print_error(str(err))
        return 1


def _add_account(
    account: str, account_type: AccountType, ingest_service: IngestService
) -> int:
    try:
        added = ingest_service.add_account(account, account_type)
    except ValueError as err:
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


def _accounts(list_service: ListService) -> int:
    lines = [(account.name, account.type) for account in list_service.list_accounts()]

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


def _list(list_service: ListService) -> int:
    transactions = list_service.list_transactions()

    for transaction in transactions:
        print(
            f"{transaction.started_on}\t{transaction.account}\t"
            f"{transaction.amount}\t{transaction.description}"
        )
    print(f"listed {_count(len(transactions), 'transaction')}")
    return 0


def _exports(list_service: ListService) -> int:
    lines = [
        (
            export.ingested_at.isoformat(sep=" ", timespec="seconds"),
            export.sha256[:12],
            export.account,
            export.name,
        )
        for export in list_service.list_exports()
    ]

    print(_table(("ingested at", "sha256", "account", "name"), lines, left_columns=4))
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
        " To add one, use: penniless add-account NAME --type TYPE"
    )


def _add_merchant(name: str, merchant_service: MerchantService) -> int:
    try:
        added = merchant_service.add_merchant(name)
    except ValueError as err:
        _print_error(str(err))
        return 2

    print(
        f"added the merchant {name!r}"
        if added
        else f"the merchant {name!r} exists already"
    )
    return 0


def _delete_merchant(name: str, merchant_service: MerchantService) -> int:
    deleted = merchant_service.delete_merchant(name)

    if not deleted:
        _print_error(
            f"failed to delete the merchant: no merchant has the name {name!r}"
        )
        return 1
    print(f"deleted the merchant {name!r} and its aliases")
    return 0


def _alias(name: str, text: str, merchant_service: MerchantService) -> int:
    try:
        added = merchant_service.add_alias(name, text)
    except ValueError as err:
        _print_error(str(err))
        return 2
    except UnknownMerchantError as err:
        _print_error(
            f"failed to add the alias: {err}. To add the merchant, use:"
            " penniless add-merchant NAME"
        )
        return 1

    moved = "" if added.moved_from is None else f", moved from {added.moved_from!r}"
    print(f"gave the merchant key {added.merchant_key!r} to {name!r}{moved}")
    return 0


def _unalias(text: str, merchant_service: MerchantService) -> int:
    try:
        removed = merchant_service.remove_alias(text)
    except ValueError as err:
        _print_error(str(err))
        return 2

    if not removed.removed:
        _print_error(
            "failed to remove the alias: no merchant has the merchant key"
            f" {removed.merchant_key!r}"
        )
        return 1
    print(f"removed the alias {removed.merchant_key!r}")
    return 0


def _add_category(name: str, kind: Kind, merchant_service: MerchantService) -> int:
    try:
        added = merchant_service.add_category(name, kind)
    except ValueError as err:
        _print_error(str(err))
        return 2
    except CategoryKindError as err:
        _print_error(f"{err}. To change it, use: penniless set-kind CATEGORY KIND")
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


def _delete_category(name: str, merchant_service: MerchantService) -> int:
    deleted = merchant_service.delete_category(name)

    if not deleted:
        _print_error(
            f"failed to delete the category: no category has the name {name!r}"
        )
        return 1
    print(f"deleted the category {name!r}. Its merchants stay, without a category")
    return 0


def _categorize(
    merchant: str, category: str | None, merchant_service: MerchantService
) -> int:
    try:
        merchant_service.set_category(merchant, category)
    except UnknownMerchantError as err:
        _print_error(
            f"failed to set the category: {err}. To add the merchant, use:"
            " penniless add-merchant NAME"
        )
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


def _merchant_keys(report_service: ReportService) -> int:
    merchant_keys = report_service.merchant_key_counts()

    rows = [
        (item.merchant_key, item.merchant or "", str(item.transactions))
        for item in merchant_keys
    ]
    print(_table(("merchant key", "merchant", "transactions"), rows, left_columns=2))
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


def _report_monthly(report_service: ReportService) -> int:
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


def _report_categories(report_service: ReportService) -> int:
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


def _report_uncategorized(report_service: ReportService) -> int:
    rows = [
        (
            item.merchant or "",
            item.merchant_key or "",
            str(item.transactions),
            str(item.total),
        )
        for item in report_service.uncategorized_totals()
    ]
    print(
        _table(
            ("merchant", "merchant key", "transactions", "total"), rows, left_columns=2
        )
    )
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


def _ingest(export_path: Path, account_name: str, ingest_service: IngestService) -> int:
    try:
        export_file = export_path.open("rb")
    except OSError as err:
        _print_error(f"cannot open {export_path}: {err.strerror}")
        return 2

    try:
        with export_file:
            report = ingest_service.ingest(export_file, export_path.name, account_name)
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
