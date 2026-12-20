"""The web pages. They are a driving adapter: they call the core."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Annotated, Protocol

from fastapi import APIRouter, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from penniless.ports import InvalidExportError, StorageError, TransactionRepository
from penniless.services.ingest_service import (
    ExportAccountError,
    IngestReport,
    IngestService,
    StoredExportError,
    UnknownAccountError,
)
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

    @property
    def ingest_service(self) -> IngestService:
        """Ingests the exports."""
        ...

    @property
    def transaction_repository(self) -> TransactionRepository:
        """Lists the registered accounts."""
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

    @pages.get("/exports/add")
    def add_export_form(request: Request) -> HTMLResponse:
        with open_services() as services:
            accounts = services.transaction_repository.list_accounts()
        return _templates.TemplateResponse(
            request,
            "add_export.html",
            {"accounts": accounts, "report": None, "error": None},
        )

    @pages.post("/exports/add")
    def add_export(
        request: Request,
        export: Annotated[UploadFile, File()],
        account: Annotated[str, Form()],
    ) -> HTMLResponse:
        # Starlette makes an UploadFile only for a form part with a file name.
        name = export.filename or ""
        report: IngestReport | None = None
        error: Exception | None = None
        status_code = 200
        with open_services() as services:
            accounts = services.transaction_repository.list_accounts()
            try:
                report = services.ingest_service.ingest(export.file, name, account)
            except (UnknownAccountError, ExportAccountError, InvalidExportError) as err:
                error, status_code = err, 422
            except StoredExportError as err:
                error, status_code = err, 500
            except StorageError as err:
                error, status_code = err, 503
        return _templates.TemplateResponse(
            request,
            "add_export.html",
            {
                "accounts": accounts,
                "name": name,
                "account": account,
                "report": report,
                "error": error,
            },
            status_code=status_code,
        )

    return pages
