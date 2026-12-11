"""Discovery documents: RFC 9728 protected resource + RFC 8414 authorization server metadata."""
from fastapi import APIRouter

from ..config.settings import settings
from .security import SUPPORTED_SCOPE

router = APIRouter(tags=["oauth"])


def protected_resource_metadata_url() -> str:
    return f"{settings.public_domain}/.well-known/oauth-protected-resource/mcp"


def _protected_resource() -> dict:
    return {
        "resource": settings.mcp_resource_url,
        "authorization_servers": [settings.public_domain],
        "bearer_methods_supported": ["header"],
        "scopes_supported": [SUPPORTED_SCOPE],
        "resource_name": "Discord MCP Bot",
    }


def _authorization_server() -> dict:
    base = settings.public_domain
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/authorize",
        "token_endpoint": f"{base}/token",
        "registration_endpoint": f"{base}/register",
        "revocation_endpoint": f"{base}/revoke",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": [SUPPORTED_SCOPE],
        "authorization_response_iss_parameter_supported": True,
    }


# Path-suffixed variants are what spec-following clients probe first for an
# MCP endpoint at /mcp; the root ones are the fallback.
@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource():
    return _protected_resource()


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/mcp")
@router.get("/.well-known/openid-configuration")
async def authorization_server():
    return _authorization_server()
