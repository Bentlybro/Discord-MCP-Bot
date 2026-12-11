"""Which user's agent sent each bot message (authorises edit/delete)."""
from typing import Optional

from sqlalchemy import select

from .core import Session
from .models import SentMessage


async def record(message_id: str, channel_id: str, discord_user_id: str):
    async with Session() as session:
        session.add(SentMessage(message_id=message_id, channel_id=channel_id, discord_user_id=discord_user_id))
        await session.commit()


async def owner_of(message_id: str) -> Optional[str]:
    async with Session() as session:
        result = await session.execute(
            select(SentMessage.discord_user_id).where(SentMessage.message_id == message_id)
        )
        return result.scalar_one_or_none()
