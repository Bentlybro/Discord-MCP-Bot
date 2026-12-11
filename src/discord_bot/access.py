"""
Access control. Every MCP request is evaluated against BOTH the bot's and the
requesting Discord user's permissions, so an agent can only see or do what
its user could already see or do in Discord, inside the configured
ALLOWED_GUILDS / ALLOWED_CHANNELS.
"""
from typing import List, Optional, Union

import discord

from ..config.settings import settings

Channel = Union[discord.TextChannel, discord.ForumChannel, discord.Thread]


def is_guild_allowed(guild: discord.Guild) -> bool:
    if settings.allowed_guilds:
        return guild.id in settings.allowed_guilds
    return settings.allow_any_guild  # fail closed unless explicitly opted in


def is_login_allowed(client: discord.Client, user_id: int) -> bool:
    """Member of an allowed guild the bot is in, holding a REQUIRED_ROLE_IDS role if any are configured."""
    for guild in client.guilds:
        if not is_guild_allowed(guild):
            continue
        member = guild.get_member(user_id)
        if member is None:
            continue
        if not settings.required_role_ids or any(r.id in settings.required_role_ids for r in member.roles):
            return True
    return False


class UserAccess:
    """Permission checks for one requesting user."""

    def __init__(self, client: discord.Client, user_id: int):
        self.client = client
        self.user_id = user_id

    # ---------------------------------------------------------------- scope

    def member(self, guild: Optional[discord.Guild]) -> Optional[discord.Member]:
        return guild.get_member(self.user_id) if guild is not None else None

    def guilds(self) -> List[discord.Guild]:
        """Allowed guilds shared by the bot and the user."""
        return [g for g in self.client.guilds if is_guild_allowed(g) and self.member(g)]

    def guild(self, guild_id: int) -> Optional[discord.Guild]:
        guild = self.client.get_guild(guild_id)
        return guild if guild and is_guild_allowed(guild) and self.member(guild) else None

    def channel(self, channel_id: int) -> Optional[Channel]:
        """The channel if it's allowed and readable by both bot and user, else None."""
        channel = self.client.get_channel(channel_id)
        return channel if self.can_read(channel) else None

    # ---------------------------------------------------------------- checks

    def _in_config(self, channel) -> bool:
        guild = getattr(channel, "guild", None)
        if guild is None or not is_guild_allowed(guild):
            return False
        if settings.allowed_channels:
            base_id = channel.parent_id if isinstance(channel, discord.Thread) else channel.id
            return base_id in settings.allowed_channels
        return True

    def can_read(self, channel) -> bool:
        if channel is None or not isinstance(channel, (discord.TextChannel, discord.ForumChannel, discord.Thread)):
            return False
        if not self._in_config(channel):
            return False
        member = self.member(channel.guild)
        if member is None:
            return False
        for perms in (channel.permissions_for(channel.guild.me), channel.permissions_for(member)):
            if not (perms.read_messages and perms.read_message_history):
                return False
        if isinstance(channel, discord.Thread) and channel.is_private():
            return self._can_see_private_thread(channel, member)
        return True

    @staticmethod
    def _can_see_private_thread(thread: discord.Thread, member: discord.Member) -> bool:
        if thread.owner_id == member.id:
            return True
        if thread.parent and thread.parent.permissions_for(member).manage_threads:
            return True
        return any(m.id == member.id for m in thread.members)

    def can_send(self, channel: Channel) -> bool:
        member = self.member(getattr(channel, "guild", None))
        if member is None:
            return False
        perm = "send_messages_in_threads" if isinstance(channel, discord.Thread) else "send_messages"
        return getattr(channel.permissions_for(channel.guild.me), perm) and getattr(channel.permissions_for(member), perm)

    def has(self, channel: Channel, permission: str) -> bool:
        """Whether the user holds `permission` in `channel`."""
        member = self.member(getattr(channel, "guild", None))
        return bool(member and getattr(channel.permissions_for(member), permission, False))

    def visible_threads(self, container) -> List[discord.Thread]:
        """Active threads of a channel/forum the user can read."""
        return [t for t in getattr(container, "threads", []) if self.can_read(t)]

    def readable_channels(self, guild: discord.Guild) -> List[Channel]:
        """Text channels plus all active threads (incl. forum posts) in `guild` the user can read."""
        channels: List[Channel] = [c for c in guild.text_channels if self.can_read(c)]
        channels += [t for t in guild.threads if self.can_read(t)]
        return channels

    def allowed_mentions(self, channel: Channel) -> discord.AllowedMentions:
        """Agents may only @everyone/@here or ping roles if their user could."""
        can_mass = self.has(channel, "mention_everyone")
        return discord.AllowedMentions(everyone=can_mass, roles=can_mass, users=True, replied_user=True)
