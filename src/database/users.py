"""User accounts (one per Discord user who has logged in)."""
import logging
from typing import List, Optional

from sqlalchemy import select

from .core import Session
from .models import User

logger = logging.getLogger(__name__)


async def get_by_id(user_id: int) -> Optional[User]:
    async with Session() as session:
        return await session.get(User, user_id)


async def get_by_discord_id(discord_user_id: str) -> Optional[User]:
    async with Session() as session:
        result = await session.execute(select(User).where(User.discord_user_id == discord_user_id))
        return result.scalar_one_or_none()


async def get_or_create(discord_user_id: str, discord_username: str) -> User:
    """Find the user for a Discord account (refreshing the stored name), creating it on first login."""
    async with Session() as session:
        result = await session.execute(select(User).where(User.discord_user_id == discord_user_id))
        user = result.scalar_one_or_none()
        if user:
            if user.discord_username != discord_username:
                user.discord_username = discord_username
                await session.commit()
            return user

        user = User(
            discord_user_id=discord_user_id,
            discord_username=discord_username,
            api_key_hash=User.unusable_key_hash(),
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        logger.info(f"Created user for Discord ID {discord_user_id}")
        return user


async def set_active(discord_user_id: str, active: bool) -> Optional[User]:
    async with Session() as session:
        result = await session.execute(select(User).where(User.discord_user_id == discord_user_id))
        user = result.scalar_one_or_none()
        if user:
            user.is_active = active
            await session.commit()
        return user


async def record_usage(user_id: int):
    async with Session() as session:
        user = await session.get(User, user_id)
        if user:
            user.update_usage()
            await session.commit()


async def list_all() -> List[User]:
    async with Session() as session:
        result = await session.execute(select(User).order_by(User.created_at.desc()))
        return list(result.scalars().all())
