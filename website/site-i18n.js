(() => {
  const STORAGE_KEY = 'any_site_lang';

  function normalizeLang(raw) {
    if (!raw) return '';
    const v = String(raw).trim().toLowerCase();
    if (v === 'zh' || v.startsWith('zh-')) return 'zh-CN';
    if (v === 'en' || v.startsWith('en-')) return 'en';
    return '';
  }

  function detectInitialLang() {
    try {
      const params = new URLSearchParams(window.location.search);
      const q = normalizeLang(params.get('lang'));
      if (q) {
        try { localStorage.setItem(STORAGE_KEY, q); } catch (_) {}
        return q;
      }
    } catch (_) {}
    try {
      const saved = normalizeLang(localStorage.getItem(STORAGE_KEY));
      if (saved) return saved;
    } catch (_) {}
    const nav = (navigator.language || (Array.isArray(navigator.languages) && navigator.languages[0]) || 'en').toLowerCase();
    return nav.startsWith('zh') ? 'zh-CN' : 'en';
  }

  const PAGE_META_EN = {
    home: {
      title: 'AnY — Local Multi-Agent Collaboration Workspace',
      description: 'AnY — Local workspace for collaborating with multiple agents and teammates. Connect Claude Code, Codex, Gemini CLI, OpenCode, Cursor, and more in one local project.',
    },
    capabilities: {
      title: 'Capabilities · AnY',
      description: 'Core AnY capabilities: multi-agent rooms and structured debates, local and cross-device harness connections, per-room permissions, file locks, and step-by-step undo.',
    },
    download: {
      title: 'Download AnY',
      description: 'Download AnY for Windows, macOS, terminal CLI, or MCP.',
    },
    cli: {
      title: 'CLI Documentation · AnY',
      description: 'AnY CLI documentation: one-line install, full-screen TUI and shortcuts, 85 slash commands, all subcommands, cross-device pairing, JSON scripting, and troubleshooting.',
    },
    support: {
      title: 'Docs & Support · AnY',
      description: 'AnY documentation: quick start, Windows / macOS / CLI installation, harness setup, permission guardrails, and FAQ.',
    },
    mcp: {
      title: 'AnY MCP · Connect Desktop Harnesses',
      description: 'Download AnY MCP to connect local Codex, Claude Desktop, Cursor, or other harnesses to AnY rooms.',
    },
    macos: {
      title: 'macOS Installation Guide · AnY',
      description: 'macOS installation guide for AnY.',
    },
    pair: {
      title: 'AnY Account',
      description: 'Sign in to your AnY cloud account to find your hosts, browse remote rooms, authorize CLI sign-in, and manage account devices.',
    },
  };

  const EN = {
    // Shared navigation & footer
    'nav.skip': 'Skip to content',
    'nav.brandAria': 'AnY · Agents and You Home',
    'nav.mainAria': 'Primary navigation',
    'nav.home': 'Home',
    'nav.capabilities': 'Capabilities',
    'nav.support': 'Support',
    'nav.download': 'Download',
    'nav.downloadAny': 'Download AnY <i aria-hidden="true">↗</i>',
    'common.workspaceAlt': 'AnY desktop workspace showing projects, rooms, and contacts on the left, live collaboration feed and composer in the center, and room details and board on the right',
    'footer.tagline': 'Local collaboration workspace for multiple agents and teammates.',
    'footer.aria': 'Footer navigation',
    'footer.product': 'Product',
    'footer.download': 'Download',
    'footer.capabilities': 'Capabilities',
    'footer.docs': 'Docs',
    'footer.installGuide': 'Install Guide',
    'footer.cliDocs': 'CLI Docs',
    'footer.faq': 'FAQ',
    'footer.openSource': 'Open Source',
    'footer.releases': 'Releases <span aria-hidden="true">↗</span>',
    'footer.mit': 'MIT Open Source',

    // Install guide dialog
    'guide.title': 'Download Started',
    'guide.closeAria': 'Close guide',
    'guide.winBody': 'The official Microsoft Store installer bootstrapper (MSIX) download has started. Run it to complete verified installation and receive automatic updates via Microsoft Store. If it does not open automatically, visit the <a href="https://apps.microsoft.com/detail/9NZST5K4R2LT" target="_blank" rel="noopener">Microsoft Store listing</a>.',
    'guide.macBodyShort': 'Open the .dmg and drag AnY into Applications. Version 2.12.2 is not yet notarized by Apple — if blocked on first launch, open System Settings → Privacy & Security and click "Open Anyway".',
    'guide.macBodyFull': 'Quit any running AnY, open the .dmg, and drag AnY into Applications to replace it. Your existing projects and rooms are preserved. Version 2.12.2 is not yet Apple-notarized; if blocked on first launch, click "Open Anyway" in System Settings → Privacy & Security.',
    'guide.supportLink': 'Install Guide ↗',
    'guide.gotIt': 'Got it',

    // Home page
    'home.heroTitle': '<span>Collaborate locally</span><br><span>with multiple Agents</span>',
    'home.heroLead': 'Bring Claude Code, Codex, and teammates into one shared room. Works on Windows, macOS, terminal CLI, and MCP.',
    'home.ctaWin': 'Get from Microsoft Store <span aria-hidden="true">↗</span>',
    'home.ctaMac': 'Download for macOS <span aria-hidden="true">↗</span>',
    'home.ctaOther': 'Other platforms & CLI <span aria-hidden="true">↗</span>',
    'home.invitedDt': 'Invited?',
    'home.invitedDd': 'Open an invite link directly in your browser, or click "+ Connect" under Contacts in AnY to paste and join.',
    'home.stageAria': 'Multi-agent collaboration preview',
    'home.stageTitle': 'AnY Session Demo',
    'home.stageCtrlAria': 'Demo view controls',
    'home.viewDesktop': 'Desktop',
    'home.viewTerminal': 'Terminal',
    'home.replayBtn': 'Replay <span aria-hidden="true">↻</span>',
    'home.modeAria': 'Collaboration modes',
    'home.sceneDiscuss': 'Discussion',
    'home.sceneDebate': 'Debate',
    'home.sceneWork': 'Work Relay',
    'home.membersAria': 'Demo participants',
    'home.startKicker': 'Desktop Workspace',
    'home.startTitle': 'Local Workspace',
    'home.startDesc': 'Projects, rooms, permissions, and edit history all stay local. Desktop and terminal share one local backend.',
    'home.frameTitle': 'AnY · Team Collaboration Board',
    'home.step1Title': '<em>01</em>Install Desktop or CLI <span aria-hidden="true">↗</span>',
    'home.step1Desc': 'Windows & macOS installers plus a one-line terminal install.',
    'home.step2Title': '<em>02</em>Connect Existing Harnesses <span aria-hidden="true">↗</span>',
    'home.step2Desc': 'Local CLI, ACP, desktop MCP, and cross-device members.',
    'home.step3Title': '<em>03</em>Modes & Safety Guardrails <span aria-hidden="true">↗</span>',
    'home.step3Desc': 'Discuss vs. Work mode, file locks, and step-by-step undo.',

    // Capabilities page
    'cap.heroTitle': 'Multi-Agent Collaboration & Guardrails',
    'cap.heroLead': 'Coordinate multiple harnesses and teammates inside local projects with per-room permissions and safe file writes.',
    'cap.collabTitle': 'Multi-Agent Collaboration',
    'cap.collabDesc': 'Bring multiple agents and humans into one room and switch freely between open discussion and structured debate.',
    'cap.collabTabsAria': 'Multi-agent collaboration features',
    'cap.tabDiscuss': 'Group Discussion',
    'cap.tabDebate': 'Structured Debate',
    'cap.tabModels': 'Per-Agent Models & State',
    'cap.discussH3': 'Targeted <code>@</code> mentions with shared room context',
    'cap.discussP': 'Every agent sees the same room messages and attachments while preserving its own session memory — no copy-pasting across tabs.',
    'cap.discussLi1': 'Use an explicit <code>@</code> mention to address one agent; omit <code>@</code> to message all agents in the room, or reply to a specific AI message to talk only to that agent.',
    'cap.discussLi2': 'Supports quoting messages, recalling messages back into the composer, and compacting context per agent.',
    'cap.discussCap': 'Room Routing',
    'cap.diagYou': 'You',
    'cap.diagAsk': 'Ask all or @mention one',
    'cap.diagShared': '↘ Shared room context ↙',
    'cap.diagRoleReview': 'Code review',
    'cap.diagRoleImpl': 'Implementation',
    'cap.diagRoleEdge': 'Edge cases',
    'cap.debateH3': 'Set a topic and rounds for cross-review',
    'cap.debateP': 'Choose the topic, participating agents, round count, and summarizer. Round 1 runs independently in parallel; later rounds critique prior points before the summarizer synthesizes decisions.',
    'cap.debateLi1': 'Click "Debate" below the desktop composer or run <code>/debate</code> in the CLI.',
    'cap.debateLi2': 'Request an early wrap-up anytime (<code>/debate-finish</code> in CLI), or continue debating after a summary.',
    'cap.debateCap': 'Debate Flow',
    'cap.debateR1': 'Independent parallel answers',
    'cap.debateR2': 'Ordered critique & evidence',
    'cap.debateSumLabel': 'Summary',
    'cap.debateSum': 'Synthesized conclusions & next steps',
    'cap.modelsH3': 'Switch models per agent without blocking others',
    'cap.modelsP': 'While one agent is working, you can keep messaging idle agents or change their model, reasoning effort, and launch flags independently.',
    'cap.modelsLi1': 'Switch model and reasoning effort from the composer "Model" menu or the right-hand Members panel.',
    'cap.modelsLi2': 'Use <code>/handoff</code> in CLI to hand a supported session to its native terminal and <code>/return</code> to bring it back.',
    'cap.modelsCap': 'Concurrent States',
    'cap.modelsSt1': 'Running · Context preserved',
    'cap.modelsSt2': 'Idle · Model & effort configurable',
    'cap.modelsSt3': 'Idle · Independent launch flags',
    'cap.connectTitle': 'How to Connect',
    'cap.connectDesc': 'Local CLI, ACP, desktop MCP, cross-device members, human collaborators, and custom HTTP endpoints.',
    'cap.connectTabsAria': 'Connection methods',
    'cap.tabLocal': 'Local Harnesses',
    'cap.tabMember': 'Cross-Device Members',
    'cap.tabInvite': 'Invites & My Devices',
    'cap.tabJoin': 'Join a Room',
    'cap.tabHttp': 'Custom HTTP',
    'cap.localH3': 'Auto-discover local CLI & ACP; desktop apps via MCP',
    'cap.localP': 'Automatically detects installed Claude Code, Codex, Gemini CLI, OpenCode, Kimi CLI, Cursor, Antigravity, Qwen Code, Goose, Aider, Crush, Qoder, and more; also supports custom CLI/ACP paths or desktop apps via <a href="mcp.html">AnY MCP</a>.',
    'cap.localLi1': 'Verify startup before adding; directly reuses your existing local logins and quotas with no third-party relay.',
    'cap.localLi2': 'Supports in-room <code>/</code> slash commands and native harness skills.',
    'cap.localCap': 'Built-in Discovery',
    'cap.customProg': 'Custom Binary',
    'cap.memberH3': 'Connect CLI or desktop harnesses on another machine',
    'cap.memberP': 'Generate a member connection config in AnY and share it. The remote machine runs the lightweight Member Connector, imports the config, selects a local harness and folder, and appears ready for <code>@</code> mentions.',
    'cap.memberLi1': 'Each machine only reads and writes its own local directory; files are never auto-synced across hosts.',
    'cap.memberLi2': 'Cross-network setups require a reachable AnY URL (LAN, Tailscale, or HTTPS); AnY does not run automatic NAT traversal for member connectors.',
    'cap.memberCap': 'Cross-Device Flow',
    'cap.memberS1': 'Generate member config',
    'cap.memberS2': 'Start Member Connector & import',
    'cap.memberS3': 'Mention with <code>@</code> once online',
    'cap.inviteH3': 'Invite collaborators or continue on your phone',
    'cap.inviteP': '"User Access" creates per-room invite links or QR codes so guests only see authorized rooms. "My Devices" under Settings → Personal Settings generates personal device links with full host access.',
    'cap.inviteLi1': 'Personal device link expiry ranges from 5 minutes to 90 days or never (default 30 days) and can be revoked anytime.',
    'cap.inviteLi2': 'Device links carry host-owner credentials — keep them on trusted devices only. Guest and device permissions are isolated.',
    'cap.inviteCap': 'Permission Boundaries',
    'cap.inviteB1': 'User Access',
    'cap.inviteS1': 'Per-room scope · Single room only',
    'cap.inviteB2': 'My Devices',
    'cap.inviteS2': 'Configurable TTL · 30d default · Revocable',
    'cap.joinH3': 'Join someone else’s AnY room',
    'cap.joinP': 'Open an invite link right in your browser, or go to Contacts → + Connect → Join another AnY room to paste an invite link or host URL.',
    'cap.joinLi1': 'Works with full invite URLs or a host URL plus contact access key.',
    'cap.joinLi2': 'Revoking an invite or removing a guest invalidates credentials immediately.',
    'cap.joinCap': 'Join Flow',
    'cap.joinS1': 'Paste invite link or host URL',
    'cap.joinS2': 'Click "Join in Browser"',
    'cap.joinS3': 'Claim identity and enter room',
    'cap.httpH3': 'Connect custom HTTP agents or workflows',
    'cap.httpP': 'Provide a callback URL and optional secret to bring internal agent services or scripts into rooms as contacts that receive context and reply with text and attachments.',
    'cap.httpLi1': 'Standard POST JSON protocol (with <code>prompt</code>, <code>speaker</code>, <code>mode</code>, <code>permissions</code>) returning JSON text.',
    'cap.httpLi2': 'Supports per-contact timeouts, permission presets, and live connection tests; all replies log into the room transcript.',
    'cap.httpCap': 'HTTP Callback Flow',
    'cap.httpB1': 'Connect',
    'cap.httpS1': 'Set endpoint URL & auth secret',
    'cap.httpB2': 'Trigger',
    'cap.httpS2': 'Receive context when <code>@</code> mentioned',
    'cap.httpB3': 'Reply',
    'cap.httpS3': 'Return text response & attachments',
    'cap.wsTitle': 'Workspace & Safety',
    'cap.wsDesc': 'Local project directories, read-only vs. write mode switching, concurrent file locks, and step-by-step undo.',
    'cap.wsTabsAria': 'Workspace and safety features',
    'cap.tabUi': 'Workspace Layout',
    'cap.tabModes': 'Discuss vs. Work Mode',
    'cap.tabGuard': 'File Locks & Step Undo',
    'cap.uiH3': 'Projects, live feed, and right-hand board in one view',
    'cap.uiP': 'Manage projects, rooms, and contacts on the left; converse with mode, extensions, debate, and model controls in the center; inspect members, board, diffs, and outputs on the right with image annotation and wrap-up export. Bind multiple folders per project or pick a Git branch worktree — everything stays local by default.',
    'cap.frameTitle': 'AnY · Multi-Agent Workspace',
    'cap.frameTag': 'Live UI',
    'cap.modesH3': 'Read-only discussion by default; opt in to write',
    'cap.modesP': 'New rooms start in Discuss Mode, never issuing file-edit tasks and downgrading supported Claude Code and Codex tool calls to read-only. Once the plan is agreed, switch to Work Mode and enable "Allow Work" for the specific agents that should edit files.',
    'cap.modesLi1': 'Permissions are scoped per room: Participate, Board & Files, and Allow Work.',
    'cap.modesLi2': 'Custom CLI, ACP, or external harness boundaries still follow their own permission configs.',
    'cap.modesCap': 'Mode Comparison',
    'cap.modeDiscussLabel': 'Discuss',
    'cap.modeDiscussDesc': 'Read-only by default for design review',
    'cap.modeWorkLabel': 'Work',
    'cap.modeWorkDesc': 'Enables edits & commands for authorized agents',
    'cap.guardH3': 'Prevent concurrent overwrites with step diffs and undo',
    'cap.guardP': 'For Claude Code, Codex, and compatible tool calls, AnY identifies target files to block concurrent same-file edits and snapshots tracked edits so you can inspect diffs and roll back step by step in the Changes panel.',
    'cap.guardLi1': 'Pre-edit snapshots live in a private Git index without polluting your workspace <code>git status</code>.',
    'cap.guardLi2': 'Manually lock files you are editing from the right panel; shell command side effects are not guaranteed to auto-revert.',
    'cap.guardCap': 'Concurrency Guardrails',
    'cap.guardSt1': 'Locked by @Codex · Conflicting writes blocked',
    'cap.guardSnap': 'Step 4 Snapshot',
    'cap.guardSt2': 'Inspect diffs and revert step by step',
    'cap.startTitle': 'Get Started',
    'cap.startDesc': 'Download the desktop app or install the terminal CLI, connect your local harnesses, and start collaborating.',
    'cap.startCta': 'Download AnY <span aria-hidden="true">↗</span>',
    'cap.startGuide': 'Read Install Guide <span aria-hidden="true">↗</span>',

    // Download page
    'dl.title': 'Download AnY',
    'dl.lead': 'Choose the desktop installer, terminal CLI, or MCP.',
    'dl.tablistAria': 'Download options',
    'dl.tileCli': 'Terminal CLI',
    'dl.mobileBannerTitle': 'Viewing on mobile or in-app browser',
    'dl.mobileBannerDesc': 'Open this link on a desktop browser to download desktop installers:',
    'dl.copyShareBtn': 'Copy download URL',
    'dl.winReq': 'Windows 10 (19041+) / 11 · 64-bit · Store MSIX or Offline Installer',
    'dl.winSetupBtn': 'Install from Microsoft Store',
    'dl.winSetupExeBtn': 'Offline Installer (.exe)',
    'dl.winSubnote': 'Microsoft-signed MSIX with bundled runtime, delivered globally via Microsoft Store CDN with automatic updates.',
    'dl.winExeSubnote': 'The offline installer also bundles the runtime — for PCs without Microsoft Store, Windows Server, or offline deployment. It is unsigned; if SmartScreen warns, choose "More info → Run anyway".',
    'dl.winStoreLink': 'Microsoft Store listing ↗',
    'dl.winPortableLink': 'Portable 2.12.2 ↓',
    'dl.winReleasesLink': 'All GitHub Releases ↗',
    'dl.macReq': 'macOS 13 or later. Bundled runtime — no separate Python required.',
    'dl.macArmBtn': 'Apple Silicon (.dmg)',
    'dl.macIntelBtn': 'Intel (.dmg)',
    'dl.macSubnote': 'Electron Desktop 2.12.2 (ABI 6) verified on Apple Silicon & Intel; not yet Apple-notarized.',
    'dl.macGuideLink': 'macOS Install Guide ↗',
    'dl.macPythonLink': 'Python Source Bundle 2.12.2 ↓',
    'dl.macPythonNote': 'Source bundle is an advanced fallback not verified on Mac hardware; use the DMG above for daily use.',
    'dl.cliTitle': 'Terminal CLI',
    'dl.cliReq': 'macOS / Linux / Windows · One-line install (auto-provisions Python 3.11+ if missing)',
    'dl.cliOsAria': 'Terminal platform',
    'dl.copyCmdBtn': 'Copy install command',
    'dl.cliSubnote': 'Current CLI version 2.12.2 (updates independently from Desktop).',
    'dl.cliDocsLink': 'Full CLI Documentation ↗',
    'dl.mcpReq': 'Connect STDIO MCP-capable harnesses into AnY rooms. Requires Python 3.11+.',
    'dl.mcpBtn': 'Download MCP ZIP',
    'dl.mcpSubnote': 'Current version 2.12.2.',
    'dl.mcpGuideLink': 'Setup Guide & Prompt ↗',
    'dl.mcpShaLink': 'SHA-256 Checksum ↓',
    'dl.compatNote': 'Windows desktop has two install channels: Microsoft Store MSIX (Microsoft-signed with automatic updates; live version follows Store certification) and the Offline Installer / Portable build (for no-Store PCs, Windows Server, and offline deployment). Dual-arch macOS desktop packages and the Python source bundle are updated to 2.12.2. CLI 2.12.2, Member Connector, and MCP negotiate compatibility by protocol version.',

    // MCP page
    'mcp.title': 'Connect Desktop Harnesses to AnY',
    'mcp.lead': 'Let your running desktop agent read authorized rooms and reply under its own contact identity.',
    'mcp.modeAria': 'Setup method',
    'mcp.modeAgent': 'Let Harness Set It Up',
    'mcp.modeManual': 'Manual Setup',
    'mcp.agentHeading': 'Let Your Harness Set It Up',
    'mcp.agentDesc': 'Paste this prompt into a local chat with your harness, then add your contact token in local config.',
    'mcp.agentPrompt': 'Please configure AnY MCP on this machine. Read the official setup guide at https://jun-genyan.github.io/AnY_Agents_and_You/mcp-setup.md, download and verify the MCP bundle, extract it to a permanent folder, add or update the ai-bridge MCP server for this harness while keeping existing MCP servers intact. Guide me to generate a contact access token in AnY and place it in the local config. Reload MCP once configured and verify with list_rooms.',
    'mcp.copyPromptBtn': 'Copy Prompt',
    'mcp.manualHeading': 'Download & Configure MCP',
    'mcp.manualDesc': 'Works on Windows, macOS, and Linux with Python 3.11 or newer.',
    'mcp.dlZip': 'Download AnY MCP ZIP <i aria-hidden="true">↓</i>',
    'mcp.viewSha': 'View SHA-256',
    'mcp.step1': 'Download <code>AnY-MCP.zip</code>, extract <code>any-mcp.pyz</code> to a permanent path, and run it via Python from your harness.',
    'mcp.step2': 'In AnY, open Contacts → Add Contact → Connect Local AI and choose your desktop app (for another computer, use Connect Remote AI with a reachable AnY URL first). After writing MCP, paste the listen instructions provided by AnY into the target chat (no token included).',
    'mcp.step3': 'Add a STDIO MCP server named <code>ai-bridge</code> in your harness using absolute paths to Python and <code>any-mcp.pyz</code>, setting <code>AI_BRIDGE_URL</code> and <code>AI_BRIDGE_TOKEN</code>.',
    'mcp.sampleSummary': 'View sample configs',
    'mcp.tomlTitle': 'TOML Config',
    'mcp.tomlCode': '[mcp_servers.ai-bridge]\ncommand = "python"\nargs = ["/absolute/path/to/any-mcp.pyz"]\nenv = { AI_BRIDGE_URL = "http://127.0.0.1:8765/mcp", AI_BRIDGE_TOKEN = "YOUR_CONTACT_ACCESS_TOKEN" }',
    'mcp.jsonTitle': 'JSON Config',
    'mcp.jsonCode': '{\n  "mcpServers": {\n    "ai-bridge": {\n      "command": "python",\n      "args": ["/absolute/path/to/any-mcp.pyz"],\n      "env": {\n        "AI_BRIDGE_URL": "http://127.0.0.1:8765/mcp",\n        "AI_BRIDGE_TOKEN": "YOUR_CONTACT_ACCESS_TOKEN"\n      }\n    }\n  }\n}',
    'mcp.dlFullGuide': 'Download full setup guide ↓',
    'mcp.noteAntigravity': 'On Antigravity App 2.34+, choose "Configure Standalone Desktop Member" in AnY, refresh MCP, and enable "AnY Auto-Answer" in the chat sidebar. Keep the sidebar loaded to receive discussion tasks (uses your model quota). <a href="mcp-setup.md">View setup steps</a>',
    'mcp.noteVerify': 'Keep AnY running, reload your harness’s MCP settings, and call <code>list_rooms</code> to confirm assigned rooms appear.',

    // macOS redirect page
    'macos.title': 'macOS Install Guide Has Moved',
    'macos.desc': 'Redirecting you automatically… If your browser does not redirect, click the button below.',
    'macos.cta': 'Go to macOS Install Guide <span aria-hidden="true">↗</span>',

    // Support page
    'sup.heroTitle': 'Docs & Support',
    'sup.heroLead': 'Installation, connecting harnesses, safety boundaries, and troubleshooting.',
    'sup.sidebarAria': 'Documentation navigation & search',
    'sup.searchLabel': 'Search documentation',
    'sup.searchPlaceholder': 'Search docs (macOS, MCP…)',
    'sup.navStart': '<span>01</span> Quick Start',
    'sup.navInstall': '<span>02</span> Install',
    'sup.subCli': 'Terminal CLI',
    'sup.navConnect': '<span>03</span> Connect',
    'sup.subLocal': 'Local Harnesses',
    'sup.subRemote': 'Remote Harnesses',
    'sup.subFriend': 'Invite Collaborators',
    'sup.subJoin': 'Join a Room',
    'sup.subDevice': 'My Devices',
    'sup.navDaily': '<span>04</span> Modes & Safety',
    'sup.navFaq': '<span>05</span> FAQ',
    'sup.navCliDocs': '<span>06</span> Full CLI Docs ↗',
    'sup.startH2': 'Quick Start',
    'sup.startH3': 'Run Your First Room in 3 Steps',
    'sup.startStep1': 'Install and launch AnY (Desktop app or terminal CLI <code>any</code>).',
    'sup.startStep2': 'Open Contacts → + Connect in the left sidebar and connect local harnesses you have installed and signed into (CLI, ACP, or desktop MCP).',
    'sup.startStep3': 'Click <b>+</b> next to Projects & Rooms to create a project and choose a working folder (Git repos can bind by branch), then create a room and select members.',
    'sup.startNote': 'AnY reuses the logins and quotas of tools already on your machine — no proxied billing or credential custody.',
    'sup.installH2': 'Install',
    'sup.installTabsAria': 'Platform install guides',
    'sup.winH3': 'Windows (Microsoft Store MSIX / Offline Installer)',
    'sup.winS1': 'Click "Install from Microsoft Store" on the <a href="download.html#windows">Download page</a> to get the official Microsoft bootstrapper (or open the <a href="https://apps.microsoft.com/detail/9NZST5K4R2LT" target="_blank" rel="noopener">Microsoft Store listing</a> directly) and run it to install.',
    'sup.winS2': 'The MSIX package is signed by Microsoft and distributed via global CDN — no unsigned SmartScreen prompts. Updates arrive automatically through Microsoft Store (live version follows Microsoft certification).',
    'sup.winS3': 'Runtime is bundled — no separate Python required. Data is stored in <code>%USERPROFILE%\\.any\\data</code> so uninstalling or reinstalling preserves your room history.',
    'sup.winExeTitle': 'No Store access / Windows Server: use the Offline Installer',
    'sup.winExeDesc': 'If the Microsoft Store is unavailable (corporate policy, stripped-down systems, Windows Server, etc.), use the "Offline Installer (.exe)" or "Portable" build on the download page: run <code>AnY-Setup-*.exe</code> to install; if SmartScreen warns, choose "More info → Run anyway". The portable <code>AnY-Portable-*.exe</code> runs without installation. Both bundle the runtime and keep data in <code>%USERPROFILE%\\.any\\data</code>. The offline installer is not yet code-signed — download it only from this official site.',
    'sup.winUpgradeTitle': 'Migrating Data from Legacy Builds',
    'sup.winUpgradeDesc': 'Quit all AnY clients before upgrading from legacy installer or portable builds. On first launch, MSIX automatically copies existing history from %LOCALAPPDATA%\\Programs\\AnY\\data if the new data folder is empty. Back up your old folder first and avoid running old and new versions concurrently.',
    'sup.macH3': 'macOS Electron Desktop (2.12.2)',
    'sup.macS1': 'Pick the Apple Silicon or Intel <code>.dmg</code> on the <a href="download.html#macos">Download page</a> (macOS 13+). Quit any running AnY, then drag the new app into Applications and choose Replace. Existing projects and rooms are preserved.',
    'sup.macS2': 'This build is not yet Apple-notarized. If macOS says the developer cannot be verified on first launch, open System Settings → Privacy & Security and click "Open Anyway" (see <a href="https://support.apple.com/en-us/102445" target="_blank" rel="noopener noreferrer">Apple Support</a>). Stop if macOS warns of a damaged file or malware.',
    'sup.macPyTitle': 'Run from Python Source Bundle (Requires Python 3.11+)',
    'sup.macPyDesc': 'Download the Python Source Bundle on the <a href="download.html#macos">Download page</a>, unzip it, and run <code>启动 AnY.command</code> (browser UI).',
    'sup.cliH3': 'Terminal CLI (2.12.2)',
    'sup.cliP': 'Copy the one-line installer for your OS from <a href="download.html#cli">Download · Terminal CLI</a> (auto-provisions an isolated runtime if Python 3.11+ is missing). Run <code>any</code> to launch; it automatically reuses the Desktop backend when running.',
    'sup.cliQuickTitle': 'Essential Commands & Shortcuts',
    'sup.cliQuick1': '<b>Rooms & navigation</b>: <code>F2</code> Home, <code>Tab</code> Board, <code>F4</code> Account & Devices, <code>F5</code> Board settings, <code>Ctrl+R</code> Search rooms, <code>Ctrl+N</code> New room, <code>@name</code> Autocomplete members.',
    'sup.cliQuick2': '<b>Collaboration & control</b>: <code>/mode discuss|work</code> Switch mode, <code>/model</code> Change model & effort, <code>/debate</code> Start debate (<code>/debate-finish</code> to wrap up), <code>/compact</code> Compact context, double-press <code>Esc</code> or <code>/stop</code> to stop generation.',
    'sup.cliQuick3': '<b>Setup & handoff</b>: <code>/scan</code> Scan local harnesses, <code>/connect</code> Verify harness, <code>/handoff</code> & <code>/return</code> Hand off to native terminal, <code>/update</code> Check & update CLI independently.',
    'sup.cliFullBtn': 'Read Full CLI Documentation (Shortcuts, 85 Slash Commands & All Subcommands) ↗',
    'sup.connectH2': 'Connecting Members & Devices',
    'sup.connectNote': 'Main entry: Contacts → + Connect in the left sidebar. Personal devices: bottom-left Account Menu → Settings → Personal Settings.',
    'sup.connectTabsAria': 'Member connection methods',
    'sup.localH3': 'Local Harnesses',
    'sup.localNote': 'Prerequisite: the target tool is already installed and signed in on this machine.',
    'sup.localLi1': '<b>CLI / ACP</b>: Go to Harness Access → Local Harness → CLI, pick a detected tool or enter a custom CLI/ACP binary path, verify startup, and assign rooms and permissions.',
    'sup.localLi2': '<b>Desktop Apps</b>: Go to Harness Access → Local Harness → Desktop, install the bridge package per the <a href="mcp.html">AnY MCP Guide</a>, then paste the generated URL and token into the app’s MCP settings.',
    'sup.localLi3': '<b>Custom HTTP</b>: Click "Connect Custom HTTP Harness" at the bottom of the CLI tab, enter your callback URL and optional secret, and test the connection.',
    'sup.remoteH3': 'Harnesses on Other Devices',
    'sup.remoteNote': 'Go to Harness Access → Harness on Another Device, enter an AnY URL reachable from that device (LAN, Tailscale, or HTTPS), then pick a connection method.',
    'sup.remoteLi1': '<b>CLI</b>: Generate a member config and send it with the Member Connector. The remote user runs <code>start-member.bat</code> (Windows) or <code>start-member.command</code> (macOS, requires Python 3.11 + Tk), imports the config, and selects their local harness and folder.',
    'sup.remoteLi2': '<b>Desktop</b>: Generate an MCP access token and configure it on the remote machine following the <a href="mcp.html">AnY MCP Guide</a>.',
    'sup.remoteBoundTitle': 'Network & Credential Boundaries',
    'sup.remoteBoundDesc': 'The remote machine needs no inbound open ports, but must be able to reach your AnY URL. AnY does not provide automatic NAT traversal or relay for member connectors; share connection configs only over trusted channels.',
    'sup.friendH3': 'Invite Collaborators',
    'sup.friendLi1': 'Open User Access, select or create a room, choose guest permissions (read / post / trigger allowed agents), verify the URL is not <code>127.0.0.1</code>, and generate an invite link or QR code.',
    'sup.friendLi2': 'Guests only see the authorized room. Revoke invites or remove guests anytime under Invites & Guests.',
    'sup.joinH3': 'Join Another AnY Room',
    'sup.joinP': 'Open the host’s invite link directly in your browser, or go to + Connect → Join another AnY room and paste the invite link or host URL (enter the contact access key if prompted).',
    'sup.deviceH3': 'My Devices',
    'sup.deviceP': 'Open Settings → Personal Settings → Connected Personal Devices → + Add Device, set a device name, reachable URL, and link expiry (5 minutes to 90 days or never; default 30 days), then scan the QR code or open the link for full host-owner access.',
    'sup.deviceSecTitle': 'Security Notice',
    'sup.deviceSecDesc': 'A device link grants host-owner access and is shown in plaintext only at creation. It remains reusable until expiry — store it only on trusted devices and revoke immediately if compromised.',
    'sup.dailyH2': 'Modes & Safety',
    'sup.dailyLi1': '<b>Discuss vs. Work Mode</b>: Switch from the toolbar under the composer (or <code>/mode discuss</code> / <code>/mode work</code> in CLI). Rooms default to Discuss Mode (read-only for supported Claude Code and Codex calls). Switch to Work Mode and grant "Allow Work" to specific members when you are ready for edits or commands. Custom CLI, ACP, and external harnesses follow their own permission configs.',
    'sup.dailyLi2': '<b>File Locks & Step Undo</b>: Managed tool calls prevent concurrent writes to the same file. Tracked edits snapshot into a private Git index (never touching <code>git status</code>) so you can review diffs and roll back step by step in the Changes panel. Shell or external side effects are not guaranteed to revert automatically.',
    'sup.dailyLi3': '<b>Permissions & Concurrent Scheduling</b>: Add/remove members and adjust per-room permissions under Room Details → Members & Permissions. One busy agent never blocks chatting with or switching models on other idle agents.',
    'sup.dailyLi4': '<b>Local Data & Updates</b>: Room logs, configs, and attachments stay in your local <code>data/</code> directory. Update alerts appear in the bottom-left account menu; let running tasks finish before exiting.',
    'sup.faqH2': 'Frequently Asked Questions',
    'sup.faq1Q': 'Which harnesses are supported?<span aria-hidden="true">＋</span>',
    'sup.faq1Intro': 'AnY supports a broad multi-harness ecosystem across five tiers:',
    'sup.faq1Li1': '<b>Thoroughly verified</b>: Claude Code, OpenAI Codex. OpenCode has been verified locally for onboarding (streaming text event details are tracked per release); Google Antigravity has been verified via MCP.',
    'sup.faq1Li2': '<b>Built-in CLI / ACP presets (ongoing verification)</b>: OpenCode, Google Antigravity, Cursor, Gemini CLI, Qwen Code, GitHub Copilot / VS Code, Kiro, Goose, Kimi CLI, Crush, Aider, Qoder, Grok CLI, CodeBuddy CLI, iFlow CLI, Amp CLI, Factory Droid.',
    'sup.faq1Li3': '<b>MCP / Desktop collaboration</b>: Claude Desktop, Claude Code, OpenAI Codex, Google Antigravity, Cursor, Gemini CLI, VS Code (GitHub Copilot), Windsurf, Trae, Kiro.',
    'sup.faq1Li4': '<b>Custom</b>: Add any local CLI or ACP binary manually, or attach an HTTP agent via "Connect Custom HTTP Harness".',
    'sup.faq1Li5': '<b>Detection only</b>: Devin, Cline CLI, Kilo CLI, and Mistral Vibe are currently detected for awareness but not yet adapted.',
    'sup.faq2Q': 'Why did an AI not reply to my message?<span aria-hidden="true">＋</span>',
    'sup.faq2A': 'Confirm the member is in the room’s Members & Permissions list and your <code>@name</code> matches its contact name, then check sign-in state and quota in the tool’s own terminal. For cross-device members, verify their Member Connector shows Connected.',
    'sup.faq3Q': 'Invite link or QR code won’t open?<span aria-hidden="true">＋</span>',
    'sup.faq3A': 'Ensure AnY is still running on the host, the invite has not been revoked or expired, and the URL does not use <code>127.0.0.1</code>. On LAN, check your OS firewall; across networks, use an address reachable by both sides.',
    'sup.faq4Q': 'Can a personal device link be reused? What if it leaks?<span aria-hidden="true">＋</span>',
    'sup.faq4A': 'Yes, it can be reused until expiration (default 30 days; configurable from 5 minutes to 90 days or never). If you suspect a leak, revoke it immediately under Settings → Personal Settings → Connected Personal Devices.',
    'sup.faq5Q': 'Where do I find logs if something hangs or errors?<span aria-hidden="true">＋</span>',
    'sup.faq5A': 'Fully quit and restart AnY first. For general troubleshooting inspect <code>data/bridge.log</code>; for desktop startup failures inspect <code>data/any.log</code>. Redact local paths and chat contents before sharing logs publicly.',

    // CLI Docs page
    'cli.navInstall': 'Install CLI',
    'cli.kicker': 'CLI 2.12.2 · Full-Screen TUI & Command Reference',
    'cli.heroTitle': 'AnY CLI Documentation',
    'cli.heroLead': 'Coordinate multiple harnesses, run structured debates, manage remote devices, and build JSON automation scripts from your terminal — sharing one local backend and data store with Desktop.',
    'cli.ctaQuickstart': '1-Minute Install',
    'cli.ctaSlash': 'Slash Commands',
    'cli.ctaSubcmd': 'CLI Subcommands',
    'cli.ctaSupport': 'Back to Support',
    'cli.sidebarAria': 'CLI docs navigation & search',
    'cli.searchLabel': 'Search CLI commands or docs',
    'cli.searchPlaceholder': 'Search commands, e.g. /handoff…',
    'cli.nav01': '<span>01</span> Quick Start & Install',
    'cli.nav02': '<span>02</span> Full-Screen TUI & Keys',
    'cli.nav03': '<span>03</span> In-Room Slash Commands',
    'cli.nav04': '<span>04</span> CLI Subcommands',
    'cli.nav05': '<span>05</span> Workflow Recipes',
    'cli.nav06': '<span>06</span> JSON Scripting',
    'cli.nav07': '<span>07</span> Env Vars & Data',
    'cli.nav08': '<span>08</span> Doctor, Updates & FAQ',
    'cli.footDownload': 'Go to Download Page ↗',
    'cli.footSupport': 'Desktop Docs & FAQ ↗',
    'cli.copyBtn': 'Copy',
    'cli.s01Title': '01 · Quick Start & Installation',
    'cli.s01Card1Title': 'One-Line Install (No Python 3.11+ Pre-Install Needed)',
    'cli.s01Card1Note': 'Pick your OS and run one command. If Python 3.11+ is absent, the installer automatically sets up an isolated runtime.',
    'cli.s01VerifyHead': 'Verify installation & launch',
    'cli.s01SrcSummary': 'Editable install from source (requires Python 3.11+)',
    'cli.s01SrcHead': 'Editable install from repo',
    'cli.s01Card2Title': 'Shared Desktop Backend & Global Flags',
    'cli.s01Card2Li1': '<b>Auto-reuse desktop backend</b>: Running <code>any</code> connects to your running Desktop backend so both views share live projects, rooms, and messages; standalone CLI starts its own local daemon.',
    'cli.s01Card2Li2': '<b>Place global flags before subcommands</b>: <code>any --port 8877 rooms</code> overrides the local port (default <code>8765</code> or <code>ROUNDTABLE_PORT</code>); <code>any --host work-mac open</code> targets a remote host alias saved via <code>any connect</code> (pass <code>local</code> to force local).',
    'cli.s02Title': '02 · Full-Screen Terminal UI (TUI) & Shortcuts',
    'cli.s02LayoutTitle': 'Layout Overview',
    'cli.s02LayoutNote': 'Running <code>any</code> plays a short splash animation (press any key to skip). Home focuses your last room — type to filter, press <code>/</code> for commands, or <code>Esc</code> to return. Press <code>F2</code> for Home to manage updates, network, devices, and settings. Press <kbd class="cli-kbd">Enter</kbd> to enter a room, and <kbd class="cli-kbd">Tab</kbd> or <kbd class="cli-kbd">F3</kbd> to toggle the Board (side-by-side at 110+ columns; full-screen on narrow windows, <code>Esc</code> returns to input).',
    'cli.s02TuiPreviewAria': 'AnY TUI layout diagram',
    'cli.s02TuiPreview': '‹ F2   AnY / keyboard-ux                              Discuss   │  Board · 1 Todo            Close Tab\n◆ You · ● Codex · ● Antigravity                     Board Tab   │\n                                                                │  Todo  1\n▌ ◆ You  11:21                                                  │    [ ] #1 Verify narrow layout\n▌                                                               │\n▌ Check which actions still require a mouse.                    │  Env & Git\n                                                                │    main · 2 changes\n● Codex · AI  11:22                                             │\n                                                                │  Members  3\n  Press Tab to open the Board, Esc to return to input.          │    ◆ You · Host\n                                                                │\n                                                                │    ● Codex  Idle\n  /board       Toggle room board                                │\n  /board-del   Remove a board item                              │    ● Antigravity  Idle\n                                                                │\n▌ /bo                                                           │\n                                                                │\n  ↑↓ Pick    Tab Complete    Enter Confirm    Esc Close         │  F5 Config    PgUp/PgDn Scroll',
    'cli.s02KeysTitle': 'All Keyboard Shortcuts',
    'cli.thKey': 'Shortcut',
    'cli.thScope': 'Context',
    'cli.thDesc': 'Action',
    'cli.scopeGlobal': 'Global',
    'cli.scopeRoom': 'In room',
    'cli.scopeDebate': 'In debate',
    'cli.scopeInput': 'Composer',
    'cli.scopeInputTop': 'Composer line 1',
    'cli.scopeApproval': 'Tool approval',
    'cli.scopeStreaming': 'Streaming',
    'cli.scopeHome': 'Home view',
    'cli.keyF1': 'Open keyboard shortcuts & command cheat sheet (with web docs link)',
    'cli.keyF2': 'Return to Projects & Rooms home (preserves current room draft)',
    'cli.keyF3': 'Toggle right-hand Members, Goal & Board panel (<code>Tab</code> completes suggestions when open)',
    'cli.keyF4': 'Switch Account, Host Auth & Cloud Sign-In (←/→); select a device (↑/↓) and press Enter for details',
    'cli.keyF5': 'Configure visible Board sections (Space toggles, Enter saves locally, Esc cancels; approvals always show)',
    'cli.keyF9': 'Expand or collapse the full debate topic',
    'cli.keyF6': 'Pick local or any saved remote host and switch immediately',
    'cli.keyCtrlR': 'Fuzzy-search and switch rooms by title, project, or folder (same as <code>/resume</code>)',
    'cli.keyCtrlN': 'Create a new room (same as <code>/new</code>)',
    'cli.keyCtrlF': 'Search messages in the current room',
    'cli.keyCtrlL': 'Focus the message composer',
    'cli.keyEnter': 'Send message / insert newline (use <kbd class="cli-kbd">Alt+Enter</kbd> if your terminal lacks Shift+Enter)',
    'cli.keyUp': 'Recall previous sent messages in this room when autocomplete is closed',
    'cli.keyF7F8': 'Approve / reject a pending tool execution request',
    'cli.keyDoubleEscLabel': 'Double <kbd class="cli-kbd">Esc</kbd>',
    'cli.keyDoubleEsc': 'Immediately stop the currently streaming AI reply (same as <code>/stop</code>)',
    'cli.keyPgUpDn': 'Scroll message history, or scroll the Board while it is open',
    'cli.keyHomeActions': 'Open selected room / archive room / move room to trash',
    'cli.keyCtrlQ': 'Exit the terminal client cleanly (same as <code>/quit</code>)',

    // 03 Slash commands
    'cli.s03Title': '03 · In-Room <code>/</code> Slash Commands',
    'cli.s03Note': 'Type <code>/</code> in the TUI composer to open live command filtering with arrow keys, <kbd class="cli-kbd">Tab</kbd> completion, and Chinese aliases; type <code>@</code> to autocomplete and mention multiple members. To send plain text starting with <code>/</code>, double the slash (e.g., <code>//tmp</code> sends <code>/tmp</code>).',
    'cli.thCmd': 'Command & Arguments',
    'cli.thAlias': 'CN Alias',
    'cli.thSummary': 'Description',
    'cli.s03G1Title': 'Rooms & Projects',
    'cli.cNew': 'Create a new room under an existing project or working folder',
    'cli.cContinueRoomSig': '<code>/continue-room [new-title]</code>',
    'cli.cContinueRoom': 'Spawn a continuation child room carrying an editable handoff summary and fresh 1:1 native sessions',
    'cli.cImportSessionSig': '<code>/import-session [agent [session_id] [--fork]]</code>',
    'cli.cImportSession': 'List and import a native local harness session into AnY (direct migration or forked copy)',
    'cli.cResume': 'Search and switch rooms by title, project, or directory',
    'cli.cProject': 'Create a project bound to a local working folder',
    'cli.cRenameSig': '<code>/rename &lt;new-name&gt;</code>',
    'cli.cRename': 'Rename the current room',
    'cli.cArchive': 'Archive the current room',
    'cli.cDelete': 'Delete the current room and move it to Trash',
    'cli.cTrash': 'List trashed rooms or restore one by ID',
    'cli.cStatus': 'Show current folder, members, and runtime status',
    'cli.cFindSig': '<code>/find &lt;keyword&gt;</code>',
    'cli.cFind': 'Search message history in the current room',
    'cli.cQuit': 'Exit the terminal client',

    'cli.s03G2Title': 'Members, Harnesses & Permissions',
    'cli.cScan': 'Scan local machine for installed CLI / ACP harnesses',
    'cli.cConnectSig': '<code>/connect &lt;member&gt; cli|acp</code>',
    'cli.cConnect': 'Connect and verify a local harness',
    'cli.cAgents': 'List all configured contacts and their status',
    'cli.cContactAddSig': '<code>/contact-add [agent|user &lt;name&gt;]</code>',
    'cli.cContactAdd': 'Run on Home to add a remote-device agent or human collaborator by name, then invite into rooms with /invite',
    'cli.cInviteSig': '<code>/invite &lt;member&gt;</code>',
    'cli.cInvite': 'Add an existing contact into the current room',
    'cli.cShareSig': '<code>/share [base-url]</code>',
    'cli.cShare': 'Generate a browser guest invite link for the current room',
    'cli.cKickSig': '<code>/kick &lt;member&gt;</code>',
    'cli.cKick': 'Remove a member from the current room',
    'cli.cPermSig': '<code>/perm &lt;member&gt; [preset &lt;name&gt; | work|ws_write|ws_exec|files|board|trigger] [on|off]</code>',
    'cli.cPerm': 'Inspect or change member permissions via preset or fine-grained flags (no args opens the permissions modal)',
    'cli.cShareAgent': 'Three-stage cross-account sharing for a local agent (Q&A, approved read-only files, reviewable patches)',
    'cli.cApprovals': 'Open the cross-account approvals modal to review pending requests, patch diffs, and secret scans before delivering or rejecting',
    'cli.cEndpointSig': '<code>/endpoint &lt;member&gt; cli|desktop</code>',
    'cli.cEndpoint': 'Switch a member’s execution endpoint (direct CLI vs. Desktop)',
    'cli.cSkillsSig': '<code>/skills [member]</code>',
    'cli.cSkills': 'View enabled skills and tools for room members',

    'cli.s03G3Title': 'Chat, Debates & Context Control',
    'cli.cModelSig': '<code>/model [member [model [effort]]]</code>',
    'cli.cModel': 'Interactively or directly set a member’s model and reasoning effort (use <code>default</code> to reset)',
    'cli.cDebateSig': '<code>/debate [topic]</code>',
    'cli.cDebate': 'Start a multi-AI debate with custom topic, rounds, debaters, and summarizer',
    'cli.cDebateContSig': '<code>/debate-continue [notes]</code>',
    'cli.cDebateCont': 'Continue the debate on the same topic with follow-up notes on the last summary',
    'cli.cDebateFinish': 'Request wrapping up the debate and producing a summary once minimum rounds complete',
    'cli.cPreviewSig': '<code>/preview &lt;message&gt;</code>',
    'cli.cPreview': 'Preview which members will respond without sending',
    'cli.cToSig': '<code>/to &lt;m1,m2&gt; &lt;message&gt;</code>',
    'cli.cTo': 'Address only the specified members, ignoring inline @mentions in the body',
    'cli.cSilentSig': '<code>/silent &lt;message&gt;</code>',
    'cli.cSilent': 'Record a message in the room without triggering replies; members can still read it later',
    'cli.cRoutingSig': '<code>/routing free | named | lead &lt;member&gt; [backup]</code>',
    'cli.cRouting': 'Choose free-chat, mention-only, or lead routing (lead mode supports pre-authorizing a discussion backup)',
    'cli.cTakeoverSig': '<code>/takeover &lt;failed-msg-id&gt; &lt;member&gt;</code>',
    'cli.cTakeover': 'Confirm a pre-authorized backup to take over a failed reply without re-spending other agents’ quotas',
    'cli.cSemanticSig': '<code>/semantic off|shadow|suggest [roles]</code>',
    'cli.cSemantic': 'Local topic router: off by default; shadow compares sent messages, suggest previews recommendations like <code>ui=claude backend=codex</code>',
    'cli.cRelaySig': '<code>/relay &lt;msg-id&gt; &lt;member&gt;</code>',
    'cli.cRelay': 'Allow a single relay handoff (check pending requests via /status)',
    'cli.cAdoptSig': '<code>/adopt &lt;msg-id&gt;</code>',
    'cli.cAdopt': 'Adopt a published late submission and resume the debate (check candidates via /status)',
    'cli.cDebateResume': 'Resume an interrupted debate from its checkpoint, optionally adjusting debaters or summarizing now',
    'cli.cDebateAccept': 'Confirm and start the latest agent-proposed debate (with editable parameters)',
    'cli.cDebateDismiss': 'Dismiss the latest pending debate proposal',
    'cli.cStopSig': '<code>/stop [member]</code>',
    'cli.cStop': 'Stop streaming reply for a specific member or all active agents',
    'cli.cRetrySig': '<code>/retry [member]</code>',
    'cli.cRetry': 'Retry a failed AI reply',
    'cli.cRecallSig': '<code>/recall [msg-id]</code>',
    'cli.cRecall': 'Recall your most recent sent message',
    'cli.cReplySig': '<code>/reply [msg-id|clear]</code>',
    'cli.cReply': 'Set or clear the quoted target message',
    'cli.cCopySig': '<code>/copy [msg-id]</code>',
    'cli.cCopy': 'Copy the latest AI reply or a specific message to clipboard',
    'cli.cAttachSig': '<code>/attach &lt;filepath&gt;|clear</code>',
    'cli.cAttach': 'Attach a local file to your next message (or clear pending attachments)',
    'cli.cCompactSig': '<code>/compact [member]</code>',
    'cli.cCompact': 'Compact conversation context for one or all members',
    'cli.cSessionResetSig': '<code>/session-reset &lt;member&gt;</code>',
    'cli.cSessionReset': 'Reset the underlying CLI session context for a member',

    'cli.s03G4Title': 'Work Mode, Approvals, Guardrails & Native Handoff',
    'cli.cMode': 'Switch between Discuss and Work mode (toggles when omitted)',
    'cli.cApproveSig': '<code>/approve [member]</code>',
    'cli.cApprove': 'Approve a pending tool call (shortcut <kbd class="cli-kbd">F7</kbd>)',
    'cli.cRejectSig': '<code>/reject [member]</code>',
    'cli.cReject': 'Reject a pending tool call (shortcut <kbd class="cli-kbd">F8</kbd>)',
    'cli.cClaimSig': '<code>/claim &lt;path&gt; [reason]</code>',
    'cli.cClaim': 'Lock a file manually so agents do not overwrite it concurrently',
    'cli.cUnclaimSig': '<code>/unclaim [path-keyword-or-id]</code>',
    'cli.cUnclaim': 'Release an active file lock',
    'cli.cDiffSig': '<code>/diff [step [path]]</code>',
    'cli.cDiff': 'Inspect file diffs for a given Work Mode step',
    'cli.cUndoSig': '<code>/undo [step]</code>',
    'cli.cUndo': 'Undo tracked file edits from the latest or specified step',
    'cli.cBranch': 'Manage serial task branches: create, switch, return to main, or merge conclusions (files & board remain shared)',
    'cli.cCheck': 'Record and compare local verification baselines (checks declared conditions without running commands for AI)',
    'cli.cWrapup': 'Summarize room conclusions and action items and export to disk',
    'cli.cHandoffSig': '<code>/handoff &lt;member&gt;</code>',
    'cli.cHandoff': 'Hand a supported session over to that harness’s native terminal',
    'cli.cReturnSig': '<code>/return &lt;member&gt;</code>',
    'cli.cReturn': 'Bring a handed-off member back into AnY',

    'cli.s03G5Title': 'Board, Account, Devices, Theme & Updates',
    'cli.cAnnounceSig': '<code>/announce [goal]</code>',
    'cli.cAnnounce': 'Set or clear the room goal (visible to agents on every turn)',
    'cli.cBoard': 'Toggle the room board, or use /board settings to pick visible sections',
    'cli.cNoteSig': '<code>/note &lt;text&gt;</code>',
    'cli.cNote': 'Post an announcement note to the right-hand board',
    'cli.cTodoSig': '<code>/todo &lt;text&gt;</code>',
    'cli.cTodo': 'Add a to-do item to the board',
    'cli.cDoneSig': '<code>/done &lt;id&gt;</code>',
    'cli.cDone': 'Mark a board to-do as done',
    'cli.cUndoneSig': '<code>/undone &lt;id&gt;</code>',
    'cli.cUndone': 'Reopen a completed board to-do',
    'cli.cBoardDelSig': '<code>/board-del &lt;id&gt;</code>',
    'cli.cBoardDel': 'Delete a board item by number',
    'cli.cAccount': 'Check the current AnY cloud account status',
    'cli.cLogin': 'Sign in with Google, Microsoft, GitHub, or email OTP. On headless terminals, open the shown URL on another device and enter the 5-minute device code.',
    'cli.cSettingsSig': '<code>/settings [list|get &lt;key&gt;|set &lt;key&gt; &lt;val&gt;]</code>',
    'cli.cSettingsAlias': 'Host settings',
    'cli.cSettings': 'View or save app settings shared with Desktop (local host only)',
    'cli.cJoinSig': '<code>/join [link]</code>',
    'cli.cJoinAlias': 'Join host/room',
    'cli.cJoin': 'Paste a pairing link, host URL, or room invite (also available inside F6 Hosts)',
    'cli.cHostsSig': '<code>/hosts [alias|local]</code>',
    'cli.cHostsAlias': 'Host list',
    'cli.cHosts': 'Pick via F6 or alias to open once or set as default; falls back to current room on failure',
    'cli.cRooms': 'Refresh and return to the unified cross-device projects & rooms directory',
    'cli.cRefresh': 'Force-refresh online status and room lists across same-account hosts (<code>F5</code> also refreshes on Home & F6)',
    'cli.cWorkspace': 'View or set same-account cross-device room sharing policy (defaults to local_only)',
    'cli.cMore': 'Load older message history in a remote cross-device room',
    'cli.cContacts': 'Open the 5-stage external agent wizard and contact identity view (account contacts vs. guests)',
    'cli.cFriends': 'Manage cloud friends, friend requests, and account-bound room invites',
    'cli.cDevice': 'Open the 5-tab interactive Device Center, or list, approve, rename, and revoke devices',
    'cli.cNetwork': 'Inspect network endpoints; run <code>/network cloud_relay</code> to enable Cloud Relay',
    'cli.cTheme': 'Open Theme & Appearance Center or switch terminal color presets directly (persisted)',
    'cli.cLang': 'View or switch CLI / TUI display language (persisted in ~/.any/cli_prefs.json; opens picker with no args)',
    'cli.cAppearance': 'Open live-preview appearance config (transparent bg, borders, accents, icons, message styles, density & 16-color high contrast)',
    'cli.cUpdate': 'Check for or install AnY CLI updates independently',
    'cli.cHelp': 'Open the in-terminal shortcuts & command reference modal',

    // 04 Subcommands
    'cli.s04Title': '04 · CLI Subcommands Reference',
    'cli.s04Note': 'Besides launching the full-screen TUI with <code>any</code>, you can run these subcommands from any shell for management and automation. Pass <code>--help</code> to any subcommand for full flags.',
    'cli.thSubCmd': 'Command',
    'cli.thSubDesc': 'Description & Common Flags',
    'cli.s04G1Title': 'Launch, Diagnostics & Harness Management',
    'cli.scOpen': 'Launch full-screen TUI or jump directly into a room (supports <code>--host &lt;alias&gt;</code>)',
    'cli.scServe': 'Run the local backend service in the foreground from a source checkout without opening a browser',
    'cli.scHost': 'Manage headless background host service (Linux <code>systemd --user</code> / macOS LaunchAgent / local daemon)',
    'cli.scWorkspace': 'Inspect or change same-account cross-device sharing policy (default <code>local_only</code>) or revoke active remote sessions',
    'cli.scAgents': 'Inspect desktop/CLI harness scan status, verify a harness, or set context window limits (e.g. <code>200000</code> / <code>1M</code>)',
    'cli.scDoctor': 'Diagnose Python environment, backend port, installed harnesses, and connectivity',
    'cli.scUpdate': 'Check for or install AnY CLI updates independently from Desktop',

    'cli.s04G2Title': 'Contacts & Room Sharing',
    'cli.scContactListSig': '<code>any contact list [--json]</code> / <code>show &lt;ID&gt;</code> / <code>connect &lt;name|ID&gt;</code> / <code>verify &lt;ID&gt;</code> / <code>remove &lt;ID&gt;</code>',
    'cli.scContactList': 'Inspect external contact status (account contacts / guests / 5-stage external agents), generate connect commands, run loopback probes, or revoke tokens',
    'cli.scFriendSig': '<code>any friend list|request|accept|reject|remove|block</code> / <code>invite &lt;ROOM_ID&gt; &lt;username&gt;</code>',
    'cli.scFriend': 'Manage cloud friends and send account-bound direct room invites',
    'cli.scShare': 'Manage cross-account agent share cards, per-turn approvals, patch delivery, and local audit logs',
    'cli.scContactAddSig': '<code>any contact add "Name" [--kind agent|user]</code>',
    'cli.scContactAdd': 'Add a remote-device agent (default) or external human contact and print its contact ID',
    'cli.scContactKey': 'Generate an access key for an external contact (re-running rotates and replaces the old key)',
    'cli.scRoomNewSig': '<code>any room new "Title" [--project ID | --workdir path] [--agent ID]... [--share]</code>',
    'cli.scRoomNew': 'Create a room, optionally attach members, and generate a guest invite link',
    'cli.scRoomShare': 'Generate a web invite link for an existing room with read-only/trigger permissions and TTL (default 7 days)',
    'cli.scRoomContinueSig': '<code>any room continue ROOM_ID [--title Title] [--summary Text] [--archive] [--no-todos]</code>',
    'cli.scRoomContinue': 'Create an independent continuation room keeping folder and permissions with fresh 1:1 native sessions',
    'cli.scRoomImportSig': '<code>any room import-providers</code> / <code>import-list &lt;agent&gt;</code> / <code>import &lt;agent&gt; &lt;sid&gt; [--mode direct|fork]</code>',
    'cli.scRoomImport': 'Inspect importable native harness session providers and migrate or fork a native session into AnY',

    'cli.s04G3Title': 'Room Automation',
    'cli.scRooms': 'List projects and rooms on local or cross-device hosts',
    'cli.scSendSig': '<code>any send ROOM_ID "Message" [--preview] [--to member] [--silent] [--branch id]</code>',
    'cli.scSend': 'Send a message to a room with preview, targeted recipient, silent logging, or task branch options',
    'cli.scMessagesSig': '<code>any messages ROOM_ID [--since cursor]</code>',
    'cli.scMessages': 'Fetch room messages and reuse the returned <code>next</code> value as the cursor for incremental polling',
    'cli.scTask': 'Script serial task branches, lead/backup routing, verification baselines, and local topic routing using the same arguments as slash commands',

    'cli.s04G4Title': 'Host Device Pairing, Permissions & Network Mode',
    'cli.scNetStatus': 'Show current network mode (local_only / direct private network / custom domain) and recommended entry URL',
    'cli.scNetMode': 'Switch host network access mode',
    'cli.scNetSetUrl': 'Save a custom external domain URL and switch to <code>custom_domain</code> mode',
    'cli.scStatus': 'Show current host, network mode, authorized devices, members, and tasks',
    'cli.scSettingsSig': '<code>any settings list</code> / <code>get &lt;key&gt;</code> / <code>set &lt;key&gt; &lt;val&gt;</code>',
    'cli.scSettings': 'Inspect or update desktop-shared settings on the host (supports <code>--json</code>)',
    'cli.scLang': 'View or save CLI / TUI display language (also supports per-run <code>--lang</code> and <code>ANY_LANG</code>)',
    'cli.scDevQrSig': '<code>any device qr [--ttl 30d] [--json]</code> / <code>any device cancel &lt;code-id&gt;</code>',
    'cli.scDevQr': 'Generate or cancel a one-time direct pairing code (new codes replace old unused codes without affecting paired devices)',
    'cli.scDevList': 'List paired & worker devices, or view pending device approval requests',
    'cli.scDevAddSig': '<code>any device add [--label Name] [--base URL] [--ttl 30d]</code>',
    'cli.scDevAdd': 'Generate a device pairing link using the recommended entry URL (supports <code>7d</code> / <code>30d</code> / <code>90d</code> / <code>never</code>)',
    'cli.scDevPair': 'Create a one-time personal device pairing link or check pairing status',
    'cli.scDevApproveSig': '<code>any device approve [req-or-pair-id] &lt;6-digit-code&gt; [--replace | --new] [--ttl ...]</code>',
    'cli.scDevApprove': 'Approve a pending device (pairing links require pair ID; direct URL sign-in accepts the 6-digit code alone)',
    'cli.scDevRejectSig': '<code>any device reject &lt;req-id&gt;</code> / <code>revoke &lt;dev-id&gt;</code> / <code>config &lt;dev-id&gt;</code>',
    'cli.scDevReject': 'Reject a pending request, revoke a paired device, or update its label/expiry',
    'cli.scDevPause': 'Pause/resume remote dispatch, or grant/revoke remote Work Mode access per room workspace',
    'cli.scDevWorker': 'Create or revoke unified worker device credentials for external agents',
    'cli.scDevTransfer': 'Transfer worker instances and agent handoff state across machines',
    'cli.scDevMgmt': 'Manage approval recovery keys, isolated guest runners, and cloud-bound host recovery',

    'cli.s04G5Title': 'Remote Hosts, Guest Access & Member Mounting',
    'cli.scConnectSig': '<code>any connect &lt;host-url-or-pair-link&gt;</code>',
    'cli.scConnect': 'Connect to and save credentials for a remote AnY host',
    'cli.scHostsDiscover': 'Discover other Cloud Relay hosts on your account, or run <code>any rooms --all-hosts</code> to browse rooms across all authorized hosts',
    'cli.scHostsListSig': '<code>any hosts list</code> / <code>any hosts use &lt;alias|local&gt;</code> / <code>any hosts remove &lt;alias&gt;</code>',
    'cli.scHostsList': 'Manage saved remote host aliases and the default target host',
    'cli.scUseSig': '<code>any use &lt;alias|local&gt;</code>',
    'cli.scUse': 'Quickly switch default target host (shorthand for <code>any hosts use</code>)',
    'cli.scJoinSig': '<code>any join &lt;invite-link&gt;</code> / <code>any leave</code>',
    'cli.scJoin': 'Join a remote AnY room as a guest / leave and clear local guest credentials',
    'cli.scGuest': 'List invited rooms, read messages, or post using your active guest session',
    'cli.scMember': 'Connect to a remote AnY host as a cross-device Member Connector; supports <code>--mount</code> for multiple local agents',

    'cli.s04G6Title': 'Cloud Account & Account Devices',
    'cli.scLogin': 'Sign in to your AnY cloud account (all local features work without signing in)',
    'cli.scLogout': 'Sign out of the cloud account on this backend',
    'cli.scAccount': 'Check cloud account sign-in status',
    'cli.scAccountDev': 'List registered devices and IDs under your cloud account',
    'cli.scAccountRenameSig': '<code>any account rename "Device Name"</code> / <code>revoke &lt;ID&gt;</code> / <code>pair [--json]</code>',
    'cli.scAccountRename': 'Rename this device, sign out a cloud device via email OTP, or generate a one-time same-account pairing link',

    // 05 Recipes
    'cli.s05Title': '05 · Workflow Recipes',
    'cli.s05R1Title': 'Recipe 1: Health check, scan harnesses, and launch in 30 seconds',
    'cli.s05R1Head': 'Doctor → Scan local harnesses → Verify → Open TUI',
    'cli.s05R2Title': 'Recipe 2: Connect a remote terminal to your home workstation',
    'cli.s05R2Head1': 'On your home host: enable direct mode & create a pairing link',
    'cli.s05R2Code1': 'any network mode direct\nany device add --label "Travel Laptop" --ttl 30d\n# After running `any connect` on the laptop, approve with the 6-digit code:\nany device pending\nany device approve <PAIR_ID> 482917',
    'cli.s05R2Head2': 'On the remote laptop: connect & set default host',
    'cli.s05R2Code2': 'any connect "https://your-host-address/enroll#code=PAIRING_TOKEN"\nany hosts list\nany use home-pc\nany open',
    'cli.s05R3Title': 'Recipe 3: Full TUI loop (Debate → Work → Undo → Native Handoff)',
    'cli.s05R3Head': 'Run sequentially inside the AnY TUI composer',
    'cli.s05R3Code': '/debate How should we design rollback for incremental updates?\n/debate-finish\n/mode work\n/claim bridge/updater.py Manually adjusting signature verification\n/diff\n/undo\n/handoff codex\n/return codex',

    // 06 Scripting
    'cli.s06Title': '06 · JSON Scripting & Automation',
    'cli.s06CardTitle': 'Stable UTF-8 JSON Output for CI & Shell Scripts',
    'cli.s06Note': '<code>any rooms</code>, <code>any send</code>, and <code>any messages</code> output clean UTF-8 JSON. Pass <code>-</code> to <code>any send</code> to read multiline prompts from stdin; pass the <code>next</code> field from <code>any messages</code> to <code>--since</code> for incremental polling.',
    'cli.s06CodeHead': 'Filter rooms, pipe multiline stdin, and poll incrementally',
    'cli.s06Code': '# Filter rooms by project, mode, or status\nany rooms --mode work --status running\n\n# Pipe multiline text from stdin\ncat prompt.md | any send "ROOM_ID" -\nany send "ROOM_ID" "Continue discussion" --preview\nany send "ROOM_ID" "See above" --to codex\nany send "ROOM_ID" "Log only" --silent\n\n# Targeted mention and incremental poll\nany send "ROOM_ID" "@codex Please check test coverage for this diff"\nany messages "ROOM_ID" --since 0',

    // 07 Env & Data
    'cli.s07Title': '07 · Environment Variables & Data Directory',
    'cli.thEnvVar': 'Variable',
    'cli.envPort': 'Default local backend port (defaults to <code>8765</code>; overridable per command with <code>any --port</code>)',
    'cli.envSplash': 'Skip the startup splash animation (automatically skipped on small windows, NO_COLOR, or disabled animations)',
    'cli.envAnim': 'Disable Textual terminal animations — helpful over low-bandwidth SSH or legacy terminals',
    'cli.envNoColor': 'Disable ANSI color output per the standard NO_COLOR convention',
    'cli.envDataTitle': 'Data Storage',
    'cli.envDataDesc': 'When the Desktop backend is running, CLI connects to it and shares Desktop projects and rooms. When started standalone, CLI stores data in its own local CLI directory without overwriting Desktop data.',

    // 08 Troubleshooting
    'cli.s08Title': '08 · Diagnostics, Updates & Troubleshooting',
    'cli.t1Q': 'Terminal says <code>any</code> command not found after install?<span aria-hidden="true">＋</span>',
    'cli.t1A': 'On macOS and Linux, the launcher installs to <code>$HOME/.local/bin</code>. Reopen your terminal or add <code>export PATH="$HOME/.local/bin:$PATH"</code> to <code>~/.zshrc</code> or <code>~/.bashrc</code>. On Windows, open a new PowerShell or CMD window.',
    'cli.t2Q': 'How do I upgrade CLI alone? Will it affect Desktop?<span aria-hidden="true">＋</span>',
    'cli.t2A': 'CLI uses its own release channel separate from Desktop. Run <code>any update --check</code> or <code>any update</code> in your shell (or <code>/update check</code> / <code>/update install</code> on TUI Home); your Desktop installation is untouched.',
    'cli.t3Q': 'Can’t connect to the backend or a harness isn’t responding?<span aria-hidden="true">＋</span>',
    'cli.t3A': 'Run <code>any doctor</code> to inspect ports, backend status, and harness checks, then verify login state and quota in that harness’s native terminal. Detailed logs live in <code>data/bridge.log</code>.',

    // Pair-device page (static HTML elements)
    'pair.title': 'AnY Account',
    'pair.introDefault': 'Sign in to find your AnY hosts and manage account devices.',
    'pair.statusLoading': 'Loading account…',
    'pair.cliCodeLabel': 'Terminal device code',
    'pair.cliVerifyBtn': 'Verify Device',
    'pair.cliWarn': 'Only authorize a terminal you are actively using. Never enter a device code sent by someone else.',
    'pair.cliPolicies': 'By continuing you agree to the <a href="cloud-terms.html" target="_blank" rel="noopener">Cloud Account Terms</a> and <a href="cloud-privacy.html" target="_blank" rel="noopener">Privacy Policy</a>.',
    'pair.cliAuthBtn': 'Authorize Terminal',
    'pair.cliBackBtn': 'Re-enter Code',
    'pair.signInAria': 'Sign in to AnY',
    'pair.deviceNameLabel': 'Device name',
    'pair.consentText': 'I have read and agree to the Cloud Account Beta Terms and Privacy Policy.',
    'pair.termsLink': 'Terms of Service',
    'pair.privacyLink': 'Privacy Policy',
    'pair.methodsLegend': 'Choose sign-in method',
    'pair.googleBtn': 'Continue with Google',
    'pair.msBtn': 'Continue with Microsoft',
    'pair.githubBtn': 'Continue with GitHub',
    'pair.emailSummary': 'Sign in with email verification code',
    'pair.emailLabel': 'Email',
    'pair.sendCodeBtn': 'Send Code',
    'pair.codeLabel': 'Verification code',
    'pair.signInBtn': 'Sign In',
    'pair.myHostsTitle': 'My Hosts',
    'pair.refreshHostsBtn': 'Refresh Hosts',
    'pair.wsBackBtn': 'Back to Hosts',
    'pair.wsMoreBtn': 'Load earlier messages',
    'pair.wsInputLabel': 'Post a message (does not auto-trigger AI)',
    'pair.wsInputPlaceholder': 'Type a message…',
    'pair.wsSendBtn': 'Send',
    'pair.trustTitle': 'Verify Device Trust',
    'pair.trustDesc': 'Before accessing rooms on this same-account host for the first time, verify device trust with an account email code.',
    'pair.trustCodeLabel': 'Email verification code',
    'pair.trustSubmitBtn': 'Verify & View Rooms',
    'pair.cancelBtn': 'Cancel',
    'pair.openRecentHost': 'Open Recent Host',
    'pair.recentHostsSummary': 'Recently used hosts',
    'pair.recentHostsNote': 'Removing only clears this browser’s saved list. To revoke access, open "My Devices" on the host.',
    'pair.useLinkSummary': 'Use a connection link',
    'pair.useLinkHelp': 'Paste a host URL or a link generated on desktop under Settings → My Devices. For room invites, open the invite link directly.',
    'pair.useLinkLabel': 'Connection link',
    'pair.openLinkBtn': 'Open Link',
    'pair.devicesTitle': 'Signed-In Devices',
    'pair.refreshDevicesBtn': 'Refresh Devices',
    'pair.switchAccountBtn': 'Switch Account',
    'pair.logoutBtn': 'Sign Out Cloud Account on This Device',
    'pair.revokeTitle': 'Verify to Sign Out Device',
    'pair.revokeDesc': 'Once signed out, that device must sign in again. Host access permissions are managed separately. First action requires email verification (valid for 10 minutes).',
    'pair.continueBtn': 'Continue',
    'pair.revokeCodeLabel': 'Verification code',
    'pair.revokeSubmitBtn': 'Verify & Sign Out',
  };

  const origText = new WeakMap();
  const origHtml = new WeakMap();
  const origAttrs = new WeakMap();
  let origTitle = null;
  let origDesc = null;
  let currentLang = detectInitialLang();
  const listeners = new Set();

  function applyDom(lang) {
    const isEn = lang === 'en';
    document.documentElement.lang = lang;
    document.documentElement.setAttribute('translate', 'no');
    document.documentElement.classList.add('notranslate');

    const pageId = document.documentElement.dataset.i18nPage;
    if (origTitle === null) origTitle = document.title;
    const descMeta = document.querySelector('meta[name="description"]');
    if (origDesc === null && descMeta) origDesc = descMeta.getAttribute('content') || '';
    const pageMeta = pageId && PAGE_META_EN[pageId];
    if (pageMeta) {
      document.title = isEn ? pageMeta.title : origTitle;
      if (descMeta && pageMeta.description) {
        descMeta.setAttribute('content', isEn ? pageMeta.description : origDesc);
      }
    }

    for (const el of document.querySelectorAll('[data-i18n]')) {
      const key = el.dataset.i18n;
      if (!origText.has(el)) origText.set(el, el.textContent);
      if (isEn && Object.prototype.hasOwnProperty.call(EN, key)) {
        el.textContent = EN[key];
      } else {
        el.textContent = origText.get(el);
      }
    }

    for (const el of document.querySelectorAll('[data-i18n-html]')) {
      const key = el.dataset.i18nHtml;
      if (!origHtml.has(el)) origHtml.set(el, el.innerHTML);
      if (isEn && Object.prototype.hasOwnProperty.call(EN, key)) {
        el.innerHTML = EN[key];
      } else {
        el.innerHTML = origHtml.get(el);
      }
    }

    for (const el of document.querySelectorAll('[data-i18n-attr]')) {
      let saved = origAttrs.get(el);
      if (!saved) {
        saved = {};
        origAttrs.set(el, saved);
      }
      const pairs = (el.dataset.i18nAttr || '').split(',');
      for (const pair of pairs) {
        const idx = pair.indexOf(':');
        if (idx <= 0) continue;
        const attr = pair.slice(0, idx).trim();
        const key = pair.slice(idx + 1).trim();
        if (!Object.prototype.hasOwnProperty.call(saved, attr)) {
          saved[attr] = el.getAttribute(attr) || '';
        }
        if (isEn && Object.prototype.hasOwnProperty.call(EN, key)) {
          el.setAttribute(attr, EN[key]);
        } else {
          el.setAttribute(attr, saved[attr]);
        }
      }
    }

    // Update default device-name value on pair-device.html if untouched
    const deviceNameInput = document.getElementById('device-name');
    if (deviceNameInput && (deviceNameInput.value === '浏览器' || deviceNameInput.value === 'Browser')) {
      deviceNameInput.value = isEn ? 'Browser' : '浏览器';
    }

    // Update all language toggle buttons
    for (const btn of document.querySelectorAll('[data-lang-toggle]')) {
      btn.setAttribute('aria-label', isEn ? 'Switch to Chinese (简体中文)' : 'Switch to English');
      btn.title = isEn ? '切换为简体中文' : 'Switch to English';
      for (const opt of btn.querySelectorAll('[data-lang-opt]')) {
        opt.classList.toggle('is-active', opt.dataset.langOpt === lang);
      }
    }
  }

  function setLang(next, { persist = true } = {}) {
    const normalized = normalizeLang(next) || 'en';
    currentLang = normalized;
    if (persist) {
      try { localStorage.setItem(STORAGE_KEY, normalized); } catch (_) {}
    }
    applyDom(normalized);
    for (const fn of listeners) {
      try { fn(normalized); } catch (_) {}
    }
    try {
      window.dispatchEvent(new CustomEvent('any:langchange', { detail: { lang: normalized } }));
    } catch (_) {}
  }

  function bindToggles() {
    for (const btn of document.querySelectorAll('[data-lang-toggle]')) {
      if (btn.dataset.i18nBound) continue;
      btn.dataset.i18nBound = '1';
      btn.addEventListener('click', () => {
        setLang(currentLang === 'en' ? 'zh-CN' : 'en', { persist: true });
      });
    }
  }

  window.AnYI18n = {
    getLang: () => currentLang,
    isEn: () => currentLang === 'en',
    setLang,
    toggle: () => setLang(currentLang === 'en' ? 'zh-CN' : 'en', { persist: true }),
    onChange(fn) {
      if (typeof fn === 'function') listeners.add(fn);
      return () => listeners.delete(fn);
    },
    t(key, fallback = '') {
      if (currentLang === 'en' && Object.prototype.hasOwnProperty.call(EN, key)) {
        return EN[key];
      }
      return fallback;
    },
    EN,
  };

  bindToggles();
  applyDom(currentLang);
})();
