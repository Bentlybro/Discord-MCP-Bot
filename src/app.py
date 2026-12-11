"""FastAPI application factory."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .auth import router as auth_router
from .config.settings import settings
from .mcp.transport import router as mcp_router
from .web import health, middleware


def create_app(discord_bot) -> FastAPI:
    app = FastAPI(
        title="Discord MCP Server",
        version="2.0.0",
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url="/redoc" if settings.enable_docs else None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    app.state.discord_bot = discord_bot

    middleware.install(app)
    app.include_router(health.router)
    app.include_router(auth_router)
    app.include_router(mcp_router)
    app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
    return app
