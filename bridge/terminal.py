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
from .i18n import tr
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
from .terminal_appearance import (
    AppearanceConfig,
    PRESETS,
    appearance_classes,
    default_theme_variables,
    read_appearance,
    register_all_themes,
    resolve_glyphs,
    resolve_palette,
    save_appearance,
)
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
    LIGHT_CONTRAST,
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
    BoardSettings,
    HomeSearch,
    HomeResult,
    read_board_sections,
    CLI_EFFORT_DESCS,
    CLI_EFFORT_LABELS,
    ConfirmModal,
    CreateForm,
    DebateForm,
    DebateResumeForm,
    HelpModal,
    HostPicker,
    ModelPicker,
    SessionPicker,
    SessionSearch,
    WorkspaceTrustModal,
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
    _run_friends_command = terminal_commands._run_friends_command
    _run_share_agent_command = terminal_commands._run_share_agent_command
    _run_workspace_command = terminal_commands._run_workspace_command
    _send_remote_workspace_message = terminal_commands._send_remote_workspace_message
    _load_more_remote_messages = terminal_commands._load_more_remote_messages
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
    _configure_appearance = terminal_commands._configure_appearance
    _run_find = terminal_commands._run_find
    _run_copy = terminal_commands._run_copy
    _set_reply = terminal_commands._set_reply
    _run_attach = terminal_commands._run_attach
    _confirm_session_reset = terminal_commands._confirm_session_reset
    show_skills = terminal_commands.show_skills
    _load_room_skills = terminal_commands._load_room_skills
    open_debate = terminal_commands.open_debate
    open_debate_resume = terminal_commands.open_debate_resume
    _latest_pending_proposal = terminal_commands._latest_pending_proposal
    open_debate_proposal = terminal_commands.open_debate_proposal
    dismiss_debate_proposal = terminal_commands.dismiss_debate_proposal
    continue_current_room = terminal_commands.continue_current_room
    import_native_session_cmd = terminal_commands.import_native_session_cmd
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
        ("f2", "show_projects", tr("项目与会话", "Sessions")), ("f3", "toggle_details", tr("会话详情", "Details")),
        ("f4", "account", tr("AnY 账号", "Account")), Binding("f6", "hosts", tr("切换主机", "Hosts"), priority=True),
        Binding("tab", "board_tab", show=False, priority=True),
        Binding("ctrl+r", "resume", tr("切换会话", "Switch"), priority=True), ("ctrl+q", "quit", tr("退出", "Quit")),
        Binding("left", "switch_to_rooms", show=False),
        Binding("right", "switch_to_chat", show=False, priority=True),
        Binding("ctrl+n", "new_room", show=False, priority=True), Binding("ctrl+l", "compose_message", show=False, priority=True),
        Binding("ctrl+f", "find_in_room", show=False, priority=True),
        Binding("pageup", "scroll_transcript_up", show=False, priority=True),
        Binding("pagedown", "scroll_transcript_down", show=False, priority=True),
        Binding("alt+a", "home_archive", show=False),
        Binding("f5", "board_settings", show=False),
        Binding("f9", "debate_details", show=False),
        Binding("alt+x", "home_delete", show=False),
        Binding("escape", "interrupt", show=False, priority=True), Binding("f1", "help", show=False),
        Binding("f7", "approve_pending", show=False), Binding("f8", "reject_pending", show=False),
    ]
    CSS = """
    Screen { background: $any-screen-bg; }
    OptionList > .option-list--option-highlighted,
    OptionList:focus > .option-list--option-highlighted {
        background: $any-select-bg;
        color: $any-select-fg;
        text-style: $any-select-style;
    }
    #layout { height: 1fr; background: $any-screen-bg; }
    #navigation { display: none; width: 100%; max-width: 96; padding: 1 3; background: $any-screen-bg; }
    App.-density-balanced #navigation { padding: 1 2; }
    App.-density-compact #navigation { padding: 0 1; }
    #layout.home { align-horizontal: center; }
    #layout.home #navigation { display: block; }
    #layout.home #chat, #layout.home #details-pane { display: none; }
    #layout.compact #navigation { padding: 0 1; }
    #masthead { height: auto; margin: 1 0; }
    App.-density-compact #masthead { margin: 0 0 1 0; }
    #welcome { width: auto; height: 1; padding: 0 2 0 1; }
    #masthead-info { width: 1fr; height: 1; color: $text-muted; text-overflow: ellipsis; }
    #home-search { display: none; }
    #home-search, #home-search:focus { border: $any-border $any-border-focus;
        background: $any-input-bg; padding: 0 1; height: 3; }
    App.-input-underline #home-search, App.-input-underline #home-search:focus {
        border: none; border-top: hkey $any-border-color; border-bottom: hkey $any-border-focus;
        padding: 0 1; height: 3; }
    App.-input-bar #home-search, App.-input-bar #home-search:focus {
        border: none; border-left: thick $any-border-focus; padding: 1 2; height: 3; }
    #projects-heading { height: 1; width: 1fr; }
    #project-actions { height: 1; margin: 1 0; }
    App.-density-compact #project-actions { margin: 0; }
    #rooms, #rooms:focus { height: 1fr; border: none; padding: 0; background: $any-list-bg;
        background-tint: transparent; scrollbar-size-vertical: 1; }
    #rooms > .option-list--option-disabled { color: $text-muted; text-style: bold; }
    #rooms > .option-list--option-highlighted, #completion > .option-list--option-highlighted {
        background: $any-select-bg; color: $any-select-fg; text-style: $any-select-style; }
    #layout.wide #rooms > .option-list--option-disabled { padding: 1 1 0 1; }
    App.-density-compact #layout.wide #rooms > .option-list--option-disabled { padding: 0 1; }
    #home-tools { height: 1; padding: 0 1; color: $text-muted; text-overflow: ellipsis; }
    #home-tools.hidden, #layout.compact #home-tools { display: none; }
    #home-help { height: 1; padding: 0 1; color: $text-muted; text-overflow: ellipsis; }
    #chat { width: 1fr; min-width: 10; background: $any-screen-bg; }
    #transcript { height: 1fr; min-height: 2; padding: 1 2 0 2; background: $any-screen-bg; overflow-x: hidden; scrollbar-size-vertical: 1; }
    App.-density-compact #transcript { padding: 0 1; }
    #details-pane { display: none; width: 38%; min-width: 39; max-width: 54; background: $any-surface; border-left: solid $any-border-color; }
    App.-border-none #details-pane { border-left: none; }
    #layout.expanded #details-pane { display: block; }
    #layout.expanded.narrow #chat { display: none; }
    #layout.expanded.narrow #details-pane { width: 1fr; min-width: 0; max-width: 100%; border: none; }
    #details { padding: 1 1 1 2; }
    #board-scroll, #board-scroll:focus { border: none; scrollbar-size-vertical: 1; background: $any-surface; }
    #board-help { height: 1; color: $text-muted; padding: 0 1; }

    .heading { color: $text; padding: 0 1; height: 1; text-style: bold; }
    #chat-heading, #details-heading, #roster-bar { height: 1; }
    #chat-heading, #details-heading { margin: 0; padding: 0 1; background: $any-screen-bg; }
    #details-heading { background: $any-surface; }
    #chat-heading, #details-heading { margin-top: 1; }
    #layout.compact #chat-heading, #layout.compact #details-heading,
    App.-density-compact #chat-heading, App.-density-compact #details-heading { margin-top: 0; }
    #title, #details-label { width: 1fr; height: 1; text-overflow: ellipsis; }
    #meeting-mode { width: auto; height: 1; padding: 0; background: $any-screen-bg; }
    #roster-bar { height: 1; padding: 0 1; background: $any-screen-bg; }
    #roster-scroll { width: 1fr; height: 1; overflow-x: auto; scrollbar-size-horizontal: 0; }
    #roster { width: auto; height: 1; }
    #debate-bar { display: none; height: auto; padding: 0 1; background: $any-surface; border-bottom: solid $any-border-color; }
    #debate-bar-head { height: 1; }
    #debate-bar-summary { width: 1fr; height: 1; text-overflow: ellipsis; color: $text; }
    #debate-bar-body { display: none; height: auto; max-height: 8; overflow-y: auto; padding: 0 1 1 1; color: $text-muted; }
    #debate-bar.expanded #debate-bar-body { display: block; }
    .link-button {
        width: auto; min-width: 0; height: 1; padding: 0 1; margin-left: 1;
        border: none; background: $any-btn-bg; color: $any-btn-fg; text-style: none;
    }
    .link-button:hover, .link-button:focus {
        background: $any-btn-hover-bg; color: $any-btn-hover-fg; text-style: $any-btn-hover-style;
    }
    #back-projects { margin-left: 0; margin-right: 1; }
    #status, #activity { padding: 0 2; height: auto; color: $text-muted; }
    #status { max-height: 1; text-overflow: ellipsis; background: $any-screen-bg; color: $text-muted; }
    #terminal-footer { height: 1; background: $any-screen-bg; }
    #status { width: 1fr; }
    #terminal-account { dock: right; }
    #activity { max-height: 4; }
    #approval-bar { display: none; height: auto; padding: 0 2; background: $any-surface; border-top: solid $any-approval-border; align-vertical: middle; }
    #approval-text { width: 1fr; height: auto; color: $any-approval-fg; }
    #approval-allow, #approval-deny { min-width: 8; height: 1; margin-left: 1; }
    #live-preview { display: none; height: auto; max-height: 8; padding: 0 2; background: $any-surface; border-top: solid $any-border-color; color: $text; }
    #quote-bar { display: none; height: auto; padding: 0 2; background: $any-surface; color: $text-muted; border-top: solid $any-border-color; }
    #new-members { height: auto; max-height: 6; margin-bottom: 1; }
    #composer { height: auto; padding: 0 1; background: $any-screen-bg; }
    #message, #message:focus {
        height: 3; border: $any-border $any-border-color;
        background: $any-input-bg; padding: 0 1;
    }
    #message:focus { border: $any-border $any-border-focus; }
    App.-border-none #message, App.-border-none #message:focus {
        border: none; border-top: hkey $any-border-color; border-bottom: hkey $any-border-focus; padding: 0 1;
    }
    App.-input-underline #message {
        border: none; border-top: hkey $any-border-color; border-bottom: hkey $any-border-color; padding: 0 1;
    }
    App.-input-underline #message:focus {
        border: none; border-top: hkey $any-border-color; border-bottom: hkey $any-border-focus; padding: 0 1;
    }
    App.-input-bar #message {
        border: none; border-left: thick $any-border-color; padding: 1 2;
    }
    App.-input-bar #message:focus {
        border: none; border-left: thick $any-border-focus; padding: 1 2;
    }
    #completion { display: none; width: 100%; padding: 0 1; background: $any-surface;
        border: $any-border $any-border-color; margin-bottom: 1; scrollbar-size-vertical: 1; }
    #prompt-hint { padding: 0 1; height: 1; color: $text-muted; text-overflow: ellipsis; }
    HelpModal, ConfirmModal, CreateForm, SessionPicker, DebateForm, DebateResumeForm, WorkspaceTrustModal { align: center middle; }
    #help-box { width: 78; max-width: 96%; height: 28; max-height: 92%; border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    #help-body { margin: 1 0; height: auto; }
    #confirm-box { width: 64; max-width: 95%; height: auto; max-height: 85%; border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    #confirm-body { margin: 1 0; height: auto; max-height: 16; overflow-y: auto; }
    #confirm-actions { height: auto; }
    #session-picker { width: 72; max-width: 95%; height: 18; max-height: 90%; border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    ModelPicker { align: center middle; }
    #model-picker { width: 66; max-width: 95%; height: auto; max-height: 88%; border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2 0 2; }
    #mp-sub { height: 1; padding: 0 1; color: $text-muted; }
    #mp-options { height: auto; max-height: 14; border: none; margin-top: 1; background: $any-modal-bg; }
    #mp-hint { height: 1; padding: 0 1; color: $text-muted; }
    #session-results { height: 1fr; border: none; background: $any-modal-bg; }
    #new-form { width: 66; max-width: 95%; height: auto; max-height: 96%; border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    #new-actions { height: auto; }
    #debate-form, #debate-resume-form { width: 64; max-width: 95%; height: auto; max-height: 96%; border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    #debate-rounds { height: 4; }
    #debate-members, #debate-resume-members { height: auto; max-height: 9; }
    #debate-actions, #debate-resume-actions { height: 3; }
    Splash { background: $any-screen-bg; }
    #splash-center { width: 100%; height: 100%; align: center middle; }
    #splash-box { width: auto; height: auto; }
    #splash-art { width: auto; height: auto; }
    #splash-word { width: 34; height: 1; margin-top: 1; text-align: center; }
    #splash-tag { width: 34; height: 1; text-align: center; }
    """

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return default_theme_variables()

    def get_line_filters(self):
        filters = super().get_line_filters()
        if self.theme == "any-light" and not self.no_color:
            return [LIGHT_CONTRAST, *filters]
        return filters

    def __init__(self, client, room=None, *, remote_host_ref=""):
        super().__init__()
        self.appearance: AppearanceConfig = read_appearance()
        self.palette = resolve_palette(self.appearance)
        self.glyphs = resolve_glyphs(self.appearance)
        self._applying_appearance = False
        register_all_themes(self, self.appearance)
        self.theme = self.appearance.preset
        self.update_classes(appearance_classes(self.appearance), update=False)
        self.client = client
        self.local_port = client.port if not getattr(client, "base", "") else 8765
        self.switching_host = False
        self.room = room
        self.remote_host: dict[str, Any] | None = (
            {"host_id": remote_host_ref, "label": remote_host_ref, "status": "online", "sharing_mode": "view_post", "rooms": [], "projects": []}
            if remote_host_ref and room else None
        )
        self._initial_remote_host_ref = remote_host_ref
        self.workspace_hosts: list[dict[str, Any]] = []
        self.account_scope: str = "local"
        self._remote_earliest: int | None = None
        self._remote_has_more: bool = False
        self._remote_view_gen: int = 0
        self._remote_warning_shown: bool = False
        self._remote_pending_request: dict[tuple[str, str, str], tuple[str, str]] = {}
        self._force_directory_refresh: bool = False
        self.cursor = 0
        self.rooms = []
        self.projects = []
        self.state = {}
        self.tab = secrets.token_urlsafe(18)
        self.sending = False
        self.connected = False
        self._connection_warning = False
        self.pending_result = None
        self.lease_request: asyncio.Task | None = None
        self.show_details = False
        self.board_sections = read_board_sections()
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

    def _refresh_appearance_views(self) -> None:
        if not self.is_running:
            return
        with suppress(Exception):
            self.query_one("#welcome", WelcomeMark).redraw()
        with suppress(Exception):
            if self.rooms or self.projects or self.workspace_hosts:
                self.render_rooms({"rooms": self.rooms, "projects": self.projects}, force=True)
        with suppress(Exception):
            if self.state and self.room is not None:
                self.render_state(self.state)
        with suppress(Exception):
            if self._transcript_items:
                self._rebuild_transcript(restyle=True)

    def refresh_locale(self) -> None:
        if not self.is_running:
            return
        with suppress(Exception):
            self.query_one("#home-search", HomeSearch).placeholder = tr("搜索或 / 命令", "Search or / command")
        with suppress(Exception):
            self.query_one("#projects-heading", Label).update(tr("项目与会话", "Projects & Sessions"))
            self.query_one("#home-refresh", Button).label = tr("刷新 F5", "Refresh F5")
            self.query_one("#home-new", Button).label = tr("新建会话 Ctrl+N", "New Session Ctrl+N")
            self.query_one("#home-project", Button).label = tr("新建项目", "New Project")
            self.query_one("#home-tools", Static).update("")
            self.query_one("#home-help", Static).update(tr("F4 账号 · F6 主机 · F1 帮助", "F4 Account · F6 Hosts · F1 Help"))
            self.query_one("#show-members", Button).label = tr("看板 Tab", "Board Tab")
            self.query_one("#details-label", Label).update(tr("看板与成员", "Board & Members"))
            self.query_one("#approval-allow", Button).label = tr("F7 批准", "F7 Approve")
            self.query_one("#approval-deny", Button).label = tr("F8 拒绝", "F8 Reject")
            self.query_one("#hide-members", Button).label = tr("关闭 Tab", "Close Tab")
            self.query_one("#board-help", Static).update(tr("F5 设置", "F5 Config"))
        with suppress(Exception):
            self.composer.refresh_locale()
        with suppress(Exception):
            self.refresh_account()
        self._refresh_appearance_views()

    def apply_appearance(self, config: AppearanceConfig, *, persist: bool = True) -> None:
        self._applying_appearance = True
        try:
            self.appearance = config
            self.palette = resolve_palette(config)
            self.glyphs = resolve_glyphs(config)
            if persist:
                try:
                    save_appearance(config)
                except OSError as exc:
                    self.notify(tr(f"外观已应用但无法写入配置 · {exc}", f"Appearance applied but could not be saved · {exc}"), severity="warning", markup=False)
            register_all_themes(self, config)
            self.update_classes(appearance_classes(config), update=False)
            if self.theme != config.preset:
                self.theme = config.preset
            else:
                self.refresh_css(animate=False)
            self._refresh_appearance_views()
        finally:
            self._applying_appearance = False

    def watch_theme(self, theme_name: str) -> None:
        if getattr(self, "_applying_appearance", False):
            return
        if not hasattr(self, "appearance"):
            return
        if theme_name in PRESETS and self.appearance.preset != theme_name:
            from dataclasses import replace as _dc_replace
            self.appearance = _dc_replace(self.appearance, preset=theme_name)
            self.palette = resolve_palette(self.appearance)
            self.glyphs = resolve_glyphs(self.appearance)
            self.update_classes(appearance_classes(self.appearance), update=False)
            self._refresh_appearance_views()

    @property
    def composer(self):
        return self.query_one(Composer)

    def compose(self) -> ComposeResult:
        with Horizontal(id="layout", classes="home" if self.room is None else ""):
            with Vertical(id="navigation"):
                with Horizontal(id="masthead"):
                    yield WelcomeMark(id="welcome")
                    yield Static(id="masthead-info", markup=False)
                yield HomeSearch(select_on_focus=False, placeholder=tr("搜索或 / 命令", "Search or / command"), id="home-search")
                with Horizontal(id="project-actions"):
                    yield Label(tr("项目与会话", "Projects & Sessions"), id="projects-heading", classes="heading")
                    yield Button(tr("刷新 F5", "Refresh F5"), id="home-refresh", compact=True, classes="link-button")
                    yield Button(tr("新建会话 Ctrl+N", "New Session Ctrl+N"), id="home-new", compact=True, classes="link-button")
                    yield Button(tr("新建项目", "New Project"), id="home-project", compact=True, classes="link-button")
                yield Static("", id="home-tools", classes="hidden")
                yield OptionList(id="rooms", compact=True)
                yield Static(tr("F4 账号 · F6 主机 · F1 帮助", "F4 Account · F6 Hosts · F1 Help"), id="home-help")
            with Vertical(id="chat"):
                with Horizontal(id="chat-heading"):
                    yield Button("‹ F2", id="back-projects", compact=True, classes="link-button")
                    yield Static("AnY", id="title", classes="heading", markup=False)
                    yield Static(id="meeting-mode", markup=False)
                with Horizontal(id="roster-bar"):
                    with HorizontalScroll(id="roster-scroll"):
                        yield Static(tr("你", "You"), id="roster", markup=False)
                    yield Button(tr("看板 Tab", "Board Tab"), id="show-members", compact=True, classes="link-button")
                with Vertical(id="debate-bar"):
                    with Horizontal(id="debate-bar-head"):
                        yield Static("", id="debate-bar-summary", markup=False)
                        yield Button(tr("展开 ▾", "Expand ▾"), id="debate-bar-toggle", compact=True, classes="link-button")
                    yield Static("", id="debate-bar-body", markup=False)
                yield RichLog(id="transcript", wrap=True, auto_scroll=False, max_lines=4000, min_width=10)
                yield Static(id="live-preview", markup=False)
                with Horizontal(id="approval-bar"):
                    yield Static("", id="approval-text", markup=False)
                    yield Button(tr("F7 批准", "F7 Approve"), id="approval-allow", compact=True, variant="primary")
                    yield Button(tr("F8 拒绝", "F8 Reject"), id="approval-deny", compact=True, variant="error")
                yield Static(id="quote-bar", markup=False)
                yield ReplyActivity(id="activity", markup=False)
                yield Composer(self.complete_argument)
            with Vertical(id="details-pane"):
                with Horizontal(id="details-heading"):
                    yield Label(tr("看板与成员", "Board & Members"), id="details-label", classes="heading")
                    yield Button(tr("关闭 Tab", "Close Tab"), id="hide-members", compact=True, classes="link-button")
                with VerticalScroll(id="board-scroll"):
                    yield Static(id="details", markup=False)
                yield Static(tr("F5 设置", "F5 Config"), id="board-help")
        with Horizontal(id="terminal-footer") as footer:
            footer.display = self.room is None
            yield Static(tr("正在连接 " + target_label(self.client) + "…", "Connecting to " + target_label(self.client) + "…"), id="status", markup=False)
            yield Button(account_label("loading") + " F4", id="terminal-account",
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

            def splash_done(first_key=None):
                self.splash_active = False
                if first_key:
                    self.start_home_search(first_key)
                else:
                    self.focus_main()

            self.push_screen(Splash(), splash_done)

    def _sync_compact(self, size=None):
        size = size or self.size
        layout = self.query_one("#layout")
        compact = size.width < 72 or size.height < 26
        layout.set_class(compact, "compact")
        layout.set_class(not compact, "wide")
        layout.set_class(size.width < 110, "narrow")
        mark = self.query_one("#welcome", WelcomeMark)
        mark.compact = True
        mark.redraw()

    def update_masthead(self):
        info = self.query_one("#masthead-info", Static)
        location = getattr(self.client, "base", "") or os.getcwd()
        info.update(f"v{CLI_VERSION}    {plain(location)}")

    def on_key(self, event):
        if self.room is None and self.screen is self.default_screen:
            search = self.query_one(HomeSearch)
            if self.focused is self.query_one("#rooms") and event.is_printable and not event.character.isspace():
                event.stop()
                event.prevent_default()
                self.start_home_search(event.character, append=search.display)

    def on_paste(self, event):
        if (self.room is None and self.screen is self.default_screen
                and self.focused is self.query_one("#rooms")):
            pasted = (getattr(event, "text", "") or "").replace("\r", "").replace("\n", " ").strip()
            if pasted:
                event.stop()
                event.prevent_default()
                self.start_home_search(pasted, append=self.query_one(HomeSearch).display)

    def start_home_search(self, text="", *, append=False):
        search = self.query_one(HomeSearch)
        was_visible = search.display
        search.display = True
        if append and was_visible:
            search.value = search.value + text
        else:
            search.value = text
        search.cursor_position = len(search.value)
        search.focus()

    def close_home_search(self):
        search = self.query_one(HomeSearch)
        search.clear()
        search.display = False
        if self.room is None:
            self.query_one("#rooms").focus()

    def show_result(self, heading, text):
        if self.room is not None or self.screen is not self.default_screen:
            self.pending_result = (heading, text)
            self.notify(tr("已完成（F2 查看）", "Done (F2 to view)"))
            return
        self.push_screen(HomeResult(heading, text))

    @on(Input.Changed, "#home-search")
    def filter_home(self):
        self.render_rooms({"rooms": self.rooms, "projects": self.projects}, force=True)

    @on(Input.Submitted, "#home-search")
    def open_selection(self):
        option = self.query_one("#rooms", OptionList).highlighted_option
        if option and option.id:
            self.activate_home(option.id)
        elif not self.rooms and not self.query_one(HomeSearch).value:
            self.action_new_room()

    def activate_home(self, target):
        if target.startswith("/"):
            # A suggestion can fill an argument, but only explicit input may install or mutate.
            raw = self.query_one(HomeSearch).value.strip()
            if " " in target and target.strip() != raw:
                self.start_home_search(target)
                return
            self.close_home_search()
            self.send_message(Composer.Submitted(target))
        elif target.startswith("ws-trust::"):
            host_id = target[len("ws-trust::"):]
            self.close_home_search()
            self.open_workspace_trust(host_id)
        elif target.startswith("ws::"):
            parts = target.split("::", 2)
            if len(parts) == 3:
                self.open_remote_room(parts[1], parts[2])
                self.action_compose_message()
        else:
            self.open_room(target)
            self.action_compose_message()

    def _draft_key(self, room=None, host_id=None):
        r = self.room if room is None else room
        h = (self.remote_host["host_id"] if self.remote_host else "local") if host_id is None else host_id
        if h == "local":
            return r
        return (self.account_scope or "local", h, r)

    def open_workspace_trust(self, host_id: str):
        host = next((h for h in self.workspace_hosts if str(h.get("host_id")) == host_id), None)
        label = (host or {}).get("label") or host_id

        def after_trust(ok):
            if ok:
                self.notify(tr(
                    f"已完成对「{plain(label)}」的设备信任验证，正在加载会话…",
                    f'Verified trust for "{plain(label)}". Loading sessions…',
                ), markup=False)
                self._force_directory_refresh = True
            self.focus_main()

        self.push_screen(WorkspaceTrustModal(self.client, host_id, label), after_trust)

    def open_remote_room(self, host_id: str, room_id: str):
        host = next((h for h in self.workspace_hosts if str(h.get("host_id")) == host_id), None)
        if host is None:
            host = {"host_id": host_id, "label": host_id, "status": "online", "sharing_mode": "view_only", "rooms": [], "projects": []}
        self.select_room(room_id, remote_host=host)
        self.render_rooms({"rooms": self.rooms, "projects": self.projects}, force=True)

    def action_debate_details(self):
        self.toggle_debate_bar()

    def action_board_settings(self):
        if self.room is None:
            self.action_refresh_directory()
            return
        def apply(selected):
            if selected:
                self.board_sections = selected
                self.set_details(True)
            else:
                self.focus_main()
        self.push_screen(BoardSettings(self.board_sections), apply)

    @on(Button.Pressed, "#home-refresh")
    def action_refresh_directory(self):
        self._force_directory_refresh = True
        self.refresh_account()
        self._manual_refresh_directory()

    @work(exclusive=True, group="manual-refresh")
    async def _manual_refresh_directory(self):
        self.notify(tr("正在刷新本机与同账号跨设备主机…", "Refreshing local and cross-device hosts…"), markup=False)
        try:
            if not getattr(self.client, "base", ""):
                dir_payload = await self.request("/api/workspace/directory?refresh=1")
                if not self.is_running:
                    return
                if isinstance(dir_payload, dict) and isinstance(dir_payload.get("hosts"), list):
                    self.workspace_hosts = list(dir_payload["hosts"])
                    local_host = next((h for h in self.workspace_hosts if h.get("is_local")), None)
                    if local_host is not None:
                        self.render_rooms({
                            "rooms": local_host.get("rooms") or [],
                            "projects": local_host.get("projects") or [],
                            "last": local_host.get("last") or self.last_room,
                        }, force=True)
                    remotes = [h for h in self.workspace_hosts if not h.get("is_local")]
                    online = sum(1 for h in remotes if h.get("status") == "online")
                    self.notify(tr(
                        f"已刷新 · 共 {len(remotes)} 台跨设备主机，{online} 台在线",
                        f"Refreshed · {len(remotes)} remote host(s), {online} online",
                    ), markup=False)
                    return
            rooms_payload = await self.request("/api/rooms")
            if not self.is_running:
                return
            self.render_rooms(rooms_payload, force=True)
            self.notify(tr("已刷新项目与会话列表", "Refreshed projects and sessions"), markup=False)
        except CliError as error:
            self.notify(tr(f"刷新失败：{plain(error)}", f"Refresh failed: {plain(error)}"), severity="warning", markup=False)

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
        was_narrow = self.query_one("#layout").has_class("narrow")
        self._sync_compact(event.size)
        self.update_masthead()
        if self.show_details and self.screen is self.default_screen and was_narrow != (event.size.width < 110):
            self.focus_main()
        self.composer.size_completion_menu()
        self.call_after_refresh(self._sync_transcript_width)
        if self.show_details and self.state:
            self.call_after_refresh(self._refresh_details_layout)

    def check_action(self, action, parameters):
        if self.screen is not self.default_screen:
            if action in ("focus_next", "focus_previous", "quit"):
                return super().check_action(action, parameters)
            return False
        if action in ("home_archive", "home_delete"):
            return self.room is None and not self.query_one(HomeSearch).display
        if action == "board_tab":
            return self.room is not None
        if action in ("toggle_details", "compose_message",
                      "scroll_transcript_up", "scroll_transcript_down"):
            return self.room is not None
        if action == "debate_details":
            return self.room is not None and self.query_one("#debate-bar").display
        if action == "switch_to_rooms":
            return self.room is not None
        if action == "switch_to_chat":
            return self.room is None and not self.query_one(HomeSearch).display
        if action == "interrupt":
            if self.show_details:
                return not (self.composer.menu.display and self.composer.prompt.has_focus)
            return bool(self.room and not self.sending and not self.composer.menu.display
                        and (self.state.get("running") or self.state.get("queued")))
        return super().check_action(action, parameters)

    async def request(self, path, data=None):
        return await asyncio.to_thread(self.client.call, path, data)

    async def connect_harness(self, data):
        discovery = await self.request("/api/discovery")
        pid = str(data.get("id") or "").lower()
        req_via = str(data.get("via") or "").lower()
        candidate: dict[str, Any] = next(
            (row for row in discovery.get("detected") or []
             if str(row.get("id") or "").lower() == pid or str(row.get("desktop_member") or "").lower() == pid),
            {},
        )
        if not candidate:
            discovery = await self.request("/api/discovery/scan", {})
            candidate = next(
                (row for row in discovery.get("detected") or []
                 if str(row.get("id") or "").lower() == pid or str(row.get("desktop_member") or "").lower() == pid),
                {},
            )
        options = list(candidate.get("options") or [])
        level = str(candidate.get("level") or "")
        via = None
        if req_via == "cli":
            via = next((mode for mode in options if mode in CLI_VIAS), None)
        elif req_via == "acp":
            via = "acp" if "acp" in options else None
        elif req_via == "mcp":
            via = "mcp" if ("mcp" in options or level == "mcp") else None
        elif req_via == "bridge":
            via = "bridge" if ("bridge" in options or level == "bridge") else None
        if via is None:
            raise CliError(tr("未找到对应的本机程序或接入方式，请用 /scan 查看可用接入。", "No matching local Desktop, CLI, or ACP harness found. Run /scan to see available options."))
        target_id = str(candidate.get("id") or pid)
        if via == "bridge":
            raw_binfo = candidate.get("bridge")
            binfo: dict[str, Any] = raw_binfo if isinstance(raw_binfo, dict) else {}
            if not binfo.get("trusted"):
                trust_path = str(data.get("trust_path") or (binfo.get("path") if data.get("trust") else "") or "")
                if not trust_path:
                    mpath = binfo.get("path") or ""
                    raise CliError(tr(
                        f"该桌面协议桥尚未信任：{mpath}\n请用 /scan 确认信任，或运行 /connect {target_id} bridge --trust",
                        f"This desktop bridge manifest is not trusted yet: {mpath}\nRun /scan to confirm trust, or /connect {target_id} bridge --trust",
                    ))
                await self.request("/api/discovery/trust", {"path": trust_path})
        return await self.request("/api/discovery/connect", {"id": target_id, "via": via})

    def select_room(self, room, *, remote_host=None):
        target_host_id = remote_host["host_id"] if isinstance(remote_host, dict) else "local"
        cur_host_id = self.remote_host["host_id"] if isinstance(self.remote_host, dict) else "local"
        if room == self.room and target_host_id == cur_host_id:
            return
        self.drafts[self._draft_key()] = self.composer.prompt.text
        self.room = room
        self.remote_host = dict(remote_host) if (room is not None and isinstance(remote_host, dict)) else None
        self._remote_view_gen += 1
        self._remote_earliest = None
        self._remote_has_more = False
        self._remote_warning_shown = False
        self.close_home_search()
        self.query_one("#terminal-footer").display = room is None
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
        if self.remote_host:
            hlabel = plain(self.remote_host.get("label") or self.remote_host.get("host_id") or tr("远程主机", "Remote host"))
            rm_meta: dict[str, Any] = next((item for item in (self.remote_host.get("rooms") or []) if item.get("id") == room), {})
            rtitle = plain(rm_meta.get("title") or room or "AnY")
            mode_tag = tr("只读", "Read-only") if self.remote_host.get("sharing_mode") == "view_only" else tr("可发言", "Can post")
            self.query_one("#title", Static).update(Text.assemble((f"[{hlabel} · {mode_tag}] ", f"bold {MINT}"), (rtitle, f"bold {PAPER}")))
            self.query_one("#meeting-mode", Static).update(Text(f" {mode_tag} ", style=f"bold {INK} on {SILVER}"))
            self.query_one("#roster", Static).update(tr(f"远程主机：{hlabel}", f"Remote host: {hlabel}"))
        else:
            title = next((item["title"] for item in self.rooms if item["id"] == room), room)
            self.query_one("#title", Static).update(plain(title or "AnY"))
            self.query_one("#roster", Static).update(tr("你", "You"))
        self.query_one(ReplyActivity).show([])
        self.query_one("#details", Static).update("")
        self.query_one("#board-scroll").scroll_home(animate=False)
        self.query_one("#debate-bar").display = False
        self.composer.set_history([])
        self.composer.dismissed = None
        self.composer.set_text(self.drafts.get(self._draft_key(), ""))

    @on(OptionList.OptionSelected, "#rooms")
    def choose_room(self, event):
        self.activate_home(event.option_id)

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
                if now >= rooms_due or self._force_directory_refresh:
                    force_dir = self._force_directory_refresh
                    self._force_directory_refresh = False
                    if not getattr(self.client, "base", ""):
                        try:
                            dir_payload = await self.request("/api/workspace/directory" + ("?refresh=1" if force_dir else ""))
                        except CliError:
                            dir_payload = None
                        if not self.is_running:
                            break
                        if isinstance(dir_payload, dict) and isinstance(dir_payload.get("hosts"), list):
                            new_scope = str(dir_payload.get("account_scope") or "local")
                            if new_scope != self.account_scope:
                                self.account_scope = new_scope
                                if self.remote_host is not None:
                                    self.notify(tr("云账号状态已变化，已返回本机目录。", "Cloud account changed; returned to local directory."), severity="warning")
                                    self.select_room(None)
                            self.workspace_hosts = list(dir_payload["hosts"])
                            local_host = next((h for h in self.workspace_hosts if h.get("is_local")), None)
                            if local_host is not None:
                                rooms_payload = {
                                    "rooms": local_host.get("rooms") or [],
                                    "projects": local_host.get("projects") or [],
                                    "last": local_host.get("last") or self.last_room,
                                }
                                self.render_rooms(rooms_payload)
                            else:
                                rooms_payload = await self.request("/api/rooms")
                                self.render_rooms(rooms_payload, force=True)
                        else:
                            rooms_payload = await self.request("/api/rooms")
                            self.render_rooms(rooms_payload)
                    else:
                        rooms_payload = await self.request("/api/rooms")
                        if not self.is_running:
                            break
                        self.render_rooms(rooms_payload)
                    rooms_due = now + 5
                room = self.room
                rhost = self.remote_host
                if room is not None and rhost is not None:
                    view_gen = self._remote_view_gen
                    hid = str(rhost.get("host_id") or "")
                    try:
                        from urllib.parse import quote as _quote
                        if self.cursor == 0 and not self._transcript_items:
                            rpath = f"/api/workspace/remote/{_quote(hid, safe='')}/rooms/{_quote(room, safe='')}/messages?limit=50"
                        else:
                            rpath = f"/api/workspace/remote/{_quote(hid, safe='')}/rooms/{_quote(room, safe='')}/messages?since={self.cursor}&limit=50"
                        batch = await self.request(rpath)
                        if not self.is_running:
                            break
                        if self._remote_view_gen == view_gen and self.room == room and self.remote_host:
                            if isinstance(batch.get("scope"), dict):
                                self.remote_host["sharing_mode"] = batch["scope"].get("sharing_mode", self.remote_host.get("sharing_mode"))
                                self.remote_host["allow_ai"] = bool(batch["scope"].get("allow_ai"))
                            if self._remote_earliest is None and batch.get("messages"):
                                self._remote_earliest = int(batch["messages"][0].get("id") or 0)
                                self._remote_has_more = bool(batch.get("has_more"))
                            if batch.get("room") and isinstance(batch["room"], dict):
                                rtitle = plain(batch["room"].get("title") or room)
                                hlabel = plain(batch.get("host_label") or rhost.get("label") or hid)
                                mode_tag = tr("只读", "Read-only") if self.remote_host.get("sharing_mode") == "view_only" else tr("可发言", "Can post")
                                self.query_one("#title", Static).update(Text.assemble((f"[{hlabel} · {mode_tag}] ", f"bold {MINT}"), (rtitle, f"bold {PAPER}")))
                                self.query_one("#meeting-mode", Static).update(Text(f" {mode_tag} ", style=f"bold {INK} on {SILVER}"))
                            self.render_messages({"messages": batch.get("messages") or [], "next": int(batch.get("next") or self.cursor), "recalled": [], "live": {}})
                            self._remote_warning_shown = False
                    except CliError as rerr:
                        if not self.is_running:
                            break
                        if self._remote_view_gen == view_gen and self.room == room:
                            self.status(tr(f"远程主机异常：{rerr}", f"Remote host error: {rerr}"))
                            if not self._remote_warning_shown:
                                self.notify(plain(rerr), title=tr("远程主机连接异常", "Remote host connection error"), severity="warning", markup=False)
                                self._remote_warning_shown = True
                    await asyncio.sleep(1.0)
                    continue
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
                self._connection_warning = False
                if self.sending:
                    self.status(tr("正在处理命令…", "Running command…"))
                else:
                    self.status(self.state.get("workdir") or (tr("正在加载会话…", "Loading session…") if room else ""))
            except CliError as error:
                if not self.is_running:
                    break
                self.status(str(error))
                if self.room is not None and not self._connection_warning:
                    self.notify(plain(error), title=tr("会话连接中断", "Session disconnected"), severity="error", markup=False)
                    self._connection_warning = True
                lease_due = 0
                if error.status == 404 and room is not None and room == self.room:
                    self.notify(plain(error), severity="warning", markup=False)
                    self.select_room(None)
            await asyncio.sleep(0.6)


# Keep the pre-split public import surface.
__all__ = [
    "ACCOUNT_LABELS", "AGENT_FALLBACKS", "AccountScreen", "AnYTerminal", "Any", "App", "Barred", "Binding",
    "Button", "CLI_EFFORT_DESCS", "CLI_EFFORT_LABELS", "CLI_VERSION", "CLI_VIAS", "COMMANDS", "CORAL", "Checkbox",
    "CliError", "Completion", "ComposeResult", "Composer", "ConfirmModal", "CreateForm", "DebateForm", "DebateResumeForm", "GOLD",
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
