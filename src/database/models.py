"""ORM models. Every secret (codes, tokens) is stored only as a SHA-256 hash."""
import hashlib
import json
import secrets
from datetime import datetime, timezone
from typing import List

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import declarative_base
from sqlalchemy.sql import func


def ensure_utc(dt: datetime) -> datetime:
    """Coerce a possibly-naive datetime to UTC-aware.

    SQLite via aiosqlite strips tzinfo on read, so DateTime columns come
    back naive even when stored with tz-aware values. Comparing those to
    tz-aware `now()` raises TypeError on strict backends (Postgres).
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


Base = declarative_base()


class OAuthClient(Base):
    """Registered OAuth clients (Claude Code, Claude Desktop, etc.)"""
    __tablename__ = "oauth_clients"

    id = Column(Integer, primary_key=True)
    client_id = Column(String(64), unique=True, nullable=False, index=True)
    client_name = Column(String(100), nullable=True)
    redirect_uris = Column(Text, nullable=True)  # JSON array of redirect URIs
    created_at = Column(DateTime, default=func.now())

    @staticmethod
    def generate_client_id() -> str:
        return secrets.token_urlsafe(32)

    def redirect_uri_list(self) -> List[str]:
        try:
            uris = json.loads(self.redirect_uris) if self.redirect_uris else []
        except (json.JSONDecodeError, TypeError):
            return []
        return [u for u in uris if isinstance(u, str)]


class AuthorizationCode(Base):
    """OAuth authorization codes (short-lived, single use)"""
    __tablename__ = "authorization_codes"

    id = Column(Integer, primary_key=True)
    # Legacy column: now holds the code's hash as well - plaintext codes are never stored.
    code = Column(String(64), unique=True, nullable=False, index=True)
    code_hash = Column(String(64), unique=True, nullable=False)  # SHA256 of code
    client_id = Column(String(64), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    redirect_uri = Column(String(500), nullable=True)
    code_challenge = Column(String(128), nullable=True)  # PKCE
    code_challenge_method = Column(String(10), nullable=True)  # always S256
    scope = Column(String(500), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    used = Column(Boolean, default=False)
    created_at = Column(DateTime, default=func.now())

    @staticmethod
    def generate_code() -> str:
        """Generate a secure authorization code"""
        return secrets.token_urlsafe(32)

    @staticmethod
    def hash_code(code: str) -> str:
        """Hash authorization code"""
        return hashlib.sha256(code.encode()).hexdigest()

    def is_expired(self) -> bool:
        return datetime.now(timezone.utc) > ensure_utc(self.expires_at)


class OAuthToken(Base):
    """OAuth access tokens"""
    __tablename__ = "oauth_tokens"

    id = Column(Integer, primary_key=True)
    access_token_hash = Column(String(64), unique=True, nullable=False, index=True)
    refresh_token_hash = Column(String(64), unique=True, nullable=True, index=True)
    client_id = Column(String(64), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    scope = Column(String(500), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    refresh_expires_at = Column(DateTime, nullable=True)
    revoked = Column(Boolean, default=False)
    created_at = Column(DateTime, default=func.now())

    @staticmethod
    def generate_token() -> str:
        """Generate a secure token"""
        return secrets.token_urlsafe(32)

    @staticmethod
    def hash_token(token: str) -> str:
        """Hash a token"""
        return hashlib.sha256(token.encode()).hexdigest()

    def is_expired(self) -> bool:
        return datetime.now(timezone.utc) > ensure_utc(self.expires_at)

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    discord_user_id = Column(String(20), unique=True, nullable=False)
    discord_username = Column(String(100), nullable=False)
    # Legacy column from the API-key era. API keys are no longer accepted;
    # new users get a random, never-disclosed placeholder so the existing
    # NOT NULL / UNIQUE constraint on old databases is still satisfied.
    api_key_hash = Column(String(64), unique=True, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=func.now())
    last_used = Column(DateTime, nullable=True)
    usage_count = Column(Integer, default=0)

    @staticmethod
    def unusable_key_hash() -> str:
        """Random placeholder for the legacy api_key_hash column (matches no key)."""
        return "disabled-" + secrets.token_hex(27)

    def update_usage(self):
        """Update usage statistics"""
        self.last_used = datetime.now(timezone.utc)
        self.usage_count = (self.usage_count or 0) + 1


class SentMessage(Base):
    """Which user's agent sent a given bot message (for edit/delete authorization)."""
    __tablename__ = "sent_messages"

    id = Column(Integer, primary_key=True)
    message_id = Column(String(20), unique=True, nullable=False, index=True)
    channel_id = Column(String(20), nullable=False)
    discord_user_id = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=func.now())
