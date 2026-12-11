from unittest.mock import MagicMock

import discord
import pytest

from src.auth.security import is_safe_redirect_uri, valid_resource
from src.discord_bot.urls import parse_message_url
from src.mcp import args as a
from src.mcp.registry import ToolError
from src.web.rate_limit import RateLimiter


@pytest.mark.parametrize("uri,ok", [
    ("http://localhost:1234/cb", True),
    ("http://127.0.0.1/cb", True),
    ("https://claude.ai/api/mcp/auth_callback", True),
    ("https://evil.example/cb", False),  # not in ALLOWED_REDIRECT_HOSTS
    ("http://localhost:99999/cb", False),
    ("vscode://ms.copilot/cb", True),
    ("http://example.com/cb", False),
    ("javascript:alert(1)", False),
    ("data:text/html,x", False),
    ("https://a.test/cb#x", False),
    ("", False),
    (None, False),
])
def test_redirect_policy(uri, ok):
    assert is_safe_redirect_uri(uri) is ok


def test_loopback_redirect_any_port():
    from src.auth.security import redirect_matches
    assert redirect_matches("http://127.0.0.1:5555/cb", "http://127.0.0.1:1234/cb")
    assert not redirect_matches("http://127.0.0.1:5555/other", "http://127.0.0.1:1234/cb")
    assert not redirect_matches("https://claude.ai/x", "https://claude.ai/y")


def test_client_name_is_sanitised():
    from src.auth.security import clean_display_text
    assert clean_display_text("Claude\u202eedoC\n  Code", 100) == "ClaudeedoC Code"


def test_settings_require_guild_allowlist(monkeypatch):
    from src.config.settings import Settings
    monkeypatch.setenv("ALLOW_ANY_GUILD", "false")
    monkeypatch.setenv("ALLOWED_GUILDS", "")
    with pytest.raises(RuntimeError, match="ALLOWED_GUILDS"):
        Settings().validate()
    monkeypatch.setenv("ALLOWED_GUILDS", "123")
    Settings().validate()


def test_resource_indicator():
    assert valid_resource(None)
    assert valid_resource("https://mcp.example.test/mcp")
    assert valid_resource("https://mcp.example.test/")
    assert not valid_resource("https://other.test/mcp")


def test_parse_message_url():
    assert parse_message_url("https://discord.com/channels/1/2/3") == (1, 2, 3)
    assert parse_message_url("https://ptb.discord.com/channels/@me/2/3") == (None, 2, 3)
    assert parse_message_url("https://discordapp.com/channels/1/2/3/") == (1, 2, 3)
    assert parse_message_url("https://evil.com/channels/1/2/3") is None


def test_args():
    assert a.snowflake({"id": "123456789012345678"}, "id") == 123456789012345678
    assert a.snowflake({"id": 123456789012345678}, "id") == 123456789012345678
    assert a.snowflake({}, "id", required=False) is None
    with pytest.raises(ToolError):
        a.snowflake({"id": "12"}, "id")
    assert a.integer({"n": 500}, "n", 10, 1, 100) == 100
    assert a.integer({}, "n", 10, 1, 100) == 10
    with pytest.raises(ToolError):
        a.integer({"n": True}, "n", 10, 1, 100)
    with pytest.raises(ToolError):
        a.text({"t": "x" * 11}, "t", max_length=10)
    with pytest.raises(ToolError):
        a.text({"t": "  "}, "t")
    with pytest.raises(ToolError):
        a.boolean({"b": "yes"}, "b")


def test_rate_limiter():
    rl = RateLimiter()
    assert all(rl.allow("b", "ip", 3, 60) for _ in range(3))
    assert not rl.allow("b", "ip", 3, 60)
    assert rl.allow("b", "other-ip", 3, 60)


def _perms(read=True, send=True, **extra):
    p = MagicMock()
    p.read_messages = p.read_message_history = read
    p.send_messages = p.send_messages_in_threads = send
    for k, v in extra.items():
        setattr(p, k, v)
    return p


def test_user_access_requires_both_bot_and_user_permissions():
    from src.discord_bot.access import UserAccess

    user_id = 42
    guild = MagicMock(spec=discord.Guild)
    guild.id = 1
    member, me = MagicMock(id=user_id), MagicMock(id=7)
    guild.me = me
    guild.get_member.side_effect = lambda uid: member if uid == user_id else None
    channel = MagicMock(spec=discord.TextChannel)
    channel.id, channel.guild = 10, guild

    client = MagicMock()
    client.get_channel.return_value = channel
    access = UserAccess(client, user_id)

    channel.permissions_for.side_effect = lambda who: _perms(read=True)
    assert access.channel(10) is channel

    # User can't see the channel even though the bot can
    channel.permissions_for.side_effect = lambda who: _perms(read=who is me)
    assert access.channel(10) is None

    # Someone who isn't a member gets nothing
    assert UserAccess(client, 999).channel(10) is None


def test_allowed_mentions_follow_user_permission():
    from src.discord_bot.access import UserAccess

    guild = MagicMock(spec=discord.Guild)
    member = MagicMock()
    guild.get_member.return_value = member
    channel = MagicMock(spec=discord.TextChannel)
    channel.guild = guild
    channel.permissions_for.return_value = _perms(mention_everyone=False)
    mentions = UserAccess(MagicMock(), 1).allowed_mentions(channel)
    assert mentions.everyone is False and mentions.roles is False
