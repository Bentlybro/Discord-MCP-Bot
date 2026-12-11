"""Argument parsing for tool handlers. Raises ToolError with a message the agent can act on."""
import re
from typing import Any, Dict, Optional

from .registry import ToolError

_SNOWFLAKE = re.compile(r"^\d{15,21}$")


def snowflake(args: Dict[str, Any], key: str, required: bool = True) -> Optional[int]:
    value = args.get(key)
    if value is None or value == "":
        if required:
            raise ToolError(f"Missing required parameter '{key}'")
        return None
    text = str(value).strip()
    if not _SNOWFLAKE.match(text):
        raise ToolError(f"'{key}' must be a Discord ID (15-21 digits), got {value!r}")
    return int(text)


def integer(args: Dict[str, Any], key: str, default: int, minimum: int, maximum: int) -> int:
    """Optional integer, clamped into [minimum, maximum]."""
    value = args.get(key)
    if value is None:
        return default
    if isinstance(value, bool):
        raise ToolError(f"'{key}' must be an integer")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ToolError(f"'{key}' must be an integer, got {value!r}")
    return max(minimum, min(maximum, number))


def text(args: Dict[str, Any], key: str, required: bool = True, max_length: Optional[int] = None,
         allow_empty: bool = False) -> Optional[str]:
    value = args.get(key)
    if value is None:
        if required:
            raise ToolError(f"Missing required parameter '{key}'")
        return None
    if not isinstance(value, str):
        raise ToolError(f"'{key}' must be a string")
    if not allow_empty and not value.strip():
        raise ToolError(f"'{key}' must not be empty")
    if max_length is not None and len(value) > max_length:
        raise ToolError(f"'{key}' is {len(value)} characters; the maximum is {max_length}")
    return value


def boolean(args: Dict[str, Any], key: str, default: bool = False) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ToolError(f"'{key}' must be true or false")
    return value
