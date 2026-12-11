"""
MCP tools, grouped by area. Importing this package registers every tool.

  reading      read messages, pins, context, reply chains
  search       channel/server search and activity summaries
  channels     list channels, channel info, threads
  messaging    send, files, questions, edit/delete, reactions, DMs
  members      server member listings
  attachments  download attachments
"""
# Order here is the order clients see in tools/list.
from . import reading, search, channels, messaging, members, attachments  # noqa: F401,E402
