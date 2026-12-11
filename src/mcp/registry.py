"""
Tool registry. Each tool lives next to its implementation in `mcp/tools/<area>.py`
and registers itself with the `@tool(...)` decorator.
"""
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple

from ..database.models import User
from ..discord_bot.access import UserAccess


class ToolError(Exception):
    """A problem the agent can fix or should know about. Returned as an isError tool result."""


@dataclass
class ToolContext:
    """Everything a tool handler needs for one call."""
    client: Any            # discord.Client
    access: UserAccess     # permissions of the requesting user
    user: User             # requesting user's account

    @property
    def discord_user_id(self) -> str:
        return self.user.discord_user_id


Handler = Callable[[ToolContext, Dict[str, Any]], Awaitable[Any]]

READ = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}
DESTRUCTIVE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True}


@dataclass
class Tool:
    name: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    annotations: Dict[str, Any]
    handler: Handler
    rate_limit: Optional[Tuple[str, int, int]] = None  # (bucket, calls, per seconds), per user

    def definition(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {"title": self.title, **self.annotations},
        }


_TOOLS: Dict[str, Tool] = {}


def tool(
    name: str,
    title: str,
    description: str,
    properties: Optional[Dict[str, Any]] = None,
    required: Iterable[str] = (),
    annotations: Dict[str, Any] = READ,
    rate_limit: Optional[Tuple[str, int, int]] = None,
):
    """
    Register an async handler `(ctx, args) -> result` as an MCP tool.
    `rate_limit=(bucket, calls, seconds)` throttles each user; tools may share a bucket.
    """
    def decorator(handler: Handler) -> Handler:
        if name in _TOOLS:
            raise RuntimeError(f"Duplicate tool name: {name}")
        schema: Dict[str, Any] = {"type": "object", "properties": properties or {}, "additionalProperties": False}
        if required:
            schema["required"] = list(required)
        _TOOLS[name] = Tool(name, title, description, schema, annotations, handler, rate_limit)
        return handler
    return decorator


def get_tool(name: str) -> Optional[Tool]:
    return _TOOLS.get(name)


def all_tools() -> List[Tool]:
    return list(_TOOLS.values())


# Shared per-user limits: keep one agent (or a prompt-injected one) from
# spamming the server or burning the bot's Discord rate limits for everyone.
POSTS = ("posts", 30, 60)
DMS = ("dms", 10, 3600)
SCANS = ("scans", 10, 60)


# Common JSON-schema fragments
def snowflake_prop(description: str) -> Dict[str, Any]:
    return {"type": "string", "pattern": r"^\d{15,21}$", "description": description}


CHANNEL_ID = snowflake_prop("Channel or thread ID (from list_discord_channels)")
GUILD_ID = snowflake_prop("Server (guild) ID (from list_discord_channels)")
MESSAGE_ID = snowflake_prop("Message ID")
