"""Compact, consistent dict representations of Discord objects for tool results."""
from typing import Optional

import discord


def format_message(message: discord.Message) -> dict:
    data = {
        "id": str(message.id),
        "author": message.author.display_name,
        "author_id": str(message.author.id),
        "content": message.content,
        "timestamp": message.created_at.isoformat(),
        "channel_id": str(message.channel.id),
        "channel_name": getattr(message.channel, "name", None),
    }
    if message.edited_at:
        data["edited_at"] = message.edited_at.isoformat()
    if message.author.bot:
        data["author_is_bot"] = True
    if message.attachments:
        data["attachment_count"] = len(message.attachments)
    if message.reference and message.reference.message_id:
        data["reply_to_message_id"] = str(message.reference.message_id)
        ref = message.reference.resolved
        if isinstance(ref, discord.Message):
            data["replied_to"] = {
                "author": ref.author.display_name,
                "content": ref.content[:300],
            }
    if isinstance(message.channel, discord.Thread) and message.channel.parent_id:
        data["thread_parent_id"] = str(message.channel.parent_id)
    return data


def format_message_full(message: discord.Message) -> dict:
    """format_message plus link, attachments, embeds and reactions."""
    data = format_message(message)
    data["url"] = message.jump_url
    data["attachments"] = [
        {"index": i, "filename": a.filename, "content_type": a.content_type, "size": a.size}
        for i, a in enumerate(message.attachments)
    ]
    data["embeds"] = [
        {k: v for k, v in {"title": e.title, "description": (e.description or "")[:500], "url": e.url}.items() if v}
        for e in message.embeds
    ]
    data["reactions"] = [{"emoji": str(r.emoji), "count": r.count} for r in message.reactions]
    if message.thread:
        data["thread_id"] = str(message.thread.id)
    return data


def format_user(member: discord.Member, include_roles: bool = False) -> dict:
    data = {
        "id": str(member.id),
        "username": member.name,
        "display_name": member.display_name,
        "is_bot": member.bot,
        "mention": member.mention,
    }
    if include_roles:
        data["joined_at"] = member.joined_at.isoformat() if member.joined_at else None
        data["roles"] = [r.name for r in member.roles if not r.is_default()]
    return data


def format_channel(channel: discord.TextChannel) -> dict:
    return {
        "id": str(channel.id),
        "name": channel.name,
        "type": "announcement" if channel.is_news() else "text",
        "category": channel.category.name if channel.category else None,
        "topic": channel.topic,
    }


def format_thread(thread: discord.Thread) -> dict:
    return {
        "id": str(thread.id),
        "name": thread.name,
        "type": "private_thread" if thread.is_private() else "thread",
        "parent_id": str(thread.parent_id),
        "parent_name": thread.parent.name if thread.parent else None,
        "archived": thread.archived,
        "locked": thread.locked,
        "message_count": thread.message_count,
        "created_at": thread.created_at.isoformat() if thread.created_at else None,
    }


def format_forum(forum: discord.ForumChannel, visible_posts: Optional[int] = None) -> dict:
    data = {
        "id": str(forum.id),
        "name": forum.name,
        "type": "forum",
        "category": forum.category.name if forum.category else None,
        "topic": forum.topic,
        "tags": [t.name for t in forum.available_tags],
    }
    if visible_posts is not None:
        data["active_post_count"] = visible_posts
    return data
