"""Token endpoint (authorization_code + refresh_token grants) and RFC 7009 revocation."""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import JSONResponse

from ..config.settings import settings
from ..database import oauth as oauth_repo
from ..database import users as user_repo
from ..database.models import OAuthToken, ensure_utc
from . import state
from .security import NO_STORE, SUPPORTED_SCOPE, oauth_error, pkce_s256, same, valid_resource

logger = logging.getLogger(__name__)
router = APIRouter(tags=["oauth"])


@router.post("/token")
async def token_endpoint(
    request: Request,
    grant_type: Optional[str] = Form(None),
    code: Optional[str] = Form(None),
    redirect_uri: Optional[str] = Form(None),
    client_id: Optional[str] = Form(None),
    code_verifier: Optional[str] = Form(None),
    refresh_token: Optional[str] = Form(None),
    resource: Optional[str] = Form(None),
):
    if not valid_resource(resource):
        return oauth_error("invalid_target", "Unknown resource")
    if grant_type == "authorization_code":
        return await _code_grant(code, redirect_uri, client_id, code_verifier)
    if grant_type == "refresh_token":
        return await _refresh_grant(request, refresh_token, client_id)
    if not grant_type:
        return oauth_error("invalid_request", "Missing grant_type")
    return oauth_error("unsupported_grant_type", "Unsupported grant_type")


@router.post("/revoke")
async def revoke(token: Optional[str] = Form(None), token_type_hint: Optional[str] = Form(None)):
    if not token:
        return oauth_error("invalid_request", "Missing token")
    await oauth_repo.revoke_by_value(token)
    return Response(status_code=200, headers=NO_STORE)  # RFC 7009: 200 even for unknown tokens


async def _issue(client_id: str, user_id: int) -> JSONResponse:
    access_token, refresh_token = OAuthToken.generate_token(), OAuthToken.generate_token()
    now = datetime.now(timezone.utc)
    await oauth_repo.create_token(
        access_token=access_token,
        refresh_token=refresh_token,
        client_id=client_id,
        user_id=user_id,
        scope=SUPPORTED_SCOPE,
        expires_at=now + timedelta(hours=settings.oauth_token_expiry_hours),
        refresh_expires_at=now + timedelta(days=settings.oauth_refresh_token_expiry_days),
    )
    return JSONResponse(
        {
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": settings.oauth_token_expiry_hours * 3600,
            "refresh_token": refresh_token,
            "scope": SUPPORTED_SCOPE,
        },
        headers=NO_STORE,
    )


async def _code_grant(code, redirect_uri, client_id, code_verifier):
    if not code or not client_id or not code_verifier:
        return oauth_error("invalid_request", "code, client_id and code_verifier are required")

    auth_code = await oauth_repo.get_code(code)
    if not auth_code:
        return oauth_error("invalid_grant", "Invalid authorization code")
    if auth_code.used:
        # A redeemed code came back: assume it leaked and kill what it issued.
        revoked = await oauth_repo.revoke_all_for_user(auth_code.user_id, auth_code.client_id)
        logger.warning(f"Authorization code replay (user {auth_code.user_id}); revoked {revoked} token(s)")
        return oauth_error("invalid_grant", "Authorization code already used")
    if auth_code.is_expired():
        return oauth_error("invalid_grant", "Authorization code expired")
    if not same(client_id, auth_code.client_id):
        return oauth_error("invalid_grant", "Code was not issued to this client")
    if not same(redirect_uri, auth_code.redirect_uri):
        return oauth_error("invalid_grant", "redirect_uri does not match the authorization request")
    if not auth_code.code_challenge or not same(pkce_s256(code_verifier), auth_code.code_challenge):
        return oauth_error("invalid_grant", "Invalid code_verifier")
    if not await oauth_repo.consume_code(code):
        return oauth_error("invalid_grant", "Authorization code already used")

    return await _issue(auth_code.client_id, auth_code.user_id)


async def _refresh_grant(request: Request, refresh_token, client_id):
    if not refresh_token:
        return oauth_error("invalid_request", "Missing refresh_token")

    record = await oauth_repo.get_by_refresh_token(refresh_token)
    if not record:
        return oauth_error("invalid_grant", "Invalid refresh token")
    if client_id and not same(client_id, record.client_id):
        return oauth_error("invalid_grant", "Refresh token was not issued to this client")

    if record.revoked:
        if OAuthToken.hash_token(refresh_token) not in state.recently_rotated:
            revoked = await oauth_repo.revoke_all_for_user(record.user_id, record.client_id)
            logger.warning(f"Refresh token reuse (user {record.user_id}); revoked {revoked} token(s)")
        return oauth_error("invalid_grant", "Refresh token has been revoked")

    if record.refresh_expires_at and datetime.now(timezone.utc) > ensure_utc(record.refresh_expires_at):
        return oauth_error("invalid_grant", "Refresh token expired")

    # Don't extend the session of someone who was disabled or left the team server.
    user = await user_repo.get_by_id(record.user_id)
    if not user or not user.is_active:
        return oauth_error("invalid_grant", "Account disabled")
    bot = request.app.state.discord_bot
    if bot.is_ready() and not bot.is_login_allowed(int(user.discord_user_id)):
        await oauth_repo.revoke_all_for_user(user.id)
        return oauth_error("invalid_grant", "You no longer have access to this server")

    # Revoke atomically first: of two concurrent refreshes with the same token,
    # exactly one wins (the other gets invalid_grant inside the grace window).
    if not await oauth_repo.revoke_if_active(record.id):
        return oauth_error("invalid_grant", "Refresh token has been revoked")
    state.recently_rotated.put(OAuthToken.hash_token(refresh_token), {})
    return await _issue(record.client_id, record.user_id)
