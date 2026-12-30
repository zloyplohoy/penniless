"""The web pages. They are a driving adapter: they call the core."""

from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Protocol

from fastapi import APIRouter, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BeforeValidator
from starlette.datastructures import URL

from penniless.adapters.driving.web.expense_graph import (
    HEIGHT,
    WIDTH,
    expense_graph,
)
from penniless.domain import MAX_CATEGORIES, Kind, Period
from penniless.ports import (
    InvalidExportError,
    MerchantExistsError,
    RemovedAlias,
    StorageError,
    TooManyCategoriesError,
    TransactionRepository,
    UnknownCategoryError,
)
from penniless.services.ingest_service import (
    ExportAccountError,
    IngestReport,
    IngestService,
    StoredExportError,
    SuggestedPeriod,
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

_FOLDER = Path(__file__).parent

# With StrictUndefined, a wrong name in a template is an error, not an empty text.
_templates = Jinja2Templates(
    env=Environment(
        loader=FileSystemLoader(_FOLDER / "templates"),
        autoescape=True,
        undefined=StrictUndefined,
    )
)


def _relative(url: URL) -> str:
    """Give the path and the query of an address, without the server.

    A link or a redirect then works also behind a proxy.
    """
    return str(url.replace(scheme="", netloc=""))


def _month_name(month: date) -> str:
    return f"{month:%B} {month.year}"


def _expense(amount: Decimal) -> str:
    """Give an expense as the owner reads it: money out has no minus sign."""
    return f"{-amount:,.2f}"


def _kronor(amount: Decimal) -> str:
    """Give an expense in whole kronor."""
    # An integer has no -0
    return f"{round(-amount):,}"


def _tick(amount: Decimal) -> str:
    """Give an amount of the axis. Its steps have one decimal place or none."""
    return f"{amount:,.1f}".removesuffix(".0")


def _versioned(url: URL) -> str:
    """Give the path of a static file, with a text that its content makes.

    A browser can use its copy of a file for a long time without a question to the
    server. After an update, a page would then have the old stylesheet. With this
    text, a new stylesheet has a new address.
    """
    content = (_FOLDER / "static" / Path(url.path).name).read_bytes()
    return f"{url.path}?v={sha256(content).hexdigest()[:12]}"


_templates.env.filters |= {
    "relative": _relative,
    "month_name": _month_name,
    "expense": _expense,
    "kronor": _kronor,
    "tick": _tick,
    "versioned": _versioned,
}


def _first_day(month: str) -> date:
    return date.fromisoformat(f"{month}-01")


# In an address, a month is YYYY-MM. In the core, it is its first day.
_Month = Annotated[date, BeforeValidator(_first_day)]


class Services(Protocol):
    """What the pages use from the core."""

    @property
    def report_service(self) -> ReportService:
        """Makes the reports."""
        ...

    @property
    def ingest_service(self) -> IngestService:
        """Ingests and removes the exports."""
        ...

    @property
    def transaction_repository(self) -> TransactionRepository:
        """Lists the registered accounts and the exports."""
        ...

    @property
    def merchant_service(self) -> MerchantService:
        """Keeps the categories, the merchants and their aliases."""
        ...


def create_app(
    open_services: Callable[[], AbstractContextManager[Services]],
    today: Callable[[], date],
) -> FastAPI:
    """Make the web app.

    Args:
        open_services: Gives services that work inside the context, in the
            thread that entered it.
        today: Gives the date that decides which month is the current one.

    Returns:
        The app with all pages and their static files. It has no pages for API
        documentation, because it has no API, and those pages load scripts from
        other servers.
    """
    app = FastAPI(openapi_url=None)
    app.mount("/static", StaticFiles(directory=_FOLDER / "static"), name="static")
    app.include_router(_pages(open_services, today))
    return app


def _pages(
    open_services: Callable[[], AbstractContextManager[Services]],
    today: Callable[[], date],
) -> APIRouter:
    pages = APIRouter(default_response_class=HTMLResponse)

    @pages.get("/")
    def transactions(request: Request, month: _Month | None = None) -> HTMLResponse:
        date_of_today = today()
        current_month = date_of_today.replace(day=1)
        # Open the services here and not in a dependency with yield. FastAPI can
        # run a sync dependency and its route in different threads, and a SQLite
        # connection works only in the thread that opened it.
        with open_services() as services:
            report = services.report_service.month_report(
                month or current_month, date_of_today
            )
        previous_month, next_month = _neighbours(report.months, report.month)
        return _templates.TemplateResponse(
            request,
            "transactions.html",
            {
                "report": report,
                "graph": expense_graph(report) if report.months else None,
                "graph_size": (WIDTH, HEIGHT),
                "current_month": current_month,
                "previous_month": previous_month,
                "next_month": next_month,
            },
        )

    @pages.get("/exports")
    def exports(request: Request) -> HTMLResponse:
        with open_services() as services:
            return _exports_page(request, services)

    @pages.post("/exports/delete")
    def delete_export(request: Request, sha256: Annotated[str, Form()]) -> Response:
        with open_services() as services:
            try:
                services.ingest_service.remove_export(sha256)
            except UnknownExportError:
                error, status_code = "the export is not stored any more", 404
            except StoredExportError as err:
                error, status_code = str(err), 500
            except StorageError as err:
                error, status_code = str(err), 503
            else:
                return _see_other(request.url_for("exports"))
            return _exports_page(
                request,
                services,
                error=f"Failed to delete the export: {error}",
                status_code=status_code,
            )

    @pages.get("/exports/add")
    def add_export_form(request: Request) -> HTMLResponse:
        with open_services() as services:
            accounts = services.transaction_repository.list_accounts()
        return _templates.TemplateResponse(
            request,
            "add_export.html",
            {
                "accounts": accounts,
                "report": None,
                "error": None,
                "first_day": None,
                "last_day": None,
            },
        )

    @pages.post("/exports/add")
    def add_export(
        request: Request,
        export: Annotated[UploadFile, File()],
        account: Annotated[str, Form()],
        first_day: Annotated[date, Form()],
        last_day: Annotated[date, Form()],
    ) -> HTMLResponse:
        # Starlette makes an UploadFile only for a form part with a file name.
        name = export.filename or ""
        report: IngestReport | None = None
        error: Exception | None = None
        status_code = 200
        with open_services() as services:
            accounts = services.transaction_repository.list_accounts()
            try:
                period = Period(first_day, last_day)
            except ValueError as err:
                error, status_code = err, 422
            else:
                try:
                    report = services.ingest_service.ingest(
                        export.file, name, account, period
                    )
                except (
                    UnknownAccountError,
                    ExportAccountError,
                    InvalidExportError,
                ) as err:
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
                "first_day": first_day,
                "last_day": last_day,
            },
            status_code=status_code,
        )

    # The page puts each response in the form. The suggestion is only help, so a
    # failure gives empty fields and never an error page.
    @pages.post("/exports/suggest-period")
    def suggest_period(
        request: Request,
        export: Annotated[UploadFile | None, File()] = None,
        account: Annotated[str, Form()] = "",
    ) -> HTMLResponse:
        suggested: SuggestedPeriod | None = None
        if export and export.filename:
            with (
                suppress(UnknownAccountError, InvalidExportError, StorageError),
                open_services() as services,
            ):
                suggested = services.ingest_service.suggest_period(
                    export.file, export.filename, account
                )
        return _templates.TemplateResponse(
            request,
            "period_fields.html",
            {
                "first_day": suggested and suggested.period.first_day,
                "last_day": suggested and suggested.period.last_day,
                "is_guess": suggested and suggested.is_guess,
            },
        )

    @pages.get("/categories")
    def categories(request: Request) -> HTMLResponse:
        with open_services() as services:
            return _categories_page(request, services)

    @pages.post("/categories/add")
    def add_category(
        request: Request,
        name: Annotated[str, Form()],
        kind: Annotated[Kind, Form()],
    ) -> Response:
        with open_services() as services:
            try:
                services.merchant_service.add_category(name, kind)
            except InvalidInputError as err:
                error, status_code = f"Failed to add the category: {err}", 422
            except CategoryKindError as err:
                error = (
                    f"Failed to add the category: {err}. To change its kind, choose"
                    " a kind in the table and save it."
                )
                status_code = 409
            except TooManyCategoriesError as err:
                error = f"Failed to add the category: {err}. Delete one first."
                status_code = 409
            else:
                return _see_other(request.url_for("categories"))
            return _categories_page(
                request,
                services,
                error=error,
                status_code=status_code,
                entered={"name": name, "kind": kind},
            )

    @pages.post("/categories/set-kind")
    def set_category_kind(
        request: Request,
        name: Annotated[str, Form()],
        kind: Annotated[Kind, Form()],
    ) -> Response:
        with open_services() as services:
            try:
                services.merchant_service.set_category_kind(name, kind)
            except UnknownCategoryError as err:
                return _categories_page(
                    request,
                    services,
                    error=f"Failed to change the kind: {err}",
                    status_code=404,
                )
        return _see_other(request.url_for("categories"))

    @pages.post("/categories/delete")
    def delete_category(request: Request, name: Annotated[str, Form()]) -> Response:
        with open_services() as services:
            if not services.merchant_service.delete_category(name):
                return _categories_page(
                    request,
                    services,
                    error=(
                        "Failed to delete the category: no category has the name"
                        f" {name!r}"
                    ),
                    status_code=404,
                )
        return _see_other(request.url_for("categories"))

    @pages.get("/merchants")
    def merchants(request: Request) -> HTMLResponse:
        with open_services() as services:
            return _merchants_page(request, services)

    @pages.post("/merchants/add-alias")
    def add_alias_on_merchants_page(
        request: Request, name: Annotated[str, Form()], alias: Annotated[str, Form()]
    ) -> Response:
        with open_services() as services:
            try:
                moved = services.merchant_service.add_alias(name, alias)
            except InvalidInputError as err:
                return _merchants_page(
                    request,
                    services,
                    error=f"Failed to add the alias: {err}",
                    status_code=422,
                    entered={"name": name, "alias": alias},
                )
        return _see_other(_merchant_url(request, name, moved))

    # The name of a merchant is in the query and not in the path, because a name
    # can have a slash.
    @pages.get("/merchant")
    def merchant(
        request: Request,
        name: str,
        moved_from: str | None = None,
        deleted: bool = False,
    ) -> HTMLResponse:
        with open_services() as services:
            return _merchant_page(
                request, services, name, moved_from=moved_from, deleted=deleted
            )

    @pages.post("/merchant/set-category")
    def set_category(
        request: Request,
        name: Annotated[str, Form()],
        category: Annotated[str | None, Form()] = None,
    ) -> Response:
        # A browser sends an empty text for "No category", and FastAPI then gives
        # the default.
        with open_services() as services:
            try:
                services.merchant_service.set_category(name, category)
            except (UnknownMerchantError, UnknownCategoryError) as err:
                return _merchant_page(
                    request,
                    services,
                    name,
                    error=f"Failed to set the category: {err}",
                    status_code=422,
                )
        return _see_other(_merchant_url(request, name))

    @pages.post("/merchant/rename")
    def rename_merchant(
        request: Request,
        name: Annotated[str, Form()],
        new_name: Annotated[str, Form()],
    ) -> Response:
        existing = None
        with open_services() as services:
            try:
                services.merchant_service.rename_merchant(name, new_name)
            except (InvalidInputError, UnknownMerchantError) as err:
                error, status_code = f"Failed to rename the merchant: {err}", 422
            except MerchantExistsError as err:
                error, status_code = f"Failed to rename the merchant: {err}.", 409
                existing = new_name
            else:
                return _see_other(_merchant_url(request, new_name))
            return _merchant_page(
                request,
                services,
                name,
                error=error,
                status_code=status_code,
                entered={"new_name": new_name},
                existing=existing,
            )

    @pages.post("/merchant/add-alias")
    def add_alias(
        request: Request, name: Annotated[str, Form()], alias: Annotated[str, Form()]
    ) -> Response:
        with open_services() as services:
            try:
                moved = services.merchant_service.add_alias(name, alias)
            except InvalidInputError as err:
                return _merchant_page(
                    request,
                    services,
                    name,
                    error=f"Failed to add the alias: {err}",
                    status_code=422,
                    entered={"alias": alias},
                )
        return _see_other(_merchant_url(request, name, moved))

    @pages.post("/merchant/remove-alias")
    def remove_alias(
        request: Request, name: Annotated[str, Form()], alias: Annotated[str, Form()]
    ) -> Response:
        with open_services() as services:
            removed = services.merchant_service.remove_alias(alias)
            if removed is None:
                return _merchant_page(
                    request,
                    services,
                    name,
                    error=(
                        "Failed to remove the alias: no merchant has the alias"
                        f" {alias!r}"
                    ),
                    status_code=404,
                )
        if removed.merchant_deleted:
            return _see_other(request.url_for("merchants"))
        return _see_other(_merchant_url(request, name))

    @pages.post("/merchant/delete")
    def delete_merchant(request: Request, name: Annotated[str, Form()]) -> Response:
        with open_services() as services:
            if not services.merchant_service.delete_merchant(name):
                return _merchant_page(
                    request,
                    services,
                    name,
                    error=(
                        "Failed to delete the merchant: no merchant has the name"
                        f" {name!r}"
                    ),
                    status_code=404,
                )
        return _see_other(request.url_for("merchants"))

    return pages


def _merchant_url(
    request: Request, name: str, moved: RemovedAlias | None = None
) -> URL:
    url = request.url_for("merchant").include_query_params(name=name)
    if moved is None:
        return url
    return url.include_query_params(
        moved_from=moved.merchant, deleted=moved.merchant_deleted
    )


def _see_other(url: URL) -> RedirectResponse:
    # Status 303 makes the browser get the page, so that a reload does not send
    # the form again.
    return RedirectResponse(_relative(url), status_code=303)


def _exports_page(
    request: Request,
    services: Services,
    *,
    error: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return _templates.TemplateResponse(
        request,
        "exports.html",
        {"exports": services.transaction_repository.list_exports(), "error": error},
        status_code=status_code,
    )


def _categories_page(
    request: Request,
    services: Services,
    *,
    error: str | None = None,
    status_code: int = 200,
    entered: dict[str, str] | None = None,
) -> HTMLResponse:
    return _templates.TemplateResponse(
        request,
        "categories.html",
        {
            "categories": services.report_service.category_counts(),
            "kinds": tuple(Kind),
            "max_categories": MAX_CATEGORIES,
            "error": error,
            "entered": entered or {},
        },
        status_code=status_code,
    )


def _merchants_page(
    request: Request,
    services: Services,
    *,
    error: str | None = None,
    status_code: int = 200,
    entered: dict[str, str] | None = None,
) -> HTMLResponse:
    return _templates.TemplateResponse(
        request,
        "merchants.html",
        {
            "merchants": services.report_service.merchant_counts(),
            "error": error,
            "entered": entered or {},
        },
        status_code=status_code,
    )


def _merchant_page(
    request: Request,
    services: Services,
    name: str,
    *,
    error: str | None = None,
    status_code: int = 200,
    entered: dict[str, str] | None = None,
    existing: str | None = None,
    moved_from: str | None = None,
    deleted: bool = False,
) -> HTMLResponse:
    # An unknown merchant gives status 404, also after a failed change: the page
    # then has nothing to change.
    try:
        merchant = services.merchant_service.merchant(name)
    except UnknownMerchantError:
        merchant, status_code = None, 404
        error = error or f"No merchant has the name {name!r}."
    return _templates.TemplateResponse(
        request,
        "merchant.html",
        {
            "merchant": merchant,
            "categories": sorted(
                item.category for item in services.report_service.category_counts()
            ),
            "error": error,
            "entered": entered or {},
            "existing": existing,
            "moved_from": moved_from,
            "deleted": deleted,
        },
        status_code=status_code,
    )


def _neighbours(
    months: tuple[date, ...], month: date
) -> tuple[date | None, date | None]:
    """Give the month before and the month after, or None where the months end."""
    if month not in months:
        return None, None
    position = months.index(month)
    return (None, *months)[position], (*months, None)[position + 1]
