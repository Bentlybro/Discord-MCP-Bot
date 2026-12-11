from urllib.parse import parse_qs, urlparse

from tests.conftest import BLOCKED_USER
from tests.helpers import REDIRECT, authorize_params, consent_fields, full_login, login_to_consent, pkce, register

BASE = "https://mcp.example.test"


def test_discovery_documents(client):
    prm = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert prm["resource"] == f"{BASE}/mcp"
    assert prm["authorization_servers"] == [BASE]
    assert client.get("/.well-known/oauth-protected-resource").json() == prm

    asm = client.get("/.well-known/oauth-authorization-server").json()
    assert asm["issuer"] == BASE
    assert asm["code_challenge_methods_supported"] == ["S256"]
    assert asm["token_endpoint_auth_methods_supported"] == ["none"]
    assert client.get("/.well-known/openid-configuration").json() == asm


def test_mcp_requires_auth_with_resource_metadata_hint(client):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == f'Bearer resource_metadata="{BASE}/.well-known/oauth-protected-resource/mcp"'


def test_registration_rejects_unsafe_redirects(client):
    for uri in ["http://evil.example/cb", "javascript:alert(1)", "https://x.test/cb#frag", "https://user:pw@x.test/cb"]:
        r = client.post("/register", json={"redirect_uris": [uri]})
        assert r.status_code == 400, uri
    assert client.post("/register", json={"redirect_uris": []}).status_code == 400
    assert client.post("/register", json={"redirect_uris": ["cursor://anysphere.cursor-retrieval/oauth"]}).status_code == 201
    assert client.post("/register", json={"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]}).status_code == 201


def test_full_flow_and_token_use(client):
    client_id, _, tokens = full_login(client)
    assert tokens["token_type"] == "Bearer" and tokens["refresh_token"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    r = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                                   "params": {"protocolVersion": "2025-06-18"}})
    assert r.status_code == 200
    assert r.json()["result"]["protocolVersion"] == "2025-06-18"


def test_authorize_rejects_unregistered_redirect_without_redirecting(client):
    client_id = register(client)
    _, challenge = pkce()
    r = client.get("/authorize", params=authorize_params(client_id, challenge, redirect="https://evil.test/cb"),
                   follow_redirects=False)
    assert r.status_code == 400
    assert "location" not in r.headers


def test_authorize_requires_pkce(client):
    client_id = register(client)
    params = authorize_params(client_id, "x" * 43)
    del params["code_challenge"]
    r = client.get("/authorize", params=params, follow_redirects=False)
    assert r.status_code == 302
    assert parse_qs(urlparse(r.headers["location"]).query)["error"] == ["invalid_request"]

    r = client.get("/authorize", params={**authorize_params(client_id, "x" * 43), "code_challenge_method": "plain"},
                   follow_redirects=False)
    assert parse_qs(urlparse(r.headers["location"]).query)["error"] == ["invalid_request"]


def test_user_outside_team_server_is_refused(client):
    client_id = register(client)
    _, challenge = pkce()
    r = login_to_consent(client, client_id, challenge, discord_user_id=BLOCKED_USER)
    assert r.status_code == 403


def test_consent_deny_returns_access_denied(client):
    client_id = register(client)
    _, challenge = pkce()
    r = login_to_consent(client, client_id, challenge)
    r = client.post("/authorize/consent", data={**consent_fields(r.text), "decision": "deny"}, follow_redirects=False)
    assert parse_qs(urlparse(r.headers["location"]).query)["error"] == ["access_denied"]


def test_consent_requires_same_browser(client):
    client_id = register(client)
    _, challenge = pkce()
    r = login_to_consent(client, client_id, challenge)
    fields = consent_fields(r.text)
    client.cookies.clear()
    r = client.post("/authorize/consent", data={**fields, "decision": "allow"}, follow_redirects=False)
    assert r.status_code == 400
    assert "location" not in r.headers


def test_consent_csrf_token_checked(client):
    client_id = register(client)
    _, challenge = pkce()
    r = login_to_consent(client, client_id, challenge)
    fields = consent_fields(r.text)
    r = client.post("/authorize/consent", data={**fields, "csrf_token": "wrong", "decision": "allow"},
                    follow_redirects=False)
    assert r.status_code == 400


def _code(client, client_id, challenge):
    r = login_to_consent(client, client_id, challenge)
    r = client.post("/authorize/consent", data={**consent_fields(r.text), "decision": "allow"}, follow_redirects=False)
    return parse_qs(urlparse(r.headers["location"]).query)["code"][0]


def test_token_checks_verifier_client_and_redirect(client):
    client_id = register(client)
    verifier, challenge = pkce()
    code = _code(client, client_id, challenge)
    base = {"grant_type": "authorization_code", "code": code, "client_id": client_id,
            "redirect_uri": REDIRECT, "code_verifier": verifier}

    assert client.post("/token", data={**base, "code_verifier": "x" * 50}).json()["error"] == "invalid_grant"
    assert client.post("/token", data={**base, "client_id": register(client)}).json()["error"] == "invalid_grant"
    assert client.post("/token", data={**base, "redirect_uri": "http://localhost:1/other"}).json()["error"] == "invalid_grant"
    ok = client.post("/token", data=base)
    assert ok.status_code == 200
    assert ok.headers["cache-control"] == "no-store"


def test_code_replay_revokes_issued_tokens(client):
    client_id = register(client)
    verifier, challenge = pkce()
    code = _code(client, client_id, challenge)
    data = {"grant_type": "authorization_code", "code": code, "client_id": client_id,
            "redirect_uri": REDIRECT, "code_verifier": verifier}
    tokens = client.post("/token", data=data).json()
    assert client.post("/token", data=data).json()["error"] == "invalid_grant"
    r = client.post("/mcp", headers={"Authorization": f"Bearer {tokens['access_token']}"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 401


def test_refresh_rotation_and_reuse_detection(client):
    from src.auth import state

    client_id, _, tokens = full_login(client)
    first_refresh = tokens["refresh_token"]
    r = client.post("/token", data={"grant_type": "refresh_token", "refresh_token": first_refresh, "client_id": client_id})
    assert r.status_code == 200
    new = r.json()
    assert new["refresh_token"] != first_refresh

    # Within the grace window, reuse is rejected but doesn't kill the new session.
    assert client.post("/token", data={"grant_type": "refresh_token", "refresh_token": first_refresh}).status_code == 400
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert client.post("/mcp", headers={"Authorization": f"Bearer {new['access_token']}"}, json=ping).status_code == 200

    # After the grace window, reuse revokes the whole grant.
    state.recently_rotated._data.clear()
    assert client.post("/token", data={"grant_type": "refresh_token", "refresh_token": first_refresh}).status_code == 400
    assert client.post("/mcp", headers={"Authorization": f"Bearer {new['access_token']}"}, json=ping).status_code == 401


def test_refresh_denied_after_leaving_server(client, bot):
    from tests.conftest import ALLOWED_USER
    client_id, _, tokens = full_login(client)
    bot.allowed.discard(ALLOWED_USER)
    try:
        r = client.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
        assert r.status_code == 400
    finally:
        bot.allowed.add(ALLOWED_USER)


def test_revoke(client):
    _, _, tokens = full_login(client)
    assert client.post("/revoke", data={"token": tokens["access_token"]}).status_code == 200
    r = client.post("/mcp", headers={"Authorization": f"Bearer {tokens['access_token']}"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 401


def test_purge_expired_runs(client):
    from src.database.maintenance import purge_expired
    assert set(client.portal.call(purge_expired)) == {"codes", "tokens", "clients"}


def test_foreign_origin_rejected_on_mcp(client):
    r = client.post("/mcp", headers={"Origin": "https://evil.test"}, json={})
    assert r.status_code == 403


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "strict-transport-security" in r.headers
