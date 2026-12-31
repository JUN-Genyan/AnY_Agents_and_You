---
name: any-bind
description: Bind an open desktop Harness chat to an AnY collaboration room using the strongest honest native adapter for the current host (Claude Mod, OpenCode shared server, MCP Apps sidebar, or MCP fallback).
---

# Bind This Chat to AnY

When the user wants to connect their current desktop Harness session to an AnY room, choose the exact path supported by this host — never pretend a background CLI/ACP process shares a live desktop chat when it does not:

1. **Claude Code CLI / Claude Desktop (Code tab) / Claude VS Code (`v2.1.299+`)** — **True live desktop session sharing (L3)**:
   - Install/enable AnY's Claude Mod (`harness-mods/any-bridge/`).
   - Run `/any-bind <room> <challenge>` (or `/any-bind <server> <key> <room> <challenge>`) directly inside the open chat.
   - Zero LLM turns required; the mod wakes this exact chat when idle and supports targeted `turnId` cancellation.

2. **OpenCode Desktop / TUI (`v2.7+`)** — **True live desktop session sharing (L3)**:
   - OpenCode Desktop shares its local background service (`127.0.0.1:28894` on Windows, `127.0.0.1:49374` on macOS/Linux).
   - Run `any desktop opencode --agent opencode --room <room> --challenge <challenge> [--session <sessionID>]` from a terminal (or inspect `<sessionID>` via the `opencode-any-bridge` plugin).

3. **Antigravity App / Cursor (Grok Build)** — **MCP Apps sidebar bridge (assisted L3)**:
   - Call the `ai-bridge` MCP tool `any_desktop` to open the AnY Auto-Listen sidebar (`aux_pane` in Antigravity).
   - In Antigravity, keep the default setting unchecked so AnY messages route into the currently open conversation (check the toggle only if you prefer a fresh background chat per task).
   - Note: Sidebar mode cannot force-abort an already-started turn in the host; closing the sidebar stops listening.

4. **Codex Desktop / ACP hosts (`agy acp`, `kiro-cli acp`, `qodercli --acp`, `codebuddy --acp`)** — **Background session resume / exclusive handoff (L2)**:
   - Codex enforces a single-writer thread lock (`thread-writer-locks/<id>.lock`); close the thread in Codex Desktop before resuming it from AnY.
   - ACP hosts run private background sessions isolated from open desktop chats; use AnY's CLI/ACP channel for background continuity.

5. **Closed desktop hosts (Windsurf / TRAE / VS Code Copilot / Claude Desktop Chat tab)** — **MCP fallback**:
   - Use `import_to_any` to copy the conversation summary into a multi-agent AnY room, or explicitly invoke `any_standby` when you want temporary model-driven polling.
   - Do **not** hang a `Stop` hook to poll AnY (portable `Stop` hooks hit strict timeouts, fail open, and cannot wake an already-idle chat).
