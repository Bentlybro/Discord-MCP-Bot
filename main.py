import asyncio
import logging
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import uvicorn

from src.discord_bot.bot import DiscordBot
from src.mcp.protocol import MCPProtocolHandler
from src.api.routes import APIRoutes
from src.api.middleware import MiddlewareSetup
from src.api.oauth import router as oauth_router
from src.config.settings import settings

# Configure logging - concise format
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# Reduce noise from uvicorn access logs
logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


class DiscordMCPServer:
    def __init__(self):
        docs_url = "/docs" if settings.enable_docs else None
        redoc_url = "/redoc" if settings.enable_docs else None
        self.app = FastAPI(
            title="Discord MCP Server",
            version="1.0.0",
            docs_url=docs_url,
            redoc_url=redoc_url,
        )
        self.discord_bot = DiscordBot()
        self.mcp_handler = MCPProtocolHandler(self.discord_bot)

        # Setup middleware and routes
        self.middleware_setup = MiddlewareSetup(self.app)
        self.api_routes = APIRoutes(self.app, self.discord_bot, self.mcp_handler)

        # Register OAuth routes
        self.app.include_router(oauth_router)

        # Mount static files for OAuth pages
        static_dir = Path(__file__).parent / "src" / "static"
        if static_dir.exists():
            self.app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    async def run_discord_bot(self):
        """Run the Discord bot"""
        await self.discord_bot.start()

    async def run_api_server(self):
        """Run the FastAPI server"""
        config = uvicorn.Config(
            self.app,
            host=settings.api_host,
            port=settings.api_port,
            log_level="info",
            access_log=False  # Disable access logs
        )
        server = uvicorn.Server(config)
        await server.serve()

    async def start(self):
        """Start both Discord bot and API server"""
        logger.info("Starting Discord MCP Bot...")

        await asyncio.gather(
            self.run_discord_bot(),
            self.run_api_server()
        )

async def main():
    server = DiscordMCPServer()
    await server.start()

if __name__ == "__main__":
    asyncio.run(main())