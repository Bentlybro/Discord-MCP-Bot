"""Discord gateway client: intents, lifecycle and slash-command registration."""
import logging

import discord
from discord.ext import commands

from ..config.settings import settings
from .access import UserAccess, is_login_allowed
from .commands import register_commands

logger = logging.getLogger(__name__)


class DiscordBot:
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # read message text
        intents.members = True          # resolve users' permissions and member lists

        # No prefix commands - only slash commands are used.
        self.client = commands.Bot(command_prefix=commands.when_mentioned, intents=intents, help_command=None)
        register_commands(self.client.tree)

        @self.client.event
        async def on_ready():
            logger.info(f"Connected to Discord as {self.client.user} in {len(self.client.guilds)} guild(s)")
            try:
                synced = await self.client.tree.sync()
                logger.info(f"Synced {len(synced)} slash command(s)")
            except discord.HTTPException as e:
                logger.error(f"Failed to sync slash commands: {e}")

    async def start(self):
        await self.client.start(settings.discord_token)

    async def close(self):
        await self.client.close()

    def is_ready(self) -> bool:
        return self.client.is_ready()

    def is_login_allowed(self, user_id: int) -> bool:
        return is_login_allowed(self.client, user_id)

    def access_for(self, user_id: int) -> UserAccess:
        return UserAccess(self.client, user_id)
