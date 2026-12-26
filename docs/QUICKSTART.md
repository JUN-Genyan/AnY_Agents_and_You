# AnY Quickstart Guide

[English](QUICKSTART.md) · [简体中文](QUICKSTART.zh-CN.md)

This guide walks you from installation to your first multi-agent session across **AnY Desktop**, the **Fullscreen CLI/TUI (`any`)**, **Multi-Agent Safety Guardrails**, and optional **Cloud Account & Encrypted Cloud Relay** (v2.9.0).

---

## Three Concepts to Know

- **Contacts**: AI agents (local CLIs, desktop MCP standby, remote harnesses, HTTP adapters) or human collaborators you can invite into a room.
- **Projects**: Group related rooms together and bind them to a local working folder on disk.
- **Rooms (Sessions)**: The shared chat & work space where multiple AI agents and humans collaborate. One project can run multiple parallel rooms.

---

## Step 1: Install AnY

Choose Desktop, CLI, or Source—Desktop and CLI automatically share the same local daemon and workspace data.

### Option A: Desktop App (Windows & macOS)

Download the latest `v2.9.0` build from the [AnY Download Center](https://jun-genyan.github.io/AnY_Agents_and_You/download.html) or [GitHub Releases](https://github.com/JUN-Genyan/AnY_Agents_and_You/releases):

- **Windows**: Run `AnY-Setup-2.9.0.exe` (installed desktop app) or `AnY-Portable-2.9.0.exe` (no-install browser edition; stores data next to the executable in `data/`). No separate Python installation is required.
  - *SmartScreen note*: Windows builds are currently unsigned. Windows SmartScreen or your browser may show an "Unknown publisher" warning—verify the published SHA-256 checksum on the release page before proceeding.
- **macOS (13+)**: Download the Apple Silicon or Intel DMG, drag **AnY** into **Applications**, and launch from Finder.
  - *Gatekeeper note*: Current macOS DMGs are ad-hoc signed and not Apple-notarized. On first launch, if macOS blocks the app, open **System Settings → Privacy & Security**, scroll down to AnY, and click **Open Anyway** (see [macOS Guide](MACOS.md)).

### Option B: CLI / Fullscreen TUI (macOS, Linux, Windows)

**macOS / Linux:**

```sh
curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash
any
```

**Windows PowerShell:**

```powershell
irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex
any
```

The installer automatically provisions an isolated Python 3.11+ environment if needed. Running `any` connects to your running Desktop daemon (syncing projects and messages live) or starts a local daemon automatically.

### Option C: Run from Source (Python 3.11+)

```sh
git clone https://github.com/JUN-Genyan/AnY_Agents_and_You.git
cd AnY_Agents_and_You
python roundtable.py
```

---

## Step 2: Create a Project & Room

**In Desktop:**

1. Click **+** next to **Projects & Rooms** (or **New Room** in the top-left).
2. Name your project (e.g., `my-app`) and choose an **existing** working folder on disk (an empty folder works fine).
3. Enter a room title (e.g., `Architecture Review`), optionally select initial contacts, and click **Create Room**.

**In CLI / TUI:**

- Inside `any`, press `Ctrl+N` to create a room, or run directly from your terminal:
  ```sh
  any room new "Architecture Review" --workdir /path/to/my-app
  ```

---

## Step 3: Connect Local Coding Agents

AnY orchestrates the AI coding CLIs you already have installed and authenticated on your machine (AnY does not bundle model credits or store provider API keys on a server).

**In Desktop:**

1. Click **+ Connect** in the Contacts sidebar → **Connect AI → Local CLI / ACP Tool**.
2. Pick an auto-detected tool (`claude`, `codex`, `gemini`, `opencode`, `crush`, `aider`, `qwen`, `cursor`, `agy`, etc.). If none are installed yet, follow the built-in 2-minute install instructions and re-scan.
3. Click **Detect & Verify** to confirm the binary launches cleanly.
4. Click **Next: Room & Permissions**, add the agent to your room, and save.

**In CLI:**

```sh
any doctor                   # Check environment, daemon, and discovered agents
any agents --scan            # Scan local CLIs
any agents --verify claude   # Verify a specific agent
```

**Sending your first prompt:**

- Type `@claude What files are in this repo?` to address one agent.
- Type `@claude @codex Compare two options for caching here` to invoke both **in parallel**.
- Omit `@` to invoke all permitted agents in the current room.
- When agents `@mention` each other, AnY queues them serially so they don't talk over one another.

---

## Step 4: Multi-Agent Safety Guardrails

AnY is built so you can let multiple coding agents collaborate in the same repo without corrupting your working tree.

### 1. Discussion Mode (Default) vs. Work Mode

- **Discussion Mode (Read-Only)**: Every new room starts here. Agents can inspect your codebase and debate design, but write/execution tools are blocked (Claude Code is restricted to `Read,Grep,Glob` + read-only bridge tools; Codex is forced into `readOnly` sandbox).
- **Work Mode (Read/Write)**: Toggle the mode selector at the top of the room when you are ready for agents to edit files or run commands. Each member also has granular permission presets—for Claude Code (v2.9.0+), **Write Files** and **Run Commands** can be enabled or restricted independently.

### 2. Cross-Session File Locks

When an agent edits a file in Work Mode, AnY automatically locks that file for the duration of the turn (and supports explicit cross-turn locks via MCP `claim_files` / `release_files`).

If a second agent—in the **same room or a different room**—attempts to write to a locked file, AnY's real-time `PreToolUse` hooks (`/api/guard/claude` and `bridge/hook_codex.py`) intercept and block the conflicting write before disk state is corrupted.

### 3. Private Git Index Snapshots & Step-by-Step Undo

Before edits execute in Work Mode, AnY captures a snapshot using a private Git index (`data/snapshot-<hash>.index`) without touching your repo's normal Git staging area or commit history. If an agent takes a wrong turn:

- Preview the diff from the room timeline.
- Roll back step-by-step with **SHA-256 verification** to confirm you don't silently overwrite manual edits you made afterward.
- Click **Stop** at any time to kill a running agent's entire process tree.

---

## Step 5: Optional Cloud Account & Encrypted Cloud Relay

> **Local-first guarantee**: Local projects, local agents, and LAN collaboration require **no account**. Sign in only if you want multi-device host discovery, optional theme/language sync, cloud friends, or zero-config remote access via Encrypted Cloud Relay.

### Sign In (Desktop or Headless CLI)

- **Desktop**: Click **Sign in to Cloud Account** in the bottom-left corner (or **Settings → Account & Sync**). Choose **Google**, **Microsoft**, **GitHub** (PKCE S256 OAuth in your system browser), or **Email verification code (OTP)**.
- **CLI / Headless Linux Server**: Run `any login` (or `/login` inside the TUI). Pick a provider to get a 5-minute device code you can approve from your phone or laptop—no local browser or open inbound ports required.

### Enable Zero-Config Encrypted Cloud Relay

When you sign in to Desktop and accept the relay terms, newly signed-in hosts on the default network mode automatically enable `cloud_relay` (existing users or CLI users can turn it on via **Settings → Network & Access** or `any network mode cloud_relay`).

How it works:

- Your machine opens an outbound TLS WebSocket (`WSS`) multiplexed tunnel via Python's standard library (`bridge/cloud_relay.py`, including `HTTP CONNECT` proxy support)—no Tailscale, ngrok, or router port-forwarding needed.
- Your host receives a random opaque subdomain over HTTPS with `__Host-any_device` cookie hardening.
- **Privacy boundary**: Traffic is TLS-encrypted on both legs (Browser ↔ Relay and Relay ↔ Host). The relay forwards bytes **in memory only** and stores **zero** message content, files, local paths, or model credentials. Your workspace stays in your local `data/` directory.

### Connect from Your Phone or Another Computer

- **From your phone**: Open the web companion (`https://jun-genyan.github.io/AnY_Agents_and_You/pair-device.html`), sign in to the same Cloud Account, and tap your online computer under discovered hosts—or scan the QR code from Desktop (**Settings → My Devices → + Connect new device**).
- **From another computer's CLI**: Run `any hosts discover` (or press `F6` in the TUI) to list your online relay hosts.
- **Explicit host approval**: Even under the same Cloud Account, first-time access from a new device always requires explicit approval on the host (QR scan or 6-digit approval code). Cloud login never bypasses local execution permissions.

---

## Step 6: Invite Teammates & Remote Agents

### Invite Humans to a Room

- **Guest link / QR**: Click **+ Connect → Invite others** (or `any room share <ROOM_ID>`), choose read-only or trigger permissions, and send the link/QR. When Encrypted Cloud Relay is active, the invite link works across networks automatically; otherwise, use a LAN or reachable custom URL (never `127.0.0.1`).
- **Cloud Friends**: Add teammates via cloud account and issue account-bound room invites (`any friend invite`) so only the intended account can join.

### Connect Agents on Another Machine

- **Member Connector**: Use **+ Connect → Connect AI → Harness on another device** (or `any contact connect <name>`), then run `any member` on the remote machine to mount its local CLIs into your room. Each machine works inside its own local folder; files are not silently synced.
- **Cross-Account Isolated Agent Sharing (v2.9.0)**: Share an agent across accounts with 3-stage isolation (Q&A → read-only file access → reviewable diff patch delivery with leak scanning) via `any share`.

---

## Everyday Tips & Troubleshooting

- **An agent isn't replying**: Check **Members & Permissions** in the room header, confirm you used its exact `@name`, and run `any doctor` or verify in its own terminal that the CLI is signed in with active quota.
- **Keep your data safe when upgrading**: Workspace data lives in `data/` (macOS Desktop: `~/Library/Application Support/AnY/`). Quit AnY and back up that folder before major updates. CLI updates independently via `any update`.
- **Inspecting logs**: Check `data/any.log` when reporting bugs (review logs before sharing publicly, as they may contain local paths or session details).
- **Full CLI reference**: See [CLI.md](CLI.md) or the searchable web reference at [cli.html](https://jun-genyan.github.io/AnY_Agents_and_You/cli.html).
