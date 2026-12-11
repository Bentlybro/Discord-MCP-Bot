"""
Browser authorization flow.

  GET  /authorize          validate the client's request, send the browser to Discord
  GET  /callback           Discord returns here; verify identity + access, show consent
  POST /authorize/consent  user approves/denies; redirect back to the client
"""
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import RedirectResponse

from ..config.settings import settings
from ..database import oauth as oauth_repo
from ..database import users as user_repo
from ..database.models import AuthorizationCode
from . import state
from .discord_identity import DISCORD_AUTHORIZE_URL, callback_url, fetch_discord_user
from .pages import consent_page, error_page
from .security import (
    BINDING_COOKIE, SUPPORTED_SCOPE, binding_matches, binding_value, describe_redirect,
    redirect_matches, redirect_to_client, same, set_binding, sha256, valid_resource,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["oauth"])


async def _registered_client(client_id: Optional[str], redirect_uri: Optional[str]):
    """The client, if it exists and redirect_uri exactly matches one it registered."""
    if not client_id or not redirect_uri:
        return None
    client = await oauth_repo.get_client(client_id)
    if client and any(redirect_matches(redirect_uri, r) for r in client.redirect_uri_list()):
        return client
    return None


def _with_state(params: dict, original_state: Optional[str]) -> dict:
    return {**params, "state": original_state} if original_state else params


@router.get("/authorize")
async def authorize(
    request: Request,
    response_type: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    redirect_uri: Optional[str] = Query(None),
    state_param: Optional[str] = Query(None, alias="state"),
    scope: Optional[str] = Query(None),
    code_challenge: Optional[str] = Query(None),
    code_challenge_method: Optional[str] = Query(None),
    resource: Optional[str] = Query(None),
):
    # Never redirect anywhere until client_id + redirect_uri are verified.
    client = await _registered_client(client_id, redirect_uri)
    if not client:
        return error_page(
            request, "Invalid request",
            "Unknown client or unregistered redirect URI. Remove and re-add the MCP server in your app.",
        )

    def fail(error: str, description: str):
        return redirect_to_client(redirect_uri, _with_state({"error": error, "error_description": description}, state_param))

    if state_param and len(state_param) > 512:
        return fail("invalid_request", "state is too long")
    if response_type != "code":
        return fail("unsupported_response_type", "Only response_type=code is supported")
    if not code_challenge or code_challenge_method != "S256" or not 43 <= len(code_challenge) <= 128:
        return fail("invalid_request", "PKCE with code_challenge_method=S256 is required")
    if not valid_resource(resource):
        return fail("invalid_target", "Unknown resource")

    binding = binding_value(request)
    login_state = secrets.token_urlsafe(32)
    state.pending_logins.put(login_state, {
        "client_id": client_id,
        "client_name": client.client_name or "Unknown client",
        "redirect_uri": redirect_uri,
        "code_challenge": code_challenge,
        "original_state": state_param,
        "binding": sha256(binding),
    })

    discord_params = {
        "client_id": settings.discord_client_id,
        "redirect_uri": callback_url(),
        "response_type": "code",
        "scope": "identify",
        "state": login_state,
    }
    response = RedirectResponse(f"{DISCORD_AUTHORIZE_URL}?{urlencode(discord_params)}", status_code=302)
    set_binding(response, binding)
    return response


@router.get("/callback")
async def discord_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state_param: Optional[str] = Query(None, alias="state"),
    error: Optional[str] = Query(None),
):
    pending = state.pending_logins.pop(state_param)
    if not pending:
        return error_page(request, "Login expired", "This login link has expired. Start again from your MCP app.")
    if not binding_matches(request, pending["binding"]):
        return error_page(request, "Session mismatch", "Finish logging in in the same browser you started in.")

    if error or not code:
        return redirect_to_client(
            pending["redirect_uri"],
            _with_state({"error": "access_denied", "error_description": "Discord login was cancelled"}, pending["original_state"]),
        )

    discord_user = await fetch_discord_user(code)
    if not discord_user:
        return error_page(request, "Discord login failed", "Couldn't verify your Discord account. Please try again.", 502)
    discord_user_id = str(discord_user["id"])
    display_name = discord_user.get("global_name") or discord_user.get("username") or discord_user_id

    bot = request.app.state.discord_bot
    if not bot.is_ready():
        return error_page(request, "Server starting", "The bot is still connecting to Discord. Try again in a minute.", 503)
    if not bot.is_login_allowed(int(discord_user_id)):
        logger.info(f"Login refused for Discord user {discord_user_id}: no allowed guild/role")
        requirement = " and hold a required role" if settings.required_role_ids else ""
        return error_page(
            request, "Access denied",
            f"Your Discord account can't use this server. You need to be a member of the team server{requirement}.", 403,
        )

    existing = await user_repo.get_by_discord_id(discord_user_id)
    if existing and not existing.is_active:
        return error_page(request, "Access disabled", "An administrator has disabled your access.", 403)
    user = await user_repo.get_or_create(discord_user_id, display_name)

    consent_id, csrf_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    state.pending_consents.put(consent_id, {**pending, "user_id": user.id, "csrf": csrf_token})

    return consent_page(
        request,
        username=display_name,
        client_name=pending["client_name"],
        redirect=describe_redirect(pending["redirect_uri"]),
        consent_id=consent_id,
        csrf_token=csrf_token,
    )


@router.post("/authorize/consent")
async def authorize_consent(
    request: Request,
    consent_id: str = Form(...),
    csrf_token: str = Form(...),
    decision: str = Form(...),
):
    consent = state.pending_consents.pop(consent_id)
    if not consent or not same(csrf_token, consent["csrf"]):
        return error_page(request, "Page expired", "This approval page has expired. Start again from your MCP app.")
    if not binding_matches(request, consent["binding"]):
        return error_page(request, "Session mismatch", "Finish logging in in the same browser you started in.")

    if decision == "allow":
        code = AuthorizationCode.generate_code()
        await oauth_repo.create_code(
            code=code,
            client_id=consent["client_id"],
            user_id=consent["user_id"],
            redirect_uri=consent["redirect_uri"],
            code_challenge=consent["code_challenge"],
            scope=SUPPORTED_SCOPE,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=settings.oauth_code_expiry_minutes),
        )
        params = {"code": code, "iss": settings.public_domain}
    else:
        params = {"error": "access_denied", "error_description": "The user denied access"}

    response = redirect_to_client(consent["redirect_uri"], _with_state(params, consent["original_state"]))
    response.delete_cookie(BINDING_COOKIE, path="/")
    return response
