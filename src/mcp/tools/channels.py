"""Discovering channels and threads, and creating threads / forum posts."""
import discord

from ...discord_bot.formatters import format_channel, format_forum, format_thread
from .. import args as a
from ..registry import POSTS, CHANNEL_ID, GUILD_ID, MESSAGE_ID, WRITE, ToolContext, ToolError, tool
from ._common import attributed, channel, check_content, fetch_message, record_owner

ARCHIVE_DURATIONS = (60, 1440, 4320, 10080)


@tool(
    "list_discord_channels",
    "List channels",
    "List the servers, channels, forums and active threads you can read, with their IDs. Call this "
    "first to discover IDs. Archived threads aren't included; use list_archived_threads for those.",
    {"guild_id": {**GUILD_ID, "description": "Only list this server (optional)"}},
)
async def list_discord_channels(ctx: ToolContext, args):
    only = a.snowflake(args, "guild_id", required=False)
    guilds = []
    for g in ctx.access.guilds():
        if only and g.id != only:
            continue
        text = [c for c in g.text_channels if ctx.access.can_read(c)]
        forums = [f for f in g.forums if ctx.access.can_read(f)]
        threads = [t for t in g.threads if ctx.access.can_read(t)]
        guilds.append({
            "guild_id": str(g.id),
            "guild_name": g.name,
            "channels": [format_channel(c) for c in text],
            "forums": [format_forum(f, sum(1 for t in threads if t.parent_id == f.id)) for f in forums],
            "threads": [format_thread(t) for t in threads],
        })
    if only and not guilds:
        raise ToolError("Server not found or you're not a member")
    return {"guilds": guilds}


@tool(
    "get_channel_info",
    "Get channel details",
    "Details of a channel, forum or thread: topic, category, settings, and (for forums) active posts.",
    {"channel_id": CHANNEL_ID},
    required=["channel_id"],
)
async def get_channel_info(ctx: ToolContext, args):
    chan = channel(ctx, a.snowflake(args, "channel_id"))
    if isinstance(chan, discord.Thread):
        info = format_thread(chan)
        info.update(owner_id=str(chan.owner_id) if chan.owner_id else None, auto_archive_duration=chan.auto_archive_duration)
    elif isinstance(chan, discord.ForumChannel):
        posts = ctx.access.visible_threads(chan)
        info = format_forum(chan, len(posts))
        info["active_posts"] = [{"id": str(t.id), "name": t.name} for t in posts[:50]]
    else:
        info = format_channel(chan)
        info.update(
            slowmode_delay=chan.slowmode_delay,
            nsfw=chan.nsfw,
            active_thread_count=len(ctx.access.visible_threads(chan)),
        )
    info.update(guild_id=str(chan.guild.id), guild_name=chan.guild.name,
                created_at=chan.created_at.isoformat() if chan.created_at else None,
                you_can_send=ctx.access.can_send(chan) if not isinstance(chan, discord.ForumChannel) else None)
    return {"channel": info}


@tool(
    "list_archived_threads",
    "List archived threads",
    "List archived (inactive) public threads of a text channel, or archived posts of a forum, newest first.",
    {
        "channel_id": CHANNEL_ID,
        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Max threads (default 25)"},
    },
    required=["channel_id"],
)
async def list_archived_threads(ctx: ToolContext, args):
    chan = channel(ctx, a.snowflake(args, "channel_id"))
    if isinstance(chan, discord.Thread):
        raise ToolError("Pass the parent channel's ID, not a thread's")
    limit = a.integer(args, "limit", 25, 1, 100)
    threads = [t async for t in chan.archived_threads(limit=limit) if ctx.access.can_read(t)]
    return {"channel_id": str(chan.id), "threads": [format_thread(t) for t in threads]}


@tool(
    "create_thread",
    "Create a thread or forum post",
    "Start a thread in a text channel (from an existing message, or standalone), or create a new "
    "post in a forum channel (forum posts require `content`). You are added to private threads.",
    {
        "channel_id": {**CHANNEL_ID, "description": "Text or forum channel to create the thread in"},
        "name": {"type": "string", "minLength": 1, "maxLength": 100, "description": "Thread / post title"},
        "content": {"type": "string", "maxLength": 1900, "description": "First message (required for forum posts)"},
        "message_id": {**MESSAGE_ID, "description": "Start the thread from this message (text channels only)"},
        "private": {"type": "boolean", "description": "Create a private thread (text channels only, default false)"},
        "auto_archive_duration": {"type": "integer", "enum": list(ARCHIVE_DURATIONS),
                                  "description": "Minutes of inactivity before archiving: 60, 1440 (default), 4320, 10080"},
    },
    required=["channel_id", "name"],
    annotations=WRITE,
    rate_limit=POSTS,
)
async def create_thread(ctx: ToolContext, args):
    chan = channel(ctx, a.snowflake(args, "channel_id"))
    name = a.text(args, "name", max_length=100)
    content = a.text(args, "content", required=False, max_length=1900)
    message_id = a.snowflake(args, "message_id", required=False)
    private = a.boolean(args, "private", False)
    duration = a.integer(args, "auto_archive_duration", 1440, 60, 10080)
    if duration not in ARCHIVE_DURATIONS:
        raise ToolError(f"auto_archive_duration must be one of {ARCHIVE_DURATIONS}")
    if content:
        check_content(content)
    mentions = ctx.access.allowed_mentions(chan)

    if isinstance(chan, discord.Thread):
        raise ToolError("Threads can't contain threads; pass the parent channel's ID")

    if isinstance(chan, discord.ForumChannel):
        if not content:
            raise ToolError("Forum posts need `content` for their first message")
        if message_id or private:
            raise ToolError("message_id and private aren't supported for forum posts")
        if not (ctx.access.has(chan, "send_messages") and chan.permissions_for(chan.guild.me).send_messages):
            raise ToolError("You or the bot can't create posts in this forum")
        created = await chan.create_thread(
            name=name, content=attributed(ctx, content), auto_archive_duration=duration, allowed_mentions=mentions
        )
        thread, first_message = created.thread, created.message
        await record_owner(ctx, first_message)
        return {"thread": format_thread(thread), "first_message_id": str(first_message.id)}

    perm = "create_private_threads" if private else "create_public_threads"
    if not (ctx.access.has(chan, perm) and getattr(chan.permissions_for(chan.guild.me), perm)):
        raise ToolError(f"You or the bot lack the '{perm}' permission in this channel")

    if message_id:
        if private:
            raise ToolError("Threads started from a message are always public")
        source = await fetch_message(chan, message_id)
        thread = await source.create_thread(name=name, auto_archive_duration=duration)
    else:
        thread = await chan.create_thread(
            name=name,
            auto_archive_duration=duration,
            type=discord.ChannelType.private_thread if private else discord.ChannelType.public_thread,
        )
        member = ctx.access.member(chan.guild)
        if private and member:
            await thread.add_user(member)

    result = {"thread": format_thread(thread)}
    if content:
        first = await thread.send(attributed(ctx, content), allowed_mentions=mentions)
        await record_owner(ctx, first)
        result["first_message_id"] = str(first.id)
    return result
