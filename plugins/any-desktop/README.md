# AnY Desktop Collaboration Plugin (`Agent Plugins v1.1.0`)

Portable [Agent Plugins v1.1.0](https://agent-plugins.org/specification) distribution package for AnY desktop integration.

## What is included

- `plugin.json`: Strict v1.1.0 manifest (`https://agent-plugins.org/schemas/1.1.0/plugin.schema.json`).
- `mcp.json`: Portable Streamable HTTP MCP definition for local AnY (`http://127.0.0.1:8765/mcp`). Configure the per-agent Bearer key in AnY's Agent Settings (never hardcoded in this package).
- `skills/any-bind/SKILL.md`: Cross-host binding guide routing each desktop Harness to its honest highest capability (Claude Mod, OpenCode shared server, MCP Apps sidebar, exclusive L2 handoff, or MCP fallback).

## Why no `hooks.json` with a long-polling `Stop` hook?

By the Agent Plugins v1.1.0 specification, `Stop` hooks are short-lived synchronous processes subject to strict host timeouts (e.g. 30 s fail-open in Antigravity, 5 s in Grok Build), do not fire on aborts, and cannot asynchronously wake an already-idle session. Zero-standby idle wakeup is handled by host-native adapters (`harness-mods/any-bridge/` for Claude Code/Desktop Code tab, and `bridge/opencode_desktop.py` for OpenCode Desktop).
