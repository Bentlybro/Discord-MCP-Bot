"""Shared OAuth security helpers: hashing, redirect URI policy, browser binding, errors."""
import base64
import hashlib
import hmac
import re
import secrets
from typing import Dict, Optional
from urllib.parse import urlencode, urlparse

from fastapi import Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from ..config.settings import settings

SUPPORTED_SCOPE = "mcp:tools"
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
BINDING_COOKIE = "dmcp_oauth"
MAX_URI_LENGTH = 500  # matches the authorization_codes.redirect_uri column

_BLOCKED_SCHEMES = {"javascript", "file", "data", "vbscript", "about", "blob", "ftp", "ws", "wss", "http"}
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def same(a: Optional[str], b: Optional[str]) -> bool:
    """Constant-time string equality; False if either side is missing."""
    return a is not None and b is not None and hmac.compare_digest(a.encode(), b.encode())


def pkce_s256(code_verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).rstrip(b"=").decode()


def valid_resource(resource: Optional[str]) -> bool:
    """RFC 8707: a resource indicator, if sent, must name this MCP server."""
    if not resource:
        return True
    return resource.rstrip("/") in (settings.mcp_resource_url, settings.public_domain)


def oauth_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": error, "error_description": description}, status_code=status, headers=NO_STORE)


# ---------------------------------------------------------------- redirect URIs

def _host_allowed(host: str) -> bool:
    allowed = settings.allowed_redirect_hosts
    return "*" in allowed or any(host == h or host.endswith("." + h) for h in allowed)


def is_safe_redirect_uri(uri: object) -> bool:
    """
    Loopback http, a native-app private-use scheme, or https to an allowed host
    (ALLOWED_REDIRECT_HOSTS). No fragments or userinfo.
    """
    if not isinstance(uri, str) or not uri or len(uri) > MAX_URI_LENGTH:
        return False
    try:
        parsed = urlparse(uri)
        parsed.port  # raises on a malformed port
    except ValueError:
        return False
    if parsed.fragment or parsed.username or parsed.password:
        return False
    scheme = parsed.scheme.lower()
    if scheme == "https":
        return bool(parsed.hostname) and _host_allowed(parsed.hostname.lower())
    if scheme == "http":
        return (parsed.hostname or "").lower() in _LOOPBACK_HOSTS
    return bool(re.fullmatch(r"[a-z][a-z0-9+.-]*", scheme)) and scheme not in _BLOCKED_SCHEMES


def redirect_matches(requested: str, registered: str) -> bool:
    """Exact match, except loopback redirects may use any port (RFC 8252 section 7.3)."""
    if requested == registered:
        return True
    try:
        req, reg = urlparse(requested), urlparse(registered)
        if req.scheme == reg.scheme == "http" and (req.hostname or "") in _LOOPBACK_HOSTS:
            return (req.hostname, req.path, req.query) == (reg.hostname, reg.path, reg.query) and not req.fragment
    except ValueError:
        pass
    return False


_UNSAFE_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


def clean_display_text(value: str, max_length: int) -> str:
    """Strip control and bidi-override characters (used for spoof-prone client names)."""
    return " ".join(_UNSAFE_CHARS.sub("", value).split())[:max_length]


def describe_redirect(uri: str) -> Dict[str, object]:
    """Human-readable destination for the consent screen."""
    parsed = urlparse(uri)
    if parsed.scheme == "http" and (parsed.hostname or "").lower() in _LOOPBACK_HOSTS:
        return {"display": f"an app on this computer (localhost:{parsed.port or 80})", "local": True}
    if parsed.scheme == "https":
        return {"display": parsed.netloc, "local": False}
    return {"display": f"the {parsed.scheme}:// app on this computer", "local": True}


def redirect_to_client(redirect_uri: str, params: Dict[str, str]) -> RedirectResponse:
    """Redirect to a redirect_uri that has ALREADY been matched against the client's registration."""
    separator = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(url=f"{redirect_uri}{separator}{urlencode(params)}", status_code=302)  # lgtm[py/url-redirection]


# ---------------------------------------------------------------- browser binding
# Ties each step of the browser flow to the browser that started it, so a
# login/consent page can't be completed from a link sent to someone else.

def binding_value(request: Request) -> str:
    existing = request.cookies.get(BINDING_COOKIE)
    if existing and 32 <= len(existing) <= 100:
        return existing  # reuse so parallel logins in one browser don't clobber each other
    return secrets.token_urlsafe(32)


def set_binding(response: Response, value: str):
    response.set_cookie(
        BINDING_COOKIE,
        value,
        max_age=900,
        httponly=True,
        secure=settings.public_domain.startswith("https://"),
        samesite="lax",  # sent on the top-level redirect back from Discord
        path="/",
    )


def binding_matches(request: Request, expected_hash: str) -> bool:
    return same(sha256(request.cookies.get(BINDING_COOKIE, "")), expected_hash)
