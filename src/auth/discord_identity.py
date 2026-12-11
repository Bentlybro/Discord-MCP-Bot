"""Exchange a Discord OAuth code for the user's identity (scope: identify)."""
import logging
from typing import Optional

import httpx

from ..config.settings import settings

logger = logging.getLogger(__name__)

DISCORD_API = "https://discord.com/api/v10"
DISCORD_AUTHORIZE_URL = "https://discord.com/oauth2/authorize"


def callback_url() -> str:
    return f"{settings.public_domain}/callback"


async def fetch_discord_user(code: str) -> Optional[dict]:
    """Return Discord's /users/@me payload, or None on any failure."""
    auth = (settings.discord_client_id, settings.discord_client_secret)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            token_response = await client.post(
                f"{DISCORD_API}/oauth2/token",
                data={"grant_type": "authorization_code", "code": code, "redirect_uri": callback_url()},
                auth=auth,
            )
            if token_response.status_code != 200:
                logger.error(f"Discord token exchange failed: HTTP {token_response.status_code}")
                return None
            discord_token = token_response.json().get("access_token")
            if not discord_token:
                return None

            user_response = await client.get(
                f"{DISCORD_API}/users/@me", headers={"Authorization": f"Bearer {discord_token}"}
            )
            # Identity is all we need: revoke Discord's token straight away.
            try:
                await client.post(
                    f"{DISCORD_API}/oauth2/token/revoke",
                    data={"token": discord_token, "token_type_hint": "access_token"},
                    auth=auth,
                )
            except httpx.HTTPError:
                pass

            if user_response.status_code != 200:
                logger.error(f"Discord /users/@me failed: HTTP {user_response.status_code}")
                return None
            user = user_response.json()
            return user if isinstance(user, dict) and user.get("id") else None
    except (httpx.HTTPError, ValueError) as e:
        logger.error(f"Discord API error during login: {e}")
        return None
