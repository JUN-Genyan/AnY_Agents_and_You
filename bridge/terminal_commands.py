"""Keyboard actions and slash commands."""
import asyncio
import os
import secrets
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on, work
from textual.css.query import NoMatches
from textual.widgets import Button, OptionList, Static

from . import cli_updater, common, network_settings
from .cli import (
    TASK_ACTIONS,
    CliError,
    task_action,
    approve_device,
    external_contact,
    room_path,
    settings_result,
    settings_text,
    share_options,
    share_room,
    target_label,
)
from .i18n import tr
from .terminal_account import AccountScreen, account_label, account_state
from .terminal_brand import (
    CORAL,
    GOLD,
    MINT,
    MUTED_TEXT,
    SILVER,
)
from .terminal_filter import parse_room_filter_query as parse_room_filter_query
from .terminal_input import COMMANDS, Completion, Composer, plain, resolve_command_name
from .terminal_modals import (
    ConfirmModal,
    ContactForm,
    CreateForm,
    DebateForm,
    DebateResumeForm,
    HelpModal,
    HostPicker,
    ModelPicker,
    SessionPicker,
    effort_label,
    probe_terminal_host,
)
from .terminal_widgets import (
    CLI_VIAS,
)

if TYPE_CHECKING:
    from .terminal import AnYTerminal


@on(Button.Pressed, "#back-projects")
def action_show_projects(self: "AnYTerminal"):
    previous = self.room
    self.select_room(None)
    rooms = self.query_one("#rooms", OptionList)
    if previous and any(row["id"] == previous for row in self.rooms):
        with suppress(Exception):
            rooms.highlighted = rooms.get_option_index(previous)
    self.focus_main()
    if self.pending_result:
        result, self.pending_result = self.pending_result, None
        self.show_result(*result)


def action_switch_to_rooms(self: "AnYTerminal"):
    if self.room is None:
        return
    prompt = self.composer.prompt
    if self.focused is prompt and (bool(getattr(prompt, "text", "")) or self.composer.menu.display):
        return
    self.action_show_projects()


def action_switch_to_chat(self: "AnYTerminal"):
    if self.room is not None:
        return
    widget = self.query_one("#rooms", OptionList)
    option = widget.highlighted_option
    target = option.id if option and option.id else None
    if not target:
        active_ids = [row["id"] for row in self.rooms if not row.get("archived")]
        if self.last_room in active_ids:
            target = self.last_room
        elif active_ids:
            target = active_ids[0]
    if target:
        self.open_room(target)
        self.action_compose_message()


@on(Button.Pressed, "#show-members, #hide-members")
def action_toggle_details(self: "AnYTerminal"):
    if self.room is not None:
        self.set_details(not self.show_details)


def action_board_tab(self: "AnYTerminal"):
    if self.composer.menu.display and not (self.show_details and self.query_one("#layout").has_class("narrow")):
        self.composer.prompt.focus()
        self.composer.accept_completion(execute=False)
    else:
        self.action_toggle_details()


def set_details(self: "AnYTerminal", visible):
    self.show_details = visible
    self.query_one("#layout").set_class(visible, "expanded")
    self.focus_main()
    if visible and self.state:
        self.call_after_refresh(self._refresh_details_layout)
    elif not visible:
        self.call_after_refresh(self._sync_transcript_width)


def _details_wrap_width(self: "AnYTerminal") -> int:
    width = 0
    with suppress(Exception):
        details_widget = self.query_one("#details", Static)
        region_w = getattr(details_widget.content_region, "width", 0) or 0
        if region_w > 0:
            width = region_w
    if width <= 0:
        total = max(40, getattr(self.size, "width", 100) or 100)
        if self.show_details and total < 110:
            width = total - 4
        else:
            width = min(54, int(total * 0.38)) - 5
    return max(20, width - 1)


def _refresh_details_layout(self: "AnYTerminal"):
    if self.show_details and self.state:
        self.render_state(self.state)
    self.call_after_refresh(self._sync_transcript_width)


def focus_main(self: "AnYTerminal"):
    if self.room is None:
        self.query_one("#rooms").focus()
    elif self.show_details and self.query_one("#layout").has_class("narrow"):
        self.query_one("#board-scroll").focus()
    else:
        self.query_one("#message").focus()


def action_compose_message(self: "AnYTerminal"):
    if self.room is not None and self.show_details and self.query_one("#layout").has_class("narrow"):
        self.set_details(False)
    else:
        self.focus_main()


def action_help(self: "AnYTerminal"):
    self.push_screen(HelpModal(home=self.room is None))


def action_find_in_room(self: "AnYTerminal"):
    if self.room is None:
        self.start_home_search()
        return
    self.action_compose_message()
    self.composer.set_text("/find ")
    self.composer.prompt.focus()


def action_scroll_transcript_up(self: "AnYTerminal"):
    if self.room is not None and self.screen is self.default_screen:
        self.query_one("#board-scroll" if self.show_details else "#transcript").scroll_page_up(animate=False)


def action_scroll_transcript_down(self: "AnYTerminal"):
    if self.room is not None and self.screen is self.default_screen:
        self.query_one("#board-scroll" if self.show_details else "#transcript").scroll_page_down(animate=False)


def action_home_archive(self: "AnYTerminal"):
    if self.room is not None or self.screen is not self.default_screen:
        return
    opt = self.query_one("#rooms", OptionList).highlighted_option
    if opt and opt.id:
        title = next((r["title"] for r in self.rooms if r["id"] == opt.id), opt.id)
        self._confirm_archive(opt.id, title)


def action_home_delete(self: "AnYTerminal"):
    if self.room is not None or self.screen is not self.default_screen:
        return
    opt = self.query_one("#rooms", OptionList).highlighted_option
    if opt and opt.id:
        title = next((r["title"] for r in self.rooms if r["id"] == opt.id), opt.id)
        self._confirm_delete_room(opt.id, title)


def _pending_approvals(self: "AnYTerminal"):
    pending = []
    for member in self.state.get("participants", []):
        approval = (self.state.get("ais") or {}).get(member, {}).get("approval")
        if isinstance(approval, dict) and approval.get("id"):
            pending.append((member, approval))
    return pending


def _resolve_approval_target(self: "AnYTerminal", argument, command):
    pending = self._pending_approvals()
    if not pending:
        raise CliError(tr("当前没有等待确认的操作。", "No pending actions awaiting approval."))
    target = argument.strip().lstrip("@")
    if not target:
        if len(pending) == 1:
            return pending[0]
        names_zh = "、".join(member for member, _ in pending)
        names_en = ", ".join(member for member, _ in pending)
        raise CliError(
            tr(
                f"有多个成员等待确认（{names_zh}），请指定：/{command} 成员ID",
                f"Multiple members awaiting approval ({names_en}). Specify: /{command} <member_id>",
            )
        )
    for member, approval in pending:
        if member.casefold() == target.casefold():
            return member, approval
    names_zh = "、".join(member for member, _ in pending)
    names_en = ", ".join(member for member, _ in pending)
    raise CliError(
        tr(
            f"{target} 当前没有等待确认的操作（等待中：{names_zh}）。",
            f"{target} has no pending approval (waiting: {names_en}).",
        )
    )


def _trigger_approval_shortcut(self: "AnYTerminal", decision):
    if self.room is None or self.sending:
        return
    command = "approve" if decision == "allow" else "reject"
    try:
        _, approval = self._resolve_approval_target("", command)
    except CliError as error:
        self.notify(str(error), severity="warning")
        return
    self.submit(room_path(self.room, "turn/approval"), {"id": approval["id"], "decision": decision})


def action_approve_pending(self: "AnYTerminal"):
    self._trigger_approval_shortcut("allow")


def action_reject_pending(self: "AnYTerminal"):
    self._trigger_approval_shortcut("deny")


@on(Button.Pressed, "#terminal-account")
def action_account(self: "AnYTerminal"):
    self.open_account()


def open_account(self: "AnYTerminal", *, logout=False):
    if isinstance(self.screen, AccountScreen):
        return
    self.push_screen(AccountScreen(self.client, self.account_changed, logout=logout), self.account_changed)


def account_changed(self: "AnYTerminal", _result=None) -> None:
    self.refresh_account()


@work(exclusive=True, group="account-status")
async def refresh_account(self: "AnYTerminal"):
    caps = {}
    try:
        state, caps = await account_state(self.client)
    except CliError:
        state = "unavailable"
    if not self.is_running or not self.screen_stack:
        return
    try:
        button = self.screen_stack[0].query_one("#terminal-account", Button)
    except NoMatches:
        return
    button.label = account_label(state, caps) + " F4"


def action_resume(self: "AnYTerminal"):
    self.push_screen(SessionPicker(self.rooms, self.projects, self.room), self.resume_room)


def resume_room(self: "AnYTerminal", room):
    if room is not None:
        self.open_room(room)
    self.action_compose_message()


def action_interrupt(self: "AnYTerminal"):
    if self.show_details:
        self.set_details(False)
        return
    now = time.monotonic()
    if now > self._esc_stop_until:
        self._esc_stop_until = now + 2.5
        self.notify(
            tr("再按一次 Esc 停止回复", "Press Esc again to stop"),
            severity="warning",
            timeout=3,
        )
        return
    self._esc_stop_until = 0.0
    self.submit(room_path(self.room, "stop"), {})


@on(Button.Pressed, "#home-new")
def action_new_room(self: "AnYTerminal"):
    if self.sending:
        return
    option = self.query_one("#rooms", OptionList).highlighted_option
    current = self.room if self.room is not None else option.id if option else None
    project = next((r["project"] for r in self.rooms if r["id"] == current), "")
    self.open_room_form(project)


@on(Button.Pressed, "#home-project")
def action_new_project(self: "AnYTerminal"):
    if not self.sending:
        self.push_screen(CreateForm([], "", create_project=True), self.create_project)


def open_room_form(self: "AnYTerminal", project):
    contacts = self.state.get("agents") or []
    pending = self._send_attempts.get("/api/rooms/new")
    self.push_screen(CreateForm(self.projects, project, contacts=contacts, initial=pending[0] if pending else None), self.create_room)


def create_room(self: "AnYTerminal", data):
    if data is not None:
        self.submit("/api/rooms/new", data, created=True)


def create_project(self: "AnYTerminal", data):
    if data is not None:
        self.submit("/api/projects/new", data, project_created=True)


def complete_argument(self: "AnYTerminal", command, argument):
    labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
    participants = {pid: labels.get(pid, pid) for pid in self.state.get("participants", [])}
    if command == "@":
        prefix = argument.casefold()
        return [(pid, label) for pid, label in participants.items() if pid.casefold() != prefix
                and (pid.casefold().startswith(prefix) or label.casefold().startswith(prefix))]
    args = argument.split()
    if not args or argument.endswith(" "):
        args.append("")
    index = len(args) - 1
    choices, suffix = self.argument_values(command, args, index, participants)
    prefix = args[-1].casefold()
    return [Completion(value, hint, " ".join(("/" + command, *args[:-1], value)) + suffix)
            for value, hint in choices.items() if value.casefold() != prefix and value.casefold().startswith(prefix)]


def argument_values(self: "AnYTerminal", command, args, index, participants):
    if command == "model":
        # /model 使用交互式选择器（成员→模型→思考强度），不再走行内补全；
        # 否则补全菜单会吃掉 Enter，选择器永远打不开。完整参数仍可直接执行。
        return {}, " "
    if command == "connect" and index == 0:
        return self.discovered, " "
    if command == "connect" and index == 1:
        return {"cli": tr("原生命令行", "Native CLI"), "acp": "Agent Client Protocol"}, ""
    if index == 0:
        if command == "semantic":
            return {
                "status": tr("查看分工和对比结果", "View owners & comparison stats"),
                "off": tr("关闭并清空分工", "Turn off and clear owners"),
                "shadow": tr("仅对比已发消息", "Compare sent messages only"),
                "suggest": tr("发送前可查看建议", "Suggest before sending"),
            }, " "
        if command == "settings":
            return {
                "list": tr("查看所有设置", "List all settings"),
                "get": tr("查看字段", "Get a setting"),
                "set": tr("修改字段", "Update a setting"),
            }, " "
        if command == "lang":
            return {
                "auto": tr("自动跟随系统语言", "Follow system locale"),
                "zh-CN": tr("简体中文", "Simplified Chinese"),
                "en": "English",
            }, ""
        if command == "board":
            return {"settings": tr("设置看板显示内容", "Configure visible board sections")}, ""
        if command == "mode":
            return {"discuss": tr("讨论模式", "Discussion mode"), "work": tr("干活模式", "Work mode")}, ""
        if command == "device":
            return {
                "pending": tr("查看待审批设备登录请求", "View pending device login requests"),
                "approve": tr("输入 6 位码批准登录", "Approve login with 6-digit code"),
                "reject": tr("拒绝待审批请求", "Reject a pending request"),
            }, " "
        if command == "update":
            return {
                "check": tr("检查 CLI 新版本", "Check for CLI updates"),
                "install": tr("下载并安装 CLI 新版本", "Download and install CLI update"),
            }, ""
        if command == "invite":
            return {row["id"]: row["label"] for row in self.state.get("agents", [])
                    if row["enabled"] and row["id"] not in participants}, ""
        if command in ("handoff", "return", "stop", "compact", "skills", "retry", "kick", "perm", "session-reset", "endpoint"):
            return participants, ""
        if command == "theme":
            return {
                "cozy": tr("暖糖轻盈（默认）", "Warm Sugar (default)"),
                "light": tr("奶油浅色", "Cream Light"),
                "sky": tr("晴空马卡龙", "Sky Macaron"),
                "clay": tr("陶土暖阳", "Terracotta Sun"),
                "midnight": tr("经典暗夜", "Classic Midnight"),
                "ansi": tr("终端原生 ANSI（Linux 安全）", "Native Terminal ANSI (Linux-safe)"),
            }, ""
        if command == "appearance":
            return {
                "reset": tr("恢复默认外观", "Reset appearance to defaults"),
                "transparent": tr("切换透明背景（on / off / full）", "Toggle transparent background (on / off / full)"),
                "border": tr("切换边框风格（round / solid / double / heavy / none）", "Switch border style (round / solid / double / heavy / none)"),
                "accent": tr("设置主强调色（peach / mint / sky / #RRGGBB）", "Set accent color (peach / mint / sky / #RRGGBB)"),
            }, " "
        if command in ("approve", "reject"):
            return {member: approval.get("title", tr("等待确认", "Pending approval")) for member, approval in self._pending_approvals()}, ""
        if command in ("done", "undone", "board-del"):
            if command == "done":
                return {str(row["id"]): row["text"] for row in self.state.get("board", [])
                        if row["kind"] == "todo" and not row["done"]}, ""
            if command == "undone":
                return {str(row["id"]): row["text"] for row in self.state.get("board", [])
                        if row["kind"] == "todo" and row["done"]}, ""
            return {str(row["id"]): row["text"] for row in self.state.get("board", [])}, ""
    return {}, ""


@on(Composer.Submitted)
def send_message(self: "AnYTerminal", event):
    value = event.text.strip()
    if not value or self.sending or self.switching_host:
        return
    command, argument = "", ""
    if value.startswith("//"):
        value = value[1:]
    elif value.startswith("/"):
        parts = value[1:].split(maxsplit=1)
        command = resolve_command_name(parts[0]) if parts else ""
        argument = parts[1] if len(parts) == 2 else ""
        if command not in COMMANDS:
            self.notify(
                tr("未知命令（/ 查看命令，// 发送原文）", "Unknown command (/ for commands, // for literal text)"),
                severity="warning",
            )
            return
    if not command:
        value = value.strip()
        if not value:
            return
    local = {"help": self.action_help, "new": self.action_new_room, "resume": self.action_resume,
             "status": self.show_status, "quit": self.exit,
             "project": self.action_new_project}
    if command in local:
        self.composer.set_text("")
        local[command]()
        return
    if command == "agents":
        self.composer.set_text("")
        self.submit("/api/agents", None, draft=event.text)
        return
    if command == "contacts":
        from .terminal_device_center import ExternalAgentWizardModal
        self.composer.set_text("")
        self.push_screen(ExternalAgentWizardModal(self.client, room_id=self.room or "", prefill=argument.strip()))
        return
    if command == "friends":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg or arg.lower() in ("list", "列表"):
            from .terminal_pickers import FriendsModal
            self.push_screen(FriendsModal(self.client, room_id=self.room or ""))
        else:
            self._run_friends_command(arg)
        return
    if command == "approvals":
        from .terminal_pickers import ShareApprovalsModal
        self.composer.set_text("")
        self.push_screen(ShareApprovalsModal(self.client, initial_tab="approvals"))
        return
    if command == "share-agent":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            from .terminal_pickers import ShareApprovalsModal
            self.push_screen(ShareApprovalsModal(self.client, initial_tab="issued"))
        else:
            self._run_share_agent_command(arg)
        return
    if command == "contact-add":
        def add_contact(selection):
            if selection:
                kind, name = selection
                self.submit("/api/agents/add", {"spec": external_contact(name, kind)}, draft=event.text)

        parts = argument.split(maxsplit=1)
        kind = parts[0] if parts and parts[0] in ("agent", "user") else ""
        if kind and len(parts) == 2:
            add_contact(parts)
        else:
            self.composer.set_text("")
            self.push_screen(ContactForm(kind, "" if kind else argument), add_contact)
        return
    if command == "scan":
        self.composer.set_text("")
        self.submit("/api/discovery/scan", {}, draft=event.text)
        return
    if command in ("account", "login", "logout"):
        self.composer.set_text("")
        self.open_account(logout=command == "logout")
        return
    if command == "join" or (command == "connect" and argument.startswith(("http://", "https://"))):
        self.composer.set_text("")
        self.action_hosts(link=argument.strip(), focus_link=True)
        return
    if command == "connect":
        parts = argument.split()
        if not parts:
            self.composer.set_text("")
            self.submit("/api/discovery/scan", {}, draft=event.text)
            return
        trust_flag = "--trust" in parts[2:]
        clean_parts = [p for p in parts if p != "--trust"]
        if len(clean_parts) != 2 or clean_parts[1] not in ("cli", "acp", "mcp", "bridge"):
            self.notify(
                tr(
                    "用法 /connect ID cli|acp|mcp|bridge [--trust]，或直接输入 /connect 弹窗选择。",
                    "Usage: /connect <id> cli|acp|mcp|bridge [--trust], or run /connect to pick interactively.",
                ),
                severity="warning",
            )
            return
        payload: dict[str, Any] = {"id": clean_parts[0], "via": clean_parts[1]}
        if trust_flag:
            payload["trust"] = True
        self.submit("/api/discovery/connect", payload, draft=event.text)
        return
    if command == "hosts":
        self.composer.set_text("")
        if argument:
            self._switch_host(argument.strip())
        else:
            self.action_hosts()
        return
    if command == "settings":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            from .terminal_settings import SettingsCenterModal
            self.push_screen(SettingsCenterModal(self.client, initial_tab="app"))
        else:
            self._run_host_command(command, arg)
        return
    if command == "lang":
        from . import i18n
        from .terminal_settings import LanguagePicker, _format_ui_lang_pref
        self.composer.set_text("")
        arg = argument.strip()

        def _apply_lang(choice: str | None):
            if not choice:
                self.focus_main()
                return
            i18n.save_lang_pref(choice)
            self.refresh_locale()
            self.notify(tr(
                f"界面语言已切换：{_format_ui_lang_pref(i18n.get_lang_pref())}（当前生效：{i18n.get_lang()}）",
                f"UI language switched to: {_format_ui_lang_pref(i18n.get_lang_pref())} (active: {i18n.get_lang()})",
            ), markup=False)
            self.focus_main()

        if not arg:
            self.push_screen(LanguagePicker(), _apply_lang)
        else:
            norm = i18n._normalize_pref(arg)
            if norm not in ("auto", "zh-CN", "en"):
                self.notify(tr("用法 /lang [auto|zh-CN|en]", "Usage: /lang [auto|zh-CN|en]"), severity="warning")
                return
            _apply_lang(norm)
        return
    if command == "device":
        self.composer.set_text("")
        self._run_device_command(argument.strip())
        return
    if command == "rooms":
        self.composer.set_text("")
        self.select_room(None)
        self.focus_main()
        self.action_refresh_directory()
        return
    if command == "refresh":
        self.composer.set_text("")
        self.action_refresh_directory()
        return
    if command == "workspace":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            from .terminal_settings import SettingsCenterModal
            self.push_screen(SettingsCenterModal(self.client, initial_tab="workspace"))
        else:
            self._run_workspace_command(arg)
        return
    if command == "more":
        self.composer.set_text("")
        if self.remote_host and self.room:
            self._load_more_remote_messages()
        else:
            self.notify(tr("当前为本机会话，已加载全部消息。", "This is a local room; all messages are already loaded."), severity="information")
        return
    if command == "network":
        self.composer.set_text("")
        mode = argument.strip()
        if not mode:
            from .terminal_settings import SettingsCenterModal
            self.push_screen(SettingsCenterModal(self.client, initial_tab="network"))
        elif mode in ("local_only", "direct", "cloud_relay"):
            def change_network(ok):
                if ok:
                    self._run_network_command(mode)
            self.push_screen(ConfirmModal(tr("切换网络访问", "Switch Network Access"), f"{target_label(self.client)} → {mode}",
                                         default_cancel=True), change_network)
        else:
            self.notify(tr("用法 /network [local_only|direct|cloud_relay]", "Usage: /network [local_only|direct|cloud_relay]"), severity="warning")
        return
    if command == "update":
        sub = argument.strip().lower()
        if sub not in ("", "check", "install"):
            self.notify(tr("用法 /update、/update check 或 /update install", "Usage: /update, /update check, or /update install"), severity="warning")
            return
        if self.updating_cli:
            self.notify(tr("正在检查或更新 CLI，请稍候…", "Already checking or updating CLI, please wait…"), severity="warning")
            return
        self.composer.set_text("")
        self.run_cli_update(install=(sub == "install"))
        return
    if command in ("theme", "appearance"):
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            from .terminal_settings import SettingsCenterModal
            self.push_screen(SettingsCenterModal(self.client, initial_tab="theme"))
        elif command == "theme":
            self._switch_theme(arg.lower())
        else:
            self._configure_appearance(arg)
        return
    if command == "trash":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            from .terminal_pickers import TrashModal
            def _after_trash(changed):
                if changed:
                    self.refresh_backend()
            self.push_screen(TrashModal(self.client), _after_trash)
        else:
            self._run_trash(arg)
        return
    if not self.room:
        self.notify(tr("请先选择或创建会话。", "Please select or create a room first."), severity="warning")
        return
    if self.remote_host is not None:
        if command:
            self.notify(
                tr("远程会话仅支持浏览与发言", "Remote rooms only support reading and posting"),
                severity="warning",
            )
            return
        if self.remote_host.get("sharing_mode") == "view_only":
            self.notify(tr("这台远程主机当前设为「仅查看」，无法发言。", "This remote host is set to Read-Only; posting is disabled."), severity="warning")
            return
        self._send_remote_workspace_message(value)
        return
    if command == "board":
        if argument not in ("", "settings"):
            self.notify(tr("用法 /board 或 /board settings", "Usage: /board or /board settings"), severity="warning")
            return
        self.composer.set_text("")
        if argument:
            self.action_board_settings()
        else:
            self.action_toggle_details()
        return
    if command == "share":
        self.submit("/api/invites", {"room": self.room, "base": argument}, draft=event.text)
        return
    if command in ("debate", "debate-continue"):
        self.open_debate(argument, resume=command == "debate-continue")
        return
    if command == "debate-accept":
        self.open_debate_proposal()
        return
    if command == "debate-dismiss":
        self.dismiss_debate_proposal()
        return
    if command == "debate-resume":
        self.open_debate_resume()
        return
    if command == "continue-room":
        self.continue_current_room(argument.strip())
        return
    if command == "import-session":
        self.import_native_session_cmd(argument.strip())
        return
    if command == "skills":
        self.composer.set_text("")
        self.show_skills(argument.strip().lstrip("@"))
        return
    if command == "find":
        self.composer.set_text("")
        self._run_find(argument.strip())
        return
    if command == "copy":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            seen_copy: set[int] = set()
            ai_msgs = []
            for r in reversed(self._transcript_records):
                if r and not r.get("recalled") and r.get("speaker") not in ("你", "系统") and r.get("text") and r.get("id") is not None:
                    mid = int(r["id"])
                    if mid not in seen_copy:
                        seen_copy.add(mid)
                        ai_msgs.append(r)
            if len(ai_msgs) > 1:
                from .terminal_pickers import ChoicePickerModal
                opts = [(str(r["id"]), f"#{r['id']} [{r.get('speaker') or 'AI'}]", plain(r.get("text") or "").replace("\n", " ")[:48]) for r in ai_msgs[:20]]
                self.push_screen(
                    ChoicePickerModal(tr("选择要复制的消息", "Select Message to Copy"), opts),
                    lambda mid: self._run_copy(mid) if mid else None,
                )
                return
        self._run_copy(arg)
        return
    if command == "reply":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            seen_reply: set[int] = set()
            msgs = []
            for r in reversed(self._transcript_records):
                if r and not r.get("recalled") and r.get("id") is not None:
                    mid = int(r["id"])
                    if mid not in seen_reply:
                        seen_reply.add(mid)
                        msgs.append(r)
            if len(msgs) > 1:
                from .terminal_pickers import ChoicePickerModal
                opts = []
                if self._pending_reply is not None:
                    opts.append((
                        "clear",
                        tr("取消当前引用", "Clear current quote"),
                        tr(f"当前引用 #{self._pending_reply}", f"Currently quoting #{self._pending_reply}"),
                    ))
                opts.extend((str(r["id"]), f"#{r['id']} [{r.get('speaker') or ''}]", plain(r.get("text") or "").replace("\n", " ")[:48]) for r in msgs[:20])
                self.push_screen(
                    ChoicePickerModal(tr("选择要引用的消息", "Select Message to Quote"), opts),
                    lambda mid: self._set_reply(mid) if mid else None,
                )
                return
        self._set_reply(arg)
        return
    if command == "attach":
        self.composer.set_text("")
        self._run_attach(argument.strip())
        return
    if command == "session-reset":
        target = argument.strip().lstrip("@")
        participants = list(self.state.get("participants") or [])
        if not target:
            self.composer.set_text("")
            if not participants:
                self.notify(tr("当前会话暂无成员。", "No members in this room."), severity="warning")
                return
            labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
            from .terminal_pickers import ChoicePickerModal
            self.push_screen(
                ChoicePickerModal(
                    tr("选择要重置底层会话的成员", "Select Member for Session Reset"),
                    [(pid, f"@{pid}", labels.get(pid, "")) for pid in participants],
                ),
                lambda picked: self._confirm_session_reset(picked, draft="") if picked else None,
            )
            return
        if target not in participants:
            self.notify(tr("用法 /session-reset 成员ID", "Usage: /session-reset <member_id>"), severity="warning")
            return
        self._confirm_session_reset(target, draft=event.text)
        return
    if command == "endpoint":
        parts = argument.split()
        participants = list(self.state.get("participants") or [])
        labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
        if not parts or (len(parts) == 1 and parts[0].lstrip("@") in participants):
            self.composer.set_text("")
            if not participants:
                self.notify(tr("当前会话暂无成员。", "No members in this room."), severity="warning")
                return
            from .terminal_pickers import ChoicePickerModal
            room_now = self.room

            def _pick_ep(member_id: str | None) -> None:
                if not member_id or self.room != room_now:
                    return
                cur_ep = str(((self.state.get("execution") or {}).get(member_id) or {}).get("endpoint") or "cli")
                cur_ver = int(((self.state.get("execution") or {}).get(member_id) or {}).get("version") or 0)
                def _apply_ep(ep: str | None) -> None:
                    if ep:
                        self.submit(room_path(room_now, "execution"), {"ai": member_id, "endpoint": ep, "version": cur_ver})
                self.push_screen(
                    ChoicePickerModal(
                        tr(f"切换 @{member_id} 执行端（当前：{cur_ep}）", f"Switch Execution Endpoint for @{member_id} (current: {cur_ep})"),
                        [
                            ("cli", tr("终端执行 (cli)", "Terminal (cli)"), tr("在本机 CLI 后台执行", "Run via local CLI backend")),
                            ("desktop", tr("桌面执行 (desktop)", "Desktop (desktop)"), tr("由桌面客户端执行", "Run via desktop app")),
                        ],
                        initial_id=cur_ep,
                    ),
                    _apply_ep,
                )

            if len(parts) == 1:
                _pick_ep(parts[0].lstrip("@"))
            else:
                self.push_screen(
                    ChoicePickerModal(
                        tr("选择要切换执行端的成员", "Select Member to Switch Endpoint"),
                        [(pid, f"@{pid}", labels.get(pid, "")) for pid in participants],
                    ),
                    _pick_ep,
                )
            return
        if len(parts) != 2 or parts[1].lower() not in ("cli", "desktop"):
            self.notify(tr("用法 /endpoint 成员ID cli|desktop", "Usage: /endpoint <member_id> cli|desktop"), severity="warning")
            return
        target = parts[0].lstrip("@")
        cur_ver = int(((self.state.get("execution") or {}).get(target) or {}).get("version") or 0)
        self.submit(room_path(self.room, "execution"),
                    {"ai": target, "endpoint": parts[1].lower(), "version": cur_ver}, draft=event.text)
        return
    if command == "diff":
        self.composer.set_text("")
        arg = argument.strip()
        if not arg:
            undone = set(self.state.get("steps_undone") or [])
            steps = [s for s in (self.state.get("steps") or []) if s.get("seq") not in undone]
            if len(steps) > 1:
                from .terminal_pickers import ChoicePickerModal
                opts = [
                    (
                        str(s["seq"]),
                        tr(f"第 #{s['seq']} 步 ({s.get('ai') or 'AI'})", f"Step #{s['seq']} ({s.get('ai') or 'AI'})"),
                        tr(f"{len(s.get('files') or [])} 个文件", f"{len(s.get('files') or [])} file(s)"),
                    )
                    for s in reversed(steps[-20:])
                ]
                def _on_diff_seq(seq: str | None) -> None:
                    if seq:
                        self._run_diff(seq)
                self.push_screen(ChoicePickerModal(tr("选择要查看差异的步骤", "Select Step to View Diff"), opts), _on_diff_seq)
                return
        self._run_diff(arg)
        return
    if command == "claim":
        self._run_claim(argument.strip(), draft=event.text)
        return
    if command == "unclaim":
        self._run_unclaim(argument.strip(), draft=event.text)
        return
    if command == "archive":
        self._confirm_archive(self.room, self.state.get("title") or self.room, draft=event.text)
        return
    if command == "delete":
        self._confirm_delete_room(self.room, self.state.get("title") or self.room, draft=event.text)
        return
    if command == "kick":
        target = argument.strip().lstrip("@")
        participants = list(self.state.get("participants") or [])
        if not target:
            self.composer.set_text("")
            if not participants:
                self.notify(tr("当前会话暂无成员。", "No members in this room."), severity="warning")
                return
            labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
            from .terminal_pickers import ChoicePickerModal
            self.push_screen(
                ChoicePickerModal(
                    tr("选择要移出当前会话的成员", "Select Member to Remove from Room"),
                    [(pid, f"@{pid}", labels.get(pid, "")) for pid in participants],
                ),
                lambda picked: self._confirm_kick(picked, draft="") if picked else None,
            )
            return
        if target not in participants:
            self.notify(tr("用法 /kick 成员ID（成员需在当前会话中）。", "Usage: /kick <member_id> (must be in the current room)."), severity="warning")
            return
        self._confirm_kick(target, draft=event.text)
        return
    if command == "perm" and len(argument.split()) <= 1:
        self.composer.set_text("")
        participants = list(self.state.get("participants") or [])
        if not participants:
            self.write(tr("当前会话暂无成员。", "No members in this room."), MUTED_TEXT)
            return
        from .terminal_pickers import PermissionsModal
        room_now = self.room
        def _after_perm(_res=None) -> None:
            self.refresh_backend()
        self.push_screen(
            PermissionsModal(
                self.client,
                room_now,
                participants,
                self.state.get("permissions") or {},
                initial_member=argument.strip().lstrip("@"),
                agents_meta=list(self.state.get("agents") or []),
                driver_caps=dict(self.state.get("driver_capabilities") or {}),
            ),
            _after_perm,
        )
        return
    if command in ("done", "undone", "board-del") and not argument.strip():
        self.composer.set_text("")
        from .terminal_pickers import BoardTodoModal
        bmode = "del" if command == "board-del" else command
        def _after_board(_res=None) -> None:
            self.refresh_backend()
        self.push_screen(
            BoardTodoModal(self.client, self.room, self.state.get("board") or [], mode=bmode),
            _after_board,
        )
        return
    if command == "invite" and not argument.strip():
        self.composer.set_text("")
        participants_set = set(self.state.get("participants") or [])
        candidates = [a for a in self.state.get("agents", []) if a.get("enabled") and a.get("id") not in participants_set]
        if not candidates:
            self.notify(
                tr(
                    "没有可邀请的已启用联系人。可用 /scan 接入本机工具或 /contact-add 添加。",
                    "No enabled contacts available to invite. Use /scan to connect local tools or /contact-add to add one.",
                ),
                severity="warning",
            )
            return
        from .terminal_pickers import ChoicePickerModal
        room_now = self.room
        def _do_invite(cid: str | None):
            if not cid or self.room != room_now:
                return
            contact = next((a for a in candidates if a["id"] == cid), None)
            if contact:
                perms = {"read": True, "post": True, "trigger": True, **contact.get("default_permissions", {})}
                self.submit(room_path(room_now, "invite"), {"contact": cid, "permissions": perms})
        self.push_screen(
            ChoicePickerModal(
                tr("邀请联系人加入当前会话", "Invite Contact to Current Room"),
                [(a["id"], plain(a.get("label") or a["id"]), a["id"]) for a in candidates],
            ),
            _do_invite,
        )
        return
    if command in ("handoff", "return") and not argument.strip():
        self.composer.set_text("")
        participants = list(self.state.get("participants") or [])
        if command == "return":
            handed = [pid for pid in participants if (self.state.get("ais") or {}).get(pid, {}).get("handed_off")]
            pool = handed or participants
        else:
            pool = participants
        if not pool:
            self.notify(tr("当前会话暂无可选成员。", "No selectable members in this room."), severity="warning")
            return
        labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
        from .terminal_pickers import ChoicePickerModal
        room_now = self.room
        title = (
            tr("选择要交给原生终端的成员", "Select Member to Hand Off to Native Terminal")
            if command == "handoff"
            else tr("选择要从原生终端收回的成员", "Select Member to Return from Native Terminal")
        )
        def _do_handoff(picked: str | None) -> None:
            if picked:
                self.submit(room_path(room_now, "handoff"), {"ai": picked, "on": command == "handoff"}, handoff=(picked if command == "handoff" else None))
        self.push_screen(
            ChoicePickerModal(title, [(pid, f"@{pid}", labels.get(pid, "")) for pid in pool]),
            _do_handoff,
        )
        return
    if command == "rename" and not argument.strip():
        self.composer.set_text("")
        from .terminal_settings import TextPromptModal
        room_now = self.room
        def _do_rename(new_title: str | None) -> None:
            if new_title:
                self.submit(room_path(room_now, "rename"), {"title": new_title})
        self.push_screen(
            TextPromptModal(
                tr("重命名当前会话", "Rename Current Room"),
                initial=str(self.state.get("title") or ""),
                placeholder=tr("输入新会话名称", "Enter new room title"),
            ),
            _do_rename,
        )
        return
    if command == "to" and not argument.strip():
        self.composer.set_text("")
        participants = list(self.state.get("participants") or [])
        if not participants:
            self.notify(tr("当前会话暂无成员。", "No members in this room."), severity="warning")
            return
        labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
        from .terminal_pickers import MultiSelectPickerModal
        from .terminal_settings import TextPromptModal
        room_now = self.room
        def _picked_targets(targets: list[str] | None) -> None:
            if not targets or self.room != room_now:
                return
            def _do_send_to(msg: str | None) -> None:
                if msg:
                    self.submit(room_path(room_now, "dispatch/send"), {"text": msg, "targets": targets}, clear_pending_send=True)
            self.push_screen(
                TextPromptModal(
                    tr(f"定向发送给 {', '.join('@' + t for t in targets)}", f"Send to {', '.join('@' + t for t in targets)}"),
                    placeholder=tr("输入消息内容", "Enter message"),
                    confirm_label=tr("发送", "Send"),
                ),
                _do_send_to,
            )
        self.push_screen(
            MultiSelectPickerModal(
                tr("选择要唤醒的成员 (/to)", "Select Members to Trigger (/to)"),
                [(pid, f"@{pid}  {labels.get(pid, '')}".strip(), False) for pid in participants],
                allow_empty=False,
            ),
            _picked_targets,
        )
        return
    if command == "routing" and not argument.strip():
        self.composer.set_text("")
        participants = list(self.state.get("participants") or [])
        labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
        from .terminal_pickers import RoutingModal
        room_now = self.room
        def _do_routing(cfg: dict[str, Any] | None) -> None:
            if cfg:
                self.submit(room_path(room_now, "dispatch/settings"), cfg)
        self.push_screen(
            RoutingModal(participants, labels, self.state.get("dispatch") or {}),
            _do_routing,
        )
        return
    if command == "semantic" and not argument.strip():
        self.composer.set_text("")
        participants = list(self.state.get("participants") or [])
        labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
        from .terminal_pickers import SemanticModal
        self.push_screen(SemanticModal(self.client, self.room, participants, labels))
        return
    if command == "branch" and not argument.strip():
        self.composer.set_text("")
        from .terminal_pickers import BranchModal
        room_now = self.room
        def _after_branch(st):
            if isinstance(st, dict) and self.room == room_now:
                self.state["task_branches"] = st
        self.push_screen(BranchModal(self.client, room_now, self.state.get("task_branches") or {}), _after_branch)
        return
    if command == "check" and not argument.strip():
        self.composer.set_text("")
        from .terminal_pickers import CheckModal
        active_branch = str((self.state.get("task_branches") or {}).get("active") or "")
        self.push_screen(CheckModal(self.client, self.room, active_branch))
        return
    if command in ("approve", "reject") and not argument.strip():
        pending = self._pending_approvals()
        if len(pending) > 1:
            self.composer.set_text("")
            from .terminal_pickers import ChoicePickerModal
            room_now = self.room
            dec = "allow" if command == "approve" else "deny"
            opts = [(str(ap["id"]), f"@{m}", plain(ap.get("title") or tr("等待确认", "Pending approval"))) for m, ap in pending]
            def _do_approval(aid: str | None) -> None:
                if aid:
                    self.submit(room_path(room_now, "turn/approval"), {"id": aid, "decision": dec})
            self.push_screen(
                ChoicePickerModal(
                    tr("批准待确认操作", "Approve Pending Action") if dec == "allow" else tr("拒绝待确认操作", "Reject Pending Action"),
                    opts,
                ),
                _do_approval,
            )
            return
    if command == "compact" and not argument.strip():
        participants = list(self.state.get("participants") or [])
        if len(participants) > 1:
            self.composer.set_text("")
            labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
            from .terminal_pickers import ChoicePickerModal
            room_now = self.room
            opts = [
                ("__all__", tr("全部成员", "All members"), tr("压缩本房间所有成员上下文", "Compact context for all members in this room"))
            ] + [(pid, f"@{pid}", labels.get(pid, "")) for pid in participants]
            def _do_compact(picked: str | None) -> None:
                if picked:
                    self.submit(room_path(room_now, "compact"), {"ai": "" if picked == "__all__" else picked})
            self.push_screen(
                ChoicePickerModal(tr("选择要压缩上下文的成员", "Select Member to Compact Context"), opts),
                _do_compact,
            )
            return
    if command == "retry" and not argument.strip():
        ais = self.state.get("ais") or {}
        failed = [(pid, info["failure"]) for pid, info in ais.items() if isinstance((info or {}).get("failure"), int)]
        if len(failed) > 1:
            self.composer.set_text("")
            from .terminal_pickers import ChoicePickerModal
            room_now = self.room
            opts = [(str(fid), f"@{pid}", tr(f"失败消息 #{fid}", f"Failed message #{fid}")) for pid, fid in failed]
            def _do_retry(fid: str | None) -> None:
                if fid:
                    self.submit(room_path(room_now, "turn/retry"), {"id": int(fid)})
            self.push_screen(
                ChoicePickerModal(tr("选择要重试的失败任务", "Select Failed Turn to Retry"), opts),
                _do_retry,
            )
            return
    if command == "relay" and not argument.strip():
        self.composer.set_text("")
        reqs = list(self.state.get("relay_requests") or [])
        if not reqs:
            self.notify(tr("当前没有等待批准的接力请求。", "No pending relay requests."), severity="information")
            return
        from .terminal_pickers import ChoicePickerModal
        room_now = self.room
        opts = [(f"{r['source']}:{r['target']}", f"{r['caller']} → @{r['target']}", tr(f"消息 #{r['source']}", f"Message #{r['source']}")) for r in reqs]
        def _do_relay(val: str | None):
            if val and ":" in val and self.room == room_now:
                src, tgt = val.split(":", 1)
                self.submit(room_path(room_now, "dispatch/approve"), {"source": int(src), "target": tgt})
        self.push_screen(ChoicePickerModal(tr("批准一次接力", "Approve Relay Request"), opts), _do_relay)
        return
    if command == "takeover" and not argument.strip():
        self.composer.set_text("")
        reqs = list(self.state.get("takeovers") or [])
        if not reqs:
            self.notify(tr("当前没有待接手的失败讨论。", "No failed discussions awaiting takeover."), severity="information")
            return
        from .terminal_pickers import ChoicePickerModal
        room_now = self.room
        opts = [
            (
                f"{r['failure_id']}:{r['target']}",
                tr(f"由 @{r['target']} 接手 {r['lead']}", f"@{r['target']} takes over from {r['lead']}"),
                tr(f"任务 #{r['source']}", f"Turn #{r['source']}"),
            )
            for r in reqs
        ]
        def _do_takeover(val: str | None):
            if val and ":" in val and self.room == room_now:
                fid, tgt = val.split(":", 1)
                self.submit(room_path(room_now, "dispatch/takeover"), {"failure_id": int(fid), "target": tgt})
        self.push_screen(ChoicePickerModal(tr("确认由本机替补接手", "Confirm Local Backup Takeover"), opts), _do_takeover)
        return
    if command == "adopt" and not argument.strip():
        self.composer.set_text("")
        prev = self.state.get("debate") or {}
        cands = list(prev.get("candidates") or [])
        if not prev.get("can_resume") or not cands:
            self.notify(tr("当前没有可采用的论道补交发言。", "No late debate replies available to adopt."), severity="information")
            return
        from .terminal_pickers import ChoicePickerModal
        room_now = self.room
        opts = [
            (
                str(c["id"]),
                tr(f"采用 @{c.get('agent', '')} 的补交", f"Adopt late reply from @{c.get('agent', '')}"),
                tr(f"发言 #{c['id']}", f"Message #{c['id']}"),
            )
            for c in cands
        ]
        def _do_adopt(cid: str | None) -> None:
            if cid:
                self.submit(room_path(room_now, "debate/resume"), {"resume_id": prev.get("resume_id"), "adopt": [int(cid)]})
        self.push_screen(
            ChoicePickerModal(tr("采用补交发言并恢复论道", "Adopt Late Reply & Resume Debate"), opts),
            _do_adopt,
        )
        return
    if command == "undo" and not argument.strip():
        undone = set(self.state.get("steps_undone") or [])
        steps = [s for s in (self.state.get("steps") or []) if s.get("seq") not in undone]
        if len(steps) > 1:
            self.composer.set_text("")
            from .terminal_pickers import ChoicePickerModal
            opts = [
                (
                    str(s["seq"]),
                    tr(f"第 #{s['seq']} 步 ({s.get('ai') or 'AI'})", f"Step #{s['seq']} ({s.get('ai') or 'AI'})"),
                    tr(f"{len(s.get('files') or [])} 个文件", f"{len(s.get('files') or [])} file(s)"),
                )
                for s in reversed(steps[-20:])
            ]
            def _do_undo_pick(seq: str | None) -> None:
                if seq:
                    self._confirm_undo(int(seq), draft="")
            self.push_screen(ChoicePickerModal(tr("选择要撤回的步骤", "Select Step to Undo"), opts), _do_undo_pick)
            return
    if command == "recall" and not argument.strip():
        seen_mine: set[int] = set()
        mine = []
        for rec in reversed(self._transcript_records):
            if rec and rec.get("speaker") == "你" and not rec.get("recalled") and rec.get("id") is not None:
                mid = int(rec["id"])
                if mid not in seen_mine:
                    seen_mine.add(mid)
                    mine.append(rec)
        if len(mine) > 1:
            self.composer.set_text("")
            from .terminal_pickers import ChoicePickerModal
            opts = [(str(r["id"]), f"#{r['id']}", plain(r.get("text") or "").replace("\n", " ")[:54]) for r in mine[:20]]
            self.push_screen(
                ChoicePickerModal(tr("选择要撤回的发言", "Select Message to Recall"), opts),
                lambda mid: self._confirm_recall(int(mid), draft="") if mid else None,
            )
            return
    if command == "model" and len(argument.split()) < 2:
        self.open_model_picker(argument.strip().lstrip("@") or None)
        return
    try:
        action, data = self.message_action(command, argument, value)
    except CliError as error:
        self.notify(str(error), severity="warning")
        return
    if command == "undo":
        self._confirm_undo(data["step"], draft=event.text)
        return
    if command == "recall":
        self._confirm_recall(data["id"], draft=event.text)
        return
    if command == "wrapup":
        self._confirm_wrapup(draft=event.text)
        return
    handoff_target = argument.strip().lstrip("@") if command == "handoff" else None
    self.submit(room_path(self.room, action), data, draft=event.text, handoff=handoff_target,
                clear_pending_send=(action in ("send", "dispatch/send")))


@work(group="confirm-undo")
async def _confirm_undo(self: "AnYTerminal", seq: int, *, draft: str):
    room = self.room
    if not room:
        return
    try:
        preview = await self.request(room_path(room, "undo/preview"), {"step": seq})
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)
        return
    if self.room != room:
        return
    if not preview.get("ok"):
        self.notify(plain(preview.get("error") or tr("无法撤回此步骤。", "Unable to undo this step.")), severity="warning", markup=False)
        return
    plan = preview.get("plan") or {}
    lines = [tr(f"将撤回第 #{seq} 步（{plan.get('ai') or 'AI'}）：", f"Will undo step #{seq} ({plan.get('ai') or 'AI'}):")]
    for item in (plan.get("items") or [])[:15]:
        lines.append(f"  · [{item.get('act', '')}] {item.get('path', '')}")
    extra = len(plan.get("items") or []) - 15
    if extra > 0:
        lines.append(tr(f"  … 另有 {extra} 个文件", f"  … and {extra} more file(s)"))
    outside = plan.get("outside") or []
    if outside:
        lines.append(
            tr(
                f"注意：以下工作区外文件不会自动撤回：{', '.join(outside[:5])}",
                f"Note: files outside workspace will not be undone automatically: {', '.join(outside[:5])}",
            )
        )

    def on_confirm(confirmed: bool | None):
        if confirmed and self.room == room:
            self.submit(room_path(room, "undo"), {"step": seq}, draft=draft)

    self.push_screen(
        ConfirmModal(tr("确认撤回文件修改", "Confirm Undo File Changes"), "\n".join(lines), confirm_label=tr("确认撤回", "Undo"), danger=True),
        on_confirm,
    )


def _confirm_recall(self: "AnYTerminal", mid: int, *, draft: str):
    room = self.room
    if not room:
        return
    target = next((rec for rec in reversed(self._transcript_records) if rec and rec.get("id") == mid), None)
    snippet = plain((target or {}).get("text") or "").strip().replace("\n", " ")
    if len(snippet) > 80:
        snippet = snippet[:79] + "…"
    body = tr(
        f"确认撤回消息 #{mid}？\n撤回后会停止该消息触发的进行中回复，并将原文回填到输入框。",
        f"Recall message #{mid}?\nThis stops any active replies triggered by it and restores the text to the input box.",
    )
    if snippet:
        body += tr(f"\n\n原文预览：{snippet}", f"\n\nPreview: {snippet}")

    def on_confirm(confirmed: bool | None):
        if confirmed and self.room == room:
            self.submit(room_path(room, "recall"), {"id": mid}, draft=draft, restore_recall_draft=True)

    self.push_screen(
        ConfirmModal(tr("确认撤回消息", "Confirm Recall Message"), body, confirm_label=tr("确认撤回", "Recall"), danger=True),
        on_confirm,
    )


def _confirm_wrapup(self: "AnYTerminal", *, draft: str):
    room = self.room
    if not room:
        return

    def on_confirm(confirmed: bool | None):
        if confirmed and self.room == room:
            self.submit(room_path(room, "wrapup"), {}, draft=draft)

    self.push_screen(
        ConfirmModal(
            tr("确认整理并落盘", "Confirm Wrap Up & Save"),
            tr("将把本场会话的结论与待办整理并落盘到工作区。确认继续？", "Summarize this room's conclusions and to-dos and save them to the workspace. Continue?"),
            confirm_label=tr("确认落盘", "Wrap Up"),
        ),
        on_confirm,
    )


@work(group="diff")
async def _run_diff(self: "AnYTerminal", argument: str):
    room = self.room
    if not room:
        return
    parts = argument.split(maxsplit=1) if argument else []
    undone = set(self.state.get("steps_undone") or [])
    steps = [s for s in (self.state.get("steps") or []) if s.get("seq") not in undone]
    seq = None
    target_path = ""
    if parts and parts[0].isdecimal():
        seq = int(parts[0])
        target_path = parts[1].strip() if len(parts) > 1 else ""
    else:
        if not steps:
            self.write(tr("当前会话暂无可查看的文件改动步骤。", "No file change steps to diff in this room."), MUTED_TEXT)
            return
        seq = int(steps[-1]["seq"])
        target_path = argument.strip()
    try:
        info = await self.request(room_path(room, "step/info"), {"step": seq})
        step = info.get("step") or {}
        files = [f.get("path") for f in (step.get("files") or []) if f.get("path")]
        chosen = [target_path] if target_path else files[:3]
        if not chosen:
            self.write(tr(f"第 #{seq} 步没有可展示的文本文件改动。", f"Step #{seq} has no text file changes to display."), MUTED_TEXT)
            return
        out = Text()
        out.append(tr(f"─ 第 #{seq} 步文件差异（{step.get('ai') or 'AI'}）", f"─ Step #{seq} File Diff ({step.get('ai') or 'AI'})"), style=f"bold {GOLD}")
        for fpath in chosen:
            res = await self.request(room_path(room, "step/diff"), {"step": seq, "path": fpath})
            out.append(f"\n── {plain(fpath)} ──\n", style=f"bold {SILVER}")
            diff_text = str(res.get("diff") or res.get("reason") or tr("（无文本差异）", "(No text diff)"))
            for line in diff_text.splitlines()[:120]:
                if line.startswith("+") and not line.startswith("+++"):
                    out.append(plain(line) + "\n", style=MINT)
                elif line.startswith("-") and not line.startswith("---"):
                    out.append(plain(line) + "\n", style=CORAL)
                elif line.startswith("@@"):
                    out.append(plain(line) + "\n", style=GOLD)
                else:
                    out.append(plain(line) + "\n", style=MUTED_TEXT)
        if not target_path and len(files) > 3:
            out.append(
                tr(
                    f"… 共 {len(files)} 个文件，输入 /diff {seq} <路径> 查看其余文件。",
                    f"… {len(files)} files total. Run /diff {seq} <path> to view remaining files.",
                ),
                style=f"dim {MUTED_TEXT}",
            )
        self._append_transcript(out, scroll_end=True)
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


def action_hosts(self: "AnYTerminal", link="", focus_link=False):
    from .cli_remote import list_hosts
    if not self.switching_host:
        def selected(choice):
            if not choice:
                return
            if isinstance(choice, dict):
                if choice.get("workspace_host"):
                    hid = str(choice["workspace_host"])
                    hstatus = str(choice.get("status") or "")
                    hlabel = str(choice.get("label") or hid)
                    if hstatus == "trust_required":
                        self.open_workspace_trust(hid)
                    else:
                        self.select_room(None)
                        self.focus_main()
                        self.action_refresh_directory()
                        self.notify(
                            tr(
                                f"已在首页显示同账号主机「{plain(hlabel)}」，可直接选择其会话进入。",
                                f"Same-account host '{plain(hlabel)}' is now shown on Home. Select any of its rooms to open.",
                            ),
                            markup=False,
                        )
                    return
                alias = str(choice.get("alias") or "")
                set_default = bool(choice.get("set_default", True))
                if alias:
                    if set_default:
                        self._switch_host(alias)
                    else:
                        self._switch_host(alias, set_default=False)
            else:
                self._switch_host(str(choice))
        picker = HostPicker(target_label(self.client), list_hosts(), self.client, link)
        self.push_screen(picker, selected)
        if focus_link:
            self.call_after_refresh(lambda: picker.query_one("#host-link").focus())


@work(group="switch-host")
async def _switch_host(self: "AnYTerminal", alias, *, set_default: bool = True):
    from .cli_remote import use_host
    if self.switching_host:
        return
    if self.sending or self.updating_cli or self._pending_attachments or self._pending_reply is not None:
        self.notify(
            tr(
                "请先完成发送、更新或取消附件与引用，再切换主机。",
                "Finish sending/updating or clear attachments and quotes before switching hosts.",
            ),
            severity="warning",
        )
        return
    self.switching_host = True
    try:
        self.notify(tr("正在连接 ", "Connecting to ") + plain(alias), markup=False)
        target = await asyncio.to_thread(probe_terminal_host, alias, self.local_port)
        if (not self.is_running or self.screen is not self.default_screen or self.sending
                or self._pending_attachments or self._pending_reply is not None or self.updating_cli):
            self.notify(
                tr("当前操作尚未结束，已保留原连接。", "Another action is still in progress; kept existing connection."),
                severity="warning",
            )
            return
        if set_default:
            use_host(alias)
        self.drafts[self._draft_key()] = self.composer.prompt.text
        # The runner creates a fresh screen tree. Old requests retain the old client.
        self.exit(result=target)
    except (CliError, OSError, ValueError) as error:
        self.notify(plain(error), severity="error", markup=False)
    finally:
        self.switching_host = False


@work(group="host-command")
async def _run_host_command(self: "AnYTerminal", command, argument):
    try:
        parts = argument.split(maxsplit=2) or ["list"]
        if {"list": 1, "get": 2, "set": 3}.get(parts[0]) != len(parts):
            raise CliError(tr("用法 /settings list | get 字段 | set 字段 值", "Usage: /settings list | get <key> | set <key> <value>"))
        result = await asyncio.to_thread(settings_result, self.client, *parts)
        self.show_result(tr("主机设置", "Host Settings"), settings_text(result))
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="pending-devices", exclusive=True)
async def _poll_pending_devices(self: "AnYTerminal"):
    try:
        res = await self.request("/api/devices/pending")
    except CliError:
        return
    reqs = res.get("requests") or []
    active_ids = {str(r.get("id") or "") for r in reqs}
    self._seen_pending_devices &= active_ids
    for req in reqs:
        rid = str(req.get("id") or "")
        if not rid or rid in self._seen_pending_devices:
            continue
        self._seen_pending_devices.add(rid)
        label = plain(req.get("label") or tr("新设备", "New device"))
        self.notify(
            tr(f"设备「{label}」请求登录（/device pending）", f"Device '{label}' requesting login (/device pending)"),
            title=tr("设备登录请求", "Device Login"),
            markup=False,
            timeout=15,
        )


@work(group="device-cmd")
async def _run_device_command(self: "AnYTerminal", argument: str):
    from .cli import _parse_ttl_arg
    from .terminal_device_center import DeviceCenterModal

    parts = argument.split()
    if not parts:
        self.push_screen(DeviceCenterModal(self.client, initial_tab="host"))
        return
    sub = parts[0].lower()
    try:
        if sub in ("add", "添加", "pair"):
            self.push_screen(DeviceCenterModal(self.client, initial_tab="add"))
            return
        if sub in ("workers", "worker", "执行设备"):
            self.push_screen(DeviceCenterModal(self.client, initial_tab="workers"))
            return
        if sub in ("sharing", "share", "共享"):
            self.push_screen(DeviceCenterModal(self.client, initial_tab="sharing"))
            return
        if sub in ("list", "devices", "列表"):
            self.push_screen(DeviceCenterModal(self.client, initial_tab="host"))
            return
        if sub in ("pending", "待审批"):
            self.push_screen(DeviceCenterModal(self.client, initial_tab="pending"))
            return
        if sub in ("revoke", "撤销") and len(parts) >= 2:
            await self.request("/api/devices/revoke", {"id": parts[1]})
            self.show_result(tr("设备管理", "Device Management"), tr(f"已撤销设备 {parts[1]} 的本机访问权限。", f"Revoked local access for device {parts[1]}."))
            return
        if sub in ("rename", "改名") and len(parts) >= 3:
            new_label = " ".join(parts[2:]).strip()
            await self.request("/api/devices/config", {"id": parts[1], "label": new_label})
            self.show_result(tr("设备管理", "Device Management"), tr(f"已将设备 {parts[1]} 重命名为「{new_label}」。", f"Renamed device {parts[1]} to '{new_label}'."))
            return
        if sub in ("config", "ttl", "有效期") and len(parts) >= 3:
            ttl = _parse_ttl_arg(parts[2])
            await self.request("/api/devices/config", {"id": parts[1], "ttl_seconds": ttl})
            self.show_result(tr("设备管理", "Device Management"), tr(f"已更新设备 {parts[1]} 有效期（{parts[2]}）。", f"Updated expiry for device {parts[1]} ({parts[2]})."))
            return
        if sub in ("approve", "批准") and len(parts) >= 2:
            replace = parts[-1] == "--replace"
            params = parts[1:-1] if replace else parts[1:]
            if len(params) not in (1, 2):
                raise CliError(tr("用法 /device approve [请求ID或配对ID] <6位码> [--replace]", "Usage: /device approve [request_id] <6-digit-code> [--replace]"))
            res = await asyncio.to_thread(approve_device, self.client, params[0],
                                          params[1] if len(params) > 1 else "", replace="__auto__" if replace else "")
            dev = res.get("device") or {}
            dev_label = dev.get("label") or tr("我的设备", "My Device")
            verb = tr("已替换并重连设备", "Replaced and reconnected device") if res.get("replaced") else tr("已允许新设备登录", "Approved login for new device")
            self.show_result(
                tr("设备登录", "Device Login"),
                tr(f"{verb}：「{dev_label}」（{dev.get('id', '')}）", f"{verb}: '{dev_label}' ({dev.get('id', '')})"),
            )
            return
        if sub in ("reject", "拒绝") and len(parts) >= 2:
            await self.request("/api/devices/pending/reject", {"id": parts[1]})
            self.show_result(tr("设备登录", "Device Login"), tr(f"已拒绝设备登录请求：{parts[1]}", f"Rejected device login request: {parts[1]}"))
            return
        self.notify(
            tr(
                "用法 /device | /device list | /device add | /device pending | /device approve [ID] <6位码> [--replace] | /device revoke <ID> | /device workers",
                "Usage: /device | /device list | /device add | /device pending | /device approve [id] <6-digit-code> [--replace] | /device revoke <id> | /device workers",
            ),
            severity="warning",
        )
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="network-cmd")
async def _run_network_command(self: "AnYTerminal", mode=""):
    try:
        if mode:
            await self.request("/api/settings/network", {"mode": mode})
        res = await self.request("/api/settings/network")
        mode = res.get("mode") or "direct"
        lines = [tr(f"网络模式：{mode}", f"Network mode: {mode}")]
        if mode == "cloud_relay":
            label = network_settings.relay_label(res.get("cloud_relay") or {})
            lines.append(tr(f"官方云中继：{label}", f"AnY Cloud Relay: {label}"))
        else:
            base = res.get("preferred_public_base") or tr("（仅本机）", "(local only)")
            lines.append(tr(f"首选主入口：{base}", f"Preferred URL: {base}"))
        if res.get("lan_url"):
            lines.append(tr(f"局域网：{res['lan_url']}", f"LAN: {res['lan_url']}"))
        if res.get("tailscale_serve_url"):
            lines.append(tr(f"Tailscale Serve：{res['tailscale_serve_url']}", f"Tailscale Serve: {res['tailscale_serve_url']}"))
        elif res.get("tailscale_url"):
            lines.append(tr(f"Tailscale：{res['tailscale_url']}", f"Tailscale: {res['tailscale_url']}"))
        hint = res.get("hostname_hint")
        if isinstance(hint, dict) and hint.get("message"):
            lines.append(tr(f"提示：{hint['message']}", f"Hint: {hint['message']}"))
        self.show_result(tr("网络与访问", "Network & Access"), "\n".join(lines))
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="share-agent-cmd")
async def _run_share_agent_command(self: "AnYTerminal", argument: str):
    parts = argument.split()
    try:
        if len(parts) >= 2 and parts[0].lower() in ("revoke", "撤销"):
            await self.request("/api/shares/revoke", {"id": parts[1]})
            self.show_result(tr("Agent 共享", "Agent Sharing"), tr(f"已撤销共享授权：{parts[1]}", f"Revoked share authorization: {parts[1]}"))
            return
        if len(parts) >= 2:
            agent_id = parts[0].lstrip("@")
            target = parts[1].lstrip("@")
            preset = parts[2] if len(parts) >= 3 else "qa_and_approve"
            res = await self.request("/api/shares/create", {"agent_id": agent_id, "target": target, "preset": preset})
            sh = res.get("share") or {}
            self.show_result(
                tr("Agent 共享", "Agent Sharing"),
                tr(
                    f"已创建共享卡（ID: {sh.get('id', '')}）\nAgent: @{agent_id} → {target}\n预设: {preset}",
                    f"Share created (ID: {sh.get('id', '')})\nAgent: @{agent_id} → {target}\nPreset: {preset}",
                ),
            )
            return
        self.notify(
            tr(
                "用法 /share-agent <AgentID> <好友用户名> [qa_only|qa_and_approve] 或 /share-agent revoke <共享ID>",
                "Usage: /share-agent <agent_id> <friend_handle> [qa_only|qa_and_approve] or /share-agent revoke <share_id>",
            ),
            severity="warning",
        )
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="friends-cmd")
async def _run_friends_command(self: "AnYTerminal", argument: str):
    parts = argument.split() if argument else ["list"]
    sub = parts[0].lower()
    try:
        if sub in ("list", "列表"):
            res = await self.request("/api/social/friends")
            friends = res.get("friends") or []
            incoming = res.get("incoming_requests") or []
            outgoing = res.get("outgoing_requests") or []
            lines = [tr(f"好友（{len(friends)} 位）：", f"Friends ({len(friends)}):")]
            for f in friends:
                lines.append(f"  · {f.get('display_name') or f.get('handle') or f.get('account_id')}  (@{f.get('handle') or f.get('account_id')})")
            if incoming:
                lines.append(
                    tr(
                        f"\n待处理好友申请（{len(incoming)} 条 · 用 /friends accept <ID> 同意）：",
                        f"\nPending friend requests ({len(incoming)} · use /friends accept <id>):",
                    )
                )
                for req in incoming:
                    sender = req.get("display_name") or req.get("handle") or req.get("from_account")
                    lines.append(
                        tr(
                            f"  · {req.get('id')}  来自 {sender}：{req.get('message') or ''}",
                            f"  · {req.get('id')}  from {sender}: {req.get('message') or ''}",
                        )
                    )
            if outgoing:
                lines.append(tr(f"\n已发出申请（{len(outgoing)} 条）", f"\nSent requests ({len(outgoing)})"))
            self.show_result(tr("云账号好友", "Cloud Friends"), "\n".join(lines))
            return
        if sub in ("request", "add", "申请") and len(parts) >= 2:
            msg = " ".join(parts[2:]).strip()
            res = await self.request("/api/social/friends/request", {"target": parts[1], "message": msg})
            self.show_result(
                tr("好友申请", "Friend Request"),
                tr(f"已发送好友申请（ID: {res.get('request_id', '')}）。", f"Friend request sent (ID: {res.get('request_id', '')})."),
            )
            return
        if sub in ("accept", "同意") and len(parts) >= 2:
            await self.request("/api/social/friends/accept", {"request_id": parts[1]})
            self.show_result(tr("好友申请", "Friend Request"), tr(f"已同意好友申请：{parts[1]}", f"Accepted friend request: {parts[1]}"))
            return
        if sub in ("reject", "拒绝") and len(parts) >= 2:
            await self.request("/api/social/friends/reject", {"request_id": parts[1]})
            self.show_result(tr("好友申请", "Friend Request"), tr(f"已拒绝好友申请：{parts[1]}", f"Rejected friend request: {parts[1]}"))
            return
        if sub in ("invite", "邀请") and len(parts) >= 3:
            res = await self.request("/api/social/invites/create", {"room": parts[1], "target": parts[2]})
            self.show_result(
                tr("定向房间邀请", "Directed Room Invite"),
                tr(
                    f"已创建账号绑定定向邀请：\n会话：{res.get('room_id')}\n受邀账号：{res.get('to_account')}\n邀请码：{res.get('code')}",
                    f"Created account-bound room invite:\nRoom: {res.get('room_id')}\nAccount: {res.get('to_account')}\nCode: {res.get('code')}",
                ),
            )
            return
        self.notify(
            tr(
                "用法 /friends [list | request <用户名> | accept <ID> | reject <ID> | invite <会话ID> <用户名>]",
                "Usage: /friends [list | request <handle> | accept <id> | reject <id> | invite <room_id> <handle>]",
            ),
            severity="warning",
        )
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="workspace-cmd")
async def _run_workspace_command(self: "AnYTerminal", argument: str):
    parts = argument.split() if argument else []
    try:
        if parts and parts[0].lower() in ("revoke", "断开"):
            res = await self.request("/api/workspace/sessions/revoke", {})
            self.show_result(
                tr("跨设备共享", "Cross-Device Sharing"),
                tr(f"已断开所有活跃跨设备会话（共 {res.get('revoked', 0)} 个）。", f"Revoked all active cross-device sessions ({res.get('revoked', 0)} total)."),
            )
            return
        patch: dict[str, object] = {}
        if parts:
            sub = parts[0].lower()
            if sub in ("local_only", "view_only", "view_post"):
                patch["sharing_mode"] = sub
            elif sub in ("allow-ai", "allow_ai") and len(parts) >= 2 and parts[1].lower() in ("on", "off"):
                patch["allow_ai"] = parts[1].lower() == "on"
            elif sub in ("allow-create", "allow_create") and len(parts) >= 2 and parts[1].lower() in ("on", "off"):
                patch["allow_create"] = parts[1].lower() == "on"
            else:
                self.notify(
                    tr(
                        "用法 /workspace [local_only|view_only|view_post|allow-ai on|off|allow-create on|off|revoke]",
                        "Usage: /workspace [local_only|view_only|view_post|allow-ai on|off|allow-create on|off|revoke]",
                    ),
                    severity="warning",
                )
                return
        res = await self.request("/api/workspace/policy", patch) if patch else await self.request("/api/workspace/policy")
        pol = res.get("policy") if isinstance(res.get("policy"), dict) else res
        mode_labels = {
            "local_only": tr("仅本机（不共享给其他设备）", "Local only (not shared)"),
            "view_only": tr("同账号只读查看历史", "Same-account read-only"),
            "view_post": tr("同账号查看并发言", "Same-account view & post"),
        }
        mode = str(pol.get("sharing_mode") or "local_only")
        raw_active = pol.get("active_sessions")
        active_n = len(raw_active) if isinstance(raw_active, (list, tuple, set)) else (
            int(raw_active) if isinstance(raw_active, (int, float)) and not isinstance(raw_active, bool) else 0
        )
        lines = [
            tr(f"共享模式：{mode_labels.get(mode, mode)} ({mode})", f"Sharing mode: {mode_labels.get(mode, mode)} ({mode})"),
            tr(f"允许唤起 AI：{'是' if pol.get('allow_ai') else '否'}", f"AI trigger: {'Yes' if pol.get('allow_ai') else 'No'}"),
            tr(f"允许新建会话：{'是' if pol.get('allow_create') else '否'}", f"Create room: {'Yes' if pol.get('allow_create') else 'No'}"),
            tr(f"活跃会话：{active_n}", f"Active sessions: {active_n}"),
        ]
        self.show_result(tr("跨设备共享", "Cross-Device Sharing"), "\n".join(lines))
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="remote-send")
async def _send_remote_workspace_message(self: "AnYTerminal", text: str):
    rhost = self.remote_host
    room = self.room
    if not rhost or not room:
        return
    hid = str(rhost.get("host_id") or "")
    key = (self.account_scope or "local", hid, room)
    prev = self._remote_pending_request.get(key)
    req_id = prev[0] if (prev and prev[1] == text) else f"wsmsg_{secrets.token_hex(10)}"
    self._remote_pending_request[key] = (req_id, text)
    self.sending = True
    self.status(tr("正在发送到远程主机…", "Sending to remote host…"))
    try:
        from urllib.parse import quote as _quote
        spath = f"/api/workspace/remote/{_quote(hid, safe='')}/rooms/{_quote(room, safe='')}/send"
        res = await self.request(spath, {"text": text, "request_id": req_id})
        self._remote_pending_request.pop(key, None)
        if self.room == room and self.remote_host and self.remote_host.get("host_id") == hid:
            self.composer.set_text("")
            self.drafts.pop(self._draft_key(), None)
            msg = res.get("message")
            if isinstance(msg, dict):
                self.render_messages({"messages": [msg], "next": int(msg.get("id") or self.cursor) + 1, "recalled": [], "live": {}})
    except CliError as error:
        self.notify(plain(error), title=tr("远程发言未确认", "Remote Send Unconfirmed"), severity="warning", markup=False)
    finally:
        self.sending = False


@work(group="remote-more")
async def _load_more_remote_messages(self: "AnYTerminal"):
    rhost = self.remote_host
    room = self.room
    if not rhost or not room:
        return
    if not self._remote_has_more or self._remote_earliest is None:
        self.notify(tr("已经到达最早一条消息。", "Already at the earliest message."), severity="information")
        return
    hid = str(rhost.get("host_id") or "")
    view_gen = self._remote_view_gen
    try:
        from urllib.parse import quote as _quote
        path = f"/api/workspace/remote/{_quote(hid, safe='')}/rooms/{_quote(room, safe='')}/messages?before={self._remote_earliest}&limit=50"
        batch = await self.request(path)
        if view_gen != self._remote_view_gen or self.room != room:
            return
        older = list(batch.get("messages") or [])
        if not older:
            self._remote_has_more = False
            self.notify(tr("没有更早的消息了。", "No older messages."))
            return
        self._remote_earliest = int(older[0].get("id") or self._remote_earliest)
        self._remote_has_more = bool(batch.get("has_more"))
        from .terminal_widgets import agent_colors, transcript_entry
        colors = agent_colors(self.state)
        agents = {a["id"]: a for a in self.state.get("agents", [])}
        members = self.state.get("members") or {}
        older_items = [transcript_entry(m, agents, colors, members) for m in older if not m.get("quiet")]
        older_recs = [dict(m) for m in older if not m.get("quiet")]
        self._transcript_items = [*older_items, *self._transcript_items]
        self._transcript_records = [*older_recs, *self._transcript_records]
        self._rebuild_transcript()
        self.notify(tr(f"已加载更早的 {len(older_recs)} 条消息。", f"Loaded {len(older_recs)} older message(s)."))
    except CliError as error:
        self.notify(plain(error), severity="warning", markup=False)


@work(group="trash")
async def _run_trash(self: "AnYTerminal", argument: str):
    parts = argument.split(maxsplit=1) if argument else []
    try:
        if len(parts) == 2 and parts[0].lower() in ("restore", "恢复"):
            tid = parts[1].strip()
            res = await self.request("/api/trash/restore", {"id": tid})
            if not res.get("ok"):
                self.notify(plain(res.get("error") or tr("恢复失败", "Restore failed")), severity="warning", markup=False)
                return
            self.render_rooms(await self.request("/api/rooms"), force=True)
            self.show_result(tr("回收站", "Trash"), tr(f"已从回收站恢复会话：{tid}", f"Restored room from trash: {tid}"))
            return
        payload = await self.request("/api/rooms")
        trash = payload.get("trash") or []
        if not trash:
            self.show_result(tr("回收站", "Trash"), tr("回收站为空。", "Trash is empty."))
            return
        lines = [tr("回收站：", "Trash:")]
        for row in trash[:20]:
            lines.append(f"  · {row.get('id')}  ·  {row.get('title') or tr('未命名', 'Untitled')}")
        self.show_result(tr("回收站", "Trash"), "\n".join(lines))
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="claim")
async def _run_claim(self: "AnYTerminal", argument: str, *, draft: str):
    if not argument:
        self.notify(tr("用法 /claim <路径> [原因]", "Usage: /claim <path> [reason]"), severity="warning")
        return
    parts = argument.split(maxsplit=1)
    raw_path = parts[0].strip().strip('"')
    reason = parts[1].strip() if len(parts) > 1 else tr("用户自己在改", "Editing locally")
    wd = self.state.get("workdir") or os.getcwd()
    abs_path = raw_path if os.path.isabs(raw_path) else os.path.normpath(os.path.join(wd, raw_path))
    try:
        res = await self.request("/api/claims/mine", {"paths": [abs_path], "reason": reason})
        if self.composer.prompt.text == draft:
            self.composer.set_text("")
        claimed = res.get("claimed") or []
        blocked = res.get("blocked") or []
        if claimed:
            self.write(tr(f"已占锁：{', '.join(claimed)}", f"Claimed lock(s): {', '.join(claimed)}"), MINT)
        if blocked:
            self.write(
                tr(
                    "占锁冲突：" + "、".join(f"{b['path']}（被 {b['by']} 占用）" for b in blocked),
                    "Lock conflict: " + ", ".join(f"{b['path']} (held by {b['by']})" for b in blocked),
                ),
                CORAL,
            )
        if self.room:
            self.render_state(await self.request(room_path(self.room, "state")))
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


@work(group="unclaim")
async def _run_unclaim(self: "AnYTerminal", argument: str, *, draft: str):
    claims = self.state.get("claims") or []
    if not claims:
        self.notify(tr("当前没有活动中的文件锁。", "No active file locks."), severity="warning")
        return
    target = None
    if not argument:
        if len(claims) == 1:
            target = claims[0]
        else:
            from .terminal_pickers import ChoicePickerModal
            opts = [(str(c.get("key") or ""), plain(c.get("shown") or ""), plain(c.get("who") or "")) for c in claims]
            def _do_unclaim(key: str | None) -> None:
                if key:
                    self._run_unclaim(key, draft="")
            self.push_screen(
                ChoicePickerModal(tr("选择要放开的文件锁", "Select File Lock to Release"), opts),
                _do_unclaim,
            )
            return
    elif argument.isdecimal() and 1 <= int(argument) <= len(claims):
        target = claims[int(argument) - 1]
    else:
        needle = argument.casefold()
        target = next((c for c in claims if needle in str(c.get("shown") or "").casefold()
                       or needle == str(c.get("key") or "").casefold()), None)
    if not target:
        self.notify(tr(f"未找到匹配的文件锁：{argument}", f"No matching file lock found: {argument}"), severity="warning")
        return
    try:
        await self.request("/api/claims/release", {"key": target["key"]})
        if self.composer.prompt.text == draft:
            self.composer.set_text("")
        self.write(tr(f"已放开文件锁：{target.get('shown')}", f"Released file lock: {target.get('shown')}"), MINT)
        if self.room:
            self.render_state(await self.request(room_path(self.room, "state")))
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


def _confirm_archive(self: "AnYTerminal", room_id: str, title: str, *, draft: str | None = None):
    if not room_id:
        return
    def on_confirm(confirmed: bool | None):
        if confirmed:
            self._do_room_lifecycle("/api/rooms/archive", {"id": room_id, "on": True}, room_id, draft=draft)
    self.push_screen(
        ConfirmModal(
            tr("确认归档会话", "Confirm Archive Room"),
            tr(f"将归档会话「{title}」，归档后仍可在 Ctrl+R 中查看。", f"Archive room '{title}'? You can still view it via Ctrl+R."),
            confirm_label=tr("确认归档", "Archive"),
        ),
        on_confirm,
    )


def _confirm_delete_room(self: "AnYTerminal", room_id: str, title: str, *, draft: str | None = None):
    if not room_id:
        return
    def on_confirm(confirmed: bool | None):
        if confirmed:
            self._do_room_lifecycle("/api/rooms/delete", {"id": room_id}, room_id, draft=draft)
    self.push_screen(
        ConfirmModal(
            tr("确认删除会话", "Confirm Delete Room"),
            tr(f"将会话「{title}」移入回收站？（可用 /trash restore 恢复）", f"Move room '{title}' to trash? (Restore with /trash restore)"),
            confirm_label=tr("移入回收站", "Move to Trash"),
            danger=True,
        ),
        on_confirm,
    )


@work(group="room-lifecycle")
async def _do_room_lifecycle(self: "AnYTerminal", endpoint: str, payload: dict[str, Any], room_id: str, *, draft: str | None = None):
    try:
        await self.request(endpoint, payload)
        if draft is not None and self.composer.prompt.text == draft:
            self.composer.set_text("")
        if self.room == room_id:
            self.select_room(None)
        self.render_rooms(await self.request("/api/rooms"), force=True)
        self.focus_main()
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


def _confirm_kick(self: "AnYTerminal", target: str, *, draft: str):
    room = self.room
    if not room:
        return
    def on_confirm(confirmed: bool | None):
        if confirmed and self.room == room:
            parts = [p for p in self.state.get("participants", []) if p != target]
            perms = {k: v for k, v in (self.state.get("permissions") or {}).items() if k != target}
            self.submit(room_path(room, "members"), {"participants": parts, "permissions": perms}, draft=draft)
    self.push_screen(
        ConfirmModal(
            tr("确认移出成员", "Confirm Remove Member"),
            tr(f"将 @{target} 移出当前会话？历史发言会保留。", f"Remove @{target} from this room? Past messages will be kept."),
            confirm_label=tr("确认移出", "Remove"),
            danger=True,
        ),
        on_confirm,
    )


def _show_permissions(self: "AnYTerminal", target: str = ""):
    perms = self.state.get("permissions") or {}
    targets = [target] if target and target in perms else list(self.state.get("participants") or [])
    if not targets:
        self.write(tr("当前会话暂无成员。", "No members in this room."), MUTED_TEXT)
        return
    lines = [tr("成员权限：", "Permissions:")]
    for pid in targets:
        p = perms.get(pid) or {}
        flags = " ".join(f"{k}:{'✓' if p.get(k) else '✗'}" for k in ("read", "post", "trigger", "board", "files", "work"))
        lines.append(f"  @{pid}  {flags}")
    self.write("\n".join(lines), SILVER)


def show_status(self: "AnYTerminal"):
    if self.room:
        self.set_details(True)
        for req in self.state.get("takeovers", []):
            self.write(
                tr(
                    f"{req['lead']} 未完成任务 #{req['source']}，让本机替补接手请用 /takeover {req['failure_id']} {req['target']}",
                    f"{req['lead']} did not finish turn #{req['source']}. Run /takeover {req['failure_id']} {req['target']} for local backup.",
                ),
                MINT,
            )
        for req in self.state.get("relay_requests", []):
            self.write(
                tr(
                    f"{req['caller']} 邀请 {req['target']}，允许一次请用 /relay {req['source']} {req['target']}",
                    f"{req['caller']} wants to relay to {req['target']}. Run /relay {req['source']} {req['target']} to allow once.",
                ),
                MINT,
            )
        for c in (self.state.get("debate") or {}).get("candidates", []):
            self.write(
                tr(
                    f"采用 {c['agent']} 的补交并恢复论道可用 /adopt {c['id']}",
                    f"Run /adopt {c['id']} to adopt {c['agent']}'s late reply and resume the debate.",
                ),
                MINT,
            )


def _sync_quote_bar(self: "AnYTerminal"):
    with suppress(Exception):
        bar = self.query_one("#quote-bar", Static)
        bits = []
        if self._pending_reply is not None:
            rec = next((r for r in reversed(self._transcript_records) if r and r.get("id") == self._pending_reply), None)
            snippet = plain((rec or {}).get("text") or "").replace("\n", " ")[:48]
            bits.append(
                tr(f"引用 #{self._pending_reply}（{snippet}）", f"Quoting #{self._pending_reply} ({snippet})")
            )
        if self._pending_attachments:
            names_zh = "、".join(a.get("name") or "附件" for a in self._pending_attachments)
            names_en = ", ".join(a.get("name") or "attachment" for a in self._pending_attachments)
            bits.append(
                tr(f"附件({len(self._pending_attachments)})：{names_zh}", f"Attachments ({len(self._pending_attachments)}): {names_en}")
            )
        bar.update("  ·  ".join(bits))
        bar.display = bool(bits)


def _switch_theme(self: "AnYTerminal", name: str):
    from dataclasses import replace as _dc_replace
    from .terminal_appearance import PRESETS, PRESET_ORDER, THEME_ALIASES

    key = (name or "").strip().lower()
    if not key:
        cur = self.appearance.preset
        nxt = PRESET_ORDER[(PRESET_ORDER.index(cur) + 1) % len(PRESET_ORDER)] if cur in PRESET_ORDER else "any"
        target = nxt
    elif key in THEME_ALIASES:
        target = THEME_ALIASES[key]
    else:
        self.notify(tr("用法 /theme cozy | light | sky | clay | midnight | ansi", "Usage: /theme cozy | light | sky | clay | midnight | ansi"), severity="warning")
        return
    self.apply_appearance(_dc_replace(self.appearance, preset=target), persist=True)
    self.notify(tr(f"已切换终端主题：{PRESETS[target].label}", f"Switched terminal theme: {PRESETS[target].label}"), timeout=3)


def _configure_appearance(self: "AnYTerminal", argument: str):
    from dataclasses import replace as _dc_replace
    import re as _re
    from .terminal_appearance import (
        ACCENT_SWATCHES,
        BORDER_STYLES,
        default_appearance,
        format_accent_label,
        format_option_label,
    )

    parts = argument.split()
    sub = (parts[0].lower() if parts else "")
    val = (parts[1].lower() if len(parts) > 1 else "")
    if sub == "reset":
        self.apply_appearance(default_appearance(), persist=True)
        self.notify(tr("已恢复默认外观配置。", "Appearance reset to defaults."), timeout=3)
        return
    if sub == "transparent":
        mode_map = {"on": "transparent", "true": "transparent", "1": "transparent",
                    "off": "solid", "false": "solid", "0": "solid", "solid": "solid",
                    "full": "full_transparent"}
        if val not in mode_map:
            self.notify(tr("用法 /appearance transparent on | off | full", "Usage: /appearance transparent on | off | full"), severity="warning")
            return
        self.apply_appearance(_dc_replace(self.appearance, bg_mode=mode_map[val]), persist=True)
        self.notify(tr(f"已更新背景模式：{mode_map[val]}", f"Updated background mode: {mode_map[val]}"), timeout=3)
        return
    if sub == "border":
        allowed = {k for k, _ in BORDER_STYLES}
        if val not in allowed:
            self.notify(tr("用法 /appearance border round | solid | double | heavy | none", "Usage: /appearance border round | solid | double | heavy | none"), severity="warning")
            return
        self.apply_appearance(_dc_replace(self.appearance, border_style=val), persist=True)
        self.notify(tr(f"已更新边框风格：{format_option_label(BORDER_STYLES, val)}", f"Updated border style: {format_option_label(BORDER_STYLES, val)}"), timeout=3)
        return
    if sub == "accent":
        swatch_keys = {k for k, _, _ in ACCENT_SWATCHES}
        if val and not val.startswith("#") and len(val) == 6 and _re.fullmatch(r"[0-9a-f]{6}", val):
            val = "#" + val
        if val not in swatch_keys and not _re.fullmatch(r"#[0-9a-f]{6}", val):
            self.notify(tr("用法 /appearance accent auto|peach|sakura|mint|sky|lavender|honey|#RRGGBB", "Usage: /appearance accent auto|peach|sakura|mint|sky|lavender|honey|#RRGGBB"), severity="warning")
            return
        self.apply_appearance(_dc_replace(self.appearance, accent=val), persist=True)
        self.notify(tr(f"已更新主强调色：{format_accent_label(val)}", f"Updated accent color: {format_accent_label(val)}"), timeout=3)
        return
    self.notify(
        tr(
            "用法 /appearance [reset | transparent on|off|full | border round|solid|double|heavy|none | accent 颜色]",
            "Usage: /appearance [reset | transparent on|off|full | border round|solid|double|heavy|none | accent <color>]",
        ),
        severity="warning",
    )


def _run_find(self: "AnYTerminal", keyword: str):
    if not keyword:
        self.notify(tr("用法 /find <关键词>", "Usage: /find <keyword>"), severity="warning")
        return
    needle = keyword.casefold()
    hits = []
    for rec in self._transcript_records:
        if not rec or rec.get("recalled"):
            continue
        text = plain(rec.get("text") or "")
        if needle in text.casefold() or needle in str(rec.get("speaker") or "").casefold():
            snippet = text.replace("\n", " ")
            if len(snippet) > 72:
                snippet = snippet[:71] + "…"
            hits.append(f"  #{rec.get('id')} [{rec.get('speaker')}] {snippet}")
    if not hits:
        self.write(tr(f"未找到包含「{keyword}」的消息。", f"No messages matching '{keyword}'."), MUTED_TEXT)
        return
    self.write(
        tr(f"搜索「{keyword}」共命中 {len(hits)} 条：\n", f"Found {len(hits)} match(es) for '{keyword}':\n") + "\n".join(hits[-20:]),
        SILVER,
    )


def _run_copy(self: "AnYTerminal", argument: str):
    target = None
    if argument.isdecimal():
        mid = int(argument)
        target = next((r for r in reversed(self._transcript_records) if r and r.get("id") == mid), None)
    else:
        target = next((r for r in reversed(self._transcript_records)
                       if r and not r.get("recalled") and r.get("speaker") not in ("你", "系统") and r.get("text")), None)
    if not target or not target.get("text"):
        self.notify(tr("没有可复制的消息内容。", "No message content available to copy."), severity="warning")
        return
    text = str(target["text"])
    import base64
    import subprocess
    import sys as _sys
    try:
        if _sys.stdout and _sys.stdout.isatty():
            encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
            _sys.stdout.write(f"\033]52;c;{encoded}\007")
            _sys.stdout.flush()
    except OSError:
        # Expected: non-interactive stdout may reject OSC 52 clipboard escape sequences
        pass
    try:
        if os.name == "nt":
            subprocess.run(["clip"], input=text.encode("utf-16le"), check=False, timeout=2)
        elif _sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=False, timeout=2)
    except (OSError, subprocess.SubprocessError):
        # Expected: clipboard utility may be unavailable in headless or minimal environments
        pass
    self.notify(
        tr(f"已复制消息 #{target.get('id')}（{len(text)} 字）到剪贴板。", f"Copied message #{target.get('id')} ({len(text)} chars) to clipboard."),
        timeout=3,
    )


def _set_reply(self: "AnYTerminal", argument: str):
    if argument.lower() in ("clear", "off", "取消"):
        self._pending_reply = None
        self._sync_quote_bar()
        return
    if argument.isdecimal():
        mid = int(argument)
    else:
        last = next((r for r in reversed(self._transcript_records) if r and not r.get("recalled") and r.get("id") is not None), None)
        if not last:
            self.notify(tr("当前没有可引用的消息。", "No messages available to quote."), severity="warning")
            return
        mid = int(last["id"])
    self._pending_reply = mid
    self._sync_quote_bar()


@work(group="attach")
async def _run_attach(self: "AnYTerminal", argument: str):
    if argument.lower() in ("clear", "清空"):
        self._pending_attachments.clear()
        self._sync_quote_bar()
        return
    if not argument or not self.room:
        self.notify(tr("用法 /attach <本地文件路径> 或 /attach clear", "Usage: /attach <local_file_path> or /attach clear"), severity="warning")
        return
    if len(self._pending_attachments) >= common.MAX_ATTACH:
        self.notify(tr(f"每条消息最多 {common.MAX_ATTACH} 个附件，请分批发送",
                       f"Send up to {common.MAX_ATTACH} attachments per message."), severity="warning")
        return
    raw_path = argument.strip().strip('"').strip("'")
    wd = self.state.get("workdir") or os.getcwd()
    full = raw_path if os.path.isabs(raw_path) else os.path.normpath(os.path.join(wd, raw_path))
    try:
        uploaded = await asyncio.to_thread(self.client.upload, self.room, full)
        self._pending_attachments.append(uploaded)
        self._sync_quote_bar()
        self.notify(
            tr(f"已添加附件：{uploaded.get('name') or os.path.basename(full)}", f"Attached file: {uploaded.get('name') or os.path.basename(full)}"),
            timeout=3,
        )
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)


def _confirm_session_reset(self: "AnYTerminal", target: str, *, draft: str):
    room = self.room
    if not room:
        return
    def on_confirm(confirmed: bool | None):
        if confirmed and self.room == room:
            self.submit(room_path(room, "session/reset"), {"ai": target}, draft=draft)
    self.push_screen(
        ConfirmModal(
            tr("确认重置底层会话", "Confirm Session Reset"),
            tr(
                f"重置 @{target} 的底层上下文会话？聊天记录保留，下轮将开启全新上下文。",
                f"Reset underlying session context for @{target}? Chat history is kept; the next turn starts fresh.",
            ),
            confirm_label=tr("确认重置", "Reset"),
            danger=True,
        ),
        on_confirm,
    )


def show_skills(self: "AnYTerminal", target=""):
    if not self.room:
        return
    ais = self.state.get("ais") or {}
    targets = [target] if target and target in ais else list(ais.keys())
    if not targets:
        self.write(tr("当前会话暂无 AI 成员。", "No AI members in this room."), MUTED_TEXT)
        return
    lines = []
    for ai in targets:
        tools = (ais.get(ai) or {}).get("tools") or {}
        mcp_n = tools.get("mcp", 0)
        plug_n = tools.get("plugins", 0)
        skill_n = tools.get("skills", 0)
        lines.append(
            tr(
                f"@{ai} · MCP {mcp_n} · 插件 {plug_n} · 技能 {skill_n}",
                f"@{ai} · MCP {mcp_n} · Plugins {plug_n} · Skills {skill_n}",
            )
        )
    self.write(tr("当前会话已启用扩展概览：\n", "Enabled extensions in this room:\n") + "\n".join(lines), SILVER)
    self._load_room_skills()


@work(group="skills")
async def _load_room_skills(self: "AnYTerminal"):
    room = self.room
    if not room:
        return
    try:
        res = await self.request(room_path(room, "tools"))
        skills = [(str(s.get("name") or ""), str(s.get("description") or ""))
                  for s in (res.get("skills") or []) if isinstance(s, dict) and s.get("name")]
        if self.room == room and skills:
            self.composer.extra_skills = skills
            self.write(
                tr(
                    "可用技能（可直接输入 /<技能名> 补全）：" + "、".join("/" + n for n, _ in skills[:15]),
                    "Available skills (type /<skill> to complete): " + ", ".join("/" + n for n, _ in skills[:15]),
                ),
                MINT,
            )
    except CliError:
        # Expected: room tools endpoint is optional when agent tools are unavailable
        pass


def open_debate(self: "AnYTerminal", topic, *, resume=False, proposal=None):
    previous = self.state.get("debate") if resume else None
    if resume and (not previous or previous.get("status") in ("running", "summarizing")):
        self.notify(tr("当前没有可继续的论道。", "No debate available to continue."), severity="warning")
        return
    permissions = self.state.get("permissions", {})
    participants = self.state.get("participants", [])
    agents = self.state.get("agents", [])
    members = {a["id"]: a["label"] for a in agents if a["id"] in participants and a.get("kind") != "user"
               and permissions.get(a["id"], {}).get("read") and permissions.get(a["id"], {}).get("post")
               and not self.state.get("ais", {}).get(a["id"], {}).get("handed_off")
               and self.state.get("execution", {}).get(a["id"], {}).get("phase", "ready") == "ready"}
    if not members:
        self.notify(tr("当前会话没有可参加论道的 Agent。", "No eligible agents available for a debate in this room."), severity="warning")
        return
    room = self.room
    draft = self.composer.prompt.text
    action = "debate/continue" if resume else "debate/start"

    pending = self.state.get("debate") or {}

    def start_debate(data):
        if data is not None and pending.get("can_resume"):
            def replace(confirmed):
                if confirmed and room == self.room:
                    data["replace_checkpoint"] = pending["resume_id"]
                    self.submit(room_path(room, action), data, draft=draft)
            self.push_screen(
                ConfirmModal(
                    tr("放弃旧断点？", "Discard Previous Checkpoint?"),
                    tr(
                        "重新讨论可能重复调用已完成成员。保留进度请用 /debate-resume。",
                        "Starting a new debate may re-invoke already completed members. Use /debate-resume to keep progress.",
                    ),
                    danger=True,
                ),
                replace,
            )
            return
        if data is not None:
            self.submit(room_path(room, action), data, draft=draft)

    self.push_screen(DebateForm(members, topic, previous, proposal=proposal), start_debate)


def _latest_pending_proposal(self: "AnYTerminal"):
    statuses = self.state.get("debate_proposals") or {}
    for rec in reversed(getattr(self, "_transcript_records", ()) or ()):
        msg = rec if isinstance(rec, dict) else {}
        prop = msg.get("debate_proposal")
        mid = msg.get("id")
        if isinstance(prop, dict) and type(mid) is int and not msg.get("recalled"):
            st = (statuses.get(str(mid)) or {}).get("status", "pending")
            if st == "pending":
                return mid, prop
    return None, None


def open_debate_proposal(self: "AnYTerminal"):
    mid, prop = self._latest_pending_proposal()
    if prop is None:
        self.notify(tr("当前没有待确认的论道提案。", "No pending debate proposal."), severity="warning")
        return
    self.open_debate(str(prop.get("topic") or ""), resume=False, proposal={**prop, "message_id": mid})


def dismiss_debate_proposal(self: "AnYTerminal"):
    mid, prop = self._latest_pending_proposal()
    if prop is None or mid is None:
        self.notify(tr("当前没有待确认的论道提案。", "No pending debate proposal."), severity="warning")
        return
    self.submit(room_path(self.room, "debate/proposal/dismiss"), {"message_id": mid})


@work(exclusive=True, group="continue-room")
async def continue_current_room(self: "AnYTerminal", title: str = ""):
    if not self.room:
        return
    self.composer.set_text("")
    rid = self.room
    try:
        payload = {"title": title} if title else {}
        res = await asyncio.to_thread(self.client.post, room_path(rid, "continue"), payload)
    except CliError as exc:
        self.notify(str(exc), severity="error")
        return
    new_id = res.get("id")
    if new_id:
        self.notify(tr(f"已续接创建新会话：{res.get('title') or new_id}", f"Created continuation room: {res.get('title') or new_id}"))
        self.select_room(new_id)
        self.render_rooms(await self.request("/api/rooms"))
        self.action_compose_message()


@work(exclusive=True, group="import-session")
async def import_native_session_cmd(self: "AnYTerminal", raw_arg: str = ""):
    self.composer.set_text("")
    parts = raw_arg.split()
    if not parts:
        try:
            res = await asyncio.to_thread(self.client.get, "/api/sessions/import/providers")
        except CliError as exc:
            self.notify(str(exc), severity="error")
            return
        names = ", ".join(f"{p['id']}(T{p['tier']})" for p in (res.get("providers") or []))
        self.notify(tr(f"用法：/import-session <agent> <session_id> [--fork] · 可用：{names}", f"Usage: /import-session <agent> <session_id> [--fork] · Available: {names}"))
        return
    agent_id = parts[0]
    if len(parts) == 1:
        try:
            res = await asyncio.to_thread(self.client.post, "/api/sessions/import/list", {"agent": agent_id, "limit": 8})
        except CliError as exc:
            self.notify(str(exc), severity="error")
            return
        items = res.get("sessions") or []
        if not items:
            self.notify(tr(f"未找到 {agent_id} 可导入的本机原生会话。", f"No importable sessions found for {agent_id}."))
            return
        preview = " | ".join(f"{it['session_id'][:12]}:{it.get('title', '')[:18]}" for it in items[:4])
        self.notify(tr(f"最近会话（用完整 ID 导入）：{preview}", f"Recent sessions: {preview}"))
        return
    sid = parts[1]
    mode = "fork" if "--fork" in parts[2:] else "direct"
    try:
        res = await asyncio.to_thread(self.client.post, "/api/sessions/import", {"agent": agent_id, "session_id": sid, "mode": mode})
    except CliError as exc:
        self.notify(str(exc), severity="error")
        return
    new_id = res.get("id")
    if new_id:
        self.notify(tr(f"已导入会话：{res.get('title') or new_id}", f"Imported session: {res.get('title') or new_id}"))
        self.select_room(new_id)
        self.render_rooms(await self.request("/api/rooms"))
        self.action_compose_message()


def open_debate_resume(self: "AnYTerminal"):
    previous = self.state.get("debate")
    if not previous or not previous.get("can_resume"):
        self.notify(tr("当前没有可从断点恢复的论道。", "No debate checkpoint available to resume."), severity="warning")
        return
    permissions = self.state.get("permissions", {})
    participants = self.state.get("participants", [])
    agents = self.state.get("agents", [])
    members = {a["id"]: a["label"] for a in agents if a["id"] in participants and a.get("kind") != "user"
               and permissions.get(a["id"], {}).get("read") and permissions.get(a["id"], {}).get("post")
               and not self.state.get("ais", {}).get(a["id"], {}).get("handed_off")
               and self.state.get("execution", {}).get(a["id"], {}).get("phase", "ready") == "ready"}
    if not members:
        self.notify(tr("当前会话没有可参加论道的 Agent。", "No eligible agents available for a debate in this room."), severity="warning")
        return
    room = self.room
    draft = self.composer.prompt.text

    def submit_resume(data):
        if data is not None:
            data["resume_id"] = previous.get("resume_id")
            self.submit(room_path(room, "debate/resume"), data, draft=draft)

    self.push_screen(DebateResumeForm(members, previous), submit_resume)


def open_model_picker(self: "AnYTerminal", member):
    if not self.room:
        return
    ais = self.state.get("ais") or {}
    labels = {row["id"]: row["label"] for row in self.state.get("agents", [])}
    participants = self.state.get("participants", [])
    configurable = []
    for pid in participants:
        info = (ais.get(pid) or {}).get("model") or {}
        if info.get("model_supported") or info.get("effort_supported"):
            cur_model = (info.get("model") or info.get("effective_model") or info.get("default_model")
                         or (info.get("observed") or {}).get("model") or tr("默认", "default"))
            cur_effort = (info.get("effort") or info.get("effective_effort") or info.get("default_effort")
                          or (info.get("observed") or {}).get("effort") or "")
            summary = cur_model + ((" · " + effort_label(cur_effort)) if cur_effort else "")
            configurable.append((pid, labels.get(pid, pid), summary))
    if not configurable:
        self.notify(
            tr(
                "这场会话里没有可配置模型的成员。输入 /model 成员 模型 [强度] 手动指定。",
                "No members with configurable models in this room. Use /model <member> <model> [effort] manually.",
            ),
            severity="warning",
        )
        return
    model_info = {pid: (ais.get(pid) or {}).get("model") or {} for pid, _, _ in configurable}
    if member:
        if member not in model_info:
            opts_zh = "、".join(pid for pid, _, _ in configurable)
            opts_en = ", ".join(pid for pid, _, _ in configurable)
            self.notify(
                tr(
                    f"{member} 不在可配置的成员里（可选：{opts_zh}）",
                    f"{member} is not a configurable member (available: {opts_en})",
                ),
                severity="warning",
            )
            return
        start = member
    elif len(configurable) == 1:
        start = configurable[0][0]
    else:
        start = None
    room = self.room

    def picked(result):
        if not result or self.room != room:
            return
        if result.get("refresh"):
            self.submit(room_path(room, "models/refresh"), {"ai": result["ai"]})
            return
        self.submit(room_path(room, "models"), {"ai": result["ai"], "model": result.get("model") or "",
                                                "effort": result.get("effort") or ""})

    self.push_screen(ModelPicker(start, configurable, model_info), picked)


def message_action(self: "AnYTerminal", command, argument, value):
    if command in TASK_ACTIONS:
        return task_action(command, argument, self.state.get("task_branches", {}))
    if command == "relay":
        mid, _, target = argument.partition(" ")
        if not mid.isdecimal() or not target:
            raise CliError(tr("用法 /relay 消息编号 成员", "Usage: /relay <msg_id> <member>"))
        return "dispatch/approve", {"source": int(mid), "target": target.strip().lstrip("@")}
    if command == "adopt":
        previous = self.state.get("debate") or {}
        if not argument.isdecimal() or not previous.get("can_resume"):
            raise CliError(tr("请在未完成的论道中使用 /adopt 补交发言编号", "Use /adopt <msg_id> during an unfinished debate."))
        return "debate/resume", {"resume_id": previous.get("resume_id"), "adopt": [int(argument)]}
    if command == "debate-finish":
        return "debate/finish", {}
    if command in ("stop", "compact"):
        return command, {"ai": argument.strip().lstrip("@")}
    if command in ("approve", "reject"):
        _, approval = self._resolve_approval_target(argument, command)
        return "turn/approval", {"id": approval["id"], "decision": "allow" if command == "approve" else "deny"}
    if command == "wrapup":
        return "wrapup", {}
    if command == "rename":
        title = argument.strip()
        if not title:
            raise CliError(tr("用法 /rename 新会话名称", "Usage: /rename <new_title>"))
        return "rename", {"title": title}
    if command == "undo":
        undone = set(self.state.get("steps_undone") or [])
        steps = [s for s in (self.state.get("steps") or []) if s.get("seq") not in undone]
        if argument.strip():
            if not argument.strip().isdecimal():
                raise CliError(tr("用法 /undo [步骤编号]", "Usage: /undo [step_number]"))
            seq = int(argument.strip())
        elif steps:
            seq = int(steps[-1]["seq"])
        else:
            raise CliError(tr("当前会话暂无可撤回的文件修改步骤。", "No file change steps available to undo in this room."))
        return "undo", {"step": seq}
    if command == "recall":
        if argument.strip():
            if not argument.strip().isdecimal():
                raise CliError(tr("用法 /recall [消息ID]", "Usage: /recall [message_id]"))
            mid = int(argument.strip())
        else:
            mine = [rec for rec in reversed(self._transcript_records)
                    if rec and rec.get("speaker") == "你" and not rec.get("recalled") and rec.get("id") is not None]
            if not mine:
                raise CliError(tr("当前没有可撤回的发言。", "No messages available to recall."))
            mid = int(mine[0]["id"])
        return "recall", {"id": mid}
    if command in ("handoff", "return"):
        target = argument.strip().lstrip("@")
        if not target:
            raise CliError(tr(f"用法 /{command} 成员ID", f"Usage: /{command} <member_id>"))
        return "handoff", {"ai": target, "on": command == "handoff"}
    if command == "model":
        parts = argument.split()
        if len(parts) == 2 and parts[1].lower() == "refresh":
            return "models/refresh", {"ai": parts[0].lstrip("@")}
        if len(parts) not in (2, 3):
            raise CliError(tr("用法 /model 成员 模型 [强度]，或 /model 成员 refresh 刷新索引。", "Usage: /model <member> <model> [effort], or /model <member> refresh."))
        member, model, effort = (parts + [""])[:3]
        member = member.lstrip("@")
        return "models", {"ai": member, "model": "" if model == "default" else model,
                          "effort": "" if effort == "default" else effort}
    if command == "mode":
        raw_mode = argument.strip().lower()
        if not raw_mode:
            next_mode = "discuss" if self.state.get("mode") == "work" else "work"
            return "mode", {"mode": next_mode}
        mode_aliases = {"讨论": "discuss", "干活": "work"}
        resolved_mode = mode_aliases.get(raw_mode, raw_mode)
        if resolved_mode not in ("discuss", "work"):
            raise CliError(tr("用法 /mode [discuss|work]", "Usage: /mode [discuss|work]"))
        return "mode", {"mode": resolved_mode}
    if command == "invite":
        target = argument.strip().lstrip("@")
        contact = next((a for a in self.state.get("agents", []) if a["id"] == target and a["enabled"]), None)
        if contact is None:
            raise CliError(tr("请用 /agents 查看已启用的联系人 ID。", "Run /agents to view enabled contact IDs."))
        if target in self.state.get("participants", []):
            raise CliError(tr("此联系人已经加入会话。", "This contact is already in the room."))
        permissions = {"read": True, "post": True, "trigger": True, **contact.get("default_permissions", {})}
        return "invite", {"contact": target, "permissions": permissions}
    if command == "retry":
        target = argument.strip().lstrip("@")
        ais = self.state.get("ais") or {}
        msg_id = None
        if target:
            info = ais.get(target) or {}
            if isinstance(info.get("failure"), int):
                msg_id = info["failure"]
        else:
            for info in ais.values():
                if isinstance((info or {}).get("failure"), int):
                    msg_id = info["failure"]
                    break
        if msg_id is None:
            raise CliError(tr("当前没有可重试的失败任务。", "No failed turns available to retry."))
        return "turn/retry", {"id": msg_id}
    if command == "perm":
        parts = argument.split()
        if len(parts) != 3:
            raise CliError(
                tr(
                    "用法 /perm 成员 work|files|board|trigger|ws_write|ws_exec on|off 或 /perm 成员 preset discuss|code_only|full_work",
                    "Usage: /perm <member> work|files|board|trigger|ws_write|ws_exec on|off or /perm <member> preset discuss|code_only|full_work",
                )
            )
        target = parts[0].lstrip("@")
        key = parts[1].lower()
        val_str = parts[2].lower()
        if target not in self.state.get("participants", []):
            raise CliError(tr(f"成员 @{target} 不在当前会话中。", f"Member @{target} is not in this room."))
        perms = {pid: dict(cfg) for pid, cfg in (self.state.get("permissions") or {}).items()}
        current = perms.setdefault(target, {})
        if key == "preset":
            from .access import ROLE_PRESETS

            # The connected host knows the member kind. Its registry need not
            # match the one on the device running this terminal.
            caps = (self.state.get("driver_capabilities") or {}).get(target) or {}
            room_contact: dict[str, Any] = next((a for a in self.state.get("agents") or [] if a.get("id") == target), {})
            kind = caps.get("kind") or (
                "human" if room_contact.get("kind") == "user" else
                "shared_agent" if room_contact.get("identity_kind") == "shared_agent" or room_contact.get("share_id") else
                "agent"
            )
            presets = ROLE_PRESETS.get(kind, {})
            available = caps.get("presets") or list(presets)
            if val_str not in presets or val_str not in available:
                raise CliError(tr("可选预设：", "Available presets: ") + ", ".join(available))
            selected = dict(presets[val_str]["perms"])
            if kind == "agent":
                # These are independent switches. A role change must not
                # implicitly grant file sharing or restore a disabled handoff.
                for field in ("board", "files", "trigger"):
                    if field in current:
                        selected[field] = current[field]
            perms[target] = selected
            return "members", {"participants": list(self.state.get("participants") or []), "permissions": perms}
        if key not in ("read", "post", "trigger", "board", "files", "work", "ws_write", "ws_exec", "summon", "handoff"):
            raise CliError(
                tr(
                    "可调整权限项：work、ws_write、ws_exec、files、board、trigger、read、post",
                    "Adjustable permissions: work, ws_write, ws_exec, files, board, trigger, read, post",
                )
            )
        if val_str not in ("on", "off", "true", "false", "1", "0"):
            raise CliError(tr("开关请填 on 或 off。", "Value must be on or off."))
        enabled = val_str in ("on", "true", "1")
        if key == "work" and not enabled:
            current.pop("ws_write", None)
            current.pop("ws_exec", None)
        if key in ("trigger", "summon", "handoff"):
            current.pop("summon", None)
            current.pop("handoff", None)
        current[key] = enabled
        return "members", {"participants": list(self.state.get("participants") or []), "permissions": perms}
    if command == "announce":
        return "announcement", {"text": argument}
    if command == "note":
        if not argument:
            raise CliError(tr("用法 /note 公告内容", "Usage: /note <text>"))
        return "board", {"op": "add", "kind": "note", "text": argument}
    if command == "todo":
        if not argument:
            raise CliError(tr("用法 /todo 待办内容", "Usage: /todo <text>"))
        return "board", {"op": "add", "kind": "todo", "text": argument}
    if command == "done":
        if not argument.isascii() or not argument.isdecimal() or len(argument) > 15:
            raise CliError(tr("用法 /done 待办编号", "Usage: /done <todo_id>"))
        return "board", {"op": "done", "id": int(argument)}
    if command == "undone":
        if not argument.isascii() or not argument.isdecimal() or len(argument) > 15:
            raise CliError(tr("用法 /undone 待办编号", "Usage: /undone <todo_id>"))
        return "board", {"op": "undone", "id": int(argument)}
    if command == "board-del":
        if not argument.isascii() or not argument.isdecimal() or len(argument) > 15:
            raise CliError(tr("用法 /board-del 条目编号", "Usage: /board-del <item_id>"))
        return "board", {"op": "del", "id": int(argument)}
    payload: dict[str, Any] = {"text": value}
    branch = self.state.get("task_branches") or {}
    if branch.get("revision"):
        payload.update(branch_id=branch["active"], branch_rev=branch["revision"])
    if command == "preview":
        payload["text"] = argument
        payload["suggest"] = True
    if command in ("silent", "to"):
        names, _, text = argument.partition(" ") if command == "to" else ("", "", argument)
        if not text.strip() or (command == "to" and not names):
            raise CliError(tr("请输入消息内容", "Please enter a message."))
        payload.update(text=text, targets=[a.lstrip("@") for a in names.split(",")] if names else [])
    if self._pending_reply is not None:
        payload["reply_to"] = self._pending_reply
    if self._pending_attachments:
        payload["attachments"] = list(self._pending_attachments)
    return ("dispatch/preview" if command == "preview" else "dispatch/send" if "targets" in payload else "send"), payload


@work(group="send")
async def submit(self: "AnYTerminal", path, data, *, draft=None, created=False, project_created=False, handoff=None,
                 restore_recall_draft=False, clear_pending_send=False):
    if self.sending:
        return
    self.sending = True
    room = self.room
    try:
        if clear_pending_send or created:
            attempt = self._send_attempts.get(path)
            if not attempt or attempt[0] != data:
                attempt = (data, secrets.token_hex(16))
                self._send_attempts[path] = attempt
            data = {**data, "request_id": attempt[1]}
        if created:
            self.notify(tr("正在创建会话…", "Creating session…"), timeout=2)
            try:
                result = await self.request(path, data)
            except CliError as exc:
                if exc.status and exc.status < 500:
                    raise
                status = await self.request("/api/rooms/new/status", {"request_id": data["request_id"]})
                if status.get("state") != "created":
                    raise CliError(tr("结果待确认。核对列表后按 Ctrl+N 可恢复表单并重试。", "Unconfirmed. Check the list, then press Ctrl+N to recover the form and retry.")) from exc
                result = status
        elif path == "/api/discovery/connect":
            result = await self.connect_harness(data)
        elif path == "/api/invites":
            options = await asyncio.to_thread(share_options, self.client.call, data["base"])
            result = await asyncio.to_thread(share_room, self.client.call, data["room"], options)
        else:
            result = await self.request(path, data)
        if path.endswith("/dispatch/preview"):
            targets_zh = "、".join(result["targets"]) or "无人，仅记录"
            targets_en = ", ".join(result["targets"]) or "no one (log only)"
            prefix_zh = "主答离线，本机替补 " if result.get("backup") else "预计唤醒 "
            prefix_en = "Lead offline; local backup: " if result.get("backup") else "Will trigger: "
            self.write(result.get("wait_hint") or tr(prefix_zh + targets_zh, prefix_en + targets_en), MINT)
            if suggestion := result.get("suggestion"):
                ai = suggestion["target"]
                self.write(
                    tr(
                        f"本地建议 · {suggestion['topic']} · 可用 /to {ai} 消息 只叫这位成员",
                        f"Local suggestion · {suggestion['topic']} · use /to {ai} <message> to target this member",
                    )
                    if ai
                    else tr("暂无明确人选，沿用房间规则。", "No specific suggestion; using room routing rules."),
                    MINT,
                )
            return
        if clear_pending_send or created:
            self._send_attempts.pop(path, None)
        if clear_pending_send and room == self.room:
            self._pending_reply = None
            self._pending_attachments.clear()
            self._sync_quote_bar()
        if draft is not None:
            if room == self.room and self.composer.prompt.text == draft:
                self.composer.set_text("")
            elif room != self.room and self.drafts.get(room) == draft:
                self.drafts[room] = ""
        if restore_recall_draft and isinstance(result, dict):
            restored_text = str((result.get("draft") or {}).get("text") or "")
            if restored_text:
                if room == self.room and not self.composer.prompt.text.strip():
                    self.composer.set_text(restored_text)
                elif room != self.room and not (self.drafts.get(room) or "").strip():
                    self.drafts[room] = restored_text
        if path.endswith("/dispatch/semantic"):
            stats = result["stats"]
            mode = {"off": tr("关闭", "Off"), "shadow": tr("仅对比", "Shadow"), "suggest": tr("发送前建议", "Suggest before send")}[result["mode"]]
            unassigned = tr("未指定", "unassigned")
            topics = " · ".join(f"{k} {label} {result['owners'].get(k, unassigned)}" for k, label in result["topics"].items())
            self.write(
                tr(
                    f"话题选人 · {mode} · 仅自由讨论 · 不自动改派\n{topics}\n"
                    f"本轮设置下已对比 {stats['evaluated']} 条，建议 {stats['suggested']} 条，"
                    f"与手选一致 {stats['agreed']}/{stats['manual']}，额外模型调用 0 次",
                    f"Topic routing · {mode} · free discussion only · never auto-reroutes\n{topics}\n"
                    f"Evaluated {stats['evaluated']}, suggested {stats['suggested']}, "
                    f"matched manual {stats['agreed']}/{stats['manual']}, 0 extra model calls",
                ),
                MINT,
            )
        elif path.endswith("/dispatch/branch"):
            rows = [tr("当前分支 " + (result["active"] or "主线"), "Active branch: " + (result["active"] or "main"))]
            rows.extend(f"{b['name']} · {b['id']}" for b in result["items"])
            self.write("\n".join(rows), MINT)
            if room == self.room:
                self.state["task_branches"] = result
        elif path.endswith("/dispatch/check"):
            self.write(
                result.get("message")
                or "\n".join(
                    f"{x['name']} · {tr('待复核', 'Needs recheck') if x['status'] == 'recheck' else tr('曾验证通过', 'Verified')} · {', '.join(x['files'])}"
                    for x in result.get("items", [])
                )
                or tr("当前任务尚无基准", "No verification baselines recorded yet."),
                MINT,
            )
        elif project_created:
            project = result["project"]
            self.render_rooms(await self.request("/api/rooms"))
            self.open_room_form(project["id"])
        elif created:
            self.select_room(result["id"])
            self.render_rooms(await self.request("/api/rooms"))
            self.action_compose_message()
        elif path == "/api/agents":
            from .terminal_pickers import AgentsModal
            agents_list = list(result.get("agents") or [])
            room_now = self.room

            def _after_agents(choice):
                if not choice:
                    return
                act = choice.get("action")
                cid = choice.get("id") or ""
                if act == "add":
                    def _do_add_contact(sel) -> None:
                        if sel:
                            self.submit("/api/agents/add", {"spec": external_contact(sel[1], sel[0])})
                    self.push_screen(ContactForm(), _do_add_contact)
                elif act == "wizard":
                    from .terminal_device_center import ExternalAgentWizardModal
                    self.push_screen(ExternalAgentWizardModal(self.client, room_id=self.room or "", prefill=cid))
                elif act == "invite" and cid and room_now and self.room == room_now:
                    contact = next((a for a in agents_list if a.get("id") == cid), None)
                    perms = {"read": True, "post": True, "trigger": True, **(contact.get("default_permissions", {}) if contact else {})}
                    self.submit(room_path(room_now, "invite"), {"contact": cid, "permissions": perms})

            self.push_screen(
                AgentsModal(agents_list, in_room=bool(self.room), participants=list(self.state.get("participants") or [])),
                _after_agents,
            )
        elif path == "/api/agents/add":
            contact = data["spec"]["id"]
            label = data["spec"]["label"]
            self.show_result(
                tr("联系人", "Contacts"),
                tr(f"已添加联系人「{label}」（/invite {contact}）", f"Added contact '{label}' (/invite {contact})"),
            )
            if self.room:
                selected = self.room
                state = await self.request(room_path(selected, "state"))
                if self.room == selected:
                    self.render_state(state)
        elif path == "/api/invites":
            if room == self.room:
                self.write(tr(f"邀请链接（有效期 7 天）\n{result['url']}", f"Invite link (valid for 7 days)\n{result['url']}"), "cyan")
            else:
                self.notify(result["url"], title=tr(f"会话 {room} 的邀请链接", f"Invite link for room {room}"), markup=False, timeout=45)
        elif path == "/api/discovery/scan":
            self.discovered = {}
            detected = list(result.get("detected") or [])
            for item in detected:
                options = item.get("options", [])
                level = str(item.get("level") or "")
                modes = ["cli"] if any(mode in CLI_VIAS for mode in options) else []
                if "acp" in options:
                    modes.append("acp")
                if "mcp" in options or level == "mcp":
                    modes.append("mcp")
                if "bridge" in options or level == "bridge":
                    modes.append("bridge")
                if modes:
                    self.discovered[item["id"]] = item.get("desktop_label") if (level in ("mcp", "bridge") and item.get("desktop_label")) else item["label"]
            from .terminal_pickers import ScanConnectModal

            def _after_scan(picked):
                if picked and picked.get("id") and picked.get("via"):
                    payload = {"id": picked["id"], "via": picked["via"]}
                    if picked.get("trust_path"):
                        payload["trust_path"] = picked["trust_path"]
                    self.submit("/api/discovery/connect", payload)

            self.push_screen(
                ScanConnectModal(detected, rescan_cb=lambda: self.request("/api/discovery/scan", {})),
                _after_scan,
            )
        elif path == "/api/discovery/connect":
            cid = result["id"]
            via_used = str(result.get("via") or "")
            msg = result.get("msg") or tr("接入成功", "Connected")
            if via_used == "mcp" or result.get("staged"):
                lines = [f"{cid}  ·  {msg}"]
                instr = str(result.get("standby_instruction") or "").strip()
                prompt = str(result.get("standby_prompt") or "").strip()
                if instr and instr != msg:
                    lines.append(instr)
                if prompt:
                    lines.append(tr(f"待命指令：{prompt}", f"Standby command: {prompt}"))
                lines.append(tr(
                    f"完成重启/待命后，用 /invite {cid} 加入会话即可自动响应。",
                    f"After restarting / starting standby in the desktop app, run /invite {cid} to add it to a room.",
                ))
                self.show_result(tr("桌面端 MCP 接入", "Desktop MCP Connect"), "\n".join(lines))
            else:
                self.show_result(
                    tr("本机接入", "Local Connect"),
                    tr(
                        f"{cid}  ·  {msg}\n用 /invite {cid} 加入会话。",
                        f"{cid}  ·  {msg}\nUse /invite {cid} to add to a room.",
                    ),
                )
            if self.room:
                selected = self.room
                state = await self.request(room_path(selected, "state"))
                if self.room == selected:
                    self.render_state(state)
        elif handoff:
            state = await self.request(room_path(room, "state"))
            if self.room == room:
                command = state.get("ais", {}).get(handoff, {}).get("cmd")
                if command:
                    self.write(
                        tr(
                            f"在另一个终端运行\n{command}\n完成后在这里输入 /return {handoff}",
                            f"Run in another terminal:\n{command}\nWhen done, run /return {handoff} here.",
                        ),
                        "cyan",
                    )
    except CliError as error:
        self.notify(plain(error), severity="error", markup=False)
    finally:
        self.sending = False


@work(group="cli-update")
async def run_cli_update(self: "AnYTerminal", *, install: bool):
    if self.updating_cli:
        return
    self.updating_cli = True
    self.notify(tr("正在检查 AnY CLI 更新…", "Checking for AnY CLI updates…"), timeout=1)
    try:
        result = await asyncio.to_thread(cli_updater.check)
        state = result.get("state")
        if state == "error":
            msg = tr(
                f"检查 AnY CLI 更新失败：{result.get('error') or '请检查网络后重试'}",
                f"Failed to check for AnY CLI updates: {result.get('error') or 'please check your network and retry'}",
            )
            self.show_result(tr("AnY CLI 更新", "AnY CLI Update"), msg)
            self.notify(plain(msg), severity="error", markup=False)
            return
        if state != "available":
            msg = tr(f"AnY CLI 已是最新版本（v{result.get('current')}）", f"AnY CLI is up to date (v{result.get('current')})")
            self.show_result(tr("AnY CLI 更新", "AnY CLI Update"), msg)
            return

        notes = f"\n{result['notes']}" if result.get("notes") else ""
        if not install:
            hint = (
                tr("\nEnter 立即更新", "\nPress Enter to update")
                if result.get("can_install")
                else tr("\n源码模式，请运行 git pull", "\nSource mode: run git pull")
            )
            summary = tr(
                f"发现 AnY CLI 新版本 v{result['latest']}（当前 v{result['current']}）{notes}{hint}",
                f"New AnY CLI version available: v{result['latest']} (current v{result['current']}){notes}{hint}",
            )
            from .terminal_settings import UpdateModal
            def _after_update_modal(do_install: bool | None) -> None:
                if do_install:
                    self.run_cli_update(install=True)
            self.push_screen(
                UpdateModal(summary, can_install=bool(result.get("can_install"))),
                _after_update_modal,
            )
            return

        if not result.get("can_install") or not result.get("release"):
            msg = tr(
                f"发现新版本 v{result['latest']}（当前 v{result['current']}），源码模式请运行 git pull。",
                f"v{result['latest']} available (current v{result['current']}). Run git pull to update.",
            )
            self.show_result(tr("AnY CLI 更新", "AnY CLI Update"), msg)
            return

        self.notify(tr(f"正在下载并安装 AnY CLI v{result['latest']}…", f"Downloading and installing AnY CLI v{result['latest']}…"))
        installed = await asyncio.to_thread(cli_updater.install_update, result["release"])
        msg = tr(
            f"AnY CLI 已更新至 v{installed['installed']}（{installed['commit'][:7]}），重启 any 生效。",
            f"AnY CLI updated to v{installed['installed']} ({installed['commit'][:7]}). Restart `any` to apply.",
        )
        self.show_result(tr("AnY CLI 更新", "AnY CLI Update"), msg)
        self.notify(tr("更新完成，重启 any 生效", "Update complete; restart `any`"), timeout=6)
    except Exception as error:
        msg = tr(f"AnY CLI 更新失败：{error}", f"AnY CLI update failed: {error}")
        self.show_result(tr("AnY CLI 更新", "AnY CLI Update"), msg)
        self.notify(plain(msg), severity="error", markup=False)
    finally:
        self.updating_cli = False
