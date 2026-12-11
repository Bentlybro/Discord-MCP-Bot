"""Async engine, session factory and schema initialisation."""
import logging
import os

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ..config.settings import settings
from .models import Base

logger = logging.getLogger(__name__)

if settings.database_url.startswith("sqlite") and ":///db/" in settings.database_url:
    os.makedirs("db", exist_ok=True)

engine = create_async_engine(settings.database_url, echo=False)

if engine.dialect.name == "sqlite":
    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record):
        # WAL lets reads proceed during writes; busy_timeout waits instead of
        # failing with "database is locked" under concurrent requests.
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db():
    """Create any missing tables. Safe to call on every start."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database initialized")
