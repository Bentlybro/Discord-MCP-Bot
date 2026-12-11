import os
import logging
from typing import List
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, "true" if default else "false").strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self):
        self.discord_token = os.getenv("DISCORD_TOKEN")
        self.allowed_guilds = self._parse_ids(os.getenv("ALLOWED_GUILDS", ""))
        self.allowed_channels = self._parse_ids(os.getenv("ALLOWED_CHANNELS", ""))
        self.allowed_origins = self._parse_list(os.getenv("ALLOWED_ORIGINS", ""))
        self.api_host = os.getenv("API_HOST", "0.0.0.0")
        self.api_port = int(os.getenv("API_PORT", "8000"))

        # Public base URL of this server (scheme + host, no path), e.g.
        # https://mcp.example.com. Used for OAuth metadata, the Discord
        # redirect URI and the instructions shown to users.
        self.public_domain = os.getenv(
            "PUBLIC_DOMAIN", f"http://localhost:{self.api_port}"
        ).strip().rstrip("/")

        # SQLAlchemy async URL. Default: SQLite file under ./db/
        self.database_url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///db/discord_mcp.db")

        # Discord OAuth application (required - login is Discord-only)
        self.discord_client_id = os.getenv("DISCORD_CLIENT_ID", "")
        self.discord_client_secret = os.getenv("DISCORD_CLIENT_SECRET", "")

        # Serving members of every guild the bot is in must be opted into explicitly.
        self.allow_any_guild = _env_bool("ALLOW_ANY_GUILD", False)

        # Optional: only Discord users holding at least one of these role IDs
        # (in an allowed guild) may log in.
        self.required_role_ids = self._parse_ids(os.getenv("REQUIRED_ROLE_IDS", ""))

        # OAuth server settings
        self.oauth_token_expiry_hours = int(os.getenv("OAUTH_TOKEN_EXPIRY_HOURS", "24"))
        self.oauth_refresh_token_expiry_days = int(os.getenv("OAUTH_REFRESH_TOKEN_EXPIRY_DAYS", "30"))
        self.oauth_code_expiry_minutes = int(os.getenv("OAUTH_CODE_EXPIRY_MINUTES", "10"))

        # Reverse proxy: comma-separated IPs whose X-Forwarded-For / -Proto
        # headers uvicorn should trust (used for per-client rate limiting).
        self.forwarded_allow_ips = os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1")

        # Hosts that https:// OAuth redirect URIs may point at (web-based MCP
        # clients). Loopback and native-app (custom scheme) redirects are always
        # allowed. "*" allows any host (not recommended: enables consent phishing).
        self.allowed_redirect_hosts = [
            h.lower() for h in self._parse_list(os.getenv("ALLOWED_REDIRECT_HOSTS", "claude.ai,claude.com"))
        ]

        # API docs (Swagger/ReDoc). Off by default to reduce recon surface.
        self.enable_docs = _env_bool("ENABLE_DOCS", False)

    @property
    def mcp_resource_url(self) -> str:
        """Canonical URI of the MCP endpoint (RFC 8707 resource indicator)."""
        return f"{self.public_domain}/mcp"

    @property
    def oauth_enabled(self) -> bool:
        return bool(self.discord_client_id and self.discord_client_secret)

    def validate(self):
        """Fail fast on misconfiguration that would leave the server unusable or insecure."""
        problems = []
        if not self.discord_token:
            problems.append("DISCORD_TOKEN is not set")
        if not self.oauth_enabled:
            problems.append(
                "DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET must be set - login is Discord OAuth only"
            )
        if not self.public_domain.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            problems.append(
                f"PUBLIC_DOMAIN must be an https:// URL (got {self.public_domain!r}); "
                "OAuth 2.1 and MCP clients require HTTPS for remote servers"
            )
        if not self.allowed_guilds and not self.allow_any_guild:
            problems.append(
                "ALLOWED_GUILDS is empty. Set it to your team server's ID "
                "(or ALLOW_ANY_GUILD=true to serve every guild the bot is in)"
            )
        if problems:
            raise RuntimeError("Invalid configuration:\n  - " + "\n  - ".join(problems))

    def _parse_ids(self, ids_string: str) -> List[int]:
        if not ids_string:
            return []
        return [int(id_str.strip()) for id_str in ids_string.split(",") if id_str.strip()]

    def _parse_list(self, list_string: str) -> List[str]:
        """Parse comma-separated string list"""
        if not list_string:
            return []
        return [item.strip().rstrip("/") for item in list_string.split(",") if item.strip()]


# Global settings instance
settings = Settings()
