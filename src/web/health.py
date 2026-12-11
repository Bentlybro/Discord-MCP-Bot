"""Unauthenticated liveness endpoints (no internal details exposed)."""
from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/")
async def root(request: Request):
    return {"service": "Discord MCP Server", "mcp_endpoint": "/mcp", "bot_ready": request.app.state.discord_bot.is_ready()}


@router.get("/health")
async def health(request: Request):
    return {"status": "ok", "bot_ready": request.app.state.discord_bot.is_ready()}
