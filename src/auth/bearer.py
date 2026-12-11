"""Authenticate MCP requests by OAuth access token."""
from typing import Optional

from fastapi import HTTPException, Request

from ..database import oauth as oauth_repo
from ..database import users as user_repo
from ..database.models import User
from .metadata import protected_resource_metadata_url


def www_authenticate(error: Optional[str] = None) -> str:
    value = f'Bearer resource_metadata="{protected_resource_metadata_url()}"'
    if error:
        value += f', error="{error}"'
    return value


async def authenticate(request: Request) -> User:
    """Return the user for the request's bearer token or raise 401 (which triggers the client's OAuth flow)."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Authorization required", headers={"WWW-Authenticate": www_authenticate()})

    user = await oauth_repo.user_for_access_token(token)
    if not user:
        raise HTTPException(
            401, "Invalid or expired token", headers={"WWW-Authenticate": www_authenticate("invalid_token")}
        )
    # Live check (cheap, cached): losing the guild or a required role cuts access immediately.
    bot = request.app.state.discord_bot
    if bot.is_ready() and not bot.is_login_allowed(int(user.discord_user_id)):
        raise HTTPException(403, "You no longer have access to this server")
    await user_repo.record_usage(user.id)
    return user
