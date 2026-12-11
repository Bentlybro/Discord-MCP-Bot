"""HTML pages for the browser part of the OAuth flow."""
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory=str(Path(__file__).parent.parent / "templates"))


def error_page(request: Request, title: str, message: str, status: int = 400):
    return templates.TemplateResponse(request, "error.html", {"title": title, "message": message}, status_code=status)


def consent_page(request: Request, **context):
    return templates.TemplateResponse(request, "consent.html", context)
