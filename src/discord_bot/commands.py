"""
Slash commands.

  /mcp connect | status | logout     for everyone (replies are ephemeral)
  /mcp-admin users | disable | enable  server administrators only
"""
import logging

import discord
from discord import app_commands

from ..config.settings import settings
from ..database import oauth as oauth_repo
from ..database import users as user_repo
from .access import is_guild_allowed

logger = logging.getLogger(__name__)


def _connect_instructions() -> str:
    url = settings.mcp_resource_url
    return (
        f"**Claude Code**\n```bash\nclaude mcp add --transport http discord {url}\n```\n"
        "Then run `/mcp` in Claude Code and choose **Authenticate**. You'll log in with Discord.\n\n"
        f"**Claude Desktop / claude.ai:** Settings → Connectors → Add custom connector → `{url}`\n"
        f"**Other MCP clients:** add a remote (Streamable HTTP) server at `{url}`; OAuth is discovered automatically."
    )


async def _reply(interaction: discord.Interaction, text: str):
    await interaction.response.send_message(text[:2000], ephemeral=True)


mcp = app_commands.Group(name="mcp", description="Connect AI agents to this Discord server")


@mcp.command(name="connect", description="How to connect Claude Code or another MCP client")
async def connect(interaction: discord.Interaction):
    await _reply(interaction, "🔌 **Connect an AI agent**\n\n" + _connect_instructions())


@mcp.command(name="status", description="Your MCP account status")
async def status(interaction: discord.Interaction):
    user = await user_repo.get_by_discord_id(str(interaction.user.id))
    if not user:
        await _reply(interaction, "You haven't connected an agent yet.\n\n" + _connect_instructions())
        return
    last_used = user.last_used.strftime("%Y-%m-%d %H:%M UTC") if user.last_used else "never"
    await _reply(
        interaction,
        f"📊 **MCP status**\n"
        f"**Access:** {'✅ active' if user.is_active else '❌ disabled'}\n"
        f"**First login:** {user.created_at:%Y-%m-%d}\n"
        f"**Last request:** {last_used}\n"
        f"**Requests:** {user.usage_count or 0}",
    )


@mcp.command(name="logout", description="Sign out every connected agent (revokes all your tokens)")
async def logout(interaction: discord.Interaction):
    user = await user_repo.get_by_discord_id(str(interaction.user.id))
    revoked = await oauth_repo.revoke_all_for_user(user.id) if user else 0
    await _reply(interaction, f"🔒 Signed out. Revoked {revoked} active session(s). Re-authenticate from your MCP client to reconnect.")


@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
class AdminCommands(app_commands.Group):
    """Admin-only management. Hidden from non-admins by default; re-checked at runtime."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        ok = (
            interaction.guild is not None
            and is_guild_allowed(interaction.guild)
            and isinstance(member, discord.Member)
            and member.guild_permissions.administrator
        )
        if not ok:
            await _reply(interaction, "❌ Administrators only.")
        return ok

    @app_commands.command(name="users", description="List users who have connected agents")
    async def users(self, interaction: discord.Interaction):
        users = await user_repo.list_all()
        if not users:
            await _reply(interaction, "No users yet.")
            return
        lines = [
            f"{'✅' if u.is_active else '❌'} <@{u.discord_user_id}> · last {u.last_used:%Y-%m-%d} · {u.usage_count or 0} req"
            if u.last_used else
            f"{'✅' if u.is_active else '❌'} <@{u.discord_user_id}> · never used"
            for u in users[:25]
        ]
        more = f"\n*…and {len(users) - 25} more*" if len(users) > 25 else ""
        await _reply(interaction, f"👥 **{len(users)} user(s)**\n" + "\n".join(lines) + more)

    @app_commands.command(name="disable", description="Revoke a user's access and sign out their agents")
    async def disable(self, interaction: discord.Interaction, user: discord.User):
        record = await user_repo.set_active(str(user.id), False)
        if not record:
            await _reply(interaction, f"{user.mention} has never connected.")
            return
        revoked = await oauth_repo.revoke_all_for_user(record.id)
        logger.info(f"Admin {interaction.user.id} disabled user {user.id} ({revoked} tokens revoked)")
        await _reply(interaction, f"🚫 Disabled {user.mention} and revoked {revoked} session(s).")

    @app_commands.command(name="enable", description="Restore a disabled user's access")
    async def enable(self, interaction: discord.Interaction, user: discord.User):
        record = await user_repo.set_active(str(user.id), True)
        if not record:
            await _reply(interaction, f"{user.mention} has never connected.")
            return
        logger.info(f"Admin {interaction.user.id} enabled user {user.id}")
        await _reply(interaction, f"✅ Enabled {user.mention}. They can log in again.")


def register_commands(tree: app_commands.CommandTree):
    tree.add_command(mcp)
    tree.add_command(AdminCommands(name="mcp-admin", description="Manage MCP access (admins)"))

    @tree.error
    async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CheckFailure):
            return  # interaction_check already replied
        logger.error(f"Slash command error: {error}", exc_info=error)
        if not interaction.response.is_done():
            await _reply(interaction, "❌ Something went wrong. Please try again.")
