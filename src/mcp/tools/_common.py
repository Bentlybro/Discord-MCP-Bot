"""Lookups and helpers shared by tool modules. All lookups enforce the requesting user's access."""
import discord

from ...database import sent_messages
from ..registry import ToolContext, ToolError

MAX_MESSAGE_LENGTH = 2000
MAX_CONTENT = 1900  # leaves room for the attribution footer

NOT_ACCESSIBLE = "Channel not found or you don't have access to it. Use list_discord_channels to get valid IDs."


def channel(ctx: ToolContext, channel_id: int):
    found = ctx.access.channel(channel_id)
    if found is None:
        raise ToolError(NOT_ACCESSIBLE)
    return found


def messageable(ctx: ToolContext, channel_id: int):
    """A readable channel that holds messages directly (not a forum)."""
    found = channel(ctx, channel_id)
    if isinstance(found, discord.ForumChannel):
        raise ToolError("That's a forum channel: it contains posts (threads), not messages. Use a post's thread ID.")
    return found


def guild(ctx: ToolContext, guild_id: int) -> discord.Guild:
    found = ctx.access.guild(guild_id)
    if found is None:
        raise ToolError("Server not found or you're not a member. Use list_discord_channels to get valid IDs.")
    return found


async def fetch_message(chan, message_id: int) -> discord.Message:
    try:
        return await chan.fetch_message(message_id)
    except discord.NotFound:
        raise ToolError(f"Message {message_id} not found in this channel")
    except discord.Forbidden:
        raise ToolError("The bot can't read that message")


def attributed(ctx: ToolContext, content: str, action: str = "Sent") -> str:
    """Append a small footer naming whose agent posted the message."""
    member = None
    for g in ctx.access.guilds():
        member = g.get_member(ctx.access.user_id)
        if member:
            break
    name = member.display_name if member else ctx.user.discord_username
    footer = f"-# {action} by {discord.utils.escape_markdown(name)}'s agent"
    return f"{content}\n\n{footer}" if content else footer


def check_content(content: str):
    if len(content) > MAX_CONTENT:
        raise ToolError(
            f"Message is {len(content)} characters; the limit is {MAX_CONTENT}. "
            "Split it into several messages or send it as a file with send_discord_file."
        )


async def record_owner(ctx: ToolContext, message: discord.Message):
    await sent_messages.record(str(message.id), str(message.channel.id), ctx.discord_user_id)
