"""The command line. It is a driving adapter: it calls the services of the core."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from penniless.ports import InvalidExportError, StorageError
from penniless.services.ingest_service import IngestService, UnknownAccountError
from penniless.services.list_service import ListService
from penniless.services.report_service import ReportService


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
    commands.add_parser("accounts", help="Print the registered accounts.")

    commands.add_parser(
        "rebuild",
        help="Convert the stored rows of all exports to transactions again,"
        " and replace the stored transactions.",
    )
    commands.add_parser("list", help="Print all stored transactions.")
    commands.add_parser(
        "exports",
        help="Print the ingested exports, their sources and their row counts"
        " as a table.",
    )
    commands.add_parser(
        "merchants",
        help="Print each merchant key of the stored transactions and its number"
        " of transactions as a table.",
    )

    report = commands.add_parser("report", help="Print a report as a table.")
    report.add_argument(
        "report",
        choices=["monthly"],
        help="monthly: the income, the expense and the transfers of each account"
        " in each month.",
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
) -> int:
    """Run one command of the command line and return its exit code.

    The command prints its result to stdout.

    Args:
        argv: The arguments of the command line, without the program name.
        ingest_service: The service that the ingest, rebuild and add-account
            commands use.
        list_service: The service that the list, exports, accounts and
            merchants commands use.
        report_service: The service that the report command uses.

    Returns:
        The exit code. 0 tells that the command was successful.

    Raises:
        SystemExit: If the arguments are not valid, with the exit code 2,
            or after the help text, with the exit code 0. argparse prints
            the message.
    """
    args = _build_parser().parse_args(argv)

    if args.command == "add-account":
        return _add_account(args.account, ingest_service)
    if args.command == "accounts":
        return _accounts(list_service)
    if args.command == "rebuild":
        return _rebuild(ingest_service)
    if args.command == "list":
        return _list(list_service)
    if args.command == "exports":
        return _exports(list_service)
    if args.command == "merchants":
        return _merchants(list_service)
    if args.command == "report":
        return _report_monthly(report_service)
    return _ingest(args.export, args.account, ingest_service)


def _add_account(account: str, ingest_service: IngestService) -> int:
    try:
        added = ingest_service.add_account(account)
    except ValueError as err:
        _print_error(str(err))
        return 2
    except StorageError as err:
        _print_error(f"failed to register the account: {err}")
        return 1

    print(
        f"registered the account {account!r}"
        if added
        else f"the account {account!r} is registered already"
    )
    return 0


def _accounts(list_service: ListService) -> int:
    try:
        accounts = list_service.list_accounts()
    except StorageError as err:
        _print_error(f"failed to list the accounts: {err}")
        return 1

    for account in accounts:
        print(account)
    print(f"listed {len(accounts)} accounts")
    return 0


def _rebuild(ingest_service: IngestService) -> int:
    try:
        report = ingest_service.rebuild()
    except (InvalidExportError, StorageError) as err:
        _print_error(f"failed to rebuild the transactions: {err}")
        return 1

    print(
        f"rebuilt {report.transactions} transactions from {report.exports} exports,"
        f" transfers {report.transfers}"
    )
    return 0


def _list(list_service: ListService) -> int:
    try:
        transactions = list_service.list_transactions()
    except StorageError as err:
        _print_error(f"failed to list the transactions: {err}")
        return 1

    for transaction in transactions:
        print(
            f"{transaction.started_on}\t{transaction.account}\t"
            f"{transaction.amount}\t{transaction.description}"
        )
    print(f"listed {len(transactions)} transactions")
    return 0


def _exports(list_service: ListService) -> int:
    try:
        lines = [
            (
                export.ingested_at.isoformat(sep=" ", timespec="seconds"),
                export.sha256[:12],
                export.source,
                export.name,
                str(len(list_service.list_rows(export.sha256))),
            )
            for export in list_service.list_exports()
        ]
    except StorageError as err:
        _print_error(f"failed to list the exports: {err}")
        return 1

    print(
        _table(
            ("ingested at", "sha256", "source", "name", "rows"), lines, left_columns=4
        )
    )
    return 0


def _merchants(list_service: ListService) -> int:
    try:
        merchants = list_service.list_merchants()
    except StorageError as err:
        _print_error(f"failed to list the merchants: {err}")
        return 1

    rows = [(item.merchant_key, str(item.transactions)) for item in merchants]
    print(_table(("merchant key", "transactions"), rows, left_columns=1))
    return 0


def _report_monthly(report_service: ReportService) -> int:
    try:
        monthly_totals = report_service.monthly_totals()
    except StorageError as err:
        _print_error(f"failed to make the monthly report: {err}")
        return 1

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
        registered = ", ".join(err.registered) or "none"
        _print_error(
            f"failed to ingest {export_path}: {err}. Registered accounts:"
            f" {registered}. To add one, use: penniless add-account NAME"
        )
        return 1
    except InvalidExportError as err:
        _print_error(f"failed to load {export_path}: {err}")
        return 1
    except StorageError as err:
        _print_error(f"failed to ingest {export_path}: {err}")
        return 1

    print(
        f"ingested: inserted {report.inserted} / updated {report.updated}"
        f" / skipped {report.skipped}, total {report.total},"
        f" transfers {report.transfers}"
    )
    return 0
