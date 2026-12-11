import pytest

from src.mcp.registry import all_tools
from tests.helpers import full_login


@pytest.fixture(scope="module")
def auth(client):
    _, _, tokens = full_login(client)
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def rpc(client, auth, method, params=None, id_=1):
    body = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        body["params"] = params
    return client.post("/mcp", headers=auth, json=body)


def test_initialize_negotiates_version(client, auth):
    r = rpc(client, auth, "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]
    assert r["protocolVersion"] == "2025-11-25"
    assert r["capabilities"] == {"tools": {"listChanged": False}}


def test_notification_gets_202(client, auth):
    r = client.post("/mcp", headers=auth, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r.status_code == 202 and not r.content


def test_ping_and_unknown_method(client, auth):
    assert rpc(client, auth, "ping").json()["result"] == {}
    assert rpc(client, auth, "nope").json()["error"]["code"] == -32601


def test_parse_error_and_invalid_request(client, auth):
    r = client.post("/mcp", headers={**auth, "Content-Type": "application/json"}, content=b"{not json")
    assert r.json()["error"]["code"] == -32700
    assert client.post("/mcp", headers=auth, json={"id": 1}).json()["error"]["code"] == -32600


def test_batch(client, auth):
    r = client.post("/mcp", headers=auth, json=[
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ])
    assert [m["id"] for m in r.json()] == [1]


def test_get_mcp_is_405(client):
    assert client.get("/mcp").status_code == 405


def test_tools_list_schemas_are_consistent(client, auth):
    tools = rpc(client, auth, "tools/list").json()["result"]["tools"]
    assert len(tools) == len(all_tools()) >= 20
    for t in tools:
        schema = t["inputSchema"]
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert set(schema.get("required", [])) <= set(schema["properties"]), t["name"]
        assert t["description"] and t["title"]


def test_tool_errors_are_tool_results(client, auth):
    r = rpc(client, auth, "tools/call", {"name": "get_discord_messages", "arguments": {"channel_id": "abc"}}).json()
    assert r["result"]["isError"] is True
    assert "Discord ID" in r["result"]["content"][0]["text"]

    # FakeBot grants no channels, so a valid ID is "not accessible"
    r = rpc(client, auth, "tools/call", {"name": "get_discord_messages",
                                         "arguments": {"channel_id": "123456789012345678"}}).json()
    assert r["result"]["isError"] is True and "access" in r["result"]["content"][0]["text"]

    r = rpc(client, auth, "tools/call", {"name": "get_discord_messages",
                                         "arguments": {"channel_id": "123456789012345678", "bogus": 1}}).json()
    assert r["result"]["isError"] is True

    assert rpc(client, auth, "tools/call", {"name": "nope"}).json()["error"]["code"] == -32602


def test_oversized_chunked_body_rejected(client, auth, monkeypatch):
    from src.mcp import transport
    monkeypatch.setattr(transport, "MAX_BODY_BYTES", 100)

    def chunks():
        for _ in range(10):
            yield b"x" * 50

    r = client.post("/mcp", headers={**auth, "Content-Type": "application/json"}, content=chunks())
    assert r.status_code == 413


def test_per_user_tool_rate_limit(client, auth, monkeypatch):
    from src.mcp import protocol
    from src.mcp.registry import get_tool
    from src.web.rate_limit import RateLimiter
    monkeypatch.setattr(protocol, "_tool_limiter", RateLimiter())
    monkeypatch.setattr(get_tool("search_guild_messages"), "rate_limit", ("scans", 2, 60))
    call = {"name": "search_guild_messages", "arguments": {"guild_id": "123456789012345678", "query": "x"}}
    texts = [rpc(client, auth, "tools/call", call).json()["result"]["content"][0]["text"] for _ in range(3)]
    assert "Rate limit" not in texts[1] and "Rate limit" in texts[2]


def test_list_channels_with_no_guilds(client, auth):
    r = rpc(client, auth, "tools/call", {"name": "list_discord_channels", "arguments": {}}).json()
    assert r["result"]["isError"] is False
    assert '"guilds": []' in r["result"]["content"][0]["text"]
