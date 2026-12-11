"""RFC 7591 dynamic client registration (public clients only)."""
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..database import oauth as oauth_repo
from ..database.models import OAuthClient
from .security import NO_STORE, SUPPORTED_SCOPE, clean_display_text, is_safe_redirect_uri, oauth_error

logger = logging.getLogger(__name__)
router = APIRouter(tags=["oauth"])

MAX_REDIRECT_URIS = 10
MAX_CLIENT_NAME = 100
_ALLOWED_GRANTS = {"authorization_code", "refresh_token"}


@router.post("/register")
async def register_client(request: Request):
    try:
        body = await request.json()
    except Exception:
        return oauth_error("invalid_client_metadata", "Body must be JSON")
    if not isinstance(body, dict):
        return oauth_error("invalid_client_metadata", "Body must be a JSON object")

    client_name = body.get("client_name") or "Unknown client"
    if not isinstance(client_name, str):
        return oauth_error("invalid_client_metadata", "client_name must be a string")
    client_name = clean_display_text(client_name, MAX_CLIENT_NAME) or "Unknown client"

    redirect_uris = body.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not redirect_uris:
        return oauth_error("invalid_redirect_uri", "redirect_uris must be a non-empty list")
    if len(redirect_uris) > MAX_REDIRECT_URIS:
        return oauth_error("invalid_redirect_uri", f"At most {MAX_REDIRECT_URIS} redirect_uris are allowed")
    if not all(is_safe_redirect_uri(uri) for uri in redirect_uris):
        return oauth_error(
            "invalid_redirect_uri",
            "Each redirect_uri must be http on localhost, a native-app scheme, or HTTPS to an allowed host "
            "(ALLOWED_REDIRECT_HOSTS), with no fragment",
        )

    grant_types = body.get("grant_types") or sorted(_ALLOWED_GRANTS)
    if not isinstance(grant_types, list) or not set(grant_types) <= _ALLOWED_GRANTS:
        return oauth_error("invalid_client_metadata", "Only authorization_code and refresh_token grants are supported")

    client_id = OAuthClient.generate_client_id()
    await oauth_repo.create_client(client_id, client_name, redirect_uris)
    logger.info(f"Registered OAuth client {client_id[:8]}... ({client_name!r})")

    return JSONResponse(
        {
            "client_id": client_id,
            "client_id_issued_at": int(datetime.now(timezone.utc).timestamp()),
            "client_name": client_name,
            "redirect_uris": redirect_uris,
            "token_endpoint_auth_method": "none",
            "grant_types": sorted(_ALLOWED_GRANTS),
            "response_types": ["code"],
            "scope": SUPPORTED_SCOPE,
        },
        status_code=201,
        headers=NO_STORE,
    )
