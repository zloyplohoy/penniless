"""The web pages. They are a driving adapter: they call the core."""

from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined

_FOLDER = Path(__file__).parent

# With StrictUndefined, a wrong name in a template is an error, not an empty text.
_templates = Jinja2Templates(
    env=Environment(
        loader=FileSystemLoader(_FOLDER / "templates"),
        autoescape=True,
        undefined=StrictUndefined,
    )
)

_pages = APIRouter(default_response_class=HTMLResponse)


@_pages.get("/")
def _home(request: Request) -> HTMLResponse:
    return _templates.TemplateResponse(request, "home.html")


def create_app() -> FastAPI:
    """Make the web app.

    Returns:
        The app with all pages and their static files. It has no pages for API
        documentation, because it has no API, and those pages load scripts from
        other servers.
    """
    app = FastAPI(openapi_url=None)
    app.mount("/static", StaticFiles(directory=_FOLDER / "static"), name="static")
    app.include_router(_pages)
    return app
