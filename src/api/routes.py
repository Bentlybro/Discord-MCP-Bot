from fastapi import HTTPException, Security, Request, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import logging
import json
from typing import Any, List, Union

from .middleware import verify_api_key, get_www_authenticate_header

logger = logging.getLogger(__name__)


def _is_notification(msg: dict) -> bool:
    """A JSON-RPC notification is a request with no `id` field."""
    return isinstance(msg, dict) and "id" not in msg


class APIRoutes:
    def __init__(self, app, discord_bot, mcp_handler):
        self.app = app
        self.discord_bot = discord_bot
        self.mcp_handler = mcp_handler
        self._setup_routes()

    def _setup_routes(self):
        @self.app.get("/", summary="Health check")
        async def root():
            return {
                "service": "Discord MCP Server",
                "status": "running",
                "bot_ready": self.discord_bot.is_ready(),
                "guilds": self.discord_bot.guild_count,
            }

        @self.app.get("/health", summary="Health check for monitoring")
        async def health_check():
            """Simple health check that doesn't require auth"""
            return {
                "status": "ok",
                "bot_ready": self.discord_bot.is_ready()
            }

        @self.app.get("/mcp", summary="MCP SSE Endpoint")
        async def mcp_sse_endpoint(
            request: Request,
            credentials: HTTPAuthorizationCredentials = Security(HTTPBearer(auto_error=False))
        ):
            """Handle MCP SSE streaming endpoint (optional GET support)"""
            if not credentials:
                raise HTTPException(
                    status_code=401,
                    detail="Authorization required",
                    headers={"WWW-Authenticate": get_www_authenticate_header()}
                )

            try:
                await verify_api_key(credentials)

                origin = request.headers.get("origin")
                if origin:
                    logger.info(f"MCP GET request from origin: {origin}")

                accept = request.headers.get("accept", "")
                if "text/event-stream" not in accept:
                    return Response(
                        content="Method Not Allowed - SSE not requested",
                        status_code=405,
                        headers={"Allow": "POST"}
                    )

                return Response(
                    content="SSE streaming not implemented - use POST for requests",
                    status_code=405,
                    headers={"Allow": "POST"}
                )
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"MCP SSE handler error: {e}", exc_info=True)
                return Response(content="Internal server error", status_code=500)

        @self.app.post("/mcp", summary="MCP Protocol Handler")
        async def mcp_handler_route(
            mcp_request: Union[dict, List[dict]],
            request: Request,
            credentials: HTTPAuthorizationCredentials = Security(HTTPBearer(auto_error=False))
        ):
            """Handle MCP protocol requests with user authentication.

            Supports both single JSON-RPC requests and batched request arrays
            (per MCP 2024-11-05 / 2025-03-26 Streamable HTTP transport).
            """
            if not credentials:
                raise HTTPException(
                    status_code=401,
                    detail="Authorization required",
                    headers={"WWW-Authenticate": get_www_authenticate_header()}
                )

            try:
                user_id = await verify_api_key(credentials)

                # Batch request — iterate, run each, return array of non-notification
                # responses. If all entries are notifications, return 202 no-body.
                if isinstance(mcp_request, list):
                    if not mcp_request:
                        return Response(
                            content=json.dumps({
                                "jsonrpc": "2.0",
                                "id": None,
                                "error": {"code": -32600, "message": "Empty batch"}
                            }),
                            status_code=400,
                            media_type="application/json"
                        )

                    responses: List[Any] = []
                    for item in mcp_request:
                        if not isinstance(item, dict):
                            continue
                        method = item.get("method", "unknown")
                        logger.info(f"MCP batch item: {method}")
                        result = await self.mcp_handler.handle_request(item, user_id)
                        if not _is_notification(item):
                            responses.append(result)

                    if not responses:
                        # Entire batch was notifications
                        return Response(status_code=202)
                    return Response(
                        content=json.dumps(responses),
                        status_code=200,
                        media_type="application/json"
                    )

                # Single request
                method = mcp_request.get('method', 'unknown')
                logger.info(f"MCP request: {method}")

                response_data = await self.mcp_handler.handle_request(mcp_request, user_id)

                # Notifications: spec says 202 Accepted with no body.
                if _is_notification(mcp_request) or method == "notifications/initialized":
                    return Response(status_code=202)

                return response_data

            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"MCP handler error: {e}", exc_info=True)
                # JSON-RPC-shaped error with a generic message. HTTP 200 because
                # JSON-RPC errors are carried in the body, not the status code.
                req_id = mcp_request.get("id") if isinstance(mcp_request, dict) else None
                error_response = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32603, "message": "Internal server error"}
                }
                return Response(
                    content=json.dumps(error_response),
                    status_code=200,
                    media_type="application/json"
                )
