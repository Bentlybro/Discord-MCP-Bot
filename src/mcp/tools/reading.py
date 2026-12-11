"""Reading messages: history, single messages, pins, surrounding context, reply chains."""
import discord

from ...discord_bot.formatters import format_message, format_message_full, format_thread
from ...discord_bot.urls import parse_message_url
from .. import args as a
from ..registry import CHANNEL_ID, MESSAGE_ID, ToolContext, ToolError, tool
from ._common import channel, fetch_message, messageable


@tool(
    "get_discord_messages",
    "Read channel messages",
    "Fetch recent messages from a channel or thread, newest first. Start small (10-25) and page "
    "backwards by passing the oldest returned message's ID as before_message_id. For a forum "
    "channel this lists its posts (threads) instead; read a post by passing its thread ID.",
    {
        "channel_id": CHANNEL_ID,
        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Messages to fetch (default 20, max 100)"},
        "before_message_id": {**MESSAGE_ID, "description": "Only messages older than this message ID (pagination)"},
        "after_message_id": {**MESSAGE_ID, "description": "Only messages newer than this message ID"},
    },
    required=["channel_id"],
)
async def get_discord_messages(ctx: ToolContext, args):
    chan = channel(ctx, a.snowflake(args, "channel_id"))
    limit = a.integer(args, "limit", 20, 1, 100)

    if isinstance(chan, discord.ForumChannel):
        posts = ctx.access.visible_threads(chan)
        posts.sort(key=lambda t: t.last_message_id or t.id, reverse=True)
        return {
            "channel_type": "forum",
            "note": "Forum channels contain posts (threads). Pass a post's id as channel_id to read it.",
            "posts": [format_thread(t) for t in posts[:limit]],
        }

    before = a.snowflake(args, "before_message_id", required=False)
    after = a.snowflake(args, "after_message_id", required=False)
    history = chan.history(
        limit=limit,
        before=discord.Object(before) if before else None,
        after=discord.Object(after) if after else None,
        oldest_first=False,
    )
    messages = [format_message(m) async for m in history]
    result = {"channel_id": str(chan.id), "channel_name": chan.name, "messages": messages}
    if len(messages) == limit:
        result["next_before_message_id"] = messages[-1]["id"]
    return result


@tool(
    "get_message_by_url",
    "Read a message from a link",
    "Get a message from a Discord message link (https://discord.com/channels/<server>/<channel>/<message>), "
    "with attachments, embeds and reactions.",
    {"message_url": {"type": "string", "description": "Discord message link"}},
    required=["message_url"],
)
async def get_message_by_url(ctx: ToolContext, args):
    parsed = parse_message_url(a.text(args, "message_url", max_length=300))
    if not parsed:
        raise ToolError("Not a Discord message link. Expected https://discord.com/channels/<server>/<channel>/<message>")
    _guild_id, channel_id, message_id = parsed
    chan = messageable(ctx, channel_id)
    return {"message": format_message_full(await fetch_message(chan, message_id))}


@tool(
    "get_message_by_id",
    "Read a message",
    "Get one message by channel and message ID, with attachments, embeds and reactions.",
    {"channel_id": CHANNEL_ID, "message_id": MESSAGE_ID},
    required=["channel_id", "message_id"],
)
async def get_message_by_id(ctx: ToolContext, args):
    chan = messageable(ctx, a.snowflake(args, "channel_id"))
    return {"message": format_message_full(await fetch_message(chan, a.snowflake(args, "message_id")))}


@tool(
    "get_pinned_messages",
    "Read pinned messages",
    "Get a channel's pinned messages. Pins often hold rules, links and key decisions.",
    {"channel_id": CHANNEL_ID},
    required=["channel_id"],
)
async def get_pinned_messages(ctx: ToolContext, args):
    chan = messageable(ctx, a.snowflake(args, "channel_id"))
    pinned = [m async for m in chan.pins(limit=50)]
    return {"channel_id": str(chan.id), "channel_name": chan.name, "messages": [format_message_full(m) for m in pinned]}


@tool(
    "get_message_context",
    "Read around a message",
    "Get the messages just before and after a message, in chronological order, to understand the conversation around it.",
    {
        "channel_id": CHANNEL_ID,
        "message_id": MESSAGE_ID,
        "before_count": {"type": "integer", "minimum": 0, "maximum": 50, "description": "Messages before (default 5)"},
        "after_count": {"type": "integer", "minimum": 0, "maximum": 50, "description": "Messages after (default 5)"},
    },
    required=["channel_id", "message_id"],
)
async def get_message_context(ctx: ToolContext, args):
    chan = messageable(ctx, a.snowflake(args, "channel_id"))
    target = await fetch_message(chan, a.snowflake(args, "message_id"))
    before_count = a.integer(args, "before_count", 5, 0, 50)
    after_count = a.integer(args, "after_count", 5, 0, 50)

    before = [format_message(m) async for m in chan.history(limit=before_count, before=target)] if before_count else []
    after = [format_message(m) async for m in chan.history(limit=after_count, after=target, oldest_first=True)] if after_count else []
    return {
        "channel_id": str(chan.id),
        "channel_name": chan.name,
        "before": list(reversed(before)),
        "target": format_message_full(target),
        "after": after,
    }


@tool(
    "trace_reply_chain",
    "Trace a reply chain",
    "Follow a message's reply references backwards to rebuild a back-and-forth conversation, oldest first.",
    {
        "channel_id": CHANNEL_ID,
        "message_id": {**MESSAGE_ID, "description": "Message to start from (usually the latest reply)"},
        "max_depth": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Max messages to follow (default 20)"},
    },
    required=["channel_id", "message_id"],
)
async def trace_reply_chain(ctx: ToolContext, args):
    chan = messageable(ctx, a.snowflake(args, "channel_id"))
    max_depth = a.integer(args, "max_depth", 20, 1, 50)

    chain, next_id, complete = [], a.snowflake(args, "message_id"), True
    for depth in range(max_depth):
        try:
            message = await chan.fetch_message(next_id)
        except (discord.NotFound, discord.Forbidden):
            if not chain:
                raise ToolError("Message not found")
            complete = False  # an earlier message was deleted or is elsewhere
            break
        chain.append(format_message_full(message))
        ref = message.reference
        if not ref or not ref.message_id or (ref.channel_id and ref.channel_id != chan.id):
            break
        next_id = ref.message_id
        if depth == max_depth - 1:
            complete = False

    chain.reverse()
    return {"channel_id": str(chan.id), "channel_name": chan.name, "chain": chain, "complete": complete}
