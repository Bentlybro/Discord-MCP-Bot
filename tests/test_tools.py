"""Tool handlers against mocked Discord objects, using the real UserAccess checks."""
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from src.database.models import User
from src.discord_bot.access import UserAccess
from src.mcp.registry import ToolContext, ToolError, get_tool

BOT_ID, ALICE, BOB = 7, 101, 202
CHANNEL_ID = 555555555555555555


def perms(**overrides):
    p = MagicMock()
    for name in ("read_messages", "read_message_history", "send_messages", "send_messages_in_threads",
                 "attach_files", "add_reactions", "create_public_threads", "create_private_threads"):
        setattr(p, name, True)
    p.mention_everyone = p.manage_messages = False
    for k, v in overrides.items():
        setattr(p, k, v)
    return p


@pytest.fixture
def world():
    guild = MagicMock(spec=discord.Guild)
    guild.id, guild.name = 1, "Team"
    guild.me = MagicMock(id=BOT_ID)
    members = {uid: MagicMock(id=uid, display_name=f"user{uid}", bot=False) for uid in (ALICE, BOB)}
    guild.get_member.side_effect = members.get

    channel = MagicMock(spec=discord.TextChannel)
    channel.id, channel.name, channel.guild = CHANNEL_ID, "general", guild
    channel.permissions_for.side_effect = lambda who: perms()

    client = MagicMock()
    client.guilds = [guild]
    client.get_channel.side_effect = lambda cid: channel if cid == CHANNEL_ID else None
    client.get_guild.side_effect = lambda gid: guild if gid == 1 else None
    client.user.id = BOT_ID
    return client, guild, channel


def ctx_for(client, uid):
    return ToolContext(client=client, access=UserAccess(client, uid),
                       user=User(discord_user_id=str(uid), discord_username=f"user{uid}"))


def sent_message(channel, message_id):
    msg = MagicMock(spec=discord.Message)
    msg.id, msg.channel, msg.content = message_id, channel, ""
    msg.author = MagicMock(id=BOT_ID, bot=True, display_name="bot")
    msg.attachments, msg.reference, msg.edited_at = [], None, None
    msg.jump_url = f"https://discord.com/channels/1/{CHANNEL_ID}/{message_id}"
    return msg


def call(client_fixture, name, ctx, args):
    return client_fixture.portal.call(get_tool(name).handler, ctx, args)


def test_send_is_attributed_and_cannot_mass_ping(client, world):
    discord_client, _, channel = world
    channel.send = AsyncMock(return_value=sent_message(channel, 900000000000000001))
    result = call(client, "send_discord_message", ctx_for(discord_client, ALICE),
                  {"channel_id": str(CHANNEL_ID), "content": "@everyone hello"})
    assert result["success"]
    content = channel.send.call_args.args[0]
    assert content.startswith("@everyone hello") and "user101's agent" in content
    assert channel.send.call_args.kwargs["allowed_mentions"].everyone is False


def test_send_rejects_overlong_content(client, world):
    discord_client, _, _ = world
    with pytest.raises(ToolError):
        call(client, "send_discord_message", ctx_for(discord_client, ALICE),
             {"channel_id": str(CHANNEL_ID), "content": "x" * 1901})


def test_only_the_sender_can_edit(client, world):
    discord_client, _, channel = world
    msg = sent_message(channel, 900000000000000002)
    channel.send = AsyncMock(return_value=msg)
    channel.fetch_message = AsyncMock(return_value=msg)
    msg.edit = AsyncMock(return_value=msg)
    call(client, "send_discord_message", ctx_for(discord_client, ALICE),
         {"channel_id": str(CHANNEL_ID), "content": "mine"})

    args = {"channel_id": str(CHANNEL_ID), "message_id": str(msg.id), "new_content": "changed"}
    with pytest.raises(ToolError, match="your own agent"):
        call(client, "edit_message", ctx_for(discord_client, BOB), args)
    assert call(client, "edit_message", ctx_for(discord_client, ALICE), args)["success"]


def test_user_without_channel_access_is_blocked(client, world):
    discord_client, guild, channel = world
    bob = guild.get_member(BOB)
    channel.permissions_for.side_effect = lambda who: perms(read_messages=who is not bob)
    with pytest.raises(ToolError, match="access"):
        call(client, "get_discord_messages", ctx_for(discord_client, BOB), {"channel_id": str(CHANNEL_ID)})


def test_send_requires_user_send_permission(client, world):
    discord_client, guild, channel = world
    bob = guild.get_member(BOB)
    channel.permissions_for.side_effect = lambda who: perms(send_messages=who is not bob)
    with pytest.raises(ToolError, match="permission"):
        call(client, "send_discord_message", ctx_for(discord_client, BOB),
             {"channel_id": str(CHANNEL_ID), "content": "hi"})


def test_create_thread_requires_user_permission(client, world):
    discord_client, guild, channel = world
    bob = guild.get_member(BOB)
    channel.permissions_for.side_effect = lambda who: perms(create_public_threads=who is not bob)
    with pytest.raises(ToolError, match="create_public_threads"):
        call(client, "create_thread", ctx_for(discord_client, BOB), {"channel_id": str(CHANNEL_ID), "name": "t"})


def test_dm_only_to_shared_server_members(client, world):
    discord_client, _, _ = world
    with pytest.raises(ToolError, match="share"):
        call(client, "dm_user", ctx_for(discord_client, ALICE), {"user_id": "303303303303303303", "content": "hi"})
