"""Parse Discord message links."""
import re
from typing import Optional, Tuple

_MESSAGE_URL = re.compile(
    r"^https?://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/channels/(\d+|@me)/(\d+)/(\d+)/?$"
)


def parse_message_url(url: str) -> Optional[Tuple[Optional[int], int, int]]:
    """Return (guild_id or None for DMs, channel_id, message_id), or None if not a message link."""
    match = _MESSAGE_URL.match(url.strip())
    if not match:
        return None
    guild, channel, message = match.groups()
    return (None if guild == "@me" else int(guild)), int(channel), int(message)
