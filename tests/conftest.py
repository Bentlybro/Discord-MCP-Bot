"""Test setup: isolated SQLite DB, fake Discord bot, mocked Discord login."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="dmcp-test-")
os.environ.update({
    "DATABASE_URL": f"sqlite+aiosqlite:///{_tmp}/test.db".replace("\\", "/"),
    "PUBLIC_DOMAIN": "https://mcp.example.test",
    "DISCORD_TOKEN": "test-token",
    "DISCORD_CLIENT_ID": "123",
    "DISCORD_CLIENT_SECRET": "secret",
    "ALLOWED_GUILDS": "",
    "ALLOW_ANY_GUILD": "true",
    "ALLOWED_CHANNELS": "",
    "REQUIRED_ROLE_IDS": "",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from src.app import create_app  # noqa: E402
from src.database.core import init_db  # noqa: E402

ALLOWED_USER = 111111111111111111
BLOCKED_USER = 999999999999999999


class FakeBot:
    """Stands in for DiscordBot: one allowed user, no real gateway."""

    def __init__(self):
        self.client = None
        self.allowed = {ALLOWED_USER}

    def is_ready(self):
        return True

    def is_login_allowed(self, user_id: int) -> bool:
        return user_id in self.allowed

    def access_for(self, user_id: int):
        from unittest.mock import MagicMock
        access = MagicMock()
        access.guilds.return_value = []
        access.guild.return_value = None
        access.channel.return_value = None
        return access


@pytest.fixture(scope="session")
def bot():
    return FakeBot()


@pytest.fixture(scope="session")
def client(bot):
    with TestClient(create_app(bot), base_url="https://mcp.example.test") as c:
        c.portal.call(init_db)
        yield c


@pytest.fixture(autouse=True)
def fresh_rate_limiter(client):
    """Each test gets a fresh limiter so test order can't cause 429s."""
    from src.web.rate_limit import RateLimiter
    client.app.state.rate_limiter = RateLimiter()
