"""Downloading message attachments."""
import base64

from .. import args as a
from ..registry import SCANS, CHANNEL_ID, MESSAGE_ID, ToolContext, ToolError, tool
from ._common import fetch_message, messageable

MAX_BYTES = 10 * 1024 * 1024
_TEXT_TYPES = ("text/", "application/json", "application/xml", "application/yaml", "application/x-yaml",
               "application/javascript", "application/toml")


@tool(
    "download_attachment",
    "Download an attachment",
    "Download a message attachment (max 10 MB). Text files come back as text; other files as base64. "
    "Attachment indexes are listed by get_message_by_id.",
    {
        "channel_id": CHANNEL_ID,
        "message_id": MESSAGE_ID,
        "attachment_index": {"type": "integer", "minimum": 0, "maximum": 9, "description": "Which attachment (default 0)"},
    },
    required=["channel_id", "message_id"],
    rate_limit=SCANS,
)
async def download_attachment(ctx: ToolContext, args):
    chan = messageable(ctx, a.snowflake(args, "channel_id"))
    message = await fetch_message(chan, a.snowflake(args, "message_id"))
    if not message.attachments:
        raise ToolError("That message has no attachments")
    index = a.integer(args, "attachment_index", 0, 0, 9)
    if index >= len(message.attachments):
        raise ToolError(f"attachment_index {index} is out of range; the message has {len(message.attachments)}")

    attachment = message.attachments[index]
    if attachment.size > MAX_BYTES:
        raise ToolError(f"Attachment is {attachment.size:,} bytes; the limit is {MAX_BYTES:,}")
    data = await attachment.read()

    result = {"filename": attachment.filename, "content_type": attachment.content_type, "size": attachment.size}
    content_type = (attachment.content_type or "").lower()
    if content_type.startswith(_TEXT_TYPES) or not content_type:
        try:
            return {**result, "is_text": True, "content": data.decode("utf-8")}
        except UnicodeDecodeError:
            pass
    return {**result, "is_text": False, "content_base64": base64.b64encode(data).decode("ascii")}
