"""Interactive terminal interface for the shared AnY backend."""
import asyncio
import os
import re
import secrets
import time
from contextlib import suppress
from typing import Any

from rich import box
from rich.cells import cell_len, get_character_cell_size
from rich.console import Group, Measurement
from rich.markdown import Markdown
from rich.padding import Padding
from rich.panel import Panel
from rich.rule import Rule
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, OptionList, RichLog, Select, SelectionList, Static
from textual.widgets.option_list import Option

from . import cli_updater, terminal_commands, terminal_widgets
from .cli import (
    CliError,
    approve_device,
    external_contact,
    pending_line,
    room_path,
    settings_result,
    settings_text,
    share_options,
    share_room,
    target_label,
)
from .terminal_account import ACCOUNT_LABELS, AccountScreen, account_label, account_state
from .terminal_brand import (
    AGENT_FALLBACKS,
    CORAL,
    GOLD,
    INK,
    MINT,
    MUTED_TEXT,
    PAPER,
    RAISED,
    RED,
    SILVER,
    TERMINAL_ANSI_THEME,
    TERMINAL_LIGHT_THEME,
    TERMINAL_THEME,
    Splash,
    WelcomeMark,
    splash_enabled,
)
from .terminal_filter import filter_tui_rooms, parse_room_filter_query
from .terminal_input import COMMANDS, Completion, Composer, plain, resolve_command_name
from .terminal_modals import (
    CLI_EFFORT_DESCS,
    CLI_EFFORT_LABELS,
    ConfirmModal,
    CreateForm,
    DebateForm,
    HelpModal,
    HostPicker,
    ModelPicker,
    SessionPicker,
    SessionSearch,
    probe_terminal_host,
)
from .terminal_widgets import (
    CLI_VIAS,
    Barred,
    ReplyActivity,
    _append_wrapped_row as _append_wrapped_row,
    _format_ctx_line as _format_ctx_line,
    _message_body_items as _message_body_items,
    _wrap_cells as _wrap_cells,
    agent_colors,
    append_details_header,
    elapsed_text,
    motion_enabled,
    readable_agent_color,
    room_status,
    transcript_entry,
)
from .version import CLI_VERSION


class AnYTerminal(App):
    action_show_projects = terminal_commands.action_show_projects
    action_switch_to_rooms = terminal_commands.action_switch_to_rooms
    action_switch_to_chat = terminal_commands.action_switch_to_chat
    action_toggle_details = terminal_commands.action_toggle_details
    action_board_tab = terminal_commands.action_board_tab
    set_details = terminal_commands.set_details
    _details_wrap_width = terminal_commands._details_wrap_width
    _refresh_details_layout = terminal_commands._refresh_details_layout
    focus_main = terminal_commands.focus_main
    action_compose_message = terminal_commands.action_compose_message
    action_help = terminal_commands.action_help
    action_find_in_room = terminal_commands.action_find_in_room
    action_scroll_transcript_up = terminal_commands.action_scroll_transcript_up
    action_scroll_transcript_down = terminal_commands.action_scroll_transcript_down
    action_home_archive = terminal_commands.action_home_archive
    action_home_delete = terminal_commands.action_home_delete
    _pending_approvals = terminal_commands._pending_approvals
    _resolve_approval_target = terminal_commands._resolve_approval_target
    _trigger_approval_shortcut = terminal_commands._trigger_approval_shortcut
    action_approve_pending = terminal_commands.action_approve_pending
    action_reject_pending = terminal_commands.action_reject_pending
    action_account = terminal_commands.action_account
    open_account = terminal_commands.open_account
    account_changed = terminal_commands.account_changed
    refresh_account = terminal_commands.refresh_account
    action_resume = terminal_commands.action_resume
    resume_room = terminal_commands.resume_room
    action_interrupt = terminal_commands.action_interrupt
    action_new_room = terminal_commands.action_new_room
    action_new_project = terminal_commands.action_new_project
    open_room_form = terminal_commands.open_room_form
    create_room = terminal_commands.create_room
    create_project = terminal_commands.create_project
    complete_argument = terminal_commands.complete_argument
    argument_values = terminal_commands.argument_values
    send_message = terminal_commands.send_message
    _confirm_undo = terminal_commands._confirm_undo
    _confirm_recall = terminal_commands._confirm_recall
    _confirm_wrapup = terminal_commands._confirm_wrapup
    _run_diff = terminal_commands._run_diff
    action_hosts = terminal_commands.action_hosts
    _switch_host = terminal_commands._switch_host
    _run_host_command = terminal_commands._run_host_command
    _poll_pending_devices = terminal_commands._poll_pending_devices
    _run_device_command = terminal_commands._run_device_command
    _run_network_command = terminal_commands._run_network_command
    _run_trash = terminal_commands._run_trash
    _run_claim = terminal_commands._run_claim
    _run_unclaim = terminal_commands._run_unclaim
    _confirm_archive = terminal_commands._confirm_archive
    _confirm_delete_room = terminal_commands._confirm_delete_room
    _do_room_lifecycle = terminal_commands._do_room_lifecycle
    _confirm_kick = terminal_commands._confirm_kick
    _show_permissions = terminal_commands._show_permissions
    show_status = terminal_commands.show_status
    _sync_quote_bar = terminal_commands._sync_quote_bar
    _switch_theme = terminal_commands._switch_theme
    _run_find = terminal_commands._run_find
    _run_copy = terminal_commands._run_copy
    _set_reply = terminal_commands._set_reply
    _run_attach = terminal_commands._run_attach
    _confirm_session_reset = terminal_commands._confirm_session_reset
    show_skills = terminal_commands.show_skills
    _load_room_skills = terminal_commands._load_room_skills
    open_debate = terminal_commands.open_debate
    open_model_picker = terminal_commands.open_model_picker
    message_action = terminal_commands.message_action
    submit = terminal_commands.submit
    run_cli_update = terminal_commands.run_cli_update

    _append_transcript = terminal_widgets._append_transcript
    _rebuild_transcript = terminal_widgets._rebuild_transcript
    _sync_transcript_width = terminal_widgets._sync_transcript_width
    write = terminal_widgets.write
    status = terminal_widgets.status
    render_rooms = terminal_widgets.render_rooms
    render_state = terminal_widgets.render_state
    _sync_debate_bar = terminal_widgets._sync_debate_bar
    toggle_debate_bar = terminal_widgets.toggle_debate_bar
    _sync_approval_bar = terminal_widgets._sync_approval_bar
    _tick_approval_bar = terminal_widgets._tick_approval_bar
    _ring_terminal_alert = terminal_widgets._ring_terminal_alert
    _click_approval_allow = terminal_widgets._click_approval_allow
    _click_approval_deny = terminal_widgets._click_approval_deny
    _render_live_preview = terminal_widgets._render_live_preview
    render_messages = terminal_widgets.render_messages

    TITLE = "AnY"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        ("f2", "show_projects", "项目与会话"), ("f3", "toggle_details", "会话详情"),
        ("f4", "account", "AnY 账号"), Binding("f6", "hosts", "切换主机", priority=True),
        Binding("tab", "board_tab", show=False, priority=True),
        ("ctrl+r", "resume", "切换会话"), ("ctrl+q", "quit", "退出"),
        Binding("left", "switch_to_rooms", show=False),
        Binding("right", "switch_to_chat", show=False),
        Binding("ctrl+n", "new_room", show=False), Binding("ctrl+l", "compose_message", show=False),
        Binding("ctrl+f", "find_in_room", show=False),
        Binding("pageup", "scroll_transcript_up", show=False, priority=True),
        Binding("pagedown", "scroll_transcript_down", show=False, priority=True),
        Binding("a", "home_archive", show=False),
        Binding("x", "home_delete", show=False),
        Binding("escape", "interrupt", show=False), Binding("f1", "help", show=False),
        Binding("f7", "approve_pending", show=False), Binding("f8", "reject_pending", show=False),
    ]
    CSS = """
    #layout { height: 1fr; }
    #navigation { display: none; width: 100%; max-width: 104; padding: 0 1; }
    #layout.home { align-horizontal: center; }
    #layout.home #navigation { display: block; }
    #layout.home #chat, #layout.home #details-pane { display: none; }
    #masthead { height: auto; margin-bottom: 1; border: round #89651e; padding: 0 1; }
    #masthead-body { height: auto; }
    #welcome { width: auto; height: auto; padding: 0 2 0 1; }
    #masthead-info { width: 1fr; height: auto; padding: 0 1; }
    #masthead-tips { width: auto; height: auto; padding: 0 1 0 2; border-left: solid #2c3644; display: none; }
    #layout.wide #masthead-tips { display: block; }
    #masthead-tagline { display: none; width: auto; height: 1; padding: 0 1; color: $text-muted; }
    #layout.compact #masthead { border: none; padding: 0; }
    #layout.compact #masthead-info, #layout.compact #masthead-tips { display: none; }
    #layout.compact #masthead-tagline { display: block; }
    #projects-heading { height: 1; width: 1fr; }
    #project-actions { height: 1; margin: 0 0 1 1; }
    #rooms { height: 1fr; border: none; padding: 0 1; background: $background; background-tint: transparent; }
    #rooms:focus { border: none; background: $background; background-tint: transparent; }
    #rooms > .option-list--option-highlighted { background: $surface; color: $text; text-style: bold; }
    #home-help { height: 1; padding: 0 1; color: $text-muted; text-overflow: ellipsis; }
    #chat { width: 1fr; min-width: 10; }
    #transcript { height: 1fr; min-height: 2; padding: 1 1 0 1; background: $background; overflow-x: hidden; scrollbar-size-vertical: 1; }
    #details-pane { display: none; width: 42; max-width: 44%; background: $surface; border-left: solid $panel; }
    #layout.expanded #details-pane { display: block; }
    #layout.expanded.narrow #chat { display: none; }
    #layout.expanded.narrow #details-pane { width: 1fr; max-width: 100%; border: none; }
    #details { padding: 1 1 1 2; }
    .heading { color: $text; padding: 0 1; height: 1; text-style: bold; }
    #chat-heading, #details-heading, #roster-bar { height: 1; }
    #chat-heading, #details-heading { margin: 0; padding: 0 1; background: $background; }
    #details-heading { background: $surface; }
    #title, #details-label { width: 1fr; height: 1; text-overflow: ellipsis; }
    #meeting-mode { width: auto; height: 1; padding: 0; background: $background; }
    #roster-bar { height: 1; padding: 0 1; background: $background; }
    #roster-scroll { width: 1fr; height: 1; overflow-x: auto; scrollbar-size-horizontal: 0; }
    #roster { width: auto; height: 1; }
    #debate-bar { display: none; height: auto; padding: 0 1; background: $surface; border-bottom: solid $panel; }
    #debate-bar-head { height: 1; }
    #debate-bar-summary { width: 1fr; height: 1; text-overflow: ellipsis; color: $text; }
    #debate-bar-body { display: none; height: auto; max-height: 8; overflow-y: auto; padding: 0 1 1 1; color: $text-muted; }
    #debate-bar.expanded #debate-bar-body { display: block; }
    .link-button { width: auto; min-width: 0; height: 1; padding: 0 1; }
    #status, #activity { padding: 0 2; height: auto; color: $text-muted; }
    #status { max-height: 1; text-overflow: ellipsis; background: $background; color: $text-muted; }
    #terminal-footer { height: 1; }
    #status { width: 1fr; }
    #terminal-account { dock: right; }
    #activity { max-height: 4; }
    #approval-bar { display: none; height: auto; padding: 0 2; background: $surface; border-top: solid #d97557; align-vertical: middle; }
    #approval-text { width: 1fr; height: auto; color: #f6b39b; }
    #approval-allow, #approval-deny { min-width: 8; height: 1; margin-left: 1; }
    #live-preview { display: none; height: auto; max-height: 8; padding: 0 2; background: $surface; border-top: solid $panel; color: $text; }
    #quote-bar { display: none; height: auto; padding: 0 2; background: $surface; color: $text-muted; border-top: solid $panel; }
    #new-members { height: auto; max-height: 6; margin-bottom: 1; }
    #composer { height: auto; padding: 0 1; }
    #message { height: 3; border: round #46576b; background: $background; }
    #message:focus { border: round #9f7523; }
    #completion { display: none; width: 100%; padding: 0; background: $surface; border: round $panel; }
    #completion > .option-list--option-highlighted { background: $primary 30%; color: $text; }
    #prompt-hint { padding: 0 1; height: 1; color: $text-muted; text-overflow: ellipsis; }
    HelpModal, ConfirmModal, CreateForm, SessionPicker, DebateForm { align: center middle; }
    #help-box { width: 78; max-width: 96%; height: 28; max-height: 92%; border: round #9f7523; background: $surface; padding: 1 2; }
    #help-body { margin: 1 0; height: auto; }
    #confirm-box { width: 64; max-width: 95%; height: auto; max-height: 85%; border: round #9f7523; background: $surface; padding: 1 2; }
    #confirm-body { margin: 1 0; height: auto; max-height: 16; overflow-y: auto; }
    #confirm-actions { height: auto; }
    #session-picker { width: 72; max-width: 95%; height: 18; max-height: 90%; border: round #9f7523; background: $surface; }
    ModelPicker { align: center middle; }
    #model-picker { width: 66; max-width: 95%; height: auto; max-height: 88%; border: round #9f7523; background: $surface; padding: 1 1 0 1; }
    #mp-sub { height: 1; padding: 0 1; color: $text-muted; }
    #mp-options { height: auto; max-height: 14; border: none; margin-top: 1; }
    #mp-hint { height: 1; padding: 0 1; color: $text-muted; }
    #session-results { height: 1fr; border: none; }
    #new-form { width: 62; max-width: 95%; height: auto; border: round #9f7523; background: $surface; padding: 1 2; }
    #new-actions { height: auto; }
    #debate-form { width: 64; max-width: 95%; height: auto; max-height: 96%; border: round #9f7523; background: $surface; padding: 1; }
    #debate-rounds { height: 4; }
    #debate-members { height: auto; max-height: 9; }
    #debate-actions { height: 3; }
    Splash { background: #0b0e13; }
    #splash-center { width: 100%; height: 100%; align: center middle; }
    #splash-box { width: auto; height: auto; }
    #splash-art { width: auto; height: auto; }
    #splash-word { width: 34; height: 1; margin-top: 1; text-align: center; }
    #splash-tag { width: 34; height: 1; text-align: center; }
    """

    def __init__(self, client, room=None):
        super().__init__()
        self.register_theme(TERMINAL_THEME)
        self.register_theme(TERMINAL_LIGHT_THEME)
        self.register_theme(TERMINAL_ANSI_THEME)
        theme_pref = (os.environ.get("ANY_CLI_THEME") or "").strip().lower()
        theme_map = {"dark": "any", "light": "any-light", "ansi": "any-ansi"}
        self.theme = theme_map.get(theme_pref, TERMINAL_THEME.name)
        self.client = client
        self.local_port = client.port if not getattr(client, "base", "") else 8765
        self.switching_host = False
        self.room = room
        self.cursor = 0
        self.rooms = []
        self.projects = []
        self.state = {}
        self.tab = secrets.token_urlsafe(18)
        self.sending = False
        self.connected = False
        self.lease_request: asyncio.Task | None = None
        self.show_details = False
        self.last_room = None
        self.pending_open = None
        self.drafts: dict[str | None, str] = {}
        self._send_attempts: dict[str, tuple[dict, str]] = {}
        self.discovered: dict[str, str] = {}
        self._transcript_items: list[Any] = []
        self._transcript_records: list[dict[str, Any] | None] = []
        self._recalled_ids: set[int] = set()
        self._transcript_width: int | None = None
        self._esc_stop_until: float = 0.0
        self._approval_deadlines: dict[str, float] = {}
        self._notified_approvals: set[str] = set()
        self._pending_reply: int | None = None
        self._pending_attachments: list[dict[str, Any]] = []
        self._trimmed_notice_shown = False
        self.splash_active = False
        self.updating_cli = False
        self._debate_bar_open: dict[str, bool] = {}

    @property
    def composer(self):
        return self.query_one(Composer)

    def compose(self) -> ComposeResult:
        with Horizontal(id="layout", classes="home" if self.room is None else ""):
            with Vertical(id="navigation"):
                with Vertical(id="masthead"):
                    with Horizontal(id="masthead-body"):
                        yield WelcomeMark(id="welcome")
                        yield Static(id="masthead-info", markup=False)
                        yield Static(
                            Text.assemble(("上手提示", f"bold {GOLD}"),
                                          ("\nEnter 打开会话 · Ctrl+N 新建", f"dim {MUTED_TEXT}"),
                                          ("\n/ 命令 · @ 点名成员", f"dim {MUTED_TEXT}"),
                                          ("\nTab 看板与成员 · F1 帮助", f"dim {MUTED_TEXT}")),
                            id="masthead-tips", markup=False)
                        yield Static(f"  v{CLI_VERSION} · Agents and You", id="masthead-tagline", markup=False)
                with Horizontal(id="project-actions"):
                    yield Label("项目与会话", id="projects-heading", classes="heading")
                    yield Button("新建会话", id="home-new", compact=True, classes="link-button")
                    yield Button("新建项目", id="home-project", compact=True, classes="link-button")
                yield OptionList(id="rooms", compact=True)
                yield Static("↑↓ 选择  ·  Enter 打开  ·  Ctrl+R 搜索  ·  F6 主机", id="home-help")
            with Vertical(id="chat"):
                with Horizontal(id="chat-heading"):
                    yield Button("‹ 项目", id="back-projects", compact=True, classes="link-button")
                    yield Static("AnY", id="title", classes="heading", markup=False)
                    yield Static(id="meeting-mode", markup=False)
                with Horizontal(id="roster-bar"):
                    with HorizontalScroll(id="roster-scroll"):
                        yield Static("你", id="roster", markup=False)
                    yield Button("看板 Tab", id="show-members", compact=True, classes="link-button")
                with Vertical(id="debate-bar"):
                    with Horizontal(id="debate-bar-head"):
                        yield Static("", id="debate-bar-summary", markup=False)
                        yield Button("展开 ▾", id="debate-bar-toggle", compact=True, classes="link-button")
                    yield Static("", id="debate-bar-body", markup=False)
                yield RichLog(id="transcript", wrap=True, auto_scroll=False, max_lines=4000, min_width=10)
                yield Static(id="live-preview", markup=False)
                with Horizontal(id="approval-bar"):
                    yield Static("", id="approval-text", markup=False)
                    yield Button("F7 批准", id="approval-allow", compact=True, variant="primary")
                    yield Button("F8 拒绝", id="approval-deny", compact=True, variant="error")
                yield Static(id="quote-bar", markup=False)
                yield ReplyActivity(id="activity", markup=False)
                yield Composer(self.complete_argument)
            with Vertical(id="details-pane"):
                with Horizontal(id="details-heading"):
                    yield Label("看板与成员", id="details-label", classes="heading")
                    yield Button("‹ 聊天", id="hide-members", compact=True, classes="link-button")
                with VerticalScroll():
                    yield Static(id="details", markup=False)
        with Horizontal(id="terminal-footer"):
            yield Static("正在连接 " + target_label(self.client) + "…", id="status", markup=False)
            yield Button(ACCOUNT_LABELS["loading"] + " F4", id="terminal-account",
                         compact=True, classes="link-button")

    def on_mount(self):
        self.splash_active = False
        self._sync_compact()
        self.update_masthead()
        self.focus_main()
        self.refresh_backend()
        self.refresh_account()
        self._seen_pending_devices: set[str] = set()
        self.set_interval(15, self.refresh_account)
        self.set_interval(10, self._poll_pending_devices)
        self.set_interval(1, self._tick_approval_bar)
        if self.room is None and motion_enabled(self) and splash_enabled(self):
            self.splash_active = True

            def splash_done(_result=None):
                self.splash_active = False

            self.push_screen(Splash(), splash_done)

    def _sync_compact(self):
        layout = self.query_one("#layout")
        compact = self.size.width < 72 or self.size.height < 26
        layout.set_class(compact, "compact")
        layout.set_class(self.size.width >= 100, "wide")
        mark = self.query_one("#welcome", WelcomeMark)
        if mark.compact != compact:
            mark.compact = compact
            mark.redraw()
        with suppress(Exception):
            self.query_one("#masthead").border_title = f" AnY v{CLI_VERSION} "

    def update_masthead(self):
        try:
            info = self.query_one("#masthead-info", Static)
        except Exception:
            return
        cwd = getattr(self.client, "base", "") or os.getcwd()
        width = max(20, self.size.width - 60)
        if cell_len(cwd) > width:
            while cwd and cell_len("…" + cwd) > width:
                cwd = cwd[1:]
            cwd = "…" + cwd
        connection = ("已连接", MINT) if self.connected else ("连接中…", MUTED_TEXT)
        lines = Text()
        lines.append("欢迎回来\n", style=f"bold {PAPER}")
        lines.append("Agents and You\n\n", style=MUTED_TEXT)
        lines.append(cwd + "\n", style=f"dim {MUTED_TEXT}")
        lines.append(plain(target_label(self.client)) + "  ", style=f"dim {MUTED_TEXT}")
        lines.append(connection[0], style=connection[1])
        info.update(lines)

    async def on_unmount(self):
        self.workers.cancel_group(self, "refresh")
        if self.lease_request is not None:
            with suppress(CliError):
                await self.lease_request
                self.connected = True
        if self.connected:
            with suppress(CliError):
                await self.request("/api/ui/session", {"tab": self.tab, "action": "close"})

    def on_resize(self, event):
        self.query_one("#layout").set_class(event.size.width < 100, "narrow")
        self._sync_compact()
        self.update_masthead()
        self.composer.size_completion_menu()
        self.call_after_refresh(self._sync_transcript_width)
        if self.show_details and self.state:
            self.call_after_refresh(self._refresh_details_layout)

    def check_action(self, action, parameters):
        if action == "board_tab":
            return (self.screen is self.default_screen and self.room is not None
                    and not self.composer.menu.display
                    and self.focused in (self.composer.prompt, self.query_one("#hide-members")))
        if action in ("show_projects", "toggle_details", "resume", "new_room", "interrupt",
                      "switch_to_rooms", "switch_to_chat", "hosts", "account") and self.screen is not self.default_screen:
            return False
        if action == "switch_to_rooms":
            return self.room is not None
        if action == "switch_to_chat":
            return self.room is None
        if action == "interrupt":
            return bool(self.room and not self.sending and not self.composer.menu.display
                        and (self.state.get("running") or self.state.get("queued")))
        return super().check_action(action, parameters)

    async def request(self, path, data=None):
        return await asyncio.to_thread(self.client.call, path, data)

    async def connect_harness(self, data):
        discovery = await self.request("/api/discovery")
        pid = data["id"].lower()
        candidate: dict[str, Any] = next((row for row in discovery["detected"] if row["id"] == pid), {})
        wanted = CLI_VIAS if data["via"] == "cli" else ("acp",)
        via = next((mode for mode in candidate.get("options", []) if mode in wanted), None)
        if via is None:
            raise CliError("未找到对应的本机程序或接入方式，请用 /scan 查看可用接入。")
        return await self.request("/api/discovery/connect", {"id": pid, "via": via})

    def select_room(self, room):
        if room == self.room:
            return
        self.drafts[self.room] = self.composer.prompt.text
        self.room = room
        self.query_one("#layout").set_class(room is None, "home")
        self.set_details(False)
        self.cursor = 0
        self.state = {}
        self._transcript_items.clear()
        self._transcript_records.clear()
        self._recalled_ids.clear()
        self._transcript_width = None
        self._esc_stop_until = 0.0
        self._approval_deadlines.clear()
        self._pending_reply = None
        self._pending_attachments.clear()
        self._trimmed_notice_shown = False
        self.composer.extra_skills = []
        self.query_one("#transcript", RichLog).clear()
        self._render_live_preview({})
        self._sync_approval_bar()
        self._sync_quote_bar()
        title = next((item["title"] for item in self.rooms if item["id"] == room), room)
        self.query_one("#title", Static).update(plain(title or "AnY"))
        self.query_one(ReplyActivity).show([])
        self.query_one("#details", Static).update("")
        self.query_one("#roster", Static).update("你")
        self.composer.set_history([])
        self.composer.dismissed = None
        self.composer.set_text(self.drafts.get(room, ""))

    @on(OptionList.OptionSelected, "#rooms")
    def choose_room(self, event):
        self.open_room(event.option_id)
        self.action_compose_message()

    def open_room(self, room):
        self.select_room(room)
        self.pending_open = room
        self.render_rooms({"rooms": self.rooms, "projects": self.projects}, force=True)

    @work(exclusive=True, group="refresh")
    async def refresh_backend(self):
        clock = asyncio.get_running_loop().time
        lease_due = rooms_due = state_due = 0.0
        last_state_room = None
        while self.is_running:
            room = self.room
            try:
                now = clock()
                if now >= lease_due:
                    self.lease_request = asyncio.create_task(self.request("/api/ui/session", {"tab": self.tab, "action": "open"}))
                    await asyncio.shield(self.lease_request)
                    if not self.is_running:
                        break
                    self.connected = True
                    self.update_masthead()
                    lease_due = now + 30
                if now >= rooms_due:
                    rooms_payload = await self.request("/api/rooms")
                    if not self.is_running:
                        break
                    self.render_rooms(rooms_payload)
                    rooms_due = now + 5
                room = self.room
                pending, self.pending_open = self.pending_open, None
                if pending is not None and pending == room:
                    await self.request(room_path(pending, "open"), {})
                    if not self.is_running:
                        break
                if room is not None:
                    if room != last_state_room or now >= state_due:
                        state = await self.request(room_path(room, "state"))
                        if not self.is_running:
                            break
                        if self.room == room:
                            if state != self.state:
                                self.render_state(state)
                            last_state_room, state_due = room, now + 2
                    if self.room == room:
                        batch = await self.request(room_path(room, f"messages?since={self.cursor}&live=1"))
                        if not self.is_running:
                            break
                        if self.room == room:
                            self.render_messages(batch)
                if self.sending:
                    self.status("正在处理命令…")
                else:
                    self.status(self.state.get("workdir") or ("正在加载会话…" if room else ""))
            except CliError as error:
                if not self.is_running:
                    break
                self.status(str(error))
                lease_due = 0
                if error.status == 404 and room is not None and room == self.room:
                    self.notify(plain(error), severity="warning", markup=False)
                    self.select_room(None)
            await asyncio.sleep(0.6)


# Keep the pre-split public import surface.
__all__ = [
    "ACCOUNT_LABELS", "AGENT_FALLBACKS", "AccountScreen", "AnYTerminal", "Any", "App", "Barred", "Binding",
    "Button", "CLI_EFFORT_DESCS", "CLI_EFFORT_LABELS", "CLI_VERSION", "CLI_VIAS", "COMMANDS", "CORAL", "Checkbox",
    "CliError", "Completion", "ComposeResult", "Composer", "ConfirmModal", "CreateForm", "DebateForm", "GOLD",
    "Group", "HelpModal", "Horizontal", "HorizontalScroll", "HostPicker", "INK", "Input", "Label", "MINT",
    "MUTED_TEXT", "Markdown", "Measurement", "ModalScreen", "ModelPicker", "Option", "OptionList", "PAPER",
    "Padding", "Panel", "RAISED", "RED", "ReplyActivity", "RichLog", "Rule", "SILVER", "Segment", "Select",
    "SelectionList", "SessionPicker", "SessionSearch", "Splash", "Static", "Style", "TERMINAL_ANSI_THEME",
    "TERMINAL_LIGHT_THEME", "TERMINAL_THEME", "Text", "Vertical", "VerticalScroll", "WelcomeMark", "account_label",
    "account_state", "agent_colors", "append_details_header", "approve_device", "asyncio", "box", "cell_len",
    "cli_updater", "elapsed_text", "external_contact", "filter_tui_rooms", "get_character_cell_size",
    "motion_enabled", "on", "os", "parse_room_filter_query", "pending_line", "plain", "probe_terminal_host", "re",
    "readable_agent_color", "resolve_command_name", "room_path", "room_status", "secrets", "settings_result",
    "settings_text", "share_options", "share_room", "splash_enabled", "suppress", "target_label", "time",
    "transcript_entry", "work",
]
