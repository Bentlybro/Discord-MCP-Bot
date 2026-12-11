"""
OAuth 2.1 authorization server for MCP clients, with Discord as the only
identity provider.

  metadata         RFC 9728 / RFC 8414 discovery documents
  registration     RFC 7591 dynamic client registration
  authorize        browser flow: /authorize -> Discord -> consent -> client
  tokens           /token (code + refresh grants) and /revoke (RFC 7009)
  bearer           access-token check used by the MCP endpoint
  discord_identity Discord OAuth code exchange
  security, state, pages  shared helpers
"""
from fastapi import APIRouter

from . import authorize, metadata, registration, tokens

router = APIRouter()
for module in (metadata, registration, authorize, tokens):
    router.include_router(module.router)

__all__ = ["router"]
