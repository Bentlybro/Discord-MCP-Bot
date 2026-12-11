"""Drive the full OAuth flow the way an MCP client (e.g. Claude Code) does."""
import base64
import hashlib
import re
import secrets
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

from tests.conftest import ALLOWED_USER

REDIRECT = "http://localhost:53682/callback"


def pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def register(client, redirect_uris=(REDIRECT,)):
    r = client.post("/register", json={"client_name": "Claude Code", "redirect_uris": list(redirect_uris)})
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def authorize_params(client_id, challenge, redirect=REDIRECT, **extra):
    return {"response_type": "code", "client_id": client_id, "redirect_uri": redirect, "state": "xyz",
            "code_challenge": challenge, "code_challenge_method": "S256", **extra}


def login_to_consent(client, client_id, challenge, discord_user_id=ALLOWED_USER, redirect=REDIRECT):
    """GET /authorize -> (mocked) Discord -> /callback. Returns the /callback response."""
    r = client.get("/authorize", params=authorize_params(client_id, challenge, redirect), follow_redirects=False)
    assert r.status_code == 302, r.text
    assert r.headers["location"].startswith("https://discord.com/oauth2/authorize")
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    user = {"id": str(discord_user_id), "username": "tester", "global_name": "Tester"}
    with patch("src.auth.authorize.fetch_discord_user", AsyncMock(return_value=user)):
        return client.get("/callback", params={"code": "discord-code", "state": state}, follow_redirects=False)


def consent_fields(html):
    return {
        "consent_id": re.search(r'name="consent_id" value="([^"]+)"', html).group(1),
        "csrf_token": re.search(r'name="csrf_token" value="([^"]+)"', html).group(1),
    }


def full_login(client, discord_user_id=ALLOWED_USER):
    """Returns (client_id, verifier, token response json)."""
    client_id = register(client)
    verifier, challenge = pkce()
    r = login_to_consent(client, client_id, challenge, discord_user_id)
    assert r.status_code == 200, r.text
    r = client.post("/authorize/consent", data={**consent_fields(r.text), "decision": "allow"}, follow_redirects=False)
    assert r.status_code == 302
    query = parse_qs(urlparse(r.headers["location"]).query)
    assert query["state"] == ["xyz"]
    r = client.post("/token", data={"grant_type": "authorization_code", "code": query["code"][0], "client_id": client_id,
                                    "redirect_uri": REDIRECT, "code_verifier": verifier})
    assert r.status_code == 200, r.text
    return client_id, verifier, r.json()
