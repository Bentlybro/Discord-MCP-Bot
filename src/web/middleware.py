"""Security headers, CORS, Origin validation and rate limiting."""
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..config.settings import settings
from .rate_limit import RULES, RateLimiter

logger = logging.getLogger(__name__)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # OAuth codes travel in URLs - never leak them via Referer.
    "Referrer-Policy": "no-referrer",
    # No form-action: browsers apply it to the post-consent redirect, which
    # must be allowed to go to the client's (localhost / custom-scheme) URI.
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def install(app: FastAPI):
    app.state.rate_limiter = RateLimiter()
    hsts = settings.public_domain.startswith("https://")
    allowed_origins = {settings.public_domain, *settings.allowed_origins}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        client_ip = request.client.host if request.client else "unknown"

        # MCP spec: validate Origin on the MCP endpoint. Agents (CLI/desktop/server-side)
        # send none; browsers do, and only listed origins may call it.
        origin = request.headers.get("origin")
        if path == "/mcp" and origin and origin.rstrip("/") not in allowed_origins:
            return JSONResponse({"error": "Origin not allowed"}, status_code=403)

        for prefix, bucket, limit, window in RULES:
            if path.startswith(prefix):
                if not request.app.state.rate_limiter.allow(bucket, client_ip, limit, window):
                    logger.warning(f"Rate limit hit: {bucket} from {client_ip}")
                    return JSONResponse(
                        {"error": "rate_limited", "error_description": "Too many requests"},
                        status_code=429,
                        headers={"Retry-After": str(window)},
                    )
                break

        response = await call_next(request)
        for name, value in _SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if hsts:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    # Bearer tokens, not cookies, authenticate API calls - so no credentials in CORS.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins or ["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Mcp-Protocol-Version", "Mcp-Session-Id"],
        expose_headers=["WWW-Authenticate", "Mcp-Session-Id"],
        max_age=600,
    )
