"""Tests for the web pages, through HTTP."""

import re

import pytest
from fastapi.testclient import TestClient

from penniless.main import web_app


@pytest.fixture
def client() -> TestClient:
    """Give a client of the app that the web server runs."""
    return TestClient(web_app())


def test_home_page_is_html(client: TestClient) -> None:
    """The app answers on its first page."""
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert "<h1" in response.text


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
