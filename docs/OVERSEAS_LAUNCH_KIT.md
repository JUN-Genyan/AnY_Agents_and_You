# AnY Overseas Community Launch Kit (`v2.9.0`)

A ready-to-execute playbook for launching **AnY (Agents and You) v2.9.0**—including public Cloud Account, Encrypted Cloud Relay, and multi-agent safety guardrails—across overseas developer and maker communities.

> **Voice rule for every channel**: Engineering-first, direct, and honest about trade-offs. Avoid hype words (*"revolutionary"*, *"game-changer"*, *"supercharge"*, *"10x"*). Lead with the concrete failure mode (parallel coding agents clobbering files and losing shared context), how AnY fixes it locally, and upfront disclosure on current binary signing status.

---

## Verified Release Fact Sheet (Keep Every Reply Consistent)

| Item | Verified Ground Truth (`v2.9.0`) |
| --- | --- |
| **Product** | AnY · Agents and You — local-first, zero-config multi-AI & human collaboration workbench (Desktop GUI + Web UI + Fullscreen TUI) |
| **Version** | `2.9.0` (Windows Setup & Portable, macOS Apple Silicon & Intel DMG, CLI `2.9.0`) |
| **License** | MIT (`LICENSE`) |
| **GitHub** | https://github.com/JUN-Genyan/AnY_Agents_and_You |
| **Website / Downloads** | https://jun-genyan.github.io/AnY_Agents_and_You/ · https://jun-genyan.github.io/AnY_Agents_and_You/download.html |
| **CLI Docs** | https://jun-genyan.github.io/AnY_Agents_and_You/cli.html |
| **CLI One-Liners** | macOS/Linux: `curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh \| bash` · Windows PS: `irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 \| iex` |
| **Supported Agents** | Auto-discovers `claude`, `codex`, `gemini`, `opencode`, `crush`, `aider`, `qwen`, `cursor`, `agy` (CLI/ACP); Desktop MCP standby (`/any_standby`); remote `any member`; custom HTTP/JSON drivers |
| **Key Guardrails** | Read-only Discussion Mode by default; Work Mode with Claude Code write-file vs. run-command split; `PreToolUse` real-time cross-session file locks; private Git index snapshots (`data/snapshot-<hash>.index`) with SHA-256 step-by-step undo |
| **Cloud & Privacy Boundary** | Local usage requires **no account**. Optional Cloud Account (Google/Microsoft/GitHub PKCE OAuth, CLI device-code, or Email OTP via Supabase Auth) + outbound pure-Python WSS TLS Encrypted Cloud Relay (forwards in memory only; stores zero messages, attachments, local paths, or model credentials; host approval always required) |
| **Signing Status (Honest)** | Windows installer/portable are currently **unsigned** (SmartScreen warning); macOS DMGs are **ad-hoc signed, not Apple-notarized** (Gatekeeper warning). Every release ships SHA-256 checksums; CLI install & `python roundtable.py` from source bypass installer warnings cleanly. |

---

## 1. Target Community Shortlist & Priority Matrix

### Tier 1 — Highest Leverage (Primary Launch Channels)

| Priority | Community | Audience Profile | Self-Promo Rules & Culture Norms | Best Posting Window (UTC / ET / PT) | Expected Signal |
| --- | --- | --- | --- | --- | --- |
| **1A** | **Hacker News (`Show HN`)** | Senior engineers, systems builders, skeptics who read code before praising. High sensitivity to security, privacy, and telemetry claims. | Must use `Show HN:` prefix; link directly to GitHub repo (not a marketing landing page). Post an honest, technical top comment immediately. Never solicit upvotes. | Tue–Thu **13:00–15:00 UTC** (**08:00–10:00 ET** / **05:00–07:00 PT**) | Deep architectural feedback, GitHub stars, CLI installs, bug reports, security audits. |
| **1B** | **Reddit `r/ClaudeAI`** | Heavy daily Claude Code & Claude Desktop users comparing workflows, MCP servers, hooks, and multi-agent setups. | Self-promo allowed if clearly labeled as personal/open-source project and genuinely useful; no spammy links, answer comments thoroughly. Include a short video/GIF if possible. | Tue–Thu **14:00–17:00 UTC** (**09:00–12:00 ET** / **06:00–09:00 PT**) | High-intent Claude Code users testing `PreToolUse` locks, write/cmd split, and `/any_standby`. |
| **1C** | **Reddit `r/codex` / `r/OpenAI`** | Codex CLI & OpenAI coding tool users interested in sandboxing, appserver mode, and pairing Codex with Claude/Gemini. | Keep focus strictly on how Codex runs inside the tool (`readOnly` sandbox in Discussion mode, `bridge/hook_codex.py` file lock, parallel comparison with Claude). Follow flair rules. | Tue–Thu **15:00–18:00 UTC** (**10:00–13:00 ET** / **07:00–10:00 PT**) | Codex CLI power users validating side-by-side multi-agent runs. |
| **1D** | **Reddit `r/LocalLLaMA`** | Privacy-first, open-source-first builders running local models, Aider, OpenCode, Qwen, and custom HTTP endpoints. Strongly allergic to forced cloud accounts. | Lead with **MIT + 100% offline/local-first + zero account required** + custom HTTP/JSON & OpenCode/Aider/Qwen support. Be explicit that Supabase/Relay is opt-in only. | Mon–Thu **14:00–18:00 UTC** (**09:00–13:00 ET** / **06:00–10:00 PT**) | Local-first credibility, custom HTTP driver adapters, PRs/issues from self-hosters. |
| **1E** | **Reddit `r/vibecoding`** | Solo builders, indie makers, non-devops coders using AI agents daily who hate fighting tmux, Git conflicts, or terminal configs. | Show, don't lecture: lead with a 60s screen recording (two AIs debating → safe edits → one-click undo → checking from phone). Keep jargon light. | Wed–Sat **15:00–19:00 UTC** (**10:00–14:00 ET** / **07:00–11:00 PT**) | Desktop installer conversion, onboarding UX feedback, first-minute friction reports. |
| **1F** | **Reddit `r/cursor`** | Developers already living in Cursor who also run Claude Code / Codex CLIs alongside it. | Frame as **complementary** (AnY auto-discovers Cursor & coordinates CLI agents + humans in one room), not an "anti-Cursor" pitch. Respect subreddit flair & promo limits. | Tue–Thu **15:00–18:00 UTC** (**10:00–13:00 ET** / **07:00–10:00 PT**) | Cross-tool workflow feedback from IDE-first devs. |
| **1G** | **X / Twitter (Build-in-Public / DevTools)** | AI tooling founders, devrel engineers, coding-agent enthusiasts, early adopters who amplify crisp 60s demo videos. | Put the native video directly in Tweet 1 (no external link in Tweet 1—put GitHub & install links in Tweet 2 or final tweet so reach isn't throttled). Tag zero people unsolicited. | Tue–Thu **13:30–16:00 UTC** (**08:30–11:00 ET** / **05:30–08:00 PT**) | Retweets, video shares, DMs from DevTools builders and potential contributors. |

### Tier 2 — High-Intent Developer & Maker Communities

| Priority | Community | Audience Profile | Self-Promo Rules & Culture Norms | Best Posting Window (UTC / ET / PT) | Expected Signal |
| --- | --- | --- | --- | --- | --- |
| **2A** | **Product Hunt** | Product-minded founders, indie makers, early adopters browsing new desktop/AI tools. | Launches reset at **00:01 PT**. Prepare gallery, 60–90s video, and maker first comment ahead of time. Never buy upvotes or ask brand-new accounts to upvote. | Tue–Thu **07:01 UTC** (**03:01 ET** / **00:01 PT**) (adjust ±1h for DST) | Broad non-HN visibility, desktop downloads, newsletter pickups. |
| **2B** | **Reddit `r/SideProject`** | Indie builders giving constructive feedback on launches, UX, and positioning. | Welcomes "I built X" posts with demos/screenshots. Great warm-up channel to spot confusing messaging before Show HN. | Mon–Wed **13:00–16:00 UTC** (**08:00–11:00 ET** / **05:00–08:00 PT**) | Early UX critique, messaging calibration, first wave of testers. |
| **2C** | **Reddit `r/selfhosted`** | Privacy-conscious self-hosters who run LAN/Tailscale/reverse-proxy setups and care deeply about data ownership. | Emphasize local SQLite (`room.sqlite3` + `log.md`), `ROUNDTABLE_TAILSCALE_PORT`, custom domain mode (`any network set-url`), headless `systemd --user` host, and zero telemetry. | Tue–Thu **14:00–17:00 UTC** (**09:00–12:00 ET** / **06:00–09:00 PT**) | Linux headless daemon users, reverse-proxy/Docker requests, security scrutiny. |
| **2D** | **Reddit `r/commandline`** | Terminal-first developers who love fast TUIs, keyboard shortcuts, and composable CLIs. | Focus purely on the `any` fullscreen TUI (transparent background, 6 themes, 80 slash commands, `F6` host switcher, headless `any login` device code). Include a crisp terminal recording. | Tue–Thu **14:00–17:00 UTC** (**09:00–12:00 ET** / **06:00–09:00 PT**) | CLI/TUI power users, Linux/macOS terminal edge-case reports. |
| **2E** | **Dev.to / Hashnode** | Full-stack & AI developers reading practical engineering tutorials and post-mortems. | Publish a genuine technical deep dive (e.g., *"How we built cross-session `PreToolUse` file locks and private Git index snapshots for parallel coding agents"*), not a press release. | Tue–Wed **13:00–15:00 UTC** (**08:00–10:00 ET** / **05:00–07:00 PT**) | Long-tail SEO, backlinks to GitHub, engineering credibility. |
| **2F** | **Lobste.rs** | Invite-only, deeply technical programming community with strict moderation against marketing or low-signal posts. | **Invite-only & strict norms**: Do NOT solicit invites publicly and do NOT submit a product landing page or hype post. Only submit if you (or an existing member organically) share a concrete technical write-up (e.g., the private Git index snapshot + `PreToolUse` lock design) tagged `programming` / `vcs` / `show` as appropriate. | Tue–Thu **13:00–16:00 UTC** (**08:00–11:00 ET** / **05:00–08:00 PT**) | Extremely high-signal architecture critique if accepted organically. |
| **2G** | **Discord Communities** (Claude Code / Anthropic Devs, Cursor, LocalLLaMA, AI Engineer) | Active daily practitioners hanging out in real-time chat. | **Only post in designated `#showcase` / `#show-and-tell` / `#projects` channels.** Read pinned rules first; 3 sentences max + 1 short video/GIF + GitHub link. Never cross-post into `#general` or DM members. | Tue–Thu **15:00–20:00 UTC** (**10:00–15:00 ET** / **07:00–12:00 PT**) | Immediate interactive debugging, quick feature feedback, early community allies. |

---

## 2. Ready-to-Post Tailored Copy

### 2.1 Hacker News (`Show HN`)

**URL to submit**: `https://github.com/JUN-Genyan/AnY_Agents_and_You`

**Title Candidates** (pick one; all <= 80 characters, factual, zero hype):
1. `Show HN: AnY – Local-first workbench for Claude Code, Codex, and Gemini CLI` *(75 chars — cleanest & most scannable)*
2. `Show HN: AnY – Multi-agent local workbench with file locks and Git snapshot undo` *(80 chars — highlights the strongest engineering hook)*
3. `Show HN: AnY – Shared rooms for coding CLIs with PreToolUse locks and TUI/GUI` *(77 chars — strong for systems readers)*

**Show HN Top Comment (paste immediately after submitting):**

```text
Hi HN, I built AnY (Agents and You), an open-source (MIT) local-first workbench for running multiple coding agents—Claude Code, Codex, Gemini CLI, OpenCode, Aider, Qwen, Cursor, or custom HTTP adapters—plus human teammates in the same project room.

Why I built it:
I kept juggling Claude Code, Codex, and Gemini CLI in separate terminals on the same repo. It broke down in three predictable ways:
1. Context silos—having Claude review Codex's plan meant copy-pasting terminal output by hand.
2. Concurrent edit collisions—two agents editing the same file silently clobbered each other.
3. No clean rollback—when an agent made a bad multi-file change while my working tree was already dirty, untangling it from my own edits was painful.

How AnY works (all local-first, SQLite + plain log.md in `data/`):
- One local daemon serves a Desktop app (Electron), Web UI, and fullscreen TUI (`any`). They sync in real time. You bring the CLIs you already installed and logged into; AnY does not bundle model credits or proxy your API keys through a server.
- Read-only by default (Discussion Mode): Claude is restricted to Read/Grep/Glob + read-only bridge tools, and Codex runs in a forced `readOnly` sandbox. You can `@claude @codex` in parallel to compare designs before anyone touches disk.
- Work Mode with two safety guardrails:
  1. Cross-session file locks: `PreToolUse` hooks (`/api/guard/claude` and `bridge/hook_codex.py`) plus explicit MCP `claim_files`/`release_files` intercept conflicting writes across rooms in real time so only one agent touches a file at a time. In v2.9.0, Claude Code permissions also split Write Files vs. Run Commands independently.
  2. Private Git index snapshots: Before edits execute, AnY snapshots tracked/untracked state into a private index file (`data/snapshot-<hash>.index`) without touching your repo's normal `.git/index` or commit history. Rollback verifies SHA-256 hashes per step so it won't silently clobber edits you made manually afterward.
- Optional Cloud Account & Encrypted Cloud Relay (v2.9.0): Local workflows require no account at all. If you want to check in from your phone or another machine without configuring Tailscale or port-forwarding, you can opt in via Google/Microsoft/GitHub (PKCE OAuth or headless CLI device-code) or Email OTP. The host opens an outbound pure-Python-stdlib WSS TLS tunnel (`bridge/cloud_relay.py`) to a stateless relay that forwards bytes in memory only—storing zero messages, attachments, local paths, or keys—with `__Host-any_device` cookie hardening and mandatory host approval (QR / 6-digit code) on first device connection.

Upfront note on binaries & trying it safely:
Right now, the v2.9.0 Windows installers are unsigned (SmartScreen will warn) and the macOS DMGs are ad-hoc signed rather than Apple-notarized (Gatekeeper will warn). Every release publishes SHA-256 checksums, and we have the Windows Azure Artifact Signing workflow documented in `docs/SIGNING.md`, but until formal certificates are funded and live, the cleanest way for devs to try AnY is the CLI or source:

  macOS / Linux:  curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash && any
  Windows PS:     irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex; any
  From source:    python roundtable.py   (Python 3.11+)

Repo: https://github.com/JUN-Genyan/AnY_Agents_and_You
Quickstart: https://github.com/JUN-Genyan/AnY_Agents_and_You/blob/main/docs/QUICKSTART.md

Happy to answer questions on the PreToolUse file lock design, private Git index snapshots, Codex appserver vs exec trade-offs, or the in-memory WSS relay architecture.
```

---

### 2.2 Reddit Tailored Posts (3 Subreddit-Native Versions)

#### Version A — `r/ClaudeAI`
**Title**: `I built an MIT local workbench to run Claude Code alongside Codex/Gemini in one room—with PreToolUse file locks and Git snapshot undo`

**Body**:
```markdown
I use Claude Code daily, often paired with Codex or Gemini CLI for second opinions on architecture or tricky refactors. Running them in separate terminals kept causing two headaches: copy-pasting context back and forth, and agents clobbering the same files when working in parallel.

So I built **AnY (Agents and You)**—an open-source (MIT), local-first desktop + fullscreen TUI workbench that puts your existing local CLIs into a shared project room.

**A few Claude-specific details we focused on in v2.9.0:**

- **Read-only Discussion Mode by default**: New rooms restrict Claude Code to `Read,Grep,Glob` + read-only bridge tools (and Codex to `readOnly` sandbox). You can prompt `@claude @codex` in parallel to debate an approach without risking disk writes.
- **Granular Work Mode permissions**: When you switch to Work Mode, v2.9.0 splits Claude Code's **Write Files** and **Run Commands** permissions independently, so you can allow edits without granting shell execution.
- **Real-time cross-session file locks**: AnY wires a `PreToolUse` guard (`/api/guard/claude`, plus MCP `claim_files`/`release_files`) so if Claude is modifying `auth.py`, another agent—even in a different parallel room on the same repo—gets blocked before overwriting it.
- **Private Git index snapshots for undo**: Before edits run, AnY writes a snapshot to `data/snapshot-<hash>.index` (never touching your repo's staging area) and verifies SHA-256 hashes before rolling back step-by-step.
- **Claude Desktop MCP standby**: You can also connect Claude Desktop into a room via `/any_standby` (`python roundtable.py install claude`).
- **Optional mobile check-in**: Local use needs zero account. If you want to monitor a long task from your phone without setting up Tailscale, v2.9.0 adds an opt-in Encrypted Cloud Relay (in-memory TLS forwarding, zero messages/files/keys stored on the server, host approval required).

**Honest caveat before downloading**: It uses your own locally installed/authenticated CLIs (no bundled credits, no API key upload). Also, Windows installers are currently unsigned and macOS DMGs are ad-hoc signed, so if you prefer avoiding OS warnings, install via the 1-line CLI or run from source:

- macOS/Linux CLI: `curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash` then `any`
- Windows PowerShell: `irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex` then `any`
- Source (Python 3.11+): `python roundtable.py`

GitHub (MIT): https://github.com/JUN-Genyan/AnY_Agents_and_You

Curious how folks here are currently coordinating Claude Code with other CLIs or preventing multi-session edit collisions—happy to answer any technical questions.
```

---

#### Version B — `r/LocalLLaMA`
**Title**: `AnY (MIT): Local-first multi-agent workbench for Aider, OpenCode, Qwen, custom HTTP agents, and frontier CLIs — zero cloud required`

**Body**:
```markdown
Sharing **AnY (Agents and You) v2.9.0**, an MIT-licensed, local-first multi-agent workbench (Desktop GUI + Web UI + fullscreen TUI) built around SQLite (`room.sqlite3`) and human-readable `log.md` files on your own disk.

I'm posting here specifically because we designed the core to stay **100% usable offline with zero account and zero vendor lock-in**:

- **Mix local & frontier harnesses in one room**: Auto-discovers `opencode`, `aider`, `qwen`, `crush`, `claude`, `codex`, `gemini`, etc., and lets you drop in any **custom HTTP / JSON agent driver** (`data/agents.d/<id>.json`) to hook up local vLLM/Ollama-backed agents or custom scripts.
- **Zero telemetry / zero forced login**: Everything runs on `127.0.0.1:8765` by default. You can also expose rooms over LAN (`ROUNDTABLE_LAN_PORT`), Tailscale (`ROUNDTABLE_TAILSCALE_PORT`), or your own reverse proxy (`any network set-url https://...`).
- **Real guardrails when multiple agents share a repo**:
  - Starts in read-only **Discussion Mode** so agents can review code without touching files.
  - **Work Mode** adds cross-session file locks (`PreToolUse` hooks + MCP `claim_files`/`release_files`) and private Git index snapshots (`data/snapshot-<hash>.index`) with SHA-256-verified rollback.
- **Headless Linux friendly**: `any` gives you a lightweight fullscreen TUI, `any host enable` manages a `systemd --user` daemon, and `any member` lets you mount agents running on a beefy GPU box into a room on your laptop.
- **Transparency on the optional cloud features**: v2.9.0 includes an opt-in Cloud Account and an in-memory TLS Cloud Relay for folks who don't want to configure Tailscale for mobile access. It is completely off unless you explicitly sign in; local workflows never touch Supabase or the relay, and even when enabled the relay stores zero messages, files, or keys.

**Quick try (no unsigned installer needed):**
```sh
# macOS / Linux CLI
curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash
any

# Or run from source (Python 3.11+)
git clone https://github.com/JUN-Genyan/AnY_Agents_and_You.git
cd AnY_Agents_and_You
python roundtable.py
```

GitHub (MIT): https://github.com/JUN-Genyan/AnY_Agents_and_You

If anyone here hooks up custom local HTTP agents or tests multi-box `any member` setups against a local GPU server, I'd love feedback on what's missing in the HTTP/JSON driver spec (`docs/PROVIDERS.md`).
```

---

#### Version C — `r/vibecoding`
**Title**: `Got tired of Claude Code and Codex overwriting each other's files, so I built a free local group-chat workbench with built-in file locks & undo`

**Body**:
```markdown
If you bounce between Claude Code, Codex, Gemini CLI, or Cursor on the same project, you've probably hit the point where you have 4 terminals open, forget what you told which AI, and watch one agent quietly overwrite changes another agent just made.

I built **AnY (Agents and You)**—a free, open-source (MIT) desktop app & terminal workbench that puts your coding AIs into one shared project chat room without making you mess with tmux, YAML configs, or port-forwarding.

**What my daily workflow looks like with it:**
1. **Brainstorm safely first (Discussion Mode)**: Every room starts read-only. I type `@claude @codex How should we structure auth here?` and both answer side-by-side while reading my actual repo—neither can modify a single file yet.
2. **Switch to Work Mode with guardrails**: Once we agree on a plan, I flip to Work Mode. AnY automatically locks whichever file an agent is editing so a second agent can't clobber it at the same time.
3. **One-click step-by-step undo**: Before an agent edits anything, AnY silently takes a private Git snapshot (without messing up your real Git commits). If an edit goes sideways, you preview the diff and roll back that exact step.
4. **Check in from your phone (optional)**: v2.9.0 adds an optional zero-config Encrypted Cloud Relay—sign in, scan a QR code on your phone, and monitor or approve tasks away from your desk without configuring Tailscale or router ports. (Local use needs no account at all; the relay doesn't store your code or chat history.)

**Quick note**: AnY connects to the AI CLIs you already have installed on your computer (it doesn't sell credits or ask for API keys). Also, the Windows/macOS desktop installers aren't code-signed yet so your OS may show a security warning—SHA-256 checksums are on every release, or you can run the 1-line CLI (`any`) / Python source directly.

- GitHub: https://github.com/JUN-Genyan/AnY_Agents_and_You
- Downloads & Quickstart: https://jun-genyan.github.io/AnY_Agents_and_You/download.html

*(Attach the 60–90s demo video directly to the Reddit post!)*

Would love to hear what breaks or feels confusing in your first 2 minutes—especially if you mostly use Desktop rather than CLI.
```

---

### 2.3 X / Twitter — 6-Tweet Launch Thread & Demo Video Script

#### 6-Tweet Launch Thread

**Tweet 1 (Attach 60–90s native demo video directly — NO external link in Tweet 1):**
> Running Claude Code, Codex, and Gemini CLI in separate terminals breaks down fast: context silos, overwritten files, and messy rollbacks.
>
> Today we're shipping AnY v2.9.0 (MIT)—a local-first workbench that puts your coding agents and teammates in one shared room, with file locks, Git-snapshot undo, and optional mobile relay.
>
> Here's how it works in 60s ↓

**Tweet 2 (Problem & Core Workflow):**
> 1/ Use the CLIs you already have.
>
> AnY auto-discovers `claude`, `codex`, `gemini`, `opencode`, `aider`, `qwen`, `cursor`, and custom HTTP agents.
>
> Open a room bound to your repo folder:
> - `@claude @codex` → runs both in parallel
> - Agent-to-agent `@mentions` → queues serially
> - Every room starts read-only (Discussion Mode) so nobody touches disk while planning.

**Tweet 3 (Guardrails — File Locks & Snapshot Undo):**
> 2/ Real guardrails when you flip to Work Mode:
>
> - Cross-session file locks via `PreToolUse` hooks: if Claude is editing a file, Codex gets blocked in real time—even from another room.
> - Private Git index snapshots (`data/snapshot-<hash>.index`) before every edit: step-by-step SHA-256-verified rollback without touching your normal Git staging area.
> - Claude Code write-file vs. run-command split (new in v2.9.0).

**Tweet 4 (Local-First + Optional Encrypted Cloud Relay):**
> 3/ Local-first, optional zero-config remote access.
>
> Local workflows need zero account—everything lives in local SQLite + readable `log.md`.
>
> Want to check progress from your phone without configuring Tailscale? Sign in (Google/MS/GitHub/Email OTP) to turn on Encrypted Cloud Relay: outbound TLS tunnel, in-memory forwarding only, zero stored messages/files/keys, mandatory host approval.

**Tweet 5 (Desktop GUI + Fullscreen TUI on One Daemon):**
> 4/ Pick Desktop GUI or terminal TUI—they share one local daemon in real time.
>
> Start a room in the Desktop app, hop into `any` in your terminal (transparent background, 6 themes, 80 slash commands), or run a headless Linux host with `any login` device-code auth.

**Tweet 6 (MIT Open Source + Honest Signing Note + Links):**
> 5/ AnY v2.9.0 is MIT open source.
>
> Try the CLI in 30s (no unsigned installer warnings):
> macOS/Linux: `curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash && any`
> Windows PS: `irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex; any`
>
> Repo: https://github.com/JUN-Genyan/AnY_Agents_and_You
> Desktop builds (Windows/macOS, SHA-256 published): https://jun-genyan.github.io/AnY_Agents_and_You/download.html

---

#### 60–90s Demo Video Shot List & Script

**Recording specs**: 1920×1080 @ 60fps, 125–150% UI zoom so text is crisp on mobile feeds, clean sample repo (e.g., a small web API with 5 files), burned-in subtle captions for muted autoplay, total runtime **75–85 seconds**.

| Timestamp | Visual On Screen | On-Screen Caption / Voiceover Beat |
| --- | --- | --- |
| **0:00–0:08** | Split-screen quick cut: 3 messy terminals failing / overwriting a file → snap into AnY Desktop clean room showing `claude` and `codex` in the Contacts sidebar. | *"Running multiple coding agents shouldn't mean juggling terminals and fixing file collisions."* |
| **0:08–0:22** | Room badge shows **Discussion Mode (Read-Only)**. Type: `@claude @codex Review auth.py and propose a rate-limiter design.` Both agents stream responses in parallel in the same thread. | *"Every room starts read-only. Prompt Claude Code and Codex side-by-side against the same repo."* |
| **0:22–0:42** | Toggle room to **Work Mode** (briefly show Claude's separate **Write Files** / **Run Commands** permission toggles). Trigger `@claude` to edit `auth.py`, then while active, show `@codex` attempting to touch `auth.py` and getting intercepted by the real-time `PreToolUse` file lock banner. | *"Flip to Work Mode: cross-session PreToolUse file locks block conflicting writes before files get corrupted."* |
| **0:42–0:55** | Open the snapshot diff drawer in the timeline → click **Rollback step** → `auth.py` restores cleanly with SHA-256 verification badge. | *"Every edit snapshots into a private Git index. Roll back any step cleanly without polluting Git history."* |
| **0:55–1:10** | Show phone screen (picture-in-picture or split): open `pair-device.html`, tap the online desktop host via Encrypted Cloud Relay, send a follow-up message that immediately appears on Desktop. | *"Opt-in Encrypted Cloud Relay lets you check in from your phone—no Tailscale, zero messages stored in the cloud."* |
| **1:10–1:22** | Open a terminal beside Desktop, run `any`, show the fullscreen TUI synced to the exact same room live. End card: AnY logo, `MIT Open Source`, GitHub URL, and 1-line `curl`/`irm` command. | *"Desktop GUI + fullscreen TUI on one local daemon. Open-source MIT. Try AnY v2.9.0 today."* |

---

### 2.4 Product Hunt Launch Kit

**Tagline (59 chars — limit 60):**
> Local-first multi-AI workbench with file locks & Git undo

**Alternate Taglines:**
- `Put Claude Code, Codex & teammates in one safe local room` *(57 chars)*
- `Zero-config workspace for parallel coding agents & humans` *(57 chars)*

**Short Description (252 chars — limit 260):**
> AnY puts Claude Code, Codex, Gemini CLI, OpenCode, and human teammates into one local-first project room. Discuss in read-only mode, prevent parallel edit collisions with PreToolUse file locks, undo via private Git snapshots, and optionally check in from mobile.

**Maker First Comment:**
```text
Hey Product Hunt! I'm the maker of AnY (Agents and You).

Over the last few months, my workflow shifted from using one coding assistant to running Claude Code, Codex, and Gemini CLI together on the same project. The models got great—the ergonomics didn't. I was constantly copy-pasting plans between terminal panes, catching agents overwriting each other's edits, and struggling to roll back one bad turn without wiping my own uncommitted work.

AnY v2.9.0 is our MIT-licensed, local-first workbench to fix that without forcing you to configure tmux, YAML pipelines, or Tailscale:

- **Bring your own CLIs**: Auto-discovers locally installed `claude`, `codex`, `gemini`, `opencode`, `aider`, `qwen`, `cursor`, plus MCP standby and custom HTTP drivers. No bundled quota or API-key lock-in.
- **Safety guardrails built in**: Rooms default to read-only Discussion Mode. Work Mode adds real-time cross-session `PreToolUse` file locks, independent Write-File vs. Run-Command toggles for Claude Code, and private Git index snapshots with SHA-256-verified step-by-step undo.
- **Desktop + TUI synced on one local daemon**: Use the Electron app or run `any` in your terminal—both share local SQLite storage in real time.
- **100% optional Cloud Account & Encrypted Cloud Relay**: Local usage needs no login. If you want mobile check-ins or cross-device host discovery without port-forwarding, opt in to our outbound TLS relay (forwards in memory only; stores zero code, messages, or credentials; always requires host approval).

Transparent note: Current v2.9.0 Windows installers are unsigned and macOS DMGs are ad-hoc signed while we finalize formal code-signing certificates. SHA-256 checksums are published on every release, and you can also install in 30s via our CLI (`curl`/`irm`) or run directly from source.

I'd love your honest feedback on two things:
1. How smooth is your first 2 minutes from install to first multi-agent turn?
2. Which coding agent CLI or safety guardrail should we prioritize next?

Thanks for checking out AnY!
```

**Gallery Caption Plan (6 Assets):**
1. **Slide 1 (Hero Video / GIF)**: *60-second end-to-end demo: `@claude @codex` parallel review → file lock guardrail → snapshot undo → mobile relay.*
2. **Slide 2 (Shared Multi-Agent Room)**: *"One room, multiple coding CLIs — compare Claude Code, Codex, and Gemini CLI side-by-side against your local repo."*
3. **Slide 3 (Safety Guardrails)**: *"Read-only Discussion Mode by default. Work Mode enforces PreToolUse file locks & granular Write/Command permissions."*
4. **Slide 4 (Private Git Snapshot Undo)**: *"Automatic private Git index snapshots before edits — inspect diffs and roll back step-by-step with SHA-256 checks."*
5. **Slide 5 (Optional Mobile Encrypted Relay)**: *"Zero-config mobile check-in over in-memory TLS relay — no Tailscale, zero stored code or messages, explicit host approval."*
6. **Slide 6 (Fullscreen Terminal TUI)**: *"Prefer the terminal? Run `any` for a fullscreen TUI synced live with the Desktop daemon (6 themes, 80 slash commands)."*

---

## 3. Hard-Question FAQ & Objection Defense Playbook

Copy, adapt lightly to the commenter's tone, and never get defensive. If a commenter spots a real gap, acknowledge it directly and link/open a GitHub issue.

### Q1: "Why not just tmux + Claude Code / Codex?"

> If you only run one agent per repo or already enjoy maintaining custom tmux layouts, worktrees, and shell hooks, tmux + CLI is great and you probably don't need AnY.
>
> Where tmux broke down for us was **coordination and safety on the same working tree**:
> 1. **Shared conversation context**: In AnY, `@claude` and `@codex` see the same room transcript and can `@mention` each other serially without manual copy-paste between panes.
> 2. **Real-time write locks across sessions**: Two tmux panes running against the same repo will happily overwrite the same file. AnY's `PreToolUse` hooks block conflicting writes across rooms before they hit disk.
> 3. **Per-step rollback on a dirty tree**: Private Git index snapshots (`data/snapshot-<hash>.index`) let you undo an agent's step cleanly even when you already have uncommitted changes of your own.
> 4. **Zero-setup human & mobile access**: Inviting a teammate via link/QR or checking a long run from your phone works out of the box—and if you still want a terminal workflow, `any` gives you a fullscreen TUI backed by the same local daemon.

---

### Q2: "Is my code / API key sent to your cloud or Supabase?"

> **No.** Here is the exact data boundary (and since it's MIT open source, you can verify it in `bridge/cloud_relay.py` and `docs/CLOUD_ACCOUNT.md`):
>
> - **Local-first by default**: Local projects, rooms, agents, and LAN/Tailscale access require **zero account** and make zero calls to Supabase or the relay. Everything stays in local `data/` (`room.sqlite3`, `log.md`, `files/`).
> - **No API keys uploaded**: AnY runs your already-authenticated local CLIs (`claude`, `codex`, etc.) as local subprocesses. Model credentials never leave your machine.
> - **What Supabase stores (only if you opt in to Cloud Account)**: Your auth user UUID, verified email/display name for UI display, registered device metadata (random device UUID + name), online relay host heartbeat, and optional theme/language preferences if you toggle preference sync on. Never messages, attachments, local folder paths, or keys.
> - **What Encrypted Cloud Relay sees (only if you opt in)**: Your host opens an outbound TLS WebSocket tunnel to the relay. Both legs (Browser ↔ Relay and Relay ↔ Host) are TLS-encrypted. The relay forwards bytes **in memory only** with zero disk persistence of chat content or files. First-time access from any new device still requires explicit host approval (QR or 6-digit code) and uses `__Host-any_device` cookie hardening.

---

### Q3: "Why is Windows SmartScreen / macOS Gatekeeper warning me?"

> Fair catch—and thanks for calling it out. Being completely upfront:
>
> - Right now (`v2.9.0`), our **Windows installers are unsigned** and our **macOS DMGs are ad-hoc signed (not Apple-notarized)**. We already built the Windows Authenticode / Azure Artifact Signing pipeline in the repo (`docs/SIGNING.md`), and formal signing/notarization certificates are next on our release checklist—we just haven't funded and turned them on for public releases yet.
> - You shouldn't blindly click past OS warnings for software you don't trust. You have three clean ways to verify or bypass the installers entirely:
>   1. **Audit the MIT source** and run `python roundtable.py` directly (Python 3.11+).
>   2. **Use the CLI installer** (`curl` / `irm`, both plain auditable scripts in `website/`) and run `any`.
>   3. **Verify SHA-256 checksums** published on every GitHub Release (`website/update.json` and release assets) or build the Desktop bundle locally from source (`packaging/build_electron_macos.sh` / `build_electron.ps1`).

---

### Q4: "How is this different from Cursor / Devin / CCCC?"

> They solve adjacent but different layers of the stack:
>
> - **Cursor** is a single-player AI IDE (great when *you* are editing code interactively inside one editor). AnY doesn't replace your IDE—it's a multi-agent & human coordination workbench that can actually discover and work alongside Cursor while running Claude Code, Codex, and Gemini CLI in shared rooms.
> - **Devin** is a hosted, autonomous cloud software engineer running in remote sandboxes on its own subscription. AnY is **local-first** and runs directly against your local repos using the coding CLIs you already pay for.
> - **CCCC** and similar terminal-native orchestrators are built primarily for power users comfortable configuring terminals, hooks, and tunneling manually. AnY aims to give both CLI power users (`any` TUI) and non-ops developers (zero-config Desktop app + optional QR/Cloud Relay) the same safety guardrails—read-only Discussion mode, `PreToolUse` file locks, and private Git snapshot undo—in under 2 minutes.

---

### Q5: "What's the business model / will it stay MIT?"

> Yes—the core engine stays **MIT**. We follow an explicit **Open Core** split (documented transparently in `docs/PRODUCT_STRATEGY.md` right inside the repo):
>
> - **Always MIT / Open Source**: The local orchestration engine, multi-protocol daemon, all Harness/CLI/MCP/HTTP adapters, cross-session `PreToolUse` file locks, private Git index snapshot undo, Web UI, and CLI/TUI. Local multi-agent collaboration will never be paywalled.
> - **Future paid tiers (built separately to pay for infrastructure & ops convenience)**:
>   1. **Zero-friction Pro Desktop**: Formally code-signed/notarized installers, automated environment repair, and managed auto-updates.
>   2. **Hosted Cloud Relay & optional managed convenience**: Higher-bandwidth encrypted relay capacity and team-friendly remote access without self-hosting tunnels.
>   3. **Team / Enterprise features** (in separate private extensions): SSO/RBAC, centralized audit logs, and private/on-prem team deployments.

---

## 4. 7-Day Soft-Launch Execution Schedule

Phased rollout designed to catch onboarding friction early, maximize organic signal on Show HN, and avoid tripping Reddit/community spam filters.

### Day 0 — Pre-Launch Readiness Checklist (Do Not Skip)

- [ ] **Supabase & Cloud Relay Live Check**:
  - Verify `ANY_CLOUD_SUPABASE_AUTH_ENABLED=1` on production `any-cloud` Edge Function.
  - Smoke-test all 4 auth providers (Google, Microsoft, GitHub OAuth + Email OTP) on both Desktop loopback callback and CLI `any login` device-code flow.
  - Test mobile login & host discovery on `https://jun-genyan.github.io/AnY_Agents_and_You/pair-device.html` against a real desktop running `cloud_relay` mode; confirm first-time 6-digit/QR host approval works and revoking a device immediately blocks access.
- [ ] **Release & Checksum Verification (`v2.9.0`)**:
  - Confirm GitHub Release `v2.9.0` is marked `Latest`, all download links in `website/update.json` and `download.html` return `200`, and SHA-256 hashes match the uploaded binaries.
  - Run `curl -fsSL https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.sh | bash` (macOS/Linux) and `irm .../install-cli.ps1 | iex` (Windows) on clean environments to confirm zero install errors.
- [ ] **Media Assets**:
  - Record the **60–90s demo video** (1080p60, crisp zoom, subtitles) following the shot list in Section 2.3.
  - Export a **15-second silent looping GIF / MP4** showing `@claude @codex` parallel reply + file-lock block for embedding in Reddit/README/Discord.
- [ ] **GitHub Repo Polish**:
  - Verify `README.md` (English default) and `README.zh-CN.md` language links work cleanly.
  - Confirm `docs/QUICKSTART.md` and `docs/QUICKSTART.zh-CN.md` render cleanly with zero broken relative links.
  - Enable GitHub Discussions (Categories: *Show & Tell*, *Q&A*, *Agent Adapter Requests*) and add a minimal bug report issue template asking for `any doctor` output + OS + version.

---

### Day 1 (Monday) — Soft Dry-Run & Friction Catch

- **Morning (13:30–15:00 UTC)**:
  - Post the **6-tweet X / Twitter launch thread** with native 60–90s demo video.
  - Post in **`r/SideProject`** with the video + honest feedback ask.
- **Afternoon (16:00–19:00 UTC)**:
  - Share short (3-line + GIF/video + repo link) posts in 2–3 **Discord `#showcase` channels** (e.g., Anthropic/Claude Code community, LocalLLaMA, AI Engineer)—strictly obeying channel rules.
- **Evening**:
  - Log every confusing question, install hiccup, or doc gap from Day 1 replies. Patch `README.md` / `QUICKSTART.md` or install scripts immediately before Day 2.

---

### Day 2 (Tuesday) — Primary Spike: `Show HN`

- **13:30 UTC (08:30 ET / 05:30 PT)**:
  - Submit `Show HN` pointing directly to `https://github.com/JUN-Genyan/AnY_Agents_and_You`.
  - Immediately paste the technical top comment from Section 2.1.
- **13:30–20:00 UTC (Dedicated live response block)**:
  - Reply to every genuine technical question within 10–15 minutes using the FAQ playbook (Section 3).
  - Do **not** blast Reddit simultaneously on Day 2—keep full attention on HN threads and immediate hotfixes.

---

### Day 3 (Wednesday) — High-Intent Agent Subreddits (`r/ClaudeAI` + `r/vibecoding`)

- **14:30 UTC (09:30 ET)**: Post tailored Version A in **`r/ClaudeAI`** (leading with `PreToolUse` locks, write/cmd permission split, and `/any_standby`).
- **16:30 UTC (11:30 ET)**: Post tailored Version C in **`r/vibecoding`** with the native 60–90s demo video attached.
- **Anti-spam discipline**: Never copy-paste identical text across subreddits; engage authentically in every comment thread before posting anywhere else.

---

### Day 4 (Thursday) — Local-First & Power-User Subreddits (`r/LocalLLaMA` + `r/commandline` / `r/selfhosted`)

- **14:30 UTC (09:30 ET)**: Post tailored Version B in **`r/LocalLLaMA`** (leading with MIT, 100% offline/local-first, OpenCode/Aider/Qwen/custom HTTP drivers).
- **16:30 UTC (11:30 ET)**: Post a TUI-focused terminal demo in **`r/commandline`** (or self-hosted SQLite/Tailscale/systemd angle in **`r/selfhosted`**—pick one on Day 4 and save the other for next week so your Reddit account stays natural and well-paced).
- Optional: If relevant and non-repetitive, share a Codex-specific post in **`r/codex`** or a Cursor-companion workflow note in **`r/cursor`** only after verifying their latest self-promo rules.

---

### Day 5 (Friday) — Deep-Dive Engineering Content (Long-Tail Discovery)

- **14:00 UTC**: Publish a pure engineering deep-dive article on **Dev.to** and **Hashnode**:
  - Suggested title: *"How We Built Real-Time File Locks (`PreToolUse`) and Private Git Index Snapshots for Parallel Coding Agents"*
  - Include real code excerpts (`data/snapshot-<hash>.index`, SHA-256 pre-rollback check, `PreToolUse` lock flow, pure-stdlib WSS relay design) and link the repo at the bottom.
- **Lobste.rs note**: Only submit this technical write-up if you are already a member with good standing (or an existing member submits it organically). Never ask for invites or submit promotional links.
- Triage all GitHub issues and PRs opened during Days 1–4; label quick wins for a fast `v2.9.1` polish release.

---

### Day 6 (Saturday) — Patch Release (`v2.9.1`) or Product Hunt Prep

- Ship any critical onboarding/CLI/doc fixes gathered from launch week (tag a clean patch release if bugs were found, following `docs/RELEASE_WORKFLOW.md`).
- If targeting **Product Hunt**, schedule the launch for the following **Tuesday 00:01 PT (07:01 UTC)** rather than Saturday (weekday tech traffic is significantly higher) and finalize all 6 gallery slides + maker comment from Section 2.4.

---

### Day 7 (Sunday) — Launch Post-Mortem & Funnel Review

Review real adoption metrics (not just GitHub stars):
1. **Top-of-funnel**: Unique GitHub visitors, clones, CLI install script hits, Desktop downloads per OS.
2. **Activation & Retention**: Issues/Discussions opened, Cloud Account sign-ups (optional opt-in rate), Encrypted Cloud Relay active host count, repeat CLI/Desktop usage.
3. **Top 3 Objections / Friction Points**: Summarize the top recurring feedback (e.g., code signing priority, specific CLI driver requests like Windsurf/Cline, Docker/Linux AppImage requests).
4. Publish a concise, honest **"Launch Week Recap & What We're Fixing Next"** thread on X and GitHub Discussions thanking contributors and early testers.
