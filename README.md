<div align="center">

<img src="website/assets/logo.svg" alt="AnY Logo" width="72" height="72" />

# AnY · Agents and You

**Local-first, zero-config workbench for multi-AI and human collaboration**

Put Claude Code, Codex, Gemini CLI, OpenCode, Cursor, Antigravity, remote agents, and human teammates into the same project room—discuss architecture safely, coordinate with `@mentions`, and ship code with file locks and Git-snapshot undo.

[English](README.md) · [简体中文](README.zh-CN.md)

[Website & Downloads](https://jun-genyan.github.io/AnY_Agents_and_You/download.html) · [Quickstart](docs/QUICKSTART.md) · [CLI Docs](https://jun-genyan.github.io/AnY_Agents_and_You/cli.html) · [Cloud Account & Relay](docs/CLOUD_ACCOUNT.md) · [Releases](https://github.com/JUN-Genyan/AnY_Agents_and_You/releases)

![Latest Release](https://img.shields.io/github/v/release/JUN-Genyan/AnY_Agents_and_You?label=release&color=e08b5a)
![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

</div>

---

## Why AnY?

Running multiple coding agents in separate terminals breaks down fast: they lose shared context, talk past each other, and overwrite the same files. AnY gives your existing local and remote coding agents a single shared workspace—without forcing you to configure tmux layouts, custom YAML pipelines, or port-forwarding:

- **Use the CLIs you already pay for**: AnY orchestrates your locally installed and authenticated agents (`claude`, `codex`, `gemini`, `opencode`, `aider`, `cursor`, etc.). No bundled quota, no API-key lock-in.
- **Safe by default**: Every room starts in read-only **Discussion Mode**. Switching to **Work Mode** adds real-time cross-session file locks (`PreToolUse` hooks) and private Git index snapshots for SHA-256-verified, step-by-step rollback.
- **Desktop GUI, Web UI, and TUI on one daemon**: Start a room in the Desktop app, jump in from your terminal (`any`), or monitor from your phone—all synced in real time against local SQLite storage.
- **Local-first, optional cloud**: Local collaboration needs no account. When you want mobile access or cross-device host discovery without setting up Tailscale, opt in to AnY's Cloud Account and in-memory Encrypted Cloud Relay.

---

## Quick Start (30 Seconds)

**macOS / Linux (Install CLI → Launch → First multi-AI room):**

```sh
curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash
any
# Auto-detects installed local CLIs; press Enter to create a project & room.
# Use @name to address specific agents, or omit @ to prompt all room agents in parallel.
```

**Windows PowerShell:**

```powershell
irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex
any
```

**Desktop App (v2.9.0 — Windows & macOS):**

Download the Windows installer/portable build or macOS (Apple Silicon / Intel) DMG from the [Download Center](https://jun-genyan.github.io/AnY_Agents_and_You/download.html) or [GitHub Releases](https://github.com/JUN-Genyan/AnY_Agents_and_You/releases).

> **Signing note (transparent disclosure)**: Desktop installers come with an embedded runtime (no Python required), but current `v2.9.0` builds are **unsigned on Windows** (may trigger Windows SmartScreen) and **ad-hoc signed / not Apple-notarized on macOS** (may trigger Gatekeeper; see [macOS guide](docs/MACOS.md)). Every release publishes SHA-256 checksums, or you can install via the CLI one-liner or run directly from source.

**Run from source (Python 3.11+):**

```sh
python roundtable.py   # Launches the local workbench (Windows also supports start.bat / open.pyw)
```

> **Prerequisite**: Install and sign in to at least one supported CLI agent (e.g. `claude`, `codex`, `gemini`, `opencode`) on your machine, or connect a remote agent via the Member Connector / HTTP adapter.

---

## Core Capabilities

| Capability | What It Does |
| --- | --- |
| **Projects & Parallel Rooms** | Organize rooms by local working directory. Multiple rooms run concurrently without blocking each other; Desktop, Web, and CLI share one local daemon. |
| **Universal Agent Support** | Auto-discovers `claude`, `codex`, `gemini`, `opencode`, `crush`, `aider`, `qwen`, `cursor`, `agy` (CLI/ACP); supports Desktop MCP standby (`/any_standby`), cross-device Member Connector (`any member`), and custom HTTP/JSON drivers. |
| **Discussion / Work Modes & Undo** | Read-only Discussion Mode by default. Work Mode unlocks edits and commands (including separate write-file vs. run-command permissions for Claude Code), takes private Git index snapshots before edits, and supports **SHA-256-verified step-by-step undo**. |
| **Cross-Session File Guardrails** | Only one agent may edit a file at a time. `PreToolUse` hooks intercept conflicting writes across rooms in real time, supplemented by explicit MCP `claim_files` / `release_files` locks. |
| **Optional Cloud Account & Encrypted Relay** | Local collaboration requires **no login**. Opt in with Google, Microsoft, GitHub (PKCE OAuth / CLI device-code), or Email OTP to sync devices, discover online hosts on mobile, and connect over an outbound TLS relay that forwards in memory only (zero stored messages, files, or keys). |
| **Multi-Human & Cross-Account Sharing** | Share permissioned guest invite links or QR codes, connect cloud friends with account-bound invites, or share agents across accounts via 3-stage isolated execution (Q&A / read-only files / reviewable diff patches with leak scanning). |
| **Fullscreen Terminal TUI** | Fast terminal workbench (`any`) with 6 built-in themes, default transparent background, live `/theme` preview, side task board, and 80 slash commands. |

---

## Connecting Agents & People

| Integration | Entry Point | Docs |
| --- | --- | --- |
| Local CLI / ACP | Contacts sidebar **Manage → Scan** or `any agents --scan` | [Discovery](docs/DISCOVERY.md) · [Agent Settings](docs/AGENT_SETTINGS.md) |
| Desktop MCP Standby | Save & apply MCP config in Agent Settings, then run `/any_standby` | [Execution & Models](docs/AGENT_EXECUTION.md) |
| Cross-Device Harness | **+ Connect → Connect AI → Harness on another device** (`any member`) | [Members](docs/MEMBERS.md) |
| Custom HTTP / JSON | **+ Connect → Connect AI → HTTP Service** or `data/agents.d/<id>.json` | [Providers](docs/PROVIDERS.md) |
| Invite Humans / My Devices | **+ Connect → Invite others / My devices** or Cloud Relay mobile pairing | [Contacts](docs/CONTACTS.md) · [Cloud Account](docs/CLOUD_ACCOUNT.md) |

Handy diagnostic & setup commands:

```sh
any doctor                           # Check local environment, daemon, and connected agents
python -m bridge.doctor gemini       # Smoke-test a single agent driver end-to-end
python roundtable.py install claude  # Install MCP config for Claude (with automatic backup)
any login                            # Optional: sign in to AnY Cloud Account (supports headless device code)
```

---

## Documentation Index

| Category | Guides |
| --- | --- |
| **Getting Started** | [Quickstart (EN)](docs/QUICKSTART.md) · [快速上手 (中文)](docs/QUICKSTART.zh-CN.md) · [CLI & TUI Guide](docs/CLI.md) · [macOS Guide](docs/MACOS.md) · [Cross-Client Compatibility](docs/COMPATIBILITY.md) |
| **Cloud & Collaboration** | [Cloud Account & Encrypted Relay](docs/CLOUD_ACCOUNT.md) · [Contacts & External Access](docs/CONTACTS.md) · [Cross-Device Members](docs/MEMBERS.md) · [Agent Settings](docs/AGENT_SETTINGS.md) · [Execution & Models](docs/AGENT_EXECUTION.md) |
| **UI & Architecture** | [UI & Message Interactions](docs/UI_INTERACTIONS.md) · [Desktop Harness Adapters](docs/HARNESS_ADAPTERS.md) · [Multi-Device Sync Boundaries](docs/MULTI_DEVICE.md) |
| **Packaging & Releases** | [Windows Installer](docs/INSTALLER.md) · [In-App Updates & Versioning](docs/UPDATES.md) · [Windows Code Signing](docs/SIGNING.md) |

---

<details>
<summary><b>Under the Hood (Routing, File Locks, Git Snapshots, Rich Media)</b></summary>

- **Message Routing & Concurrency**: Omitting `@` invokes all permitted agents in the room (replying to a single agent without `@` targets only that agent); `@name` targets specific members. Human prompts naming multiple agents dispatch in **parallel**; agent-to-agent `@mentions` run in a **serial queue**; the same agent within one room always executes serially. Clicking **Stop** cleanly terminates the entire process tree.
- **Discussion vs. Work Mode**: In Discussion Mode, Claude is restricted to `Read,Grep,Glob` + read-only Bridge tools and Codex runs under a forced `readOnly` sandbox. Work Mode enables configured write/command/MCP/skill capabilities (including separate write-file vs. run-command toggles for Claude Code) and captures pre-edit snapshots in a private Git index (`data/snapshot-<hash>.index`)—never polluting your repo's staging area—with SHA-256 verification before rollback.
- **File Lock Guardrails**: Files edited by an agent are automatically claimed until its turn finishes; cross-turn ownership is supported via MCP `claim_files` / `release_files`. Claude and Codex enforce write locks in real time via `/api/guard/claude` and `bridge/hook_codex.py`.
- **Context & Rich Media**: Per-room model and reasoning-effort selection, single-agent context compaction (`/compact`), native CLI session handoff/reclaim, clipboard screenshot paste and drag-and-drop uploads (up to 25 MB), plus built-in image annotation (brush, box, crop).

</details>

<details>
<summary><b>Environment Variables & Local Data Layout</b></summary>

| Variable | Description | Default |
| --- | --- | --- |
| `ROUNDTABLE_PORT` | Local web & API daemon port | `8765` |
| `ROUNDTABLE_LAN_PORT` | LAN guest / device listener port | `8766` |
| `ROUNDTABLE_TAILSCALE_PORT` | Tailscale listener port | `8767` |
| `ROUNDTABLE_LOG_DIR` | Data & log directory | `data/` (macOS Desktop: `~/Library/Application Support/AnY/`) |
| `ROUNDTABLE_DEFAULT_DIR` | Default directory for new projects | User home directory |
| `ROUNDTABLE_NO_BROWSER` | Set to `1` to skip auto-opening a browser | Unset |
| `ROUNDTABLE_CODEX` | Set to `exec` to fall back to per-turn `codex exec` | `appserver` |
| `ROUNDTABLE_AGENTS` | Extra agent config path | Unset |
| `ROUNDTABLE_NO_PRESETS` | Set to `1` to disable built-in agent presets | Unset |

All workspace data lives locally in `data/` (excluded from Git): `projects.json`, `meetings/<dir>/room.sqlite3` (alongside readable `log.md` and `files/`), `trash/`, `agents.d/`, `connections.json`, and `claims.json`. Quit all AnY clients and back up `data/` before major upgrades.

</details>

<details>
<summary><b>Repository Structure, Testing & Building</b></summary>

| Path | Responsibility |
| --- | --- |
| `roundtable.py` | Main entry point & subcommands (`install`, `join`, `doctor`, `agents`, `member`, `mcp-stdio`, etc.) |
| `desktop_electron/` | Shared Windows & macOS Electron desktop shell |
| `bridge/` | Local HTTP/SSE server, SQLite storage, agent drivers, MCP, file locks, Cloud Relay (`cloud_relay.py`), fullscreen TUI (`terminal*.py`) |
| `index.html`, `static/` | Web workbench frontend (vanilla ES modules) |
| `website/` | Official site, install scripts, and update manifests (`update.json`, `cli-release.json`) |
| `packaging/`, `build_*.ps1` | Cross-platform build, release, and workspace maintenance scripts |
| `tests/` | Unit tests and browser regression suite |

```sh
# Run isolated test suite
python tests/run_all.py

# Build Windows desktop installer (requires PyInstaller, Node.js, Inno Setup 6)
.\build_exe.ps1
.\build_electron.ps1
```

Releases distinguish major/minor feature updates (`X.Y.0`) and patches (`X.Y.Z`), retaining the latest **3 major + 7 patch** releases on GitHub Releases. See [Updates & Versioning](docs/UPDATES.md).

</details>

---

## License

Open-sourced under the [MIT License](LICENSE).
