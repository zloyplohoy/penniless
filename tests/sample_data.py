"""A sample database: thirteen months of an invented household.

The exports are made here and ingested by the commands of the app. Thus the
database always has the current schema, and transactions that the current
readers and the current core made. No database file is in git.

The tables below are the data. All of it is made up. The dates are fixed, and
nothing is random, so a test can state a total. `just sample` shows the data in
the web app.
"""

import csv
import io
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from seb_credit_workbook import (
    CARD_1,
    CARD_2,
    CARDHOLDER_1,
    SheetRow,
    data,
    export_rows,
    note,
    xlsx,
)

from penniless.adapters.driven.json_merchant_list import JsonMerchantList
from penniless.domain import Category, Kind, Merchant, MerchantList, Period
from penniless.main import main, web_app

if TYPE_CHECKING:
    from fastapi import FastAPI

TODAY = date(2026, 10, 15)
"""The last day of the data, and the date of today for an app that shows it."""

DATABASE = Path(__file__).parents[1] / "sandbox" / "sample.sqlite"
"""The file that `just sample` makes. Git ignores the folder."""

MONTHS = tuple(
    date(2025 + number // 12, number % 12 + 1, 1) for number in range(9, 9 + 13)
)
QUIET_MONTH = date(2026, 2, 1)
"""The household is away. It pays only its bills."""

ALL_DAYS = Period(MONTHS[0], TODAY)
FIRST_REVOLUT_PERIOD = Period(MONTHS[0], date(2026, 6, 30))
SECOND_REVOLUT_PERIOD = Period(date(2026, 6, 1), TODAY)

# Amounts of a table that is shorter than the year give each month other values
GROCERIES = (412.50, 286.90, 634.00, 198.75, 521.30, 347.20, 89.90)
MEALS = ("-145", "-168", "-129", "-210", "-95")
# From January to December
POWER = (
    *("-1340", "-1180", "-860", "-610", "-430", "-320"),
    *("-290", "-310", "-420", "-540", "-790", "-1120"),
)

_LONG_TEXT = "INSAMLINGSSTIFTELSEN-FÖR-BEVARANDET-AV-SKÄRGÅRDENS-FYRAR-OCH-BÅTHUS"


@dataclass(frozen=True, slots=True)
class DebitRow:
    """One row of the SEB debit export. The amount is negative for money out."""

    day: date
    text: str
    amount: str
    booked: date | None = None


@dataclass(frozen=True, slots=True)
class RevolutRow:
    """One row of a Revolut export. The amount is negative for money out."""

    day: date
    time: str
    description: str
    amount: str
    fee: str = "0"
    type: str = "Card Payment"
    reverted: bool = False


DEBIT_SPECIAL = (
    DebitRow(date(2026, 4, 9), "SKATTEVERKET", "4200"),
    # Two equal payments on a Saturday, which the bank books on the Monday
    DebitRow(date(2026, 10, 3), "46700000001", "-100", date(2026, 10, 5)),
    DebitRow(date(2026, 10, 3), "46700000001", "-100", date(2026, 10, 5)),
    DebitRow(date(2026, 10, 13), _LONG_TEXT, "-500"),
)

REVOLUT_SPECIAL = (
    # The bank reverted the payment, and the second try worked
    RevolutRow(date(2026, 10, 6), "20:15:50", "Online Shop", "-1690", reverted=True),
    RevolutRow(date(2026, 10, 6), "23:51:08", "online-shop.se", "-1690"),
    # Still pending when the last export was made, so it is no transaction
    RevolutRow(date(2026, 10, 15), "09:12:31", "Bakery", "-64"),
)

CARD_1_SPECIAL = (
    data("2025-12-06", "2025-12-08", "FURNITURE HOUSE", 24990, city="GOTEBORG"),
    data("2026-07-06", "2026-07-07", "HOTEL BOOKING", 5595.03, city="AMSTERDAM"),
    data(
        *("2026-07-08", "2026-07-09", "MUSEUM SHOP", 147.38),
        city="AMSTERDAM",
        currency="EUR",
        foreign=12.5,
    ),
    note("Valutakurs: 11.790400 Valutapåslag ingår med 1,65\u00a0%"),
)

CARD_2_SPECIAL = (
    # The return comes in June, which has no other clothes: a net refund
    data("2026-05-28", "2026-05-29", "CLOTHING CO", 899),
    data("2026-06-04", "2026-06-05", "CLOTHING CO", -899),
    data("2026-10-02", "2026-10-03", "CLOTHING CO", 1299),
    data("2026-10-09", "2026-10-10", "CLOTHING CO", -450),
    data("2026-10-08", "2026-10-09", 'BJÖRK & SÖNER <b>"KAFFE"</b>', 215, city="ÅRE"),
)

MERCHANT_LIST = MerchantList(
    categories=(
        *(
            Category(name, Kind.EXPENSE)
            for name in (
                *("Clothes", "Eating out", "Entertainment", "Groceries", "Health"),
                *("Home", "Subscriptions", "Transport", "Travel", "Utilities"),
                # No merchant has this one
                "Gifts",
            )
        ),
        Category("Salary", Kind.INCOME),
        Category("Savings", Kind.TRANSFER),
    ),
    merchants=tuple(
        Merchant(name, frozenset(aliases), category)
        for name, category, *aliases in (
            ("Grocer", "Groceries", "GROCERY STORE 12", "GROCERY STORE 7"),
            ("Coffee Bar", "Eating out", "Coffee Bar"),
            ("Pizza Place", "Eating out", "Pizza Place"),
            ("Noodle House", "Eating out", "Noodle House"),
            ("Transit", "Transport", "Transit"),
            ("Landlord", "Home", "LANDLORD AB"),
            ("Furniture House", "Home", "FURNITURE HOUSE"),
            ("Power Company", "Utilities", "POWER COMPANY"),
            ("Phone Company", "Utilities", "PHONE COMPANY"),
            ("Gym", "Health", "GYM"),
            ("Pharmacy", "Health", "PHARMACY"),
            ("Bookshop", "Entertainment", "BOOKSHOP"),
            ("Cinema", "Entertainment", "CINEMA"),
            ("Clothing Co", "Clothes", "CLOTHING CO"),
            ("Video Stream", "Subscriptions", "Video Stream"),
            ("Software Co", "Subscriptions", "Software Co"),
            ("Hotel", "Travel", "HOTEL BOOKING"),
            ("Museum Shop", "Travel", "MUSEUM SHOP"),
            ("Employer", "Salary", "LÖN"),
            # Only one side of this transfer is ingested
            ("Savings Bank", "Savings", "SAVINGS BANK"),
            ("Barber", None, "BARBER"),
            # It has no transactions, so the app hides it
            ("Old Kiosk", None, "OLD KIOSK 3"),
        )
    ),
)


def _debit_rows() -> list[DebitRow]:
    rows = [*DEBIT_SPECIAL]
    for month in MONTHS:
        rows += (
            DebitRow(month.replace(day=day), text, amount)
            for day, text, amount in (
                (1, "LANDLORD AB", "-9800"),
                (2, "POWER COMPANY", POWER[month.month - 1]),
                (5, "PHONE COMPANY", "-349"),
                (10, "GYM", "-399"),
                (12, "SEB KORT BANK AB", "-8000"),
                (25, "LÖN", "38500"),
                (28, "SAVINGS BANK", "-3000"),
            )
        )
    return sorted(
        (row for row in rows if row.day <= TODAY),
        key=lambda row: (row.booked or row.day, row.day),
    )


def _revolut_rows() -> list[RevolutRow]:
    rows = [*REVOLUT_SPECIAL]
    for number, month in enumerate(MONTHS):
        rows += (
            RevolutRow(
                month.replace(day=3),
                *("14:54:52", "Top-up by *1111", "2000"),
                type="Deposit",
            ),
            RevolutRow(month.replace(day=8), "06:00:00", "Video Stream", "-129"),
            RevolutRow(
                month.replace(day=11), "15:15:58", "Software Co", "-153.21", "1.53"
            ),
        )
        if month == QUIET_MONTH:
            continue
        rows += (
            RevolutRow(month.replace(day=day), time, "Transit", "-42")
            for day, time in (
                *((2, "08:02:11"), (4, "08:03:40")),
                *((9, "08:02:11"), (9, "17:30:45")),
                *((11, "08:01:07"), (16, "08:02:58"), (18, "08:04:12")),
                *((23, "08:02:30"), (25, "08:00:49"), (30, "08:02:19")),
            )
        )
        rows += (
            RevolutRow(month.replace(day=day), "10:20:00", "Coffee Bar", "-48")
            for day in (6, 13, 20, 27)
        )
        rows += (
            RevolutRow(
                *(month.replace(day=day), "19:05:00", restaurant),
                MEALS[(number + place) % len(MEALS)],
            )
            for place, (day, restaurant) in enumerate(
                (
                    *((7, "Pizza Place"), (14, "Noodle House")),
                    *((21, "Pizza Place"), (28, "Noodle House")),
                )
            )
        )
    return sorted(
        (row for row in rows if row.day <= TODAY), key=lambda row: (row.day, row.time)
    )


def _purchases(rows: Sequence[tuple[date, str, float]]) -> Iterator[SheetRow]:
    """Make the card rows up to today. SEB posts each one on the next day."""
    for day, specification, belopp in rows:
        if day <= TODAY:
            posted = day + timedelta(days=1)
            yield data(day.isoformat(), posted.isoformat(), specification, belopp)


def _debit_export() -> bytes:
    balance = Decimal(60000)
    lines = []
    for row in _debit_rows():
        balance += Decimal(row.amount)
        lines.append(
            f"{row.booked or row.day};{row.day};5490990825;{row.text}"
            f";{Decimal(row.amount):.3f};{balance:.3f}"
        )
    header = "Booking date;Value date;Voucher number;Text;Amount;Balance"
    # The newest row is first
    return "\n".join((header, *reversed(lines), "")).encode("utf-8-sig")


def _revolut_export(period: Period) -> bytes:
    """Make an export that was taken on its last day.

    The payments of that day are still pending.
    """
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(
        (
            *("Type", "Product", "Started Date", "Completed Date", "Description"),
            *("Amount", "Fee", "Currency", "State", "Balance"),
        )
    )
    balance = Decimal(5000)
    for row in _revolut_rows():
        amount, fee = Decimal(row.amount), Decimal(row.fee)
        started = f"{row.day} {row.time}"
        if row.reverted:
            completed, state, balance_cell = "", "REVERTED", ""
        elif row.day == period.last_day:
            completed, state, balance_cell = "", "PENDING", ""
        else:
            balance += amount - fee
            completed, state, balance_cell = started, "COMPLETED", f"{balance:.2f}"
        if period.first_day <= row.day <= period.last_day:
            writer.writerow(
                (
                    *(row.type, "Current", started, completed, row.description),
                    *(f"{amount:.2f}", f"{fee:.2f}", "SEK", state, balance_cell),
                )
            )
    return text.getvalue().encode()


def _credit_export() -> bytes:
    card_1: list[tuple[date, str, float]] = []
    card_2: list[tuple[date, str, float]] = []
    payments: list[tuple[date, str, float]] = [(date(2026, 1, 25), "ÅRSAVGIFT", 250)]
    for number, month in enumerate(MONTHS):
        payments.append((month.replace(day=12), "INBETALNING", -8000))
        card_1.append((month.replace(day=3), "REVOLUT**1111*", 2000))
        if month == QUIET_MONTH:
            continue
        card_1 += (
            (
                month.replace(day=day),
                "GROCERY STORE 7" if place == 1 else "GROCERY STORE 12",
                GROCERIES[(number + place) % len(GROCERIES)],
            )
            for place, day in enumerate((5, 9, 14, 19, 24, 29))
        )
        card_2 += (
            (month.replace(day=8), "PHARMACY", 124),
            (month.replace(day=13), "BOOKSHOP", 189),
            (month.replace(day=22), "CINEMA", 290),
        )
        if number % 2 == 0:
            card_2.append((month.replace(day=6), "BARBER", 380))
    return xlsx(
        export_rows(
            other_events=list(_purchases(payments)),
            cards=[
                (CARD_1, CARDHOLDER_1, [*_purchases(card_1), *CARD_1_SPECIAL]),
                (CARD_2, "Bertil Exempel", [*_purchases(card_2), *CARD_2_SPECIAL]),
            ],
        )
    )


def _exports() -> tuple[tuple[str, str, Period, bytes], ...]:
    """Give the account, the file name, the period and the bytes of each export."""
    # Revolut cleans the names of merchants later, so the first export has an
    # older spelling. The two exports overlap in June.
    first_revolut = _revolut_export(FIRST_REVOLUT_PERIOD).replace(
        b"Coffee Bar", b"COFFEE BAR"
    )
    second_revolut = _revolut_export(SECOND_REVOLUT_PERIOD)
    return (
        ("revolut", "revolut-1.csv", FIRST_REVOLUT_PERIOD, first_revolut),
        ("revolut", "revolut-2.csv", SECOND_REVOLUT_PERIOD, second_revolut),
        ("seb-debit", "seb-debit.csv", ALL_DAYS, _debit_export()),
        ("seb-credit", "seb-credit.xlsx", ALL_DAYS, _credit_export()),
    )


def build(database: Path) -> None:
    """Make the sample database, with the commands that the owner uses.

    Args:
        database: The path of the new file. There must be no file yet.

    Raises:
        FileExistsError: There is a file at the path. It could hold real data.
        RuntimeError: A command failed.
    """
    if database.exists():
        raise FileExistsError(f"database must be a new file, got {database}")
    with tempfile.TemporaryDirectory() as folder:
        for account in ("revolut", "seb-debit", "seb-credit"):
            # The name of each account is also its type
            _run(database, "account", "add", account, "--type", account)
        for account, name, period, content in _exports():
            export = Path(folder, name)
            export.write_bytes(content)
            _run(
                database,
                *("export", "add", str(export), "--account", account),
                *("--from", str(period.first_day), "--to", str(period.last_day)),
            )
        merchants = Path(folder, "merchants.json")
        with merchants.open("wb") as file:
            JsonMerchantList().write(MERCHANT_LIST, file)
        _run(database, "merchant", "import", str(merchants))


def _run(database: Path, *argv: str) -> None:
    with redirect_stdout(io.StringIO()):
        exit_code = main(argv, database_path=database)
    if exit_code != 0:
        raise RuntimeError(f"penniless {' '.join(argv)} gave exit code {exit_code}")


def sample_app() -> FastAPI:
    """Build the web app on the file of `just sample`, on the last day of the data."""
    return web_app(database_path=DATABASE, today=lambda: TODAY)


if __name__ == "__main__":
    DATABASE.unlink(missing_ok=True)
    build(DATABASE)
