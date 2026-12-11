"""JSON-RPC 2.0 dispatcher for the Model Context Protocol (stateless, tools only)."""
import json
import logging
from typing import Any, Dict, Optional

from ..web.rate_limit import RateLimiter
from .registry import ToolContext, ToolError, all_tools, get_tool

logger = logging.getLogger(__name__)

SERVER_INFO = {"name": "discord-mcp-bot", "title": "Discord MCP Bot", "version": "2.0.0"}
# Newest first; we echo the client's version if we support it, else offer the newest.
SUPPORTED_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]

INSTRUCTIONS = (
    "Tools for reading and posting in the team's Discord server, acting with the permissions of the "
    "user who authenticated. Start with list_discord_channels to get channel and server IDs. For "
    "'what happened recently', call get_guild_activity_summary first, then read specific channels. "
    "Fetch small pages (10-25 messages) and paginate with before_message_id. Messages you send are "
    "attributed to the user's agent; only send when the user asked you to."
)

_tool_limiter = RateLimiter()

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603


def error_response(request_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result(request_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _tool_result(request_id: Any, payload: Any, is_error: bool = False) -> Dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)
    return _result(request_id, {"content": [{"type": "text", "text": text}], "isError": is_error})


async def handle_message(message: Any, ctx_factory) -> Optional[Dict[str, Any]]:
    """
    Handle one JSON-RPC message. Returns the response, or None for notifications.
    `ctx_factory()` builds the ToolContext lazily (only tool calls need it).
    """
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return error_response(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "Invalid JSON-RPC request")

    method = message["method"]
    is_notification = "id" not in message
    request_id = message.get("id")
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return None if is_notification else error_response(request_id, INVALID_PARAMS, "params must be an object")

    if is_notification:
        return None  # notifications/initialized, notifications/cancelled, ...: nothing to do

    if method == "initialize":
        requested = params.get("protocolVersion")
        return _result(request_id, {
            "protocolVersion": requested if requested in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        })
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": [t.definition() for t in all_tools()]})
    if method == "tools/call":
        return await _call_tool(request_id, params, ctx_factory)
    return error_response(request_id, METHOD_NOT_FOUND, f"Method not found: {method}")


async def _call_tool(request_id: Any, params: Dict[str, Any], ctx_factory) -> Dict[str, Any]:
    name = params.get("name")
    args = params.get("arguments") or {}
    if not isinstance(name, str):
        return error_response(request_id, INVALID_PARAMS, "Missing tool name")
    if not isinstance(args, dict):
        return error_response(request_id, INVALID_PARAMS, "arguments must be an object")

    tool = get_tool(name)
    if tool is None:
        return error_response(request_id, INVALID_PARAMS, f"Unknown tool: {name}")

    ctx: ToolContext = ctx_factory()
    unknown = set(args) - set(tool.input_schema["properties"])
    if unknown:
        return _tool_result(request_id, f"Unknown argument(s) for {name}: {', '.join(sorted(unknown))}", is_error=True)

    if tool.rate_limit:
        bucket, calls, seconds = tool.rate_limit
        if not _tool_limiter.allow(bucket, ctx.discord_user_id, calls, seconds):
            return _tool_result(
                request_id, f"Rate limit: at most {calls} '{bucket}' calls per {seconds}s. Wait and retry.", is_error=True
            )

    logger.info(f"Tool call: {name} by user {ctx.discord_user_id}")
    try:
        return _tool_result(request_id, await tool.handler(ctx, args))
    except ToolError as e:
        return _tool_result(request_id, str(e), is_error=True)
    except Exception as e:  # never leak internals to the client
        logger.error(f"Tool {name} failed: {e}", exc_info=True)
        return _tool_result(request_id, f"{name} failed due to an internal error", is_error=True)
