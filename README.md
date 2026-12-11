# Discord MCP Bot

A hosted [Model Context Protocol](https://modelcontextprotocol.io) server that lets AI agents (Claude Code, Claude Desktop/claude.ai, Cursor, VS Code and any other remote-MCP client) read and work in your team's Discord server: read and search channels, summarise activity, post messages and files, start threads and forum posts, react, and ask questions.

Users sign in with **Discord**. There are no API keys to share. Each agent acts with the **intersection of the bot's and its user's Discord permissions**, so it can only see and do what that person already could.

## Connect an agent

```bash
claude mcp add --transport http discord https://YOUR_DOMAIN/mcp
```

Then run `/mcp` in Claude Code and choose **Authenticate**. Your browser opens Discord login, then a consent screen. Approve it and you're connected.

- **Claude Desktop / claude.ai:** Settings → Connectors → Add custom connector → `https://YOUR_DOMAIN/mcp`
- **Other clients:** add a remote (Streamable HTTP) MCP server at `https://YOUR_DOMAIN/mcp`. OAuth is discovered automatically.

In Discord, `/mcp connect` shows these instructions, `/mcp status` shows your account, and `/mcp logout` signs out every connected agent.

## Tools

| Area | Tools |
|------|-------|
| Reading | `get_discord_messages`, `get_message_by_url`, `get_message_by_id`, `get_pinned_messages`, `get_message_context`, `trace_reply_chain` |
| Search | `search_discord_messages`, `search_guild_messages`, `get_guild_activity_summary` |
| Channels & threads | `list_discord_channels`, `get_channel_info`, `list_archived_threads`, `create_thread` (incl. forum posts and private threads) |
| Posting | `send_discord_message`, `send_discord_file`, `ask_discord_question`, `edit_message`, `delete_message`, `add_reaction`, `dm_user` |
| Members | `list_guild_users`, `list_all_users` |
| Files | `download_attachment` |

Read tools are annotated `readOnlyHint`, so clients can auto-approve them. Write tools need approval.

## Security model

- **Discord-only login.** OAuth 2.1 authorization server with PKCE (S256, mandatory), dynamic client registration, exact redirect-URI matching, RFC 8707 resource indicators, and RFC 9728/8414 discovery.
- **Who can log in:** members of `ALLOWED_GUILDS` (optionally holding one of `REQUIRED_ROLE_IDS`). Membership and role are re-checked on every request, so someone who leaves the server or loses the role is cut off immediately.
- **Anti-phishing:** web redirect URIs are limited to `ALLOWED_REDIRECT_HOSTS` (default `claude.ai`, `claude.com`). Native and loopback clients always work. After Discord login, a consent screen shows the (unverified) client name and where it will redirect. Each step is bound to the browser that started it (cookie + CSRF token).
- **Per-user permissions** on every tool: a channel must be readable by both the bot and the user, and posting, threads, files and reactions need the user's own permission. Private threads need membership. `@everyone` and role pings only work if the user could do them.
- **Ownership:** agents can only edit or delete messages their own user's agent posted. Moderators with Manage Messages can edit or delete any bot post.
- **Tokens:** stored only as SHA-256 hashes. Refresh tokens rotate. Reusing an old refresh token or authorization code revokes the grant. Disabled users are rejected immediately.
- **Abuse limits per user:** 30 posts/min, 10 DMs/hour, 10 server-wide scans/min, 2 open `ask_discord_question` waits. On top of that, per-IP limits on auth and MCP endpoints.
- **Hardening:** security headers (CSP, frame-deny, no-referrer, HSTS), Origin validation on `/mcp`, streamed request size limits, a batch cap, periodic purge of expired OAuth rows, and no internal errors leaked to clients.
- Every agent post carries a footer like *"Sent by Alice's agent"*.

Admins can use `/mcp-admin users`, `/mcp-admin disable @user` (also revokes their sessions) and `/mcp-admin enable @user`.

## Deploy

1. **Discord Developer Portal**
   - Bot → enable the **Server Members** and **Message Content** privileged intents.
   - OAuth2 → Redirects → add `https://YOUR_DOMAIN/callback`.
   - Invite the bot with View Channels, Read Message History, Send Messages, Send Messages in Threads, Create Public/Private Threads, Attach Files, Add Reactions, and `applications.commands`.
2. **Configure:** `cp .env.example .env` and fill it in. `PUBLIC_DOMAIN` and `ALLOWED_GUILDS` are required. The server refuses to start without them.
3. **Run:**
   ```bash
   pip install -r requirements.txt
   python main.py
   ```
4. **Reverse proxy** (nginx, Caddy, Cloudflare Tunnel...) terminating HTTPS for `YOUR_DOMAIN` and forwarding to `API_HOST:API_PORT`. Set `FORWARDED_ALLOW_IPS` to the proxy's IP. Allow long requests (≥ 15 min read timeout) so `ask_discord_question` can wait for replies.

Run **one process**: short-lived login state and rate limits live in memory. SQLite (WAL mode) is the default and is plenty for a team. Point `DATABASE_URL` at Postgres if you ever need more.

## Development

```bash
pip install -r requirements-dev.txt
pytest
```

```
main.py                  entrypoint: runs the bot + HTTP server
src/app.py               FastAPI app factory
src/config/              settings (.env)
src/auth/                OAuth server: metadata, registration, authorize (Discord + consent), tokens, bearer
src/mcp/                 transport (/mcp), protocol (JSON-RPC), registry (@tool), args
src/mcp/tools/           one module per area: reading, search, channels, messaging, members, attachments
src/discord_bot/         gateway client, per-user access control, formatters, slash commands
src/database/            engine + models + repositories (users, oauth, sent_messages) + maintenance
src/web/                 middleware (headers, CORS, rate limits), health
```

To add a tool, write an `@tool(...)`-decorated async function in the right `src/mcp/tools/*.py` module. Look things up through `ctx.access` (never `ctx.client` directly) so permissions are enforced.

## License

MIT
