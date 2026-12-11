"""Searching messages and summarising server activity."""
import asyncio
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

import discord

from ...discord_bot.formatters import format_message
from .. import args as a
from ..registry import SCANS, CHANNEL_ID, GUILD_ID, ToolContext, tool
from ._common import channel, guild

logger = logging.getLogger(__name__)

CHANNEL_SCAN_LIMIT = 1000   # messages scanned in a single-channel search
GUILD_SCAN_LIMIT = 300      # messages scanned per channel in a server-wide search
CONCURRENCY = 5             # channels scanned in parallel (keeps within Discord rate limits)


def _last_activity(chan) -> datetime:
    """Time of the channel's latest message, from its snowflake - no API call needed."""
    return discord.utils.snowflake_time(chan.last_message_id or chan.id)


async def _scan(chan, query: str, scan_limit: int, max_hits: int, after=None):
    hits = []
    try:
        async for message in chan.history(limit=scan_limit, after=after, oldest_first=False):
            if query in message.content.lower():
                hits.append(message)
                if len(hits) >= max_hits:
                    break
    except discord.Forbidden:
        pass
    except discord.HTTPException as e:
        logger.warning(f"Search failed in channel {chan.id}: {e}")
    return hits


async def _scan_many(channels, query: str, scan_limit: int, max_hits: int):
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(chan):
        async with sem:
            return await _scan(chan, query, scan_limit, max_hits)

    results = await asyncio.gather(*(one(c) for c in channels))
    messages = [m for hits in results for m in hits]
    messages.sort(key=lambda m: m.created_at, reverse=True)
    return messages[:max_hits]


@tool(
    "search_discord_messages",
    "Search a channel",
    f"Case-insensitive text search over the most recent {CHANNEL_SCAN_LIMIT} messages of one channel or thread "
    "(for a forum: across its active posts). Newest matches first.",
    {
        "channel_id": CHANNEL_ID,
        "query": {"type": "string", "minLength": 1, "maxLength": 200, "description": "Text to look for"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Max matches (default 10)"},
    },
    required=["channel_id", "query"],
    rate_limit=SCANS,
)
async def search_discord_messages(ctx: ToolContext, args):
    chan = channel(ctx, a.snowflake(args, "channel_id"))
    query = a.text(args, "query", max_length=200).lower()
    limit = a.integer(args, "limit", 10, 1, 50)

    if isinstance(chan, discord.ForumChannel):
        posts = ctx.access.visible_threads(chan)
        messages = await _scan_many(posts, query, GUILD_SCAN_LIMIT, limit)
        return {"channel_type": "forum", "posts_searched": len(posts), "messages": [format_message(m) for m in messages]}

    messages = await _scan(chan, query, CHANNEL_SCAN_LIMIT, limit)
    return {"channel_id": str(chan.id), "channel_name": chan.name, "messages": [format_message(m) for m in messages]}


@tool(
    "search_guild_messages",
    "Search the whole server",
    f"Case-insensitive text search across every channel and active thread you can read in a server "
    f"(last {GUILD_SCAN_LIMIT} messages of each). Use when you don't know which channel has the answer. "
    "Optionally only look at the last N hours, which is much faster.",
    {
        "guild_id": GUILD_ID,
        "query": {"type": "string", "minLength": 1, "maxLength": 200, "description": "Text to look for"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Max matches (default 25)"},
        "hours": {"type": "integer", "minimum": 1, "maximum": 720, "description": "Only search messages from the last N hours"},
    },
    required=["guild_id", "query"],
    rate_limit=SCANS,
)
async def search_guild_messages(ctx: ToolContext, args):
    g = guild(ctx, a.snowflake(args, "guild_id"))
    query = a.text(args, "query", max_length=200).lower()
    limit = a.integer(args, "limit", 25, 1, 50)
    hours = a.integer(args, "hours", 0, 0, 720)

    channels = ctx.access.readable_channels(g)
    if hours:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        channels = [c for c in channels if _last_activity(c) >= cutoff]

    messages = await _scan_many(channels, query, GUILD_SCAN_LIMIT, limit)
    return {
        "guild_id": str(g.id),
        "guild_name": g.name,
        "query": query,
        "channels_searched": len(channels),
        "messages": [format_message(m) for m in messages],
    }


@tool(
    "get_guild_activity_summary",
    "Summarise server activity",
    "Lightweight overview of which channels and threads were active in the last N hours: message "
    "counts, top participants, last activity and short previews, without full message content. "
    "Call this FIRST when asked what's been happening, then read the busy channels.",
    {
        "guild_id": GUILD_ID,
        "hours": {"type": "integer", "minimum": 1, "maximum": 168, "description": "Time window in hours (default 24)"},
    },
    required=["guild_id"],
    rate_limit=SCANS,
)
async def get_guild_activity_summary(ctx: ToolContext, args):
    g = guild(ctx, a.snowflake(args, "guild_id"))
    hours = a.integer(args, "hours", 24, 1, 168)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

    readable = ctx.access.readable_channels(g)
    candidates = [c for c in readable if _last_activity(c) >= cutoff]
    sem = asyncio.Semaphore(CONCURRENCY)
    per_channel_cap = 500

    async def summarise(chan):
        async with sem:
            authors, previews, count, last = Counter(), [], 0, None
            try:
                async for m in chan.history(limit=per_channel_cap, after=cutoff, oldest_first=False):
                    count += 1
                    authors[m.author.display_name] += 1
                    last = last or m.created_at
                    if len(previews) < 3 and len(m.content) > 15:
                        previews.append(f"{m.author.display_name}: {m.content[:100]}")
            except discord.HTTPException as e:
                logger.warning(f"Activity summary failed for channel {chan.id}: {e}")
                return None
            if not count:
                return None
            entry = {
                "id": str(chan.id),
                "name": chan.name,
                "type": "thread" if isinstance(chan, discord.Thread) else "text",
                "message_count": count,
                "message_count_capped": count >= per_channel_cap,
                "top_participants": [{"name": n, "messages": c} for n, c in authors.most_common(8)],
                "participant_count": len(authors),
                "last_activity": last.isoformat() if last else None,
                "latest_previews": previews,
            }
            if isinstance(chan, discord.Thread):
                entry["parent_name"] = chan.parent.name if chan.parent else None
            elif chan.category:
                entry["category"] = chan.category.name
            return entry

    summaries = [s for s in await asyncio.gather(*(summarise(c) for c in candidates)) if s]
    summaries.sort(key=lambda s: s["message_count"], reverse=True)
    return {
        "guild_id": str(g.id),
        "guild_name": g.name,
        "time_window_hours": hours,
        "active_channels": len(summaries),
        "quiet_channels": len(readable) - len(summaries),
        "total_messages": sum(s["message_count"] for s in summaries),
        "channels": summaries,
    }
