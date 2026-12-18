"""Build exports of the SEB credit XLSX in memory, for the tests.

An export is a list of sheet rows, and a sheet row is a list of cell values
from column A. SEB writes "" in the empty cells of a row. All values are made
up. The builder calculates the totals, so a test changes only the rows that
it is about.
"""

import io
from collections.abc import Sequence
from datetime import datetime, time

from openpyxl import Workbook

type Cell = str | int | float | datetime | time | None
type SheetRow = list[Cell]

HEADER: SheetRow = [
    "Datum",
    "Bokfört",
    "Specifikation",
    "Ort",
    "Valuta",
    "Utl. belopp",
    "Belopp",
    None,
]
BLANK: SheetRow = [""] * 8

_ENGLISH = {
    "Transaktioner": "Transactions",
    "Transaktionsexport": "Transactions Export",
    "Totalt övriga händelser": "Total other events",
    "Köp/uttag": "Purchases/withdrawals",
    "Summa köp/uttag": "Total purchases/withdrawal",
    "Totalt belopp": "Total sum",
    "Datum": "Date",
    "Bokfört": "Posted",
    "Specifikation": "Specification",
    "Ort": "City",
    "Valuta": "Currency",
    "Utl. belopp": "Foreign amount",
    "Belopp": "Amount",
}


def data(
    day: str,
    posted: str,
    specification: str,
    belopp: float,
    *,
    city: str = "",
    currency: str = "SEK",
    foreign: float = 0,
) -> SheetRow:
    """Make a data row. The dates are YYYY-MM-DD, and SEB writes them as dates."""
    return [
        datetime.fromisoformat(day),
        datetime.fromisoformat(posted),
        specification,
        city,
        currency,
        foreign,
        belopp,
        None,
    ]


def note(text: str) -> SheetRow:
    """Make a note row with the exchange rate. SEB puts it below a data row."""
    return [text, "", "", "", "", "", "", ""]


def label(text: str, total: float | str = "", *, column: int = 0) -> SheetRow:
    """Make a row with a label in a column, and a total in G or no total."""
    cells: SheetRow = [""] * 8
    cells[column] = text
    cells[6] = total
    return cells


def _belopp_sum(rows: Sequence[SheetRow]) -> float:
    # A data row has a date in A and a number in G. A note row has text in A.
    total = 0.0
    for row in rows:
        belopp = row[6]
        if isinstance(row[0], datetime) and isinstance(belopp, int | float):
            total += belopp
    return round(total, 2)


def export_rows(
    other_events: Sequence[SheetRow] = (),
    cards: Sequence[tuple[str, str, Sequence[SheetRow]]] = (),
) -> list[SheetRow]:
    """Make the rows of an export with correct totals.

    Args:
        other_events: The data rows and note rows of the account section.
        cards: The masked card number, the cardholder, and the data rows and
            note rows of each card section.

    Returns:
        The rows of the sheet, from row 1.
    """
    card_totals = [_belopp_sum(card_rows) for _, _, card_rows in cards]
    purchase_sum = round(sum(card_totals), 2)
    rows = [
        label("Transaktionsexport", "2026-11-22 10:15"),
        BLANK,
        label("Totalt övriga händelser"),
        HEADER,
        *other_events,
        label("Summa köp/uttag", purchase_sum, column=2),
        label("Totalt belopp", round(_belopp_sum(other_events) + purchase_sum, 2)),
        BLANK,
    ]
    for (card_number, cardholder, card_rows), card_total in zip(
        cards, card_totals, strict=True
    ):
        rows += [
            [card_number, cardholder, "", "", "", "", "", ""],
            label("Köp/uttag"),
            HEADER,
            *card_rows,
            label("Totalt belopp", card_total),
            BLANK,
        ]
    return rows


def in_english(rows: Sequence[SheetRow]) -> list[SheetRow]:
    """Give the rows with the labels that SEB writes on its English web page."""
    return [
        [_ENGLISH.get(cell, cell) if isinstance(cell, str) else cell for cell in row]
        for row in rows
    ]


def xlsx(rows: Sequence[SheetRow], *, sheet_name: str = "Transaktioner") -> bytes:
    """Write the rows to the first sheet of a new workbook, and give its bytes."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    for row in rows:
        sheet.append(row)
    content = io.BytesIO()
    workbook.save(content)
    return content.getvalue()


CARD_1 = "541256******1111"
CARD_2 = "541256******2222"
CARDHOLDER_1 = "Anna Exempel"
CARD_1_ROWS = [
    data("2026-10-01", "2026-10-02", "GROCERY STORE 12", 330, city="GOTEBORG"),
    data("2026-10-02", "2026-10-03", "GROCERY STORE 12", -24.8, city="GOTEBORG"),
    data(
        "2026-10-05",
        "2026-10-06",
        "MUSEUM SHOP",
        147.38,
        city="AMSTERDAM",
        currency="EUR",
        foreign=12.5,
    ),
    note("Valutakurs: 11.790400 Valutapåslag ingår med 1,65\u00a0%"),
    data("2026-10-07", "2026-10-08", "UBER   *TRIP", 89),
    data("2026-10-07", "2026-10-08", "UBER   *TRIP", 89),
]
FIXTURE_ROWS = export_rows(
    other_events=[
        data("2026-10-22", "2026-10-22", "INBETALNING", -12000),
        data("2026-10-25", "2026-10-26", "ÅRSAVGIFT", 250),
    ],
    cards=[
        (CARD_1, CARDHOLDER_1, CARD_1_ROWS),
        (
            CARD_2,
            "Bertil Exempel",
            [
                data(
                    "2026-10-03",
                    "2026-10-04",
                    "HOTEL BOOKING",
                    5595.030000000001,
                    city="AMSTERDAM",
                ),
                data("2026-10-09", "2026-10-10", "PHARMACY", 67.23, city="X"),
            ],
        ),
    ],
)
"""A Swedish export with a payment and a fee, and two card sections.

The first card has a refund, a purchase in EUR with a note row, and two
equal rows. The second card has a Belopp with a float error.
"""
