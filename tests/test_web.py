"""Tests for the web pages, through HTTP."""

import re
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from html.parser import HTMLParser
from pathlib import Path
from pkgutil import resolve_name

import pytest
import uvicorn
from cli_runner import OCTOBER
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from seb_credit_workbook import (
    CARD_1,
    CARDHOLDER_1,
    SheetRow,
    data,
    export_rows,
    xlsx,
)

import penniless.main
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.adapters.driving import web
from penniless.domain import MAX_CATEGORIES
from penniless.main import main, web_app
from penniless.ports import StorageError

FIXTURES = Path(__file__).parent / "fixtures"
REVOLUT_EXPORT = FIXTURES / "revolut-export.csv"
REVOLUT_EXPORT_OVERLAP = FIXTURES / "revolut-export-overlap.csv"
PLACEHOLDER = ("Choose an account", "", True)


@dataclass(frozen=True, slots=True)
class _Form:
    """A form of a page, as a browser would send it.

    Attributes:
        action: The address that the form sends to.
        fields: The value of each field by its name: the value of an input,
            or of the option that a list shows.
        buttons: The name of each button. It is the label for a screen reader,
            or else the text.
        confirm: The question that the browser asks before it sends the form.
    """

    action: str
    fields: dict[str, str]
    buttons: list[str]
    confirm: str | None


class _Page(HTMLParser):
    """The texts of one page, as a browser shows them.

    A list shows only the text of its selected option, or else of its first.

    Attributes:
        text: All text of the page, with one space between its words.
        column_names: The text of each column header of the table.
        rows: The values of the data attributes of each table row, then the
            text of each cell.
        title: The text on the tab of the browser.
        headings: The text of each heading.
        links: The address and the name of each link. The name is the label
            for a screen reader, or else the text.
        list_items: The text of each list item, and the class of its colour.
        alerts: The text of each element that a screen reader announces.
        fields: The label of each form field by its name, and whether the
            field is required.
        options: The text and the value of each option of a list, and whether
            it is selected.
        forms: The forms of the page.
    """

    def __init__(self, html: str) -> None:
        super().__init__()
        self.column_names: list[str] = []
        self.rows: list[tuple[str | None, ...]] = []
        self.title = ""
        self.headings: list[str] = []
        self.links: list[tuple[str | None, str]] = []
        self.list_items: list[tuple[str, str]] = []
        self._colour = ""
        self.alerts: list[str] = []
        self.fields: dict[str | None, tuple[str, bool]] = {}
        self.options: list[tuple[str, str | None, bool]] = []
        self.forms: list[_Form] = []
        self._texts: list[str] = []
        self._cell_start = 0
        self._in_body = False
        self._open: list[tuple[str, dict[str, str | None], int]] = []
        self._labels: dict[str | None, str] = {}
        self._field_ids: dict[str | None, tuple[str | None, bool]] = {}
        self._select_options: list[tuple[str, str | None, bool]] = []
        self.feed(html)
        self.close()
        self.text = self._text_from(0)
        self.fields = {
            name: (self._labels[field_id], required)
            for field_id, (name, required) in self._field_ids.items()
        }

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if (
            tag
            in ("a", "label", "option", "select", "button", "title", "h1", "h2", "li")
            or attributes.get("role") == "alert"
        ):
            self._open.append((tag, attributes, len(self._texts)))
        for name in (attributes.get("class") or "").split():
            if name.startswith("text-category-"):
                self._colour = name
        if tag in ("input", "select") and "id" in attributes:
            self._field_ids[attributes["id"]] = (
                attributes["name"],
                "required" in attributes,
            )
        if tag == "form":
            action = str(attributes["action"])
            self.forms.append(_Form(action, {}, [], attributes.get("hx-confirm")))
        elif tag == "input":
            name = str(attributes["name"])
            self.forms[-1].fields[name] = attributes.get("value") or ""
        elif tag == "select":
            self._select_options = []
        elif tag == "tbody":
            self._in_body = True
        elif tag == "tr" and self._in_body:
            self.rows.append(
                tuple(value for name, value in attrs if name.startswith("data-"))
            )
        elif tag in ("th", "td"):
            self._cell_start = len(self._texts)

    def handle_endtag(self, tag: str) -> None:
        if self._open and self._open[-1][0] == tag:
            _, attributes, start = self._open.pop()
            text = self._text_from(start)
            if attributes.get("role") == "alert":
                self.alerts.append(text)
            elif tag == "a":
                name = attributes.get("aria-label") or text
                self.links.append((attributes["href"], name))
            elif tag == "title":
                self.title = text
            elif tag in ("h1", "h2"):
                self.headings.append(text)
            elif tag == "li":
                self.list_items.append((text, self._colour))
            elif tag == "label":
                self._labels[attributes["for"]] = text
            elif tag == "button":
                self.forms[-1].buttons.append(attributes.get("aria-label") or text)
            elif tag == "option":
                selected = "selected" in attributes
                self._select_options.append((text, attributes["value"], selected))
            elif tag == "select":
                self.options += self._select_options
                shown, value, _ = next(
                    (o for o in self._select_options if o[2]), self._select_options[0]
                )
                self.forms[-1].fields[str(attributes["name"])] = str(value)
                self._texts[start:] = [f" {shown} "]
        if tag == "th":
            self.column_names.append(self._text_from(self._cell_start))
        elif tag == "td":
            self.rows[-1] += (self._text_from(self._cell_start),)

    def handle_data(self, data: str) -> None:
        self._texts.append(data)

    def _text_from(self, start: int) -> str:
        return " ".join("".join(self._texts[start:]).split())


def _form(page: _Page, button: str) -> _Form:
    """Give the one form of the page that has a button with this name."""
    (form,) = (form for form in page.forms if button in form.buttons)
    return form


def _submit(client: TestClient, page: _Page, button: str, **values: str) -> Response:
    """Send the form with the button, as a browser sends it, and follow redirects.

    Each field keeps the value of the page, unless the test gives a value.
    """
    form = _form(page, button)
    assert values.keys() <= form.fields.keys()
    return client.post(form.action, data=form.fields | values)


def _get(client: TestClient, path: str) -> _Page:
    """Give the page at the path."""
    return _Page(client.get(path).text)


@pytest.fixture
def run_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> Callable[..., str]:
    """Give a function that runs one successful command and returns its stdout.

    The commands use the database of the client.
    """

    def run(*argv: str) -> str:
        capsys.readouterr()
        assert main(list(argv), database_path=tmp_path / "penniless.sqlite") == 0
        return capsys.readouterr().out

    return run


@pytest.fixture
def set_clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    """Set the clock of the app to a day in October, and give a function to set it."""

    def set_to(now: datetime) -> None:
        monkeypatch.setattr(penniless.main, "_now", lambda: now)

    set_to(datetime(2026, 10, 15, 12, 0, tzinfo=UTC))
    return set_to


@pytest.fixture
def client(tmp_path: Path, set_clock: Callable[[datetime], None]) -> TestClient:
    """Give a client of the app that the web server runs, with an empty database.

    The current month is October 2026.
    """
    return TestClient(web_app(database_path=tmp_path / "penniless.sqlite"))


@pytest.fixture
def ingest_card_rows(
    tmp_path: Path, run_command: Callable[..., str]
) -> Callable[..., None]:
    """Give a function that ingests card rows to the new account seb-credit."""

    def ingest(*card_rows: SheetRow) -> None:
        export = tmp_path / "card.xlsx"
        export.write_bytes(xlsx(export_rows(cards=[(CARD_1, CARDHOLDER_1, card_rows)])))
        run_command("account", "add", "seb-credit", "--type", "seb-credit")
        run_command("export", "add", str(export), "--account", "seb-credit", *OCTOBER)

    return ingest


@pytest.fixture
def ledger_client(
    client: TestClient,
    run_command: Callable[..., str],
    ingest_card_rows: Callable[..., None],
) -> TestClient:
    """Give a client of an app with transactions of each kind in two months.

    The card pays the Revolut top-up, so these two are a transfer. The grocery
    store has an expense category, so its refund is an expense too. The refund
    of the museum shop has no category, so it is income.
    """
    run_command("account", "add", "revolut", "--type", "revolut")
    run_command("export", "add", str(REVOLUT_EXPORT), "--account", "revolut", *OCTOBER)
    ingest_card_rows(
        data("2026-09-30", "2026-10-01", "GROCERY STORE 12", 330, city="GOTEBORG"),
        data("2026-10-02", "2026-10-03", "GROCERY STORE 12", -24.8, city="GOTEBORG"),
        data("2026-10-05", "2026-10-06", "MUSEUM SHOP", -147.38),
        data("2026-10-07", "2026-10-08", "REVOLUT**1111*", 5000),
    )
    run_command("category", "add", "Food", "--kind", "expense")
    run_command("merchant", "add-alias", "Grocer", "GROCERY STORE 12")
    run_command("merchant", "set-category", "Grocer", "Food")
    return client


def test_home_page_shows_each_transaction_from_new_to_old(
    ledger_client: TestClient,
) -> None:
    """Each row has the facts of one transaction, and names that transaction.

    A page has only the transactions of its month.
    """
    response = ledger_client.get("/")

    page = _Page(response.text)
    september = _get(ledger_client, "/?month=2026-09")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert "8 transactions" in page.text
    assert "1 transaction" in september.text
    assert page.column_names == [
        "Date",
        "Account",
        "Description",
        "Merchant",
        "Category",
        "Kind",
        "Amount",
    ]
    card = "541256******1111"
    assert page.rows == [
        (
            *("revolut", "2026-10-12 08:02:11|Card Payment|-38|0|1"),
            *("2026-10-12", "revolut", "Transit", "Transit"),
            *("", "expense", "-38.00"),
        ),
        (
            *("revolut", "2026-10-12 17:30:45|Card Payment|-38|0|1"),
            *("2026-10-12", "revolut", "Transit", "Transit"),
            *("", "expense", "-38.00"),
        ),
        (
            *("revolut", "2026-10-11 15:15:58|Card Payment|-153.21|1.53|1"),
            *("2026-10-11", "revolut", "Software Co", "Software Co"),
            *("", "expense", "-154.74"),
        ),
        (
            *("revolut", "2026-10-07 14:54:52|Deposit|5000|0|1"),
            *("2026-10-07", "revolut", "Top-up by *1111", "Top-up by *1111"),
            *("", "transfer", "5000.00"),
        ),
        (
            "seb-credit",
            f"{card}|2026-10-07|2026-10-08|REVOLUT**1111*||SEK|0|5000|1",
            *("2026-10-07", "seb-credit", "REVOLUT**1111*", "REVOLUT**1111*"),
            *("", "transfer", "-5000.00"),
        ),
        (
            "seb-credit",
            f"{card}|2026-10-05|2026-10-06|MUSEUM SHOP||SEK|0|-147.38|1",
            *("2026-10-05", "seb-credit", "MUSEUM SHOP", "MUSEUM SHOP"),
            *("", "income", "147.38"),
        ),
        (
            "seb-credit",
            f"{card}|2026-10-02|2026-10-03|GROCERY STORE 12|GOTEBORG|SEK|0|-24.8|1",
            *("2026-10-02", "seb-credit", "GROCERY STORE 12", "Grocer"),
            *("Food", "expense", "24.80"),
        ),
        (
            *("revolut", "2026-10-01 18:48:18|Card Payment|-237|0|1"),
            *("2026-10-01", "revolut", "Pizza Place", "Pizza Place"),
            *("", "expense", "-237.00"),
        ),
    ]
    assert september.rows == [
        (
            "seb-credit",
            f"{card}|2026-09-30|2026-10-01|GROCERY STORE 12|GOTEBORG|SEK|0|330|1",
            *("2026-09-30", "seb-credit", "GROCERY STORE 12", "Grocer"),
            *("Food", "expense", "-330.00"),
        ),
    ]


def _rows_of_all_months(client: TestClient) -> list[tuple[str | None, ...]]:
    """Give the rows of the two months that have transactions, from new to old."""
    return [row for path in ("/", "/?month=2026-09") for row in _get(client, path).rows]


def test_home_page_shows_the_same_kinds_that_report_by_account_sums(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """The amounts of the pages add up to the cells of the report."""
    sums: defaultdict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    for row in _rows_of_all_months(ledger_client):
        _, _, day, account, _, _, _, kind, amount = row
        sums[str(day)[:7], str(account), str(kind)] += Decimal(str(amount))

    header, *lines = run_command("report", "by-account").splitlines()

    _, _, *kinds = header.split()
    cells = {
        (month, account, kind): Decimal(total)
        for month, account, *totals in map(str.split, lines)
        for kind, total in zip(kinds, totals, strict=True)
    }
    assert {kind for _, _, kind in sums} == {"income", "expense", "transfer"}
    assert sums == {cell: total for cell, total in cells.items() if total != 0}


def test_home_page_shows_html_in_a_description_as_text(
    client: TestClient, ingest_card_rows: Callable[..., None]
) -> None:
    """Text from a bank adds no tag and ends no attribute."""
    description = """<b>Fish</b> & "Chips" 'Co'"""
    ingest_card_rows(data("2026-10-01", "2026-10-02", description, 99))

    page = _Page(client.get("/").text)

    assert "1 transaction" in page.text
    assert "1 transactions" not in page.text
    assert page.rows == [
        (
            "seb-credit",
            f"541256******1111|2026-10-01|2026-10-02|{description}||SEK|0|99|1",
            *("2026-10-01", "seb-credit", description, description),
            *("", "expense", "-99.00"),
        )
    ]


def test_home_page_without_transactions_tells_how_to_add_them(
    client: TestClient,
) -> None:
    """An empty database gives a text in place of the table.

    The header links to each page, and the text to the page that adds an export.
    """
    response = client.get("/")

    page = _Page(response.text)
    assert response.status_code == 200
    assert "There are no transactions yet." in page.text
    assert "penniless export add" in page.text
    assert page.column_names == []
    assert page.links == [
        ("/", "Penniless"),
        ("/merchants", "Merchants"),
        ("/categories", "Categories"),
        ("/exports", "Exports"),
        ("/exports/add", "Add an export"),
        ("/exports/add", "Add an export"),
    ]


@pytest.mark.parametrize("path", ["/", "/?month=2026-09"])
def test_home_page_without_transactions_shows_no_month(
    client: TestClient, path: str
) -> None:
    """There is no month to compare, so there is no graph and no total."""
    page = _get(client, path)

    assert (page.title, page.headings) == ("Transactions · Penniless", ["Transactions"])
    assert "2026" not in page.text
    assert "SEK" not in page.text


def test_home_page_shows_the_expense_of_the_month(ledger_client: TestClient) -> None:
    """Income and transfers do not count. The refund of the grocer is in the total."""
    october = _get(ledger_client, "/")
    september = _get(ledger_client, "/?month=2026-09")

    assert october.title == "October 2026 · Penniless"
    assert october.headings == ["October 2026", "Transactions"]
    assert "442.94 SEK Total expense" in october.text
    assert september.title == "September 2026 · Penniless"
    assert september.headings == ["September 2026", "Transactions"]
    assert "330.00 SEK Total expense" in september.text


def test_a_link_to_the_current_month_shows_the_same_page_as_no_month(
    ledger_client: TestClient,
) -> None:
    """The page of a shared address is the same for each person that opens it."""
    address = "/?month=2026-10"

    assert ledger_client.get(address).text == ledger_client.get("/").text


def _links_named(page: _Page, *starts: str) -> list[tuple[str | None, str]]:
    """Give the links whose name starts with one of the texts."""
    return [link for link in page.links if link[1].startswith(starts)]


def test_home_page_links_to_the_months_next_to_it(ledger_client: TestClient) -> None:
    """There is no link past the first transaction or the current month."""
    names = ("Previous month", "Next month", "Current month")

    october = _links_named(_get(ledger_client, "/"), *names)
    september = _links_named(_get(ledger_client, "/?month=2026-09"), *names)

    assert october == [("/?month=2026-09", "Previous month, September 2026")]
    assert september == [("/", "Next month, October 2026"), ("/", "Current month")]


def test_graph_adds_up_the_expenses_of_each_day_up_to_today(
    ledger_client: TestClient,
) -> None:
    """The graph has only the selected month. The days after today have no total."""
    october = _get(ledger_client, "/").text
    september = _get(ledger_client, "/?month=2026-09").text

    assert "Up to 1 October 2026 237.00 Other 237.00" in october
    assert "Up to 2 October 2026 212.20 Food -24.80 Other 237.00" in october
    assert "Up to 15 October 2026 442.94 Food -24.80 Other 467.74" in october
    assert october.count("Up to") == 15
    assert "Up to 29 September 2026 0.00" in september
    assert "Up to 30 September 2026 330.00 Food 330.00" in september
    assert september.count("Up to") == 30


def test_legend_is_sorted_and_in_whole_kronor(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """The largest category is first, and Other is last.

    A category has the same colour in each month, also if its place changes. A
    category without expenses in the month is not in the legend.
    """
    run_command("category", "add", "Travel", "--kind", "expense")
    run_command("category", "add", "Books", "--kind", "expense")
    run_command("merchant", "set-category", "Transit", "Travel")

    october = _get(ledger_client, "/").list_items
    september = _get(ledger_client, "/?month=2026-09").list_items

    assert october == [
        ("Travel 76", "text-category-3"),
        ("Food -25", "text-category-2"),
        ("Other 392", "text-category-none"),
    ]
    assert september == [("Food 330", "text-category-2")]


def test_legend_shows_a_very_small_refund_as_zero(
    client: TestClient,
    ingest_card_rows: Callable[..., None],
    run_command: Callable[..., str],
) -> None:
    """Zero has no minus sign, and a large amount has a separator."""
    ingest_card_rows(
        data("2026-10-01", "2026-10-02", "TAILOR", -0.3),
        data("2026-10-01", "2026-10-02", "RENT", 12345.6),
    )
    run_command("category", "add", "Clothes", "--kind", "expense")
    run_command("merchant", "set-category", "TAILOR", "Clothes")

    items = _get(client, "/").list_items

    assert [text for text, _ in items] == ["Clothes 0", "Other 12,346"]


@pytest.mark.parametrize(
    "month", ["2026-13", "0000-01", "abc", "2026-1", "2026-10-01", "202610", ""]
)
def test_a_month_that_is_not_valid_gives_status_422(
    ledger_client: TestClient, month: str
) -> None:
    """A month is YYYY-MM, and nothing else."""
    assert ledger_client.get("/", params={"month": month}).status_code == 422


@pytest.mark.parametrize(
    ("month", "name"),
    [
        ("0001-01", "January 1"),
        ("2026-08", "August 2026"),
        ("2026-11", "November 2026"),
        ("9999-12", "December 9999"),
    ],
)
def test_a_month_without_neighbours_has_no_transactions(
    ledger_client: TestClient, month: str, name: str
) -> None:
    """A link goes back to the current month."""
    response = ledger_client.get("/", params={"month": month})

    page = _Page(response.text)
    assert response.status_code == 200
    assert page.headings == [name, "Transactions"]
    assert f"There are no transactions in {name}." in page.text
    assert "0.00 SEK Total expense" in page.text
    assert page.rows == []
    assert page.list_items == []
    names = ("Previous", "Next", "Current")
    assert _links_named(page, *names) == [("/", "Current month")]


@pytest.mark.parametrize(
    ("hour", "heading"), [(22, "October 2026"), (23, "November 2026")]
)
def test_the_current_month_starts_at_midnight_in_sweden(
    ledger_client: TestClient,
    set_clock: Callable[[datetime], None],
    hour: int,
    heading: str,
) -> None:
    """The dates in the exports are Swedish. The clock of the server is in UTC."""
    set_clock(datetime(2026, 10, 31, hour, 30, tzinfo=UTC))

    assert _get(ledger_client, "/").headings[0] == heading


DAYS = {"first_day": "2026-10-01", "last_day": "2026-10-31"}
NO_DAYS = {"first_day": "", "last_day": ""}
JANUARY = {"first_day": "2026-01-01", "last_day": "2026-01-31"}
REVOLUT_NAME = "account-statement_2026-01-01_2026-01-31_en-us_a1.csv"
SEB_CREDIT_NAME = "transactions-2026-01-31-to-2026-01-01.xlsx"


def _upload(
    client: TestClient,
    account: str,
    export: Path,
    name: str | None = None,
    days: dict[str, str] = DAYS,
) -> Response:
    """Send the form of the page that adds an export, as a browser sends it."""
    return client.post(
        "/exports/add",
        data={"account": account} | days,
        files={"export": (name or export.name, export.read_bytes(), "text/csv")},
    )


def _days(page: _Page) -> dict[str, str]:
    """Give the two dates that the form of the page shows."""
    (form,) = page.forms
    return {name: form.fields[name] for name in DAYS}


def _stored(run_command: Callable[..., str]) -> tuple[str, ...]:
    """Give what the commands show of the accounts, exports and transactions."""
    return tuple(
        run_command(thing, "list") for thing in ("account", "export", "transaction")
    )


def test_add_export_page_lists_exactly_the_registered_accounts(
    client: TestClient, run_command: Callable[..., str]
) -> None:
    """The owner must choose an account. Each account shows its type."""
    run_command("account", "add", "seb-credit", "--type", "seb-credit")
    run_command("account", "add", "revolut", "--type", "revolut")

    response = client.get("/exports/add")

    page = _Page(response.text)
    assert response.status_code == 200
    assert page.options == [
        PLACEHOLDER,
        ("revolut (revolut)", "revolut", False),
        ("seb-credit (seb-credit)", "seb-credit", False),
    ]
    assert page.fields == {
        "account": ("Account", True),
        "export": ("Export file", True),
        "first_day": ("From", True),
        "last_day": ("To", True),
    }
    assert _days(page) == NO_DAYS
    assert page.alerts == []


def test_add_export_page_without_accounts_tells_how_to_register_one(
    client: TestClient,
) -> None:
    """The page cannot register an account, so it shows no form."""
    page = _Page(client.get("/exports/add").text)

    assert page.fields == {}
    assert "There are no registered accounts." in page.text
    assert "penniless account add" in page.text


def test_add_export_stores_the_transactions_and_shows_what_it_did(
    client: TestClient,
    run_command: Callable[..., str],
    ingest_card_rows: Callable[..., None],
) -> None:
    """The counts are of the export. The transfer pairs are of all accounts.

    The card pays the top-up of the Revolut export, so these two are a pair.
    The same export again inserts nothing. After each export, the form is empty
    for the next one.
    """
    ingest_card_rows(data("2026-10-07", "2026-10-08", "REVOLUT**1111*", 5000))
    run_command("account", "add", "revolut", "--type", "revolut")

    first, again = (_upload(client, "revolut", REVOLUT_EXPORT) for _ in range(2))

    pages = [_Page(response.text) for response in (first, again)]
    assert [response.status_code for response in (first, again)] == [200, 200]
    assert pages[0].text.count("Inserted 5 Updated 0 Skipped 0") == 1
    assert pages[1].text.count("Inserted 0 Updated 0 Skipped 5") == 1
    for page in pages:
        assert "Ingested revolut-export.csv for the account revolut." in page.text
        assert "Period 2026-10-01 to 2026-10-31" in page.text
        assert "Total of the export 4532.26" in page.text
        assert "Transfer pairs in all accounts 1" in page.text
        assert ("/", "See the transactions") in page.links
        assert page.options[0] == PLACEHOLDER
        assert _days(page) == NO_DAYS
        assert page.alerts == []
    assert len(_Page(client.get("/").text).rows) == 6


def test_add_export_stores_the_period_of_the_form_and_not_of_the_name(
    client: TestClient, run_command: Callable[..., str]
) -> None:
    """The owner can change the dates that the page suggested."""
    run_command("account", "add", "revolut", "--type", "revolut")

    _upload(client, "revolut", REVOLUT_EXPORT, REVOLUT_NAME)

    _, line = run_command("export", "list").splitlines()
    assert line.endswith(f"  revolut  2026-10-01  2026-10-31  {REVOLUT_NAME}")


def test_add_export_with_a_reversed_period_stores_nothing_and_keeps_the_form(
    client: TestClient, run_command: Callable[..., str]
) -> None:
    """The page shows the dates again, so that the owner can correct them."""
    run_command("account", "add", "revolut", "--type", "revolut")
    before = _stored(run_command)
    reversed_days = {"first_day": "2026-10-31", "last_day": "2026-10-01"}

    response = _upload(client, "revolut", REVOLUT_EXPORT, days=reversed_days)

    page = _Page(response.text)
    assert response.status_code == 422
    assert page.alerts == [
        (
            "Failed to ingest revolut-export.csv: period must not end before it"
            " starts, got 2026-10-31 to 2026-10-01"
        )
    ]
    assert page.options[1] == ("revolut (revolut)", "revolut", True)
    assert _days(page) == reversed_days
    assert _stored(run_command) == before


def _suggest_address(client: TestClient) -> str:
    """Give the address that the page sends the form to when the file changes."""
    (address,) = re.findall(r'hx-post="([^"]+)"', client.get("/exports/add").text)
    return address


def _suggested(
    client: TestClient, address: str, account: str, name: str, content: str = ""
) -> tuple[dict[str, str], bool]:
    """Give the dates that the form gets when the owner chooses a file.

    The second value tells whether the form says that the dates are a guess.

    htmx sends the whole form, also the dates that are there already. An empty
    name is a form without a file.
    """
    parts = {"account": account, "first_day": "2025-05-05", "last_day": ""}
    body = "".join(
        f'--b\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'
        for field, value in parts.items()
    )
    # A browser sends an empty filename, which the test client leaves out
    body += (
        f'--b\r\nContent-Disposition: form-data; name="export"; filename="{name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n{content}\r\n--b--\r\n"
    )
    response = client.post(
        address,
        content=body,
        headers={"content-type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 200
    page = _Page(f'<form action="">{response.text}</form>')
    return _days(page), "This is a guess" in page.text


@pytest.mark.parametrize(
    ("account", "name", "days"),
    [
        ("revolut", REVOLUT_NAME, JANUARY),
        ("seb-credit", SEB_CREDIT_NAME, JANUARY),
        ("revolut", SEB_CREDIT_NAME, NO_DAYS),
        ("seb-debit", "kontoutdrag 20260131-0900.csv", NO_DAYS),
        ("revolut", "", NO_DAYS),
        ("savings", REVOLUT_NAME, NO_DAYS),
    ],
    ids=[
        "revolut",
        "seb-credit",
        "name-of-another-source",
        "no-period-in-the-name",
        "no-file",
        "unregistered-account",
    ],
)
def test_the_form_gets_the_period_of_the_file_name(
    client: TestClient,
    run_command: Callable[..., str],
    account: str,
    name: str,
    days: dict[str, str],
) -> None:
    """The type of the account decides how the page reads the name.

    Without a period and transactions, the fields are empty, so that no dates of
    a different file stay in the form.
    """
    for account_type in ("revolut", "seb-credit", "seb-debit"):
        run_command("account", "add", account_type, "--type", account_type)

    suggested = _suggested(client, _suggest_address(client), account, name)

    assert suggested == (days, False)


@pytest.mark.parametrize(
    ("account", "name", "export", "days"),
    [
        (
            "revolut",
            "5C1D7A20-3B4E-4F6A-9D8C-0A1B2C3D4E5F.csv",
            REVOLUT_EXPORT,
            {"first_day": "2026-10-01", "last_day": "2026-10-12"},
        ),
        (
            "seb-debit",
            "kontoutdrag 20261101-0900.csv",
            FIXTURES / "seb-debit-export.csv",
            {"first_day": "2026-10-22", "last_day": "2026-10-30"},
        ),
    ],
    ids=["revolut", "seb-debit"],
)
def test_the_form_gets_a_guess_when_the_file_name_has_no_period(
    client: TestClient,
    run_command: Callable[..., str],
    account: str,
    name: str,
    export: Path,
    days: dict[str, str],
) -> None:
    """The form tells that it is a guess, because the export can cover more days."""
    run_command("account", "add", account, "--type", account)
    content = export.read_text(encoding="utf-8")

    suggested = _suggested(client, _suggest_address(client), account, name, content)

    assert suggested == (days, True)


def test_the_form_gets_no_period_when_the_storage_fails(
    client: TestClient,
    run_command: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner can still type the dates, so the page shows no error."""
    run_command("account", "add", "revolut", "--type", "revolut")
    address = _suggest_address(client)

    def fail(_: object) -> None:
        raise StorageError("cannot read the accounts: database is locked")

    monkeypatch.setattr(SQLiteTransactionRepository, "list_accounts", fail)

    suggested = _suggested(client, address, "revolut", REVOLUT_NAME)

    assert suggested == (NO_DAYS, False)


def test_add_export_shows_html_in_a_file_name_as_text(
    client: TestClient, run_command: Callable[..., str]
) -> None:
    """A file name adds no tag and ends no attribute."""
    run_command("account", "add", "revolut", "--type", "revolut")
    name = "<b>Fish</b> & 'Chips'.csv"

    page = _Page(_upload(client, "revolut", REVOLUT_EXPORT, name).text)

    assert f"Ingested {name} for the account revolut." in page.text
    assert run_command("export", "list").count(name) == 1


@pytest.mark.parametrize(
    ("account", "export", "alert", "selected"),
    [
        pytest.param(
            "seb-debit",
            REVOLUT_EXPORT_OVERLAP,
            "seb-debit: header must have the columns",
            "seb-debit",
            id="wrong-account-type",
        ),
        pytest.param(
            "revolut-2",
            REVOLUT_EXPORT,
            "account must be 'revolut', because the same export was ingested for it",
            "revolut-2",
            id="same-export-for-another-account",
        ),
        pytest.param(
            "savings",
            REVOLUT_EXPORT_OVERLAP,
            "account must be a registered account, got 'savings'",
            "",
            id="unregistered-account",
        ),
    ],
)
def test_add_export_with_a_wrong_account_stores_nothing_and_keeps_the_choice(
    client: TestClient,
    run_command: Callable[..., str],
    account: str,
    export: Path,
    alert: str,
    selected: str,
) -> None:
    """The page tells what is wrong, and the owner can choose again.

    An account that is not registered stays unregistered, so the placeholder
    is selected. The page offers no way to register an account.
    """
    for name, account_type in (
        ("revolut", "revolut"),
        ("revolut-2", "revolut"),
        ("seb-debit", "seb-debit"),
    ):
        run_command("account", "add", name, "--type", account_type)
    run_command("export", "add", str(REVOLUT_EXPORT), "--account", "revolut", *OCTOBER)
    before = _stored(run_command)

    response = _upload(client, account, export)

    page = _Page(response.text)
    assert response.status_code == 422
    assert len(page.alerts) == 1
    assert page.alerts[0].startswith(f"Failed to ingest {export.name}: {alert}")
    assert [value for _, value, chosen in page.options if chosen] == [selected]
    assert len(page.options) == 4
    assert _days(page) == DAYS
    assert "account add" not in page.text
    assert _stored(run_command) == before


def test_add_export_with_a_stored_export_that_cannot_be_read_stores_nothing(
    client: TestClient, run_command: Callable[..., str], tmp_path: Path
) -> None:
    """A fault of the app gives status 500, and the page names the stored export."""
    run_command("account", "add", "revolut", "--type", "revolut")
    run_command("export", "add", str(REVOLUT_EXPORT), "--account", "revolut", *OCTOBER)
    _break_stored_export(tmp_path / "penniless.sqlite", "revolut-export.csv")
    before = _stored(run_command)

    response = _upload(client, "revolut", REVOLUT_EXPORT_OVERLAP)

    page = _Page(response.text)
    assert response.status_code == 500
    assert page.alerts == [
        (
            "Failed to ingest revolut-export-overlap.csv: cannot read the stored"
            " export 'revolut-export.csv': revolut: header must have the columns Type,"
            " Product, Started Date, Completed Date, Description, Amount, Fee,"
            " Currency, State, Balance"
        )
    ]
    assert page.options[1] == ("revolut (revolut)", "revolut", True)
    assert _stored(run_command) == before


def test_add_export_while_the_database_is_locked_stores_nothing(
    client: TestClient,
    run_command: Callable[..., str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner can try again later, so the status is 503."""
    run_command("account", "add", "revolut", "--type", "revolut")
    before = _stored(run_command)
    monkeypatch.setattr(sqlite3, "connect", partial(sqlite3.connect, timeout=0))
    other = sqlite3.connect(tmp_path / "penniless.sqlite", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")

    response = _upload(client, "revolut", REVOLUT_EXPORT)

    other.execute("ROLLBACK")
    other.close()
    page = _Page(response.text)
    assert response.status_code == 503
    assert page.alerts == [
        (
            "Failed to ingest revolut-export.csv: cannot change the exports:"
            " database is locked"
        )
    ]
    assert page.options[1] == ("revolut (revolut)", "revolut", True)
    assert _stored(run_command) == before


def _break_stored_export(database: Path, name: str) -> None:
    """Give the stored export bytes that no export reader can read."""
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE exports SET content = x'00' WHERE name = ?", (name,))
    connection.close()


def test_exports_page_shows_each_export(
    ledger_client: TestClient, tmp_path: Path
) -> None:
    """The order is the same as in export list. An old export has no period."""
    with sqlite3.connect(tmp_path / "penniless.sqlite") as connection:
        connection.execute(
            "UPDATE exports SET first_day = NULL, last_day = NULL"
            " WHERE name = 'card.xlsx'"
        )
    connection.close()

    response = ledger_client.get("/exports")

    page = _Page(response.text)
    ingested_at = "2026-10-15 12:00:00+00:00"
    assert response.status_code == 200
    assert page.column_names == [
        "Ingested at",
        "Account",
        "From",
        "To",
        "Name",
        "Delete",
    ]
    assert page.rows == [
        (
            *(ingested_at, "revolut", "2026-10-01", "2026-10-31"),
            *("revolut-export.csv", "Delete"),
        ),
        (ingested_at, "seb-credit", "", "", "card.xlsx", "Delete"),
    ]
    assert page.alerts == []


def test_exports_page_without_exports_tells_that_there_are_none(
    client: TestClient,
) -> None:
    """There is nothing to delete."""
    page = _get(client, "/exports")

    assert page.column_names == []
    assert page.forms == []
    assert "There are no exports yet." in page.text


def test_delete_export_deletes_the_transactions_that_only_it_gave(
    client: TestClient, run_command: Callable[..., str]
) -> None:
    """The result is the same as if the export was never ingested.

    The two exports overlap. The browser asks before it sends the form.
    """
    run_command("account", "add", "revolut", "--type", "revolut")
    _upload(client, "revolut", REVOLUT_EXPORT)
    before = _stored(run_command)
    _upload(client, "revolut", REVOLUT_EXPORT_OVERLAP)
    assert _stored(run_command) != before
    page = _get(client, "/exports")
    button = "Delete the export revolut-export-overlap.csv from revolut"

    response = _submit(client, page, button)

    assert _form(page, button).confirm == (
        "Delete the export revolut-export-overlap.csv from revolut? This deletes the"
        " stored file and the transactions that only this export gave."
    )
    assert _redirected_to(response) == "/exports"
    assert [row[4] for row in _Page(response.text).rows] == ["revolut-export.csv"]
    assert _stored(run_command) == before


def test_delete_of_a_deleted_export_tells_that_it_is_gone(
    ledger_client: TestClient,
) -> None:
    """A page that is older than the change still has the export."""
    page = _get(ledger_client, "/exports")
    button = "Delete the export card.xlsx from seb-credit"
    _submit(ledger_client, page, button)

    response = _submit(ledger_client, page, button)

    failed = _Page(response.text)
    assert response.status_code == 404
    assert failed.alerts == [
        "Failed to delete the export: the export is not stored any more"
    ]
    assert [row[4] for row in failed.rows] == ["revolut-export.csv"]


def test_delete_export_when_another_export_cannot_be_read_deletes_nothing(
    ledger_client: TestClient, run_command: Callable[..., str], tmp_path: Path
) -> None:
    """The page names the export that is bad, and the owner can delete that one."""
    _break_stored_export(tmp_path / "penniless.sqlite", "revolut-export.csv")
    before = _stored(run_command)
    page = _get(ledger_client, "/exports")

    response = _submit(
        ledger_client, page, "Delete the export card.xlsx from seb-credit"
    )

    (alert,) = _Page(response.text).alerts
    assert response.status_code == 500
    assert alert.startswith(
        "Failed to delete the export: cannot read the stored export"
        " 'revolut-export.csv': revolut: "
    )
    assert _stored(run_command) == before

    response = _submit(
        ledger_client, page, "Delete the export revolut-export.csv from revolut"
    )
    assert [row[4] for row in _Page(response.text).rows] == ["card.xlsx"]


def test_delete_export_while_the_database_is_locked_deletes_nothing(
    ledger_client: TestClient,
    run_command: Callable[..., str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner can try again later, so the status is 503."""
    before = _stored(run_command)
    page = _get(ledger_client, "/exports")
    monkeypatch.setattr(sqlite3, "connect", partial(sqlite3.connect, timeout=0))
    other = sqlite3.connect(tmp_path / "penniless.sqlite", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")

    response = _submit(
        ledger_client, page, "Delete the export card.xlsx from seb-credit"
    )

    other.execute("ROLLBACK")
    other.close()
    failed = _Page(response.text)
    assert response.status_code == 503
    assert failed.alerts == [
        "Failed to delete the export: cannot change the exports: database is locked"
    ]
    assert failed.rows == page.rows
    assert _stored(run_command) == before


def test_home_page_loads_its_files_from_the_app(client: TestClient) -> None:
    """The app has each file that the page loads, and none is from another server."""
    page = client.get("/").text

    files = re.findall(r'<(?:link|script)[^>]* (?:href|src)="([^"]+)"', page)

    assert len(files) == 2
    assert {file: client.get(file).status_code for file in files} == {
        file: 200 for file in files if file.startswith("/")
    }


def test_a_new_stylesheet_has_a_new_address(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A browser can keep the old one, so the same address could give the old one."""

    def address() -> str:
        (found,) = re.findall(
            r'<link rel="stylesheet"\s+href="([^"]+)"', client.get("/").text
        )
        return found

    monkeypatch.setattr(web, "_FOLDER", tmp_path)
    (tmp_path / "static").mkdir()
    stylesheet = tmp_path / "static" / "app.css"

    stylesheet.write_text("a{color:red}")
    first = address()
    assert address() == first
    stylesheet.write_text("a{color:blue}")
    assert address() != first


def test_stylesheet_has_the_classes_of_the_templates(client: TestClient) -> None:
    """Tailwind reads the templates when it makes the stylesheet.

    It keeps the colour of each category, also of one that no page shows now.
    """
    stylesheet = client.get("/static/app.css").text

    assert ".max-w-5xl" in stylesheet
    for colour in (*range(1, MAX_CATEGORIES + 1), "none"):
        assert f".text-category-{colour}{{" in stylesheet


@pytest.mark.usefixtures("set_clock")
def test_server_command_serves_the_database_only_on_this_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_command: Callable[..., str]
) -> None:
    """The server gets the app on the same database, on the port of the owner."""
    run_command("account", "add", "revolut", "--type", "revolut")
    run_command("export", "add", str(REVOLUT_EXPORT), "--account", "revolut", *OCTOBER)
    served: list[tuple[int, str, int]] = []

    def serve(app: FastAPI, *, host: str, port: int) -> None:
        rows = _Page(TestClient(app).get("/").text).rows
        served.append((len(rows), host, port))

    monkeypatch.setattr(uvicorn, "run", serve)

    run_command("server")
    run_command("server", "--port", "8123")

    assert served == [(5, "127.0.0.1", 8000), (5, "127.0.0.1", 8123)]


@pytest.mark.usefixtures("set_clock")
def test_server_command_can_reload_the_code(
    monkeypatch: pytest.MonkeyPatch, run_command: Callable[..., str]
) -> None:
    """The new process gets the app on the same database, and watches the package."""
    # The command changes this variable. The fixture restores it after the test
    monkeypatch.setenv("PENNILESS_DATABASE", "other.sqlite")
    run_command("account", "add", "revolut", "--type", "revolut")
    run_command("export", "add", str(REVOLUT_EXPORT), "--account", "revolut", *OCTOBER)
    served: list[tuple[int, dict[str, object]]] = []

    def serve(app: str, **options: object) -> None:
        client = TestClient(resolve_name(app)())
        served.append((len(_Page(client.get("/").text).rows), options))

    monkeypatch.setattr(uvicorn, "run", serve)

    run_command("server", "--port", "8123", "--reload")

    package = str(Path(penniless.main.__file__).parent)
    assert served == [
        (
            5,
            {
                "factory": True,
                "host": "127.0.0.1",
                "port": 8123,
                "reload": True,
                "reload_dirs": [package],
            },
        )
    ]


def _redirected_to(response: Response) -> str:
    """Give the path and query that the response redirected to with status 303."""
    assert [earlier.status_code for earlier in response.history] == [303]
    return str(response.url).removeprefix("http://testserver")


def test_categories_page_shows_each_category_with_its_counts(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """A category without merchants is shown too. Each row can change its kind."""
    run_command("category", "add", "Salary", "--kind", "income")

    response = ledger_client.get("/categories")

    page = _Page(response.text)
    assert response.status_code == 200
    assert page.column_names == [
        "Category",
        "Kind",
        "Merchants",
        "Transactions",
        "Delete",
    ]
    assert page.rows == [
        ("Food", "expense Save", "1", "2", "Delete"),
        ("Salary", "income Save", "0", "0", "Delete"),
    ]
    assert page.fields == {"name": ("Name", True), "kind": ("Kind", True)}
    assert page.alerts == []


def test_categories_page_without_categories_offers_only_to_add_one(
    client: TestClient,
) -> None:
    """The form chooses no kind for the owner."""
    page = _get(client, "/categories")

    assert page.column_names == []
    assert "There are no categories yet." in page.text
    assert _form(page, "Add category").fields == {"name": "", "kind": ""}


def test_add_category_shows_it_in_the_table(client: TestClient) -> None:
    """The text is stored as the owner wrote it, also with HTML in it."""
    name = """<b>Fish</b> & "Chips" 'Co'"""

    response = _submit(
        client, _get(client, "/categories"), "Add category", name=name, kind="income"
    )

    assert _redirected_to(response) == "/categories"
    assert _Page(response.text).rows == [(name, "income Save", "0", "0", "Delete")]


@pytest.mark.parametrize(
    ("name", "kind", "status_code", "alert"),
    [
        pytest.param(
            " Food",
            "expense",
            422,
            "Failed to add the category: category must not start or end with white"
            " space, got ' Food'",
            id="bad-name",
        ),
        pytest.param(
            "Food",
            "income",
            409,
            "Failed to add the category: the category 'Food' exists already with"
            " the kind 'expense', got 'income'. To change its kind, choose a kind in"
            " the table and save it.",
            id="different-kind",
        ),
    ],
)
def test_add_category_that_is_not_valid_changes_nothing(
    ledger_client: TestClient, name: str, kind: str, status_code: int, alert: str
) -> None:
    """The form keeps what the owner entered."""
    before = _get(ledger_client, "/categories").rows

    response = _submit(
        ledger_client,
        _get(ledger_client, "/categories"),
        "Add category",
        name=name,
        kind=kind,
    )

    page = _Page(response.text)
    assert response.status_code == status_code
    assert page.alerts == [alert]
    assert page.rows == before
    assert _form(page, "Add category").fields == {"name": name, "kind": kind}


def test_add_category_when_there_is_no_space_tells_to_delete_one(
    client: TestClient, run_command: Callable[..., str]
) -> None:
    """The form keeps what the owner entered. After a delete, there is space."""
    for number in range(15):
        run_command("category", "add", f"Category {number:02}", "--kind", "expense")
    page = _get(client, "/categories")
    assert "There can be only 15 categories." in page.text

    response = _submit(client, page, "Add category", name="Food", kind="expense")

    failed = _Page(response.text)
    assert response.status_code == 409
    assert failed.alerts == [
        "Failed to add the category: there can be only 15 categories. Delete one first."
    ]
    assert failed.rows == page.rows
    assert _form(failed, "Add category").fields == {"name": "Food", "kind": "expense"}

    _submit(client, failed, "Delete the category Category 03")
    _submit(client, failed, "Add category", name="Food", kind="expense")
    names = {row[0] for row in _get(client, "/categories").rows}
    assert len(names) == 15
    assert "Food" in names


def test_set_kind_changes_the_kind_of_each_transaction_of_the_category(
    ledger_client: TestClient,
) -> None:
    """The transactions of the merchant Grocer have the category Food."""
    response = _submit(
        ledger_client,
        _get(ledger_client, "/categories"),
        "Save the kind of Food",
        kind="income",
    )

    assert _redirected_to(response) == "/categories"
    assert _Page(response.text).rows == [("Food", "income Save", "1", "2", "Delete")]
    rows = _rows_of_all_months(ledger_client)
    assert [row[7] for row in rows if row[5] == "Grocer"] == ["income"] * 2


def test_delete_category_keeps_its_merchants_without_a_category(
    ledger_client: TestClient,
) -> None:
    """The browser asks before it sends the form."""
    page = _get(ledger_client, "/categories")

    response = _submit(ledger_client, page, "Delete the category Food")

    assert _form(page, "Delete the category Food").confirm == (
        "Delete the category Food? Its merchants stay, without a category."
    )
    assert _redirected_to(response) == "/categories"
    assert "There are no categories yet." in _Page(response.text).text
    rows = _rows_of_all_months(ledger_client)
    assert [row[6] for row in rows if row[5] == "Grocer"] == ["", ""]


@pytest.mark.parametrize(
    ("button", "values", "alert"),
    [
        pytest.param(
            "Save the kind of Food",
            {"kind": "income"},
            "Failed to change the kind: category must be the name of a category,"
            " got 'Food'",
            id="set-kind",
        ),
        pytest.param(
            "Delete the category Food",
            {},
            "Failed to delete the category: no category has the name 'Food'",
            id="delete",
        ),
    ],
)
def test_change_to_a_deleted_category_tells_that_it_is_gone(
    ledger_client: TestClient,
    run_command: Callable[..., str],
    button: str,
    values: dict[str, str],
    alert: str,
) -> None:
    """A page that is older than the change still has the category."""
    page = _get(ledger_client, "/categories")
    run_command("category", "remove", "Food")

    response = _submit(ledger_client, page, button, **values)

    assert response.status_code == 404
    assert _Page(response.text).alerts == [alert]


def _merchant_of(page: _Page) -> str:
    """Give the name of the merchant that a merchant page shows."""
    return _form(page, "Add alias").fields["name"]


def _buttons(page: _Page) -> list[str]:
    """Give the name of each button, in the order of the page."""
    return [button for form in page.forms for button in form.buttons]


def test_merchants_page_shows_each_merchant_with_a_transaction(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """Each name links to the page of its merchant.

    Bakery has an alias but no transactions, so it is hidden.
    """
    run_command("merchant", "add-alias", "Bakery", "BAKERY 1")

    response = ledger_client.get("/merchants")

    page = _Page(response.text)
    assert response.status_code == 200
    assert page.column_names == ["Merchant", "Category", "Aliases", "Transactions"]
    assert page.rows == [
        ("Grocer", "Food", "1", "2"),
        ("Transit", "", "0", "2"),
        ("MUSEUM SHOP", "", "0", "1"),
        ("Pizza Place", "", "0", "1"),
        ("REVOLUT**1111*", "", "0", "1"),
        ("Software Co", "", "0", "1"),
        ("Top-up by *1111", "", "0", "1"),
    ]
    names = [row[0] for row in page.rows]
    merchant_links = [(str(href), text) for href, text in page.links if text in names]
    assert [text for _, text in merchant_links] == names
    for href, text in merchant_links:
        assert _merchant_of(_get(ledger_client, href)) == text
    assert page.fields == {"name": ("Merchant", True), "alias": ("Description", True)}


def test_merchants_page_without_transactions_tells_that_it_has_no_merchants(
    client: TestClient,
) -> None:
    """The form can still add a merchant."""
    page = _get(client, "/merchants")

    assert page.column_names == []
    assert "No merchant has a transaction yet." in page.text
    assert _form(page, "Add alias").fields == {"name": "", "alias": ""}


def test_transactions_page_links_each_merchant_to_its_page(
    ledger_client: TestClient,
) -> None:
    """The text of the link is the merchant of the row."""
    page = _get(ledger_client, "/")

    merchants = [str(row[5]) for row in page.rows]
    links = [(str(href), text) for href, text in page.links if text in merchants]
    assert [text for _, text in links] == merchants
    for href, text in links:
        assert _merchant_of(_get(ledger_client, href)) == text


def test_merchant_page_shows_the_category_and_the_aliases(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """Case and extra spaces of the name do not matter."""
    run_command("merchant", "add-alias", "Grocer", "GROCER ONLINE")

    response = ledger_client.get("/merchant", params={"name": " grocer"})

    page = _Page(response.text)
    assert response.status_code == 200
    assert _merchant_of(page) == "Grocer"
    assert page.options == [("No category", "", False), ("Food", "Food", True)]
    assert page.fields == {
        "category": ("Category", False),
        "new_name": ("New name", True),
        "alias": ("Description", True),
    }
    assert _buttons(page) == [
        "Save category",
        "Rename",
        "Remove the alias GROCER ONLINE",
        "Remove the alias GROCERY STORE 12",
        "Add alias",
        "Delete merchant",
    ]
    assert _form(page, "Delete merchant").confirm == (
        "Delete the merchant Grocer and its aliases? Each of its descriptions"
        " becomes an automatic merchant again."
    )
    assert page.alerts == []


def test_merchant_page_of_an_automatic_merchant_cannot_delete_it(
    ledger_client: TestClient,
) -> None:
    """An automatic merchant is not stored, and has no aliases."""
    page = _get(ledger_client, "/merchant?name=museum shop")

    assert _merchant_of(page) == "MUSEUM SHOP"
    assert "No aliases." in page.text
    assert page.options == [("No category", "", True), ("Food", "Food", False)]
    assert _buttons(page) == ["Save category", "Rename", "Add alias"]


def test_merchant_page_of_an_unknown_name_offers_nothing(client: TestClient) -> None:
    """The page links to the list of merchants."""
    response = client.get("/merchant?name=Nobody")

    page = _Page(response.text)
    assert response.status_code == 404
    assert page.alerts == ["No merchant has the name 'Nobody'."]
    assert page.forms == []
    assert ("/merchants", "See the merchants") in page.links


def test_merchant_with_html_and_a_slash_in_its_name_has_a_working_page(
    client: TestClient, ingest_card_rows: Callable[..., None]
) -> None:
    """The name adds no tag, ends no attribute and stays one query value."""
    name = """A/B <b>Fish</b> & "Chips" #1?"""
    ingest_card_rows(data("2026-10-01", "2026-10-02", name, 99))
    (href,) = [h for h, text in _get(client, "/merchants").links if text == name]

    page = _get(client, str(href))
    response = _submit(client, page, "Add alias", alias="FISH AND CHIPS")

    assert _merchant_of(page) == name
    assert name in page.text
    assert _merchant_of(_Page(response.text)) == name
    assert "Remove the alias FISH AND CHIPS" in _buttons(_Page(response.text))


def test_set_category_of_an_automatic_merchant_stores_it(
    ledger_client: TestClient,
) -> None:
    """The museum shop refund then is an expense that makes the total smaller."""
    page = _get(ledger_client, "/merchant?name=MUSEUM SHOP")

    response = _submit(ledger_client, page, "Save category", category="Food")

    page = _Page(response.text)
    assert _redirected_to(response).startswith("/merchant?")
    assert _merchant_of(page) == "MUSEUM SHOP"
    assert page.options == [("No category", "", False), ("Food", "Food", True)]
    assert "Delete merchant" in _buttons(page)
    home = _get(ledger_client, "/")
    assert [row[6:8] for row in home.rows if row[5] == "MUSEUM SHOP"] == [
        ("Food", "expense")
    ]


def test_set_no_category_takes_the_category_away(ledger_client: TestClient) -> None:
    """The merchant keeps its aliases."""
    page = _get(ledger_client, "/merchant?name=Grocer")

    response = _submit(ledger_client, page, "Save category", category="")

    page = _Page(response.text)
    assert page.options == [("No category", "", True), ("Food", "Food", False)]
    assert "Remove the alias GROCERY STORE 12" in _buttons(page)


def test_add_alias_on_the_merchants_page_adds_a_merchant(
    ledger_client: TestClient,
) -> None:
    """The owner then sees the page of the new merchant."""
    page = _get(ledger_client, "/merchants")

    response = _submit(
        ledger_client, page, "Add alias", name="Museum", alias="museum shop"
    )

    page = _Page(response.text)
    assert _redirected_to(response).startswith("/merchant?")
    assert _merchant_of(page) == "Museum"
    assert "Remove the alias museum shop" in _buttons(page)
    assert "moved" not in page.text
    assert ("Museum", "", "1", "1") in _get(ledger_client, "/merchants").rows


@pytest.mark.parametrize(
    ("other_aliases", "notice", "grocer_status"),
    [
        pytest.param(
            (),
            "The alias moved from Grocer. Grocer had no other alias, so it is deleted.",
            404,
            id="last-alias",
        ),
        pytest.param(
            ("GROCER ONLINE",), "The alias moved from Grocer.", 200, id="other-alias"
        ),
    ],
)
def test_add_alias_of_a_different_merchant_moves_it(
    ledger_client: TestClient,
    run_command: Callable[..., str],
    other_aliases: tuple[str, ...],
    notice: str,
    grocer_status: int,
) -> None:
    """The page tells the owner where the alias came from."""
    for alias in other_aliases:
        run_command("merchant", "add-alias", "Grocer", alias)
    page = _get(ledger_client, "/merchant?name=MUSEUM SHOP")

    response = _submit(ledger_client, page, "Add alias", alias="grocery store 12")

    page = _Page(response.text)
    assert notice in page.text
    assert "Remove the alias grocery store 12" in _buttons(page)
    rows = _rows_of_all_months(ledger_client)
    assert [row[5] for row in rows if row[4] == "GROCERY STORE 12"] == [
        "MUSEUM SHOP"
    ] * 2
    assert ledger_client.get("/merchant?name=Grocer").status_code == grocer_status


def test_rename_merchant_shows_the_page_of_the_new_name(
    ledger_client: TestClient,
) -> None:
    """The merchant keeps its aliases and its category. The old name is gone."""
    page = _get(ledger_client, "/merchant?name=Grocer")

    response = _submit(ledger_client, page, "Rename", new_name="Groceries")

    page = _Page(response.text)
    assert _merchant_of(page) == "Groceries"
    assert page.options[1] == ("Food", "Food", True)
    assert "Remove the alias GROCERY STORE 12" in _buttons(page)
    assert ledger_client.get("/merchant?name=Grocer").status_code == 404


@pytest.mark.parametrize(
    ("new_name", "status_code", "alert"),
    [
        pytest.param(
            " Groceries",
            422,
            "Failed to rename the merchant: name must not start or end with white"
            " space, got ' Groceries'",
            id="bad-name",
        ),
        pytest.param(
            "museum",
            409,
            "Failed to rename the merchant: a different merchant has the name"
            " 'museum'. To move a description to it, add the description as an"
            " alias on its page.",
            id="stored-name",
        ),
    ],
)
def test_rename_merchant_that_fails_changes_nothing(
    ledger_client: TestClient,
    run_command: Callable[..., str],
    new_name: str,
    status_code: int,
    alert: str,
) -> None:
    """The form keeps the new name, and the page names the merchant."""
    run_command("merchant", "add-alias", "Museum", "MUSEUM SHOP")
    before = _get(ledger_client, "/merchants").rows
    page = _get(ledger_client, "/merchant?name=Grocer")

    response = _submit(ledger_client, page, "Rename", new_name=new_name)

    page = _Page(response.text)
    assert response.status_code == status_code
    assert page.alerts == [alert]
    assert _merchant_of(page) == "Grocer"
    assert _form(page, "Rename").fields["new_name"] == new_name
    assert _get(ledger_client, "/merchants").rows == before


def test_rename_to_a_stored_name_links_to_its_page(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """There the owner can add an alias, which moves a description."""
    run_command("merchant", "add-alias", "Museum", "MUSEUM SHOP")
    page = _get(ledger_client, "/merchant?name=Grocer")

    response = _submit(ledger_client, page, "Rename", new_name="Museum")

    (href,) = [h for h, text in _Page(response.text).links if text == "its page"]
    assert _merchant_of(_get(ledger_client, str(href))) == "Museum"


@pytest.mark.parametrize(
    ("page_path", "values", "alert", "entered"),
    [
        pytest.param(
            "/merchant?name=Grocer",
            {"alias": " "},
            "Failed to add the alias: alias must not be blank, got ' '",
            {"name": "Grocer", "alias": " "},
            id="merchant-page",
        ),
        pytest.param(
            "/merchants",
            {"name": " Museum", "alias": "MUSEUM SHOP"},
            "Failed to add the alias: name must not start or end with white space,"
            " got ' Museum'",
            {"name": " Museum", "alias": "MUSEUM SHOP"},
            id="merchants-page",
        ),
    ],
)
def test_add_alias_that_is_not_valid_changes_nothing(
    ledger_client: TestClient,
    page_path: str,
    values: dict[str, str],
    alert: str,
    entered: dict[str, str],
) -> None:
    """The same page shows what is wrong, and keeps what the owner entered."""
    before = _get(ledger_client, "/merchants").rows

    response = _submit(
        ledger_client, _get(ledger_client, page_path), "Add alias", **values
    )

    page = _Page(response.text)
    assert response.status_code == 422
    assert page.alerts == [alert]
    assert _form(page, "Add alias").fields == entered
    assert _get(ledger_client, "/merchants").rows == before


def test_remove_alias_keeps_a_merchant_with_other_aliases(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """The owner stays on the page of the merchant."""
    run_command("merchant", "add-alias", "Grocer", "GROCER ONLINE")
    page = _get(ledger_client, "/merchant?name=Grocer")

    response = _submit(ledger_client, page, "Remove the alias GROCER ONLINE")

    page = _Page(response.text)
    assert _merchant_of(page) == "Grocer"
    assert "Remove the alias GROCER ONLINE" not in _buttons(page)
    assert "Remove the alias GROCERY STORE 12" in _buttons(page)


@pytest.mark.parametrize(
    "button", ["Remove the alias GROCERY STORE 12", "Delete merchant"]
)
def test_remove_last_alias_or_delete_merchant_shows_the_merchants(
    ledger_client: TestClient, button: str
) -> None:
    """Each description of the merchant becomes an automatic merchant again."""
    page = _get(ledger_client, "/merchant?name=Grocer")

    response = _submit(ledger_client, page, button)

    assert _redirected_to(response) == "/merchants"
    assert ("GROCERY STORE 12", "", "0", "2") in _Page(response.text).rows
    assert ledger_client.get("/merchant?name=Grocer").status_code == 404


@pytest.mark.parametrize(
    ("button", "values", "alert"),
    [
        pytest.param(
            "Save category",
            {"category": "Food"},
            "Failed to set the category: name must be the name of a merchant, got"
            " 'Grocer'",
            id="set-category",
        ),
        pytest.param(
            "Rename",
            {"new_name": "Groceries"},
            "Failed to rename the merchant: name must be the name of a merchant,"
            " got 'Grocer'",
            id="rename",
        ),
        pytest.param(
            "Remove the alias GROCERY STORE 12",
            {},
            "Failed to remove the alias: no merchant has the alias 'GROCERY STORE 12'",
            id="remove-alias",
        ),
        pytest.param(
            "Delete merchant",
            {},
            "Failed to delete the merchant: no merchant has the name 'Grocer'",
            id="delete",
        ),
    ],
)
def test_change_to_a_deleted_merchant_tells_that_it_is_gone(
    ledger_client: TestClient,
    run_command: Callable[..., str],
    button: str,
    values: dict[str, str],
    alert: str,
) -> None:
    """A page that is older than the change still has the merchant."""
    page = _get(ledger_client, "/merchant?name=Grocer")
    run_command("merchant", "remove", "Grocer")

    response = _submit(ledger_client, page, button, **values)

    page = _Page(response.text)
    assert response.status_code == 404
    assert page.alerts == [alert]
    assert page.forms == []


def test_set_category_that_was_deleted_changes_nothing(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """The page of the merchant tells that the category is gone."""
    page = _get(ledger_client, "/merchant?name=MUSEUM SHOP")
    run_command("category", "remove", "Food")

    response = _submit(ledger_client, page, "Save category", category="Food")

    page = _Page(response.text)
    assert response.status_code == 422
    assert page.alerts == [
        (
            "Failed to set the category: category must be the name of a category,"
            " got 'Food'"
        )
    ]
    assert _buttons(page) == ["Save category", "Rename", "Add alias"]
