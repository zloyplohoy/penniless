"""The web pages. They are a driving adapter: they call the core."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from penniless.services.report_service import ReportService

_FOLDER = Path(__file__).parent

# With StrictUndefined, a wrong name in a template is an error, not an empty text.
_templates = Jinja2Templates(
    env=Environment(
        loader=FileSystemLoader(_FOLDER / "templates"),
        autoescape=True,
        undefined=StrictUndefined,
    )
)


class Services(Protocol):
    """What the pages use from the core."""

    @property
    def report_service(self) -> ReportService:
        """Makes the reports."""
        ...


def create_app(
    open_services: Callable[[], AbstractContextManager[Services]],
) -> FastAPI:
    """Make the web app.

    Args:
        open_services: Gives services that work inside the context, in the
            thread that entered it.

    Returns:
        The app with all pages and their static files. It has no pages for API
        documentation, because it has no API, and those pages load scripts from
        other servers.
    """
    app = FastAPI(openapi_url=None)
    app.mount("/static", StaticFiles(directory=_FOLDER / "static"), name="static")
    app.include_router(_pages(open_services))
    return app


def _pages(open_services: Callable[[], AbstractContextManager[Services]]) -> APIRouter:
    pages = APIRouter(default_response_class=HTMLResponse)

    @pages.get("/")
    def transactions(request: Request) -> HTMLResponse:
        # Open the services here and not in a dependency with yield. FastAPI can
        # run a sync dependency and its route in different threads, and a SQLite
        # connection works only in the thread that opened it.
        with open_services() as services:
            entries = services.report_service.entries_newest_first()
        return _templates.TemplateResponse(
            request, "transactions.html", {"entries": entries}
        )

    return pages
