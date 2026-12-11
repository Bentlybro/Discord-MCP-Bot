"""Posting: messages, files, questions, edits/deletes, reactions and DMs. All posts are attributed."""
import asyncio
import base64
import binascii
import io
import re

import discord

from ...database import sent_messages
from ...discord_bot.formatters import format_message
from .. import args as a
from ..registry import CHANNEL_ID, DESTRUCTIVE, DMS, MESSAGE_ID, POSTS, WRITE, ToolContext, ToolError, snowflake_prop, tool
from ._common import attributed, check_content, fetch_message, messageable, record_owner

_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._ -]")
MAX_PENDING_QUESTIONS = 2  # per user; each holds a request open and a gateway listener
_pending_questions: dict = {}


def _sendable(ctx: ToolContext, channel_id: int):
    chan = messageable(ctx, channel_id)
    if not ctx.access.can_send(chan):
        raise ToolError("You or the bot don't have permission to post in this channel")
    if isinstance(chan, discord.Thread) and chan.locked:
        raise ToolError("This thread is locked")
    return chan


async def _reply_target(chan, args):
    reply_id = a.snowflake(args, "reply_to_message_id", required=False)
    return await fetch_message(chan, reply_id) if reply_id else None


@tool(
    "send_discord_message",
    "Send a message",
    "Post a message (Discord markdown, up to 1900 characters) in a channel or thread, optionally as a reply. "
    "A footer shows which user's agent sent it. Only send when the user asked you to.",
    {
        "channel_id": CHANNEL_ID,
        "content": {"type": "string", "minLength": 1, "maxLength": 1900, "description": "Message text"},
        "reply_to_message_id": {**MESSAGE_ID, "description": "Reply to this message (optional)"},
    },
    required=["channel_id", "content"],
    annotations=WRITE,
    rate_limit=POSTS,
)
async def send_discord_message(ctx: ToolContext, args):
    chan = _sendable(ctx, a.snowflake(args, "channel_id"))
    content = a.text(args, "content")
    check_content(content)
    reference = await _reply_target(chan, args)
    sent = await chan.send(attributed(ctx, content), reference=reference, allowed_mentions=ctx.access.allowed_mentions(chan))
    await record_owner(ctx, sent)
    return {"success": True, "message": format_message(sent), "url": sent.jump_url}


@tool(
    "send_discord_file",
    "Send a file",
    "Upload a file (report, log, code, image...) to a channel or thread. Send text files as plain "
    "text; for binary files base64-encode the content and set is_base64=true. Size limit is the "
    "server's upload limit (usually 10 MB).",
    {
        "channel_id": CHANNEL_ID,
        "filename": {"type": "string", "minLength": 1, "maxLength": 100, "description": "File name with extension, e.g. report.md"},
        "file_content": {"type": "string", "description": "Plain text, or base64 when is_base64 is true"},
        "is_base64": {"type": "boolean", "description": "file_content is base64-encoded binary (default false)"},
        "content": {"type": "string", "maxLength": 1900, "description": "Message text to go with the file (optional)"},
        "reply_to_message_id": {**MESSAGE_ID, "description": "Reply to this message (optional)"},
    },
    required=["channel_id", "filename", "file_content"],
    annotations=WRITE,
    rate_limit=POSTS,
)
async def send_discord_file(ctx: ToolContext, args):
    chan = _sendable(ctx, a.snowflake(args, "channel_id"))
    if not chan.permissions_for(chan.guild.me).attach_files or not ctx.access.has(chan, "attach_files"):
        raise ToolError("You or the bot can't attach files in this channel")

    filename = _SAFE_FILENAME.sub("_", a.text(args, "filename", max_length=100)).strip(" .") or "file.txt"
    raw = a.text(args, "file_content", allow_empty=True)
    if a.boolean(args, "is_base64", False):
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise ToolError("file_content is not valid base64")
    else:
        data = raw.encode("utf-8")
    if len(data) > chan.guild.filesize_limit:
        raise ToolError(f"File is {len(data):,} bytes; this server's limit is {chan.guild.filesize_limit:,}")

    content = a.text(args, "content", required=False, allow_empty=True) or ""
    check_content(content)
    reference = await _reply_target(chan, args)
    sent = await chan.send(
        attributed(ctx, content),
        file=discord.File(io.BytesIO(data), filename=filename),
        reference=reference,
        allowed_mentions=ctx.access.allowed_mentions(chan),
    )
    await record_owner(ctx, sent)
    return {"success": True, "message": format_message(sent), "url": sent.jump_url, "file": {"filename": filename, "size": len(data)}}


@tool(
    "ask_discord_question",
    "Ask and wait for a reply",
    "Post a question and wait (up to `timeout` seconds) for the next human message in that channel, "
    "optionally only from one user. Use when you need an answer before continuing.",
    {
        "channel_id": CHANNEL_ID,
        "question": {"type": "string", "minLength": 1, "maxLength": 1900, "description": "Question to post"},
        "timeout": {"type": "integer", "minimum": 10, "maximum": 900, "description": "Seconds to wait (default 300, max 900)"},
        "target_user_id": snowflake_prop("Only accept a reply from this user (optional)"),
    },
    required=["channel_id", "question"],
    annotations=WRITE,
    rate_limit=POSTS,
)
async def ask_discord_question(ctx: ToolContext, args):
    chan = _sendable(ctx, a.snowflake(args, "channel_id"))
    question = a.text(args, "question")
    check_content(question)
    timeout = a.integer(args, "timeout", 300, 10, 900)
    target = a.snowflake(args, "target_user_id", required=False)

    uid = ctx.discord_user_id
    if _pending_questions.get(uid, 0) >= MAX_PENDING_QUESTIONS:
        raise ToolError(f"You already have {MAX_PENDING_QUESTIONS} questions waiting for replies")

    asked = await chan.send(attributed(ctx, question, "Asked"), allowed_mentions=ctx.access.allowed_mentions(chan))
    await record_owner(ctx, asked)

    def is_answer(m: discord.Message) -> bool:
        return m.channel.id == chan.id and not m.author.bot and (target is None or m.author.id == target)

    _pending_questions[uid] = _pending_questions.get(uid, 0) + 1
    try:
        reply = await ctx.client.wait_for("message", check=is_answer, timeout=timeout)
    except asyncio.TimeoutError:
        raise ToolError(f"No reply within {timeout} seconds (question message id {asked.id})")
    finally:
        _pending_questions[uid] -= 1
        if not _pending_questions[uid]:
            del _pending_questions[uid]
    return {"success": True, "question_message_id": str(asked.id), "response": format_message(reply)}


async def _own_bot_message(ctx: ToolContext, args, editing: bool):
    chan = messageable(ctx, a.snowflake(args, "channel_id"))
    if editing and not ctx.access.can_send(chan):
        raise ToolError("You can't post in this channel, so you can't edit messages there either")
    message = await fetch_message(chan, a.snowflake(args, "message_id"))
    if message.author.id != ctx.client.user.id:
        raise ToolError("Only messages posted by this bot can be changed")
    owner = await sent_messages.owner_of(str(message.id))
    if owner != ctx.discord_user_id and not ctx.access.has(chan, "manage_messages"):
        raise ToolError("You can only change messages your own agent posted")
    return chan, message


@tool(
    "edit_message",
    "Edit a message",
    "Edit a message that your agent posted earlier (moderators can edit any bot post).",
    {
        "channel_id": CHANNEL_ID,
        "message_id": MESSAGE_ID,
        "new_content": {"type": "string", "minLength": 1, "maxLength": 1900, "description": "Replacement text"},
    },
    required=["channel_id", "message_id", "new_content"],
    annotations=WRITE,
    rate_limit=POSTS,
)
async def edit_message(ctx: ToolContext, args):
    chan, message = await _own_bot_message(ctx, args, editing=True)
    content = a.text(args, "new_content")
    check_content(content)
    edited = await message.edit(content=attributed(ctx, content), allowed_mentions=ctx.access.allowed_mentions(chan))
    return {"success": True, "message": format_message(edited)}


@tool(
    "delete_message",
    "Delete a message",
    "Delete a message that your agent posted earlier (moderators can delete any bot post). Cannot be undone.",
    {"channel_id": CHANNEL_ID, "message_id": MESSAGE_ID},
    required=["channel_id", "message_id"],
    annotations=DESTRUCTIVE,
    rate_limit=POSTS,
)
async def delete_message(ctx: ToolContext, args):
    _chan, message = await _own_bot_message(ctx, args, editing=True)
    await message.delete()
    return {"success": True, "deleted_message_id": str(message.id)}


@tool(
    "add_reaction",
    "React to a message",
    "Add an emoji reaction to a message, e.g. ✅ to acknowledge. Use a Unicode emoji or a custom one as <:name:id>.",
    {
        "channel_id": CHANNEL_ID,
        "message_id": MESSAGE_ID,
        "emoji": {"type": "string", "minLength": 1, "maxLength": 100, "description": "Emoji to react with"},
    },
    required=["channel_id", "message_id", "emoji"],
    annotations=WRITE,
    rate_limit=POSTS,
)
async def add_reaction(ctx: ToolContext, args):
    chan = messageable(ctx, a.snowflake(args, "channel_id"))
    if not ctx.access.has(chan, "add_reactions") or not chan.permissions_for(chan.guild.me).add_reactions:
        raise ToolError("You or the bot can't add reactions in this channel")
    message = await fetch_message(chan, a.snowflake(args, "message_id"))
    emoji = a.text(args, "emoji", max_length=100).strip()
    try:
        await message.add_reaction(emoji)
    except discord.HTTPException:
        raise ToolError(f"Discord rejected the emoji {emoji!r}")
    return {"success": True}


@tool(
    "dm_user",
    "Direct-message a member",
    "Send a direct message to a member of a server you share with the bot. Fails if they've disabled DMs. "
    "A footer shows which user's agent sent it.",
    {
        "user_id": snowflake_prop("Discord user ID (from list_guild_users)"),
        "content": {"type": "string", "minLength": 1, "maxLength": 1900, "description": "Message text"},
    },
    required=["user_id", "content"],
    annotations=WRITE,
    rate_limit=DMS,
)
async def dm_user(ctx: ToolContext, args):
    target_id = a.snowflake(args, "user_id")
    content = a.text(args, "content")
    check_content(content)
    member = next((m for g in ctx.access.guilds() if (m := g.get_member(target_id))), None)
    if member is None:
        raise ToolError("User not found in any server you share with the bot")
    if member.bot:
        raise ToolError("Can't DM bots")
    try:
        sent = await member.send(attributed(ctx, content), allowed_mentions=discord.AllowedMentions.none())
    except discord.Forbidden:
        raise ToolError("Can't DM this user (they may have DMs disabled)")
    return {"success": True, "message_id": str(sent.id), "recipient": {"id": str(member.id), "display_name": member.display_name}}
