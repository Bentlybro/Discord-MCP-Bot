"""
Streamable HTTP transport (stateless): POST /mcp carries JSON-RPC; no server-initiated
stream, so GET/DELETE /mcp answer 405 as the spec allows.
"""
import json
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from ..auth.bearer import authenticate
from . import tools  # noqa: F401  (registers all tools)
from .protocol import INVALID_REQUEST, PARSE_ERROR, error_response, handle_message
from .registry import ToolContext

logger = logging.getLogger(__name__)
router = APIRouter(tags=["mcp"])

MAX_BODY_BYTES = 40 * 1024 * 1024  # room for a 25 MB file upload, base64-encoded
MAX_BATCH = 10


class _TooLarge(Exception):
    pass


async def _read_body(request: Request) -> bytes:
    """Read the body with a hard cap, also for chunked requests without Content-Length."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
        raise _TooLarge
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise _TooLarge
        chunks.append(chunk)
    return b"".join(chunks)


@router.api_route("/mcp", methods=["GET", "DELETE"], include_in_schema=False)
async def mcp_no_stream():
    return Response(status_code=405, headers={"Allow": "POST"})


@router.post("/mcp")
async def mcp_endpoint(request: Request):
    user = await authenticate(request)

    try:
        payload = json.loads(await _read_body(request))
    except _TooLarge:
        return JSONResponse(error_response(None, INVALID_REQUEST, "Request too large"), status_code=413)
    except (ValueError, UnicodeDecodeError):
        return JSONResponse(error_response(None, PARSE_ERROR, "Parse error"), status_code=400)

    bot = request.app.state.discord_bot

    def ctx_factory() -> ToolContext:
        return ToolContext(client=bot.client, access=bot.access_for(int(user.discord_user_id)), user=user)

    if isinstance(payload, list):  # JSON-RPC batch (protocol versions before 2025-06-18)
        if not payload or len(payload) > MAX_BATCH:
            return JSONResponse(error_response(None, INVALID_REQUEST, "Invalid batch"), status_code=400)
        responses = [r for r in [await handle_message(m, ctx_factory) for m in payload] if r is not None]
        return JSONResponse(responses) if responses else Response(status_code=202)

    response = await handle_message(payload, ctx_factory)
    return JSONResponse(response) if response is not None else Response(status_code=202)
