"""OAuth clients, authorization codes and tokens. Secrets are stored only as SHA-256 hashes."""
import json
from datetime import datetime
from typing import List, Optional

from sqlalchemy import select, update

from .core import Session
from .models import AuthorizationCode, OAuthClient, OAuthToken, User


# ---------------------------------------------------------------- clients

async def create_client(client_id: str, client_name: str, redirect_uris: List[str]) -> OAuthClient:
    async with Session() as session:
        client = OAuthClient(client_id=client_id, client_name=client_name, redirect_uris=json.dumps(redirect_uris))
        session.add(client)
        await session.commit()
        await session.refresh(client)
        return client


async def get_client(client_id: str) -> Optional[OAuthClient]:
    async with Session() as session:
        result = await session.execute(select(OAuthClient).where(OAuthClient.client_id == client_id))
        return result.scalar_one_or_none()


# ---------------------------------------------------------------- authorization codes

async def create_code(
    code: str,
    client_id: str,
    user_id: int,
    redirect_uri: str,
    code_challenge: str,
    scope: str,
    expires_at: datetime,
) -> AuthorizationCode:
    code_hash = AuthorizationCode.hash_code(code)
    async with Session() as session:
        auth_code = AuthorizationCode(
            code=code_hash,  # legacy column; never store the plaintext code
            code_hash=code_hash,
            client_id=client_id,
            user_id=user_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            code_challenge_method="S256",
            scope=scope,
            expires_at=expires_at,
        )
        session.add(auth_code)
        await session.commit()
        await session.refresh(auth_code)
        return auth_code


async def get_code(code: str) -> Optional[AuthorizationCode]:
    async with Session() as session:
        result = await session.execute(
            select(AuthorizationCode).where(AuthorizationCode.code_hash == AuthorizationCode.hash_code(code))
        )
        return result.scalar_one_or_none()


async def consume_code(code: str) -> bool:
    """Atomically mark a code used. False if it was already used (concurrent redemption)."""
    async with Session() as session:
        result = await session.execute(
            update(AuthorizationCode)
            .where(
                AuthorizationCode.code_hash == AuthorizationCode.hash_code(code),
                AuthorizationCode.used == False,  # noqa: E712
            )
            .values(used=True)
        )
        await session.commit()
        return result.rowcount == 1


# ---------------------------------------------------------------- tokens

async def create_token(
    access_token: str,
    refresh_token: str,
    client_id: str,
    user_id: int,
    scope: str,
    expires_at: datetime,
    refresh_expires_at: datetime,
) -> OAuthToken:
    async with Session() as session:
        token = OAuthToken(
            access_token_hash=OAuthToken.hash_token(access_token),
            refresh_token_hash=OAuthToken.hash_token(refresh_token),
            client_id=client_id,
            user_id=user_id,
            scope=scope,
            expires_at=expires_at,
            refresh_expires_at=refresh_expires_at,
        )
        session.add(token)
        await session.commit()
        await session.refresh(token)
        return token


async def get_by_refresh_token(refresh_token: str) -> Optional[OAuthToken]:
    """Includes revoked tokens, so callers can detect refresh-token reuse."""
    async with Session() as session:
        result = await session.execute(
            select(OAuthToken).where(OAuthToken.refresh_token_hash == OAuthToken.hash_token(refresh_token))
        )
        return result.scalar_one_or_none()


async def user_for_access_token(access_token: str) -> Optional[User]:
    """The active user behind a valid (unexpired, unrevoked) access token."""
    async with Session() as session:
        result = await session.execute(
            select(OAuthToken).where(
                OAuthToken.access_token_hash == OAuthToken.hash_token(access_token),
                OAuthToken.revoked == False,  # noqa: E712
            )
        )
        token = result.scalar_one_or_none()
        if not token or token.is_expired():
            return None
        user = await session.get(User, token.user_id)
        return user if user and user.is_active else None


async def revoke_if_active(token_id: int) -> bool:
    """Atomically revoke a live token. False if it was already revoked."""
    async with Session() as session:
        result = await session.execute(
            update(OAuthToken)
            .where(OAuthToken.id == token_id, OAuthToken.revoked == False)  # noqa: E712
            .values(revoked=True)
        )
        await session.commit()
        return result.rowcount == 1


async def revoke_all_for_user(user_id: int, client_id: Optional[str] = None) -> int:
    """Revoke every live token of a user (optionally only one client's). Returns the count."""
    async with Session() as session:
        stmt = update(OAuthToken).where(OAuthToken.user_id == user_id, OAuthToken.revoked == False)  # noqa: E712
        if client_id is not None:
            stmt = stmt.where(OAuthToken.client_id == client_id)
        result = await session.execute(stmt.values(revoked=True))
        await session.commit()
        return result.rowcount or 0


async def revoke_by_value(token: str) -> bool:
    """Revoke the grant holding this access or refresh token."""
    token_hash = OAuthToken.hash_token(token)
    async with Session() as session:
        result = await session.execute(
            select(OAuthToken).where(
                (OAuthToken.access_token_hash == token_hash) | (OAuthToken.refresh_token_hash == token_hash)
            )
        )
        record = result.scalar_one_or_none()
        if not record:
            return False
        record.revoked = True
        await session.commit()
        return True
