"""Entry point: runs the Discord bot and the MCP/OAuth HTTP server in one process."""
import asyncio
import logging

import uvicorn

from src.app import create_app
from src.config.settings import settings
from src.database.core import init_db
from src.database.maintenance import run_periodically
from src.discord_bot.client import DiscordBot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
logger = logging.getLogger("discord_mcp")


async def main():
    settings.validate()
    await init_db()

    bot = DiscordBot()
    server = uvicorn.Server(uvicorn.Config(
        create_app(bot),
        host=settings.api_host,
        port=settings.api_port,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
        server_header=False,
        access_log=False,
        log_level="info",
    ))

    logger.info(f"Starting Discord MCP server at {settings.mcp_resource_url}")
    bot_task = asyncio.create_task(bot.start(), name="discord")
    web_task = asyncio.create_task(server.serve(), name="http")
    cleanup_task = asyncio.create_task(run_periodically(), name="cleanup")
    done, _ = await asyncio.wait({bot_task, web_task}, return_when=asyncio.FIRST_COMPLETED)

    # If either half stops (crash or shutdown), stop the other so a supervisor can restart us cleanly.
    server.should_exit = True
    cleanup_task.cancel()
    await bot.close()
    await asyncio.gather(bot_task, web_task, return_exceptions=True)
    for task in done:
        if task.exception():
            raise task.exception()


if __name__ == "__main__":
    asyncio.run(main())
