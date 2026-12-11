"""Periodic cleanup of expired OAuth rows so tables don't grow forever."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, exists, or_, select

from .core import Session
from .models import AuthorizationCode, OAuthClient, OAuthToken

logger = logging.getLogger(__name__)

CLEANUP_INTERVAL = timedelta(hours=6)
UNUSED_CLIENT_TTL = timedelta(days=7)


async def purge_expired() -> dict:
    # Stored datetimes are naive UTC on SQLite; compare with naive UTC.
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with Session() as session:
        # Keep used codes for a day after expiry so replays are still detected (and revoke).
        codes = await session.execute(delete(AuthorizationCode).where(
            AuthorizationCode.expires_at < now - timedelta(days=1)
        ))
        tokens = await session.execute(delete(OAuthToken).where(
            or_(
                OAuthToken.refresh_expires_at < now,
                and_(OAuthToken.revoked == True, OAuthToken.created_at < now - timedelta(days=30)),  # noqa: E712
            )
        ))
        clients = await session.execute(delete(OAuthClient).where(
            OAuthClient.created_at < now - UNUSED_CLIENT_TTL,
            ~exists(select(OAuthToken.id).where(OAuthToken.client_id == OAuthClient.client_id)),
        ))
        await session.commit()
    return {"codes": codes.rowcount, "tokens": tokens.rowcount, "clients": clients.rowcount}


async def run_periodically():
    while True:
        try:
            removed = await purge_expired()
            if any(removed.values()):
                logger.info(f"Purged expired OAuth rows: {removed}")
        except Exception as e:
            logger.error(f"OAuth cleanup failed: {e}", exc_info=True)
        await asyncio.sleep(CLEANUP_INTERVAL.total_seconds())
