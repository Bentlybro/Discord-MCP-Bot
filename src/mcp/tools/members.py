"""Server member listings (only for servers the requesting user belongs to)."""
from ...discord_bot.formatters import format_user
from .. import args as a
from ..registry import GUILD_ID, ToolContext, tool
from ._common import guild


def _matches(member, query: str) -> bool:
    return not query or query in member.name.lower() or query in member.display_name.lower()


@tool(
    "list_guild_users",
    "List server members",
    "List members of a server with display names and roles. Filter by name with `query`. "
    "Use to find user IDs for mentions (<@id>) or DMs.",
    {
        "guild_id": GUILD_ID,
        "query": {"type": "string", "maxLength": 100, "description": "Only members whose name contains this (optional)"},
        "include_bots": {"type": "boolean", "description": "Include bots (default false)"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Max members (default 200)"},
    },
    required=["guild_id"],
)
async def list_guild_users(ctx: ToolContext, args):
    g = guild(ctx, a.snowflake(args, "guild_id"))
    query = (a.text(args, "query", required=False, allow_empty=True) or "").lower().strip()
    include_bots = a.boolean(args, "include_bots", False)
    limit = a.integer(args, "limit", 200, 1, 1000)
    if not g.chunked:
        await g.chunk(cache=True)
    members = [m for m in g.members if (include_bots or not m.bot) and _matches(m, query)]
    members.sort(key=lambda m: m.display_name.lower())
    return {
        "guild_id": str(g.id),
        "guild_name": g.name,
        "total_members": g.member_count,
        "matched": len(members),
        "users": [format_user(m, include_roles=True) for m in members[:limit]],
    }


@tool(
    "list_all_users",
    "Find a member across servers",
    "Search members across every server you share with the bot (deduplicated). Good for finding "
    "someone's ID when you don't know which server they're in.",
    {
        "query": {"type": "string", "maxLength": 100, "description": "Only members whose name contains this (optional)"},
        "include_bots": {"type": "boolean", "description": "Include bots (default false)"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Max members (default 200)"},
    },
)
async def list_all_users(ctx: ToolContext, args):
    query = (a.text(args, "query", required=False, allow_empty=True) or "").lower().strip()
    include_bots = a.boolean(args, "include_bots", False)
    limit = a.integer(args, "limit", 200, 1, 1000)
    users = {}
    for g in ctx.access.guilds():
        for m in g.members:
            if (include_bots or not m.bot) and _matches(m, query):
                entry = users.setdefault(m.id, {**format_user(m), "guilds": []})
                entry["guilds"].append(g.name)
    ordered = sorted(users.values(), key=lambda u: u["display_name"].lower())
    return {"matched": len(ordered), "users": ordered[:limit]}
