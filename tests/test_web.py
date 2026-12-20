"""Tests for the web pages, through HTTP."""

import re
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from seb_credit_workbook import (
    CARD_1,
    CARDHOLDER_1,
    SheetRow,
    data,
    export_rows,
    xlsx,
)

from penniless.main import main, web_app

REVOLUT_EXPORT = Path(__file__).parent / "fixtures" / "revolut-export.csv"


class _Page(HTMLParser):
    """The texts of one page, as a browser shows them.

    Attributes:
        text: All text of the page, with one space between its words.
        column_names: The text of each column header of the table.
        rows: The account and the identity key that name the transaction of
            each table row, then the text of each cell.
    """

    def __init__(self, html: str) -> None:
        super().__init__()
        self.column_names: list[str] = []
        self.rows: list[tuple[str | None, ...]] = []
        self._texts: list[str] = []
        self._cell_start = 0
        self._in_body = False
        self.feed(html)
        self.close()
        self.text = self._text_from(0)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "tbody":
            self._in_body = True
        elif tag == "tr" and self._in_body:
            self.rows.append(
                (attributes["data-account"], attributes["data-identity-key"])
            )
        elif tag in ("th", "td"):
            self._cell_start = len(self._texts)

    def handle_endtag(self, tag: str) -> None:
        if tag == "th":
            self.column_names.append(self._text_from(self._cell_start))
        elif tag == "td":
            self.rows[-1] += (self._text_from(self._cell_start),)

    def handle_data(self, data: str) -> None:
        self._texts.append(data)

    def _text_from(self, start: int) -> str:
        return " ".join("".join(self._texts[start:]).split())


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
def client(tmp_path: Path) -> TestClient:
    """Give a client of the app that the web server runs, with an empty database."""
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
        run_command("export", "add", str(export), "--account", "seb-credit")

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
    run_command("export", "add", str(REVOLUT_EXPORT), "--account", "revolut")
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
    """Each row has the facts of one transaction, and names that transaction."""
    response = ledger_client.get("/")

    page = _Page(response.text)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert "9 transactions" in page.text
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
        (
            "seb-credit",
            f"{card}|2026-09-30|2026-10-01|GROCERY STORE 12|GOTEBORG|SEK|0|330|1",
            *("2026-09-30", "seb-credit", "GROCERY STORE 12", "Grocer"),
            *("Food", "expense", "-330.00"),
        ),
    ]


def test_home_page_shows_the_same_kinds_that_report_by_account_sums(
    ledger_client: TestClient, run_command: Callable[..., str]
) -> None:
    """The amounts of the page add up to the cells of the report."""
    sums: defaultdict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    for row in _Page(ledger_client.get("/").text).rows:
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
    """An empty database gives a text in place of the table."""
    response = client.get("/")

    page = _Page(response.text)
    assert response.status_code == 200
    assert "There are no transactions yet." in page.text
    assert "penniless export add" in page.text
    assert page.column_names == []


def test_home_page_loads_its_files_from_the_app(client: TestClient) -> None:
    """The app has each file that the page loads, and none is from another server."""
    page = client.get("/").text

    files = re.findall(r'<(?:link|script)[^>]* (?:href|src)="([^"]+)"', page)

    assert len(files) == 2
    assert {file: client.get(file).status_code for file in files} == {
        file: 200 for file in files if file.startswith("/")
    }


def test_stylesheet_has_the_classes_of_the_templates(client: TestClient) -> None:
    """Tailwind reads the templates when it makes the stylesheet."""
    assert ".max-w-5xl" in client.get("/static/app.css").text


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_app_has_no_api_documentation(client: TestClient, path: str) -> None:
    """The documentation pages of FastAPI are off."""
    assert client.get(path).status_code == 404


def test_server_command_serves_the_database_only_on_this_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_command: Callable[..., str]
) -> None:
    """The server gets the app on the same database, on the port of the owner."""
    run_command("account", "add", "revolut", "--type", "revolut")
    run_command("export", "add", str(REVOLUT_EXPORT), "--account", "revolut")
    served: list[tuple[int, str, int]] = []

    def serve(app: FastAPI, *, host: str, port: int) -> None:
        rows = _Page(TestClient(app).get("/").text).rows
        served.append((len(rows), host, port))

    monkeypatch.setattr(uvicorn, "run", serve)

    run_command("server")
    run_command("server", "--port", "8123")

    assert served == [(5, "127.0.0.1", 8000), (5, "127.0.0.1", 8123)]
