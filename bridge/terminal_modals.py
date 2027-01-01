"""Session, account and collaboration dialogs."""
import asyncio
import json
from threading import Event
from urllib.parse import quote, urlsplit
import logging
import os
import secrets
from typing import Any

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, OptionList, Select, SelectionList, Static
from textual.widgets.option_list import Option

from .cli import CliError
from .cli_remote import cli_home
from .i18n import tr
from .terminal_filter import filter_tui_rooms
from .terminal_filter import parse_room_filter_query as parse_room_filter_query
from .terminal_input import COMMANDS, HOME_COMMANDS, HOME_TOOLS, plain
from .terminal_widgets import (
    room_status,
)


class SessionSearch(Input):
    BINDINGS = [("up", "previous_room"), ("down", "next_room")]

    def action_previous_room(self):
        self.screen.query_one(OptionList).action_cursor_up()

    def action_next_room(self):
        self.screen.query_one(OptionList).action_cursor_down()


class HomeSearch(SessionSearch):
    BINDINGS = [Binding("tab", "complete", priority=True), ("escape", "clear_search")]

    def check_action(self, action, parameters):
        if action == "complete":
            return self.value.startswith("/")
        return super().check_action(action, parameters)

    def action_complete(self):
        option = self.screen.query_one("#rooms", OptionList).highlighted_option
        if option and option.id:
            self.value = option.id
            command = COMMANDS.get(self.value[1:])
            if command and command.arguments:
                self.value += " "
            self.cursor_position = len(self.value)

    def action_clear_search(self):
        self.clear()
        self.display = False
        self.screen.query_one("#rooms").focus()


class HomeResult(ModalScreen):
    BINDINGS = [("escape", "close"), ("enter", "close")]
    DEFAULT_CSS = """
    HomeResult { align: center middle; }
    #result-panel { width: 82; max-width: 94%; height: auto; max-height: 88%;
                    background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #result-scroll { height: auto; max-height: 60vh; margin: 1 0; }
    #result-hint { color: $text-muted; }
    """

    def __init__(self, heading, text):
        super().__init__()
        self.heading = heading
        self.text = plain(text)

    def compose(self):
        with Vertical(id="result-panel"):
            yield Label(self.heading, classes="heading")
            with VerticalScroll(id="result-scroll"):
                yield Static(self.text, id="result-text", markup=False)
            yield Static("", id="result-hint")

    def action_close(self):
        self.dismiss()


class ContactForm(ModalScreen):
    BINDINGS = [("escape", "back")]
    DEFAULT_CSS = """
    ContactForm { align: center middle; }
    #contact-panel { width: 64; max-width: 96%; height: auto; background: $any-modal-bg;
                     border: $any-border $any-border-color; padding: 1 2; }
    #contact-type { border: none; height: 4; margin: 1 0; }
    #contact-name { margin: 1 0; }
    #contact-hint { color: $text-muted; }
    """

    def __init__(self, kind="", name=""):
        super().__init__()
        self.kind, self.initial_name = kind, name

    def compose(self):
        with Vertical(id="contact-panel"):
            yield Label(tr("添加联系人", "Add Contact"), id="contact-title", classes="heading")
            yield OptionList(Option(tr("其他设备上的 Agent", "Agent on another device"), id="agent"),
                             Option(tr("人类协作者", "Human collaborator"), id="user"), id="contact-type")
            yield Input(self.initial_name, placeholder=tr("输入显示名称", "Enter display name"), id="contact-name")
            yield Static(id="contact-hint")

    def on_mount(self):
        self.step(self.kind)

    def step(self, kind):
        self.kind = kind
        options = self.query_one(OptionList)
        name = self.query_one(Input)
        options.display, name.display = not kind, bool(kind)
        label = {
            "agent": tr("其他设备上的 Agent", "Agent on another device"),
            "user": tr("人类协作者", "Human collaborator"),
        }.get(kind)
        self.query_one("#contact-title", Label).update(tr("添加联系人", "Add Contact") + (f"  /  {label}" if label else ""))
        self.query_one("#contact-hint", Static).update(
            "" if kind else tr("本机 AI 请用 /scan", "For local AI tools, use /scan")
        )
        (name if kind else options).focus()

    @on(OptionList.OptionSelected)
    def choose(self, event):
        self.step(event.option_id)

    @on(Input.Submitted)
    def save(self, event):
        if event.value.strip() and self.kind:
            self.dismiss((self.kind, event.value.strip()))
        else:
            self.notify(tr("请先输入显示名称", "Please enter a display name."), severity="warning")

    def action_back(self):
        if self.kind:
            self.step("")
        else:
            self.dismiss(None)


BOARD_SECTIONS = {
    "goal": "会议目标",
    "todo": "待办",
    "notes": "公告",
    "done": "已完成",
    "files": "正在修改的文件",
    "debate": "论道进度与议题",
    "git": "工作目录与 Git",
    "members": "成员与模型",
}


def board_sections() -> dict[str, str]:
    return {
        "goal": tr("会议目标", "Room Goal"),
        "todo": tr("待办", "To-Do"),
        "notes": tr("公告", "Notes"),
        "done": tr("已完成", "Completed"),
        "files": tr("正在修改的文件", "Modified Files"),
        "debate": tr("论道进度与议题", "Debate Progress & Topic"),
        "git": tr("工作目录与 Git", "Workdir & Git"),
        "members": tr("成员与模型", "Members & Models"),
    }


def read_board_sections():
    try:
        data = json.loads((cli_home() / "board.json").read_text(encoding="utf8"))
        if isinstance(data, list):
            selected = {key for key in BOARD_SECTIONS if key in data}
            if selected:
                return selected
    except FileNotFoundError:
        return set(BOARD_SECTIONS)
    except (OSError, ValueError) as error:
        logging.getLogger(__name__).warning(
            tr("无法读取看板设置，使用默认栏目 · %s", "Failed to read board settings; using defaults · %s"),
            error,
        )
        return set(BOARD_SECTIONS)
    logging.getLogger(__name__).warning(
        tr("看板设置没有有效栏目，使用默认栏目", "No valid sections in board settings; using defaults")
    )
    return set(BOARD_SECTIONS)


class BoardSettings(ModalScreen):
    BINDINGS = [Binding("enter", "apply", priority=True), ("escape", "cancel")]
    DEFAULT_CSS = """
    BoardSettings { align: center middle; }
    #board-settings { width: 56; max-width: 96%; height: 20; max-height: 95%;
                      padding: 1 2; background: $any-modal-bg; border: $any-border $any-border-color; }
    #board-fields { height: 1fr; margin: 1 0; background: $any-modal-bg; border: none; }
    #board-fields:focus { border: none; }
    """

    def __init__(self, selected):
        super().__init__()
        self.selected = selected

    def compose(self):
        with Vertical(id="board-settings"):
            yield Label(tr("看板设置", "Board Settings"), classes="heading")
            yield SelectionList[str](*[(label, key, key in self.selected)
                                       for key, label in board_sections().items()], id="board-fields")

    def action_apply(self):
        selected = self.query_one(SelectionList).selected
        if not selected:
            self.notify(tr("请至少选择一项。", "Please select at least one section."), severity="warning")
            return
        path = cli_home() / "board.json"
        tmp = path.with_suffix("." + secrets.token_hex(6))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(selected), encoding="utf8")
            tmp.replace(path)
        except OSError as exc:
            self.notify(tr(f"无法保存设置 · {exc}", f"Unable to save settings · {exc}"), severity="error", markup=False)
            return
        self.dismiss(set(selected))

    def action_cancel(self):
        self.dismiss()


class SessionPicker(ModalScreen):
    BINDINGS = [("escape", "cancel")]

    def __init__(self, rooms, projects, current):
        super().__init__()
        self.rooms = rooms
        self.projects = {p["id"]: p["name"] for p in projects}
        self.current = current

    def compose(self):
        with Vertical(id="session-picker"):
            yield Label(tr("筛选与切换会话", "Filter & Switch Rooms"), classes="heading")
            yield SessionSearch(
                placeholder=tr("搜索或筛选（p: / @ / m: / s:）", "Search or filter (p: / @ / m: / s:)"),
                id="session-search",
            )
            yield OptionList(compact=True, id="session-results")

    def on_mount(self):
        self.filter_rooms("")
        self.query_one(SessionSearch).focus()

    @on(Input.Changed, "#session-search")
    def update_search(self, event):
        self.filter_rooms(event.value)

    def filter_rooms(self, value):
        results = []
        for item in filter_tui_rooms(self.rooms, self.projects, value):
            project = self.projects.get(item.get("project"), tr("独立会话", "Standalone"))
            status, color = room_status(item)
            marker = "› " if item["id"] == self.current else "  "
            mode_tag = tr("  干活", "  Work") if item.get("mode") == "work" else ""
            results.append(Option(Text.assemble(marker + plain(item["title"]), ("  " + plain(project), "dim"),
                                                (mode_tag, "dim"), ("  " + status, color)), id=item["id"]))
        options = self.query_one(OptionList)
        options.set_options(results or [Option(tr("没有匹配的会话或项目", "No matching rooms or projects"), disabled=True)])
        options.highlighted = 0 if results else None

    @on(Input.Submitted, "#session-search")
    def submit_search(self):
        option = self.query_one(OptionList).highlighted_option
        if option is not None:
            self.dismiss(option.id)

    @on(OptionList.OptionSelected, "#session-results")
    def choose(self, event):
        self.dismiss(event.option_id)

    def action_cancel(self):
        self.dismiss()


CLI_EFFORT_LABELS = {"none": "关闭", "minimal": "最低", "low": "低", "medium": "中", "high": "高", "xhigh": "很高", "max": "最高"}
CLI_EFFORT_DESCS = {
    "none": "不额外思考，最快最省",
    "minimal": "几乎不思考，只答最直接的",
    "low": "轻度思考，简单任务更快更省",
    "medium": "速度与思考深度平衡",
    "high": "深入思考，复杂任务更稳",
    "xhigh": "更深的推理，耗时明显增加",
    "max": "最大思考预算，最慢",
}


def effort_label(level: str) -> str:
    labels = {
        "none": tr("关闭", "Off"),
        "minimal": tr("最低", "Minimal"),
        "low": tr("低", "Low"),
        "medium": tr("中", "Medium"),
        "high": tr("高", "High"),
        "xhigh": tr("很高", "Very High"),
        "max": tr("最高", "Max"),
    }
    return labels.get(level, level)


def effort_desc(level: str) -> str:
    descs = {
        "none": tr("最快", "Fastest"),
        "minimal": tr("极简", "Minimal"),
        "low": tr("轻度", "Light"),
        "medium": tr("平衡", "Balanced"),
        "high": tr("深入", "Deep"),
        "xhigh": tr("更深", "Deeper"),
        "max": tr("最高预算", "Max budget"),
    }
    return descs.get(level, "")


class ModelPicker(ModalScreen):
    """Claude Code 风格的模型 / 思考强度选择器：方向键移动，Enter 确认，Esc 返回或取消。"""

    BINDINGS = [("escape", "back")]

    def __init__(self, member, members, model_info):
        super().__init__()
        self.member = member          # 已选成员 id；None 表示先选成员
        self.members = members        # [(id, label, summary)] 可配置成员
        self.model_info = model_info  # member -> model dict（state.ais[pid].model）
        self.step = "member" if member is None else "model"
        self.model = None             # 模型步选中的模型
        self.result = None

    def label_of(self, pid):
        return next((label for mid, label, _ in self.members if mid == pid), pid)

    @staticmethod
    def current_of(info):
        cur_model = (info.get("model") or info.get("effective_model") or info.get("default_model")
                     or (info.get("observed") or {}).get("model") or "")
        cur_effort = (info.get("effort") or info.get("effective_effort") or info.get("default_effort")
                      or (info.get("observed") or {}).get("effort") or "")
        return cur_model, cur_effort

    def compose(self):
        with Vertical(id="model-picker"):
            yield Label("", classes="heading", id="mp-heading")
            yield Static("", id="mp-sub", markup=False)
            yield OptionList(compact=True, id="mp-options")
            yield Static("", id="mp-hint", markup=False)

    def on_mount(self):
        self.render_step()
        self.query_one(OptionList).focus()

    def render_step(self):
        heading = self.query_one("#mp-heading", Label)
        sub = self.query_one("#mp-sub", Static)
        menu = self.query_one(OptionList)
        options = []
        current_at = [-1]
        if self.step == "member":
            heading.update(tr("选择 AI 成员", "Select AI Member"))
            sub.update("")
            for pid, label, summary in self.members:
                options.append(Option(Text.assemble((plain(label), "bold"), ("  " + plain(summary), "dim")), id=pid))
        elif self.step == "model":
            info = self.model_info.get(self.member, {})
            cur_model, _ = self.current_of(info)
            member_label = self.label_of(self.member)
            heading.update(tr(f"{member_label}：选择模型", f"{member_label}: Select Model"))
            sub.update(tr("当前：" + (cur_model or "默认"), "Current: " + (cur_model or "default")))
            models = list(info.get("models") or [])
            if cur_model and cur_model not in models:
                models.insert(0, cur_model)
            labels = info.get("model_labels") or {}
            for name in models:
                marker = "● " if name == cur_model else "○ "
                tag = labels.get(name, "")
                options.append(Option(Text.assemble((marker + plain(name), "bold" if name == cur_model else ""),
                                                    ("  " + plain(tag), "dim")), id="m:" + name))
                if name == cur_model:
                    current_at[0] = len(options) - 1
            options.append(Option(Text.assemble((tr("↻ 刷新模型索引", "↻ Refresh model catalog"), "dim")), id="m:refresh"))
        else:
            info = self.model_info.get(self.member, {})
            _, cur_effort = self.current_of(info)
            efforts = (info.get("efforts_by_model") or {}).get(self.model, []) or list(info.get("efforts") or [])
            member_label = self.label_of(self.member)
            heading.update(tr(f"{member_label}：选择思考强度", f"{member_label}: Select Reasoning Effort"))
            sub.update(
                tr(
                    "模型：" + (self.model or "默认") + " · 当前强度：" + (effort_label(cur_effort) or "默认"),
                    "Model: " + (self.model or "default") + " · Current effort: " + (effort_label(cur_effort) or "default"),
                )
            )
            for level in efforts:
                marker = "● " if level == cur_effort else "○ "
                label = effort_label(level)
                desc = effort_desc(level)
                options.append(Option(Text.assemble((marker + plain(label) + " ", "bold" if level == cur_effort else ""),
                                                    (plain(level), "dim"), ("  " + plain(desc), "dim")), id="e:" + level))
                if level == cur_effort:
                    current_at[0] = len(options) - 1
        menu.set_options(options or [Option(tr("没有可选项", "No options available"), disabled=True)])
        menu.highlighted = (current_at[0] if current_at[0] >= 0 else 0) if options else None

    @on(OptionList.OptionSelected, "#mp-options")
    def choose(self, event):
        oid = event.option_id or ""
        if self.step == "member":
            self.member = oid
            self.step = "model"
            info = self.model_info.get(self.member, {})
            if not info.get("model_supported") and info.get("effort_supported"):
                models = list(info.get("models") or [])
                cur, _ = self.current_of(info)
                self.model = cur or (models[0] if models else "")
                self.step = "effort"
            elif not info.get("model_supported") and not info.get("effort_supported"):
                self.dismiss(None)
                return
            self.render_step()
            return
        if self.step == "model":
            if oid == "m:refresh":
                self.dismiss({"ai": self.member, "refresh": True})
                return
            self.model = oid[2:]
            info = self.model_info.get(self.member, {})
            efforts = (info.get("efforts_by_model") or {}).get(self.model, []) or list(info.get("efforts") or [])
            if info.get("effort_supported") and efforts:
                self.step = "effort"
                self.render_step()
            else:
                self.dismiss({"ai": self.member, "model": self.model, "effort": ""})
            return
        self.dismiss({"ai": self.member, "model": self.model or "", "effort": oid[2:]})

    def action_back(self):
        if self.step == "effort":
            info = self.model_info.get(self.member, {})
            if info.get("model_supported"):
                self.step = "model"
                self.render_step()
                return
            if self.member is not None and len(self.members) > 1:
                self.step = "member"
                self.render_step()
                return
            self.dismiss(None)
            return
        if self.step == "model" and len(self.members) > 1:
            self.step = "member"
            self.render_step()
            return
        self.dismiss(None)


class HelpModal(ModalScreen):
    def __init__(self, *, home=False):
        super().__init__()
        self.home = home

    BINDINGS = [("escape", "close", "关闭"), ("q", "close", "关闭"), ("f1", "close", "关闭")]

    def compose(self):
        lines = [
            tr("导航", "Navigation"),
            tr(
                "  F1 帮助弹窗 · F2 会话列表 · F3/Tab 右侧看板 · F4 账号与设备 · F6 主机 · Ctrl+R 搜索切换",
                "  F1 Help · F2 Rooms · F3/Tab Board · F4 Account & Devices · F6 Hosts · Ctrl+R Switch Room",
            ),
            tr(
                "  Ctrl+N 新建会话 · Ctrl+F 会话内搜索 · PageUp/PageDown 翻看历史",
                "  Ctrl+N New Room · Ctrl+F Find in Room · PageUp/PageDown Scroll History",
            ),
            tr(
                "  首页输入文字搜索 · / 命令 · Enter 打开 · Ctrl+N 新建 · Alt+A 归档 · Alt+X 删除",
                "  Home: type to search · / commands · Enter open · Ctrl+N new · Alt+A archive · Alt+X delete",
            ),
            tr(
                "  F5 看板设置 · PgUp/PgDn 翻看已打开的看板 · F9 展开论道 · Ctrl+L 回到输入",
                "  F5 Board Settings · PgUp/PgDn Scroll Board · F9 Expand Debate · Ctrl+L Focus Input",
            ),
            "",
            tr("对话", "Conversation"),
            tr(
                "  会话内：Enter 发送 · Shift+Enter 换行 · F7 批准 / F8 拒绝 · 双按 Esc 停止",
                "  In room: Enter Send · Shift+Enter Newline · F7 Approve / F8 Reject · Double Esc Stop",
            ),
            tr(
                "  跨设备会话：首页直接打开同账号主机上的会话，不影响默认主机（any use）",
                "  Cross-device rooms: open rooms on same-account hosts from Home without changing default host (any use)",
            ),
            tr(
                "  完整 CLI 使用文档：https://jun-genyan.github.io/AnY_Agents_and_You/cli.html",
                "  Full CLI docs: https://jun-genyan.github.io/AnY_Agents_and_You/cli.html",
            ),
            "",
            tr("系统命令行", "Shell Commands"),
            tr(
                "  any rooms --all-hosts              — 查看本机与同账号所有主机的会话",
                "  any rooms --all-hosts              — List rooms across local & same-account hosts",
            ),
            tr(
                "  any open --host <主机> --room <ID>  — 临时打开指定主机上的会话",
                "  any open --host <host> --room <ID> — Temporarily open a room on a specific host",
            ),
            tr(
                "  any host status|start|stop|enable  — 管理无界面常驻主机后台",
                "  any host status|start|stop|enable  — Manage headless background host daemon",
            ),
            tr(
                "  any workspace policy --mode ...    — 配置本机跨设备共享模式",
                "  any workspace policy --mode ...    — Configure local cross-device sharing mode",
            ),
            tr(
                "  any lang [auto|zh-CN|en]           — 查看或永久切换 CLI / TUI 语言（也支持 --lang / ANY_LANG）",
                "  any lang [auto|zh-CN|en]           — View or set CLI / TUI language (also --lang / ANY_LANG)",
            ),
            "",
            tr("终端内命令", "TUI Commands"),
        ]
        home = self.home
        lines.append(tr("  首页命令", "  Home Commands") if home else tr("  会话命令", "  Room Commands"))
        for name in HOME_COMMANDS if home else COMMANDS:
            if not home and name in HOME_TOOLS:
                continue
            spec = COMMANDS[name]
            args = f" {spec.arguments}" if spec.arguments else ""
            lines.append(f"  /{name}{args}  —  {spec.description}")
        with VerticalScroll(id="help-box"):
            yield Label(tr("快捷键与命令", "Shortcuts & Commands"), classes="heading")
            yield Static("\n".join(lines), id="help-body", markup=False)
            yield Button(tr("关闭", "Close"), id="help-close", variant="primary")

    @on(Button.Pressed, "#help-close")
    def action_close(self):
        self.dismiss()


class ConfirmModal(ModalScreen[bool]):
    BINDINGS = [
        ("escape", "cancel", "取消"),
        ("n", "cancel", "取消"),
        ("y", "confirm", "确认"),
    ]

    def __init__(self, title: str, body: str, *, confirm_label: str | None = None, danger: bool = False,
                 default_cancel: bool = False):
        super().__init__()
        self._title = title
        self._body = body
        self._confirm_label = confirm_label if confirm_label is not None else tr("确认", "Confirm")
        self._danger = danger
        self._default_cancel = default_cancel

    def compose(self):
        with Vertical(id="confirm-box"):
            yield Label(plain(self._title), classes="heading")
            yield Static(plain(self._body), id="confirm-body", markup=False)
            with Horizontal(id="confirm-actions"):
                yield Button(
                    self._confirm_label,
                    id="confirm-ok",
                    variant="error" if self._danger else "primary",
                )
                yield Button(tr("取消", "Cancel"), id="confirm-cancel")

    def on_mount(self):
        try:
            self.query_one("#confirm-cancel" if self._default_cancel else "#confirm-ok", Button).focus()
        except NoMatches:
            return

    @on(Button.Pressed, "#confirm-ok")
    def action_confirm(self):
        self.dismiss(True)

    @on(Button.Pressed, "#confirm-cancel")
    def action_cancel(self):
        self.dismiss(False)


class CreateForm(ModalScreen):
    BINDINGS = [("escape", "cancel", "取消")]

    def __init__(self, projects, current_project, *, create_project=False, contacts=None, initial=None):
        super().__init__()
        self.projects = projects
        self.initial = initial or {}
        pending = self.initial.get("project", current_project)
        self.current_project = pending if pending in {p["id"] for p in projects} else ""
        self.create_project = create_project
        self.contacts = [c for c in (contacts or []) if isinstance(c, dict) and c.get("enabled")]

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="new-form"):
            yield Label(tr("新建项目", "New Project") if self.create_project else tr("新建会话", "New Room"))
            yield Input(
                placeholder=tr("项目名称", "Project name") if self.create_project else tr("会话标题", "Room title"),
                id="new-title", value=self.initial.get("title", ""),
            )
            if not self.create_project:
                choices = [(tr("独立会话", "Standalone"), "")] + [(plain(p["name"]), p["id"]) for p in self.projects]
                yield Select(choices, value=self.current_project, allow_blank=False, id="new-project")
                yield Input(self.initial.get("announcement", ""), placeholder=tr("会话目标（可选）", "Room goal (optional)"), id="new-goal")
                yield Select([(tr("使用默认模式", "Default mode"), ""), (tr("仅讨论", "Discuss"), "discuss"),
                              (tr("干活", "Work"), "work")], value=self.initial.get("mode", ""), allow_blank=False, id="new-mode")
                if self.contacts:
                    items = [
                        (f"{plain(c.get('label') or c['id'])} (@{c['id']})", c["id"], c["id"] in self.initial["participants"] if "participants" in self.initial else c.get("default_join") is True)
                        for c in self.contacts
                    ]
                    yield Label(tr("邀请成员", "Invite members"))
                    yield SelectionList[str](*items, id="new-members")
            yield Input(self.initial.get("workdir", "" if self.initial else os.getcwd()), placeholder=tr("工作目录", "Working directory"), id="new-directory")
            with Horizontal(id="new-actions"):
                yield Button(tr("创建", "Create"), id="create", variant="primary")
                yield Button(tr("取消", "Cancel"), id="cancel")

    def on_mount(self):
        self.query_one("#new-title", Input).focus()

    @on(Select.Changed, "#new-project")
    def show_directory(self, event):
        self.query_one("#new-directory", Input).disabled = bool(event.value)

    @on(Input.Submitted, "#new-title")
    @on(Input.Submitted, "#new-goal")
    @on(Input.Submitted, "#new-directory")
    @on(Button.Pressed, "#create")
    def submit(self):
        title = self.query_one("#new-title", Input).value.strip()
        if not title:
            self.notify(
                tr("请填写项目名称。", "Please enter a project name.") if self.create_project else tr("请填写会话标题。", "Please enter a room title."),
                severity="warning",
            )
            return
        folder = self.query_one("#new-directory", Input).value.strip().strip('"')
        if folder:
            folder = os.path.abspath(os.path.expandvars(os.path.expanduser(folder)))
        if self.create_project:
            if not folder:
                self.notify(tr("请填写工作目录。", "Please enter a working directory."), severity="warning")
                return
            self.dismiss({"name": title, "workdir": folder})
            return
        project = self.query_one("#new-project", Select).value
        body: dict[str, Any] = {"title": title, "project": project}
        if mode := self.query_one("#new-mode", Select).value:
            body["mode"] = mode
        goal = self.query_one("#new-goal", Input).value.strip()
        if goal:
            body["announcement"] = goal
        if self.contacts:
            chosen = list(self.query_one("#new-members", SelectionList).selected)
            body["participants"] = chosen
        if not project and folder:
            body["workdir"] = folder
        self.dismiss(body)

    @on(Button.Pressed, "#cancel")
    def cancel(self):
        self.action_cancel()

    def action_cancel(self):
        self.dismiss()


class DebateForm(ModalScreen):
    BINDINGS = [("escape", "cancel")]

    def __init__(self, members, topic, previous=None, proposal=None):
        super().__init__()
        self.members = members
        self.topic = topic
        self.previous = previous
        self.proposal = proposal if isinstance(proposal, dict) else None

    def compose(self):
        with VerticalScroll(id="debate-form"):
            resume = self.previous is not None
            prop = self.proposal or {}
            yield Label(tr("继续论道", "Continue Debate") if resume else tr("开始论道", "Start Debate"), classes="heading")
            if resume:
                yield Label(tr("原议题  ", "Original topic  ") + plain(self.previous["topic"]), markup=False)
            initial_topic = self.topic or str(prop.get("topic") or "")
            yield Input(
                initial_topic,
                placeholder=tr("补充意见", "Follow-up feedback") if resume else tr("议题", "Topic"),
                id="debate-topic",
            )
            init_min = "1" if resume else str(prop.get("min_rounds", 0))
            init_eff = "" if prop.get("min_effective_rounds") is None else str(prop.get("min_effective_rounds"))
            init_max = "3" if ("max_rounds" not in prop) else ("" if prop.get("max_rounds") is None else str(prop.get("max_rounds")))
            with Horizontal(id="debate-rounds"):
                with Vertical():
                    yield Label(tr("最少轮数", "Min rounds"))
                    yield Input(init_min, type="integer", id="debate-min")
                with Vertical():
                    yield Label(tr("最少有效轮", "Min effective rounds"))
                    yield Input(init_eff, placeholder=tr("留空不需要", "Leave blank for none"), type="integer", id="debate-min-effective")
                with Vertical():
                    yield Label(tr("最多轮数", "Max rounds"))
                    yield Input(init_max, placeholder=tr("留空不限", "Unlimited"), type="integer", id="debate-max")
            yield Checkbox(
                tr("再辩首轮独立盲发", "Blind first follow-up round")
                if resume
                else tr("首轮独立盲发", "Blind first round"),
                value=bool(prop.get("blind_first", True)),
                id="debate-blind",
            )
            yield Label(tr("参辩成员", "Participants"))
            included = set(self.previous["participants"] if resume else (prop.get("participants") or self.members))
            moderator = (self.previous or prop or {}).get("moderator")
            closer = (self.previous or prop or {}).get("closer") or "consensus"
            selected = [pid for pid in self.members if pid in included]
            yield SelectionList(*((plain(label), pid, pid in included) for pid, label in self.members.items()), id="debate-members")
            yield Label(tr("负责总结", "Moderator"))
            yield Select([(plain(self.members[pid]), pid) for pid in selected],
                         value=moderator if moderator in selected else next(iter(selected), Select.BLANK),
                         id="debate-moderator")
            yield Label(tr("由谁截至", "Concluded by"))
            closer_opts = [(tr("全员共识（默认）", "Consensus (default)"), "consensus"),
                           (tr("仅用户手动 / 达上限", "Manual / Max rounds"), "user")] + [
                (plain(self.members[pid]), pid) for pid in selected
            ]
            valid_closer = closer if closer in ("consensus", "user") or closer in selected else "consensus"
            yield Select(closer_opts, value=valid_closer, id="debate-closer")
            with Horizontal(id="debate-actions"):
                yield Button(tr("继续论道", "Continue Debate") if resume else tr("开始论道", "Start Debate"), id="debate-start", variant="primary")
                yield Button(tr("取消", "Cancel"), id="debate-cancel")

    @on(SelectionList.SelectedChanged)
    def participants_changed(self, event):
        moderator = self.query_one("#debate-moderator", Select)
        closer = self.query_one("#debate-closer", Select)
        selected = event.selection_list.selected
        previous = moderator.value
        prev_closer = closer.value
        moderator.set_options([(plain(self.members[pid]), pid) for pid in selected])
        if selected:
            moderator.value = previous if previous in selected else selected[0]
        closer_opts = [(tr("全员共识（默认）", "Consensus (default)"), "consensus"),
                       (tr("仅用户手动 / 达上限", "Manual / Max rounds"), "user")] + [
            (plain(self.members[pid]), pid) for pid in selected
        ]
        closer.set_options(closer_opts)
        closer.value = prev_closer if prev_closer in ("consensus", "user") or prev_closer in selected else "consensus"

    @on(Button.Pressed, "#debate-start")
    def submit_debate(self):
        topic = self.query_one("#debate-topic", Input).value.strip()
        min_eff_raw = self.query_one("#debate-min-effective", Input).value.strip()
        ceiling = self.query_one("#debate-max", Input).value.strip()
        selected = self.query_one("#debate-members", SelectionList).selected
        moderator = self.query_one("#debate-moderator", Select).value
        closer = self.query_one("#debate-closer", Select).value
        try:
            minimum = int(self.query_one("#debate-min", Input).value.strip())
            min_effective = int(min_eff_raw) if min_eff_raw else None
            maximum = int(ceiling) if ceiling else None
            if minimum < 0 or (maximum is not None and maximum < minimum):
                raise ValueError
            if min_effective is not None and (min_effective < 0 or (maximum is not None and min_effective > maximum)):
                raise ValueError
        except ValueError:
            self.notify(
                tr(
                    "轮数须为非负整数，最少/最少有效轮数不能大于最多轮数。",
                    "Rounds must be non-negative integers, and min / min effective rounds cannot exceed max rounds.",
                ),
                severity="warning",
            )
            return
        if not topic or len(selected) < (1 if maximum == 0 else 2) or moderator not in selected:
            self.notify(
                tr(
                    "请填写议题，选择参辩成员和总结人。论道至少需要两位，直接总结时需要一位。",
                    "Please enter a topic and choose participants and a moderator (at least 2 for debate, or 1 for direct summary).",
                ),
                severity="warning",
            )
            return
        payload = {"feedback" if self.previous is not None else "topic": topic,
                   "min_rounds": minimum, "min_effective_rounds": min_effective, "max_rounds": maximum,
                   "blind_first": self.query_one("#debate-blind", Checkbox).value,
                   "moderator": moderator, "closer": closer if isinstance(closer, str) else "consensus",
                   "participants": selected}
        if self.proposal and type(self.proposal.get("message_id")) is int:
            payload["proposal_message_id"] = self.proposal["message_id"]
        self.dismiss(payload)

    @on(Button.Pressed, "#debate-cancel")
    def cancel(self):
        self.action_cancel()

    def action_cancel(self):
        self.dismiss()


class DebateResumeForm(ModalScreen):
    BINDINGS = [("escape", "cancel")]

    def __init__(self, members, previous):
        super().__init__()
        self.members = members
        self.previous = previous

    def compose(self):
        cp = self.previous.get("checkpoint") or {}
        err = self.previous.get("last_error") or {}
        failed = set(cp.get("failed_agents") or ())
        stage = cp.get("stage") or "round"
        with VerticalScroll(id="debate-resume-form"):
            yield Label(tr("从断点恢复论道", "Resume Debate from Checkpoint"), classes="heading")
            yield Label(tr("原议题  ", "Original topic  ") + plain(self.previous.get("topic") or ""), markup=False)
            if stage == "summarizing":
                cp_desc = tr("断点：总结阶段", "Checkpoint: Summarizing")
            else:
                round_no = int(cp.get("round") or self.previous.get("completed_rounds") or 0) + 1
                blind_tag = tr("（独立盲发）", " (blind)") if stage == "blind" else ""
                cp_desc = tr(f"断点：第 {round_no} 轮{blind_tag}", f"Checkpoint: Round {round_no}{blind_tag}")
                done = [self.members.get(a, a) for a in (cp.get("done") or ())]
                if done:
                    cp_desc += tr(
                        " · 已完成 " + "、".join(plain(x) for x in done),
                        " · Done: " + ", ".join(plain(x) for x in done),
                    )
            yield Label(cp_desc, markup=False)
            if err.get("message"):
                who = self.members.get(err.get("ai"), err.get("ai") or "")
                prefix = tr(f"{plain(who)}：", f"{plain(who)}: ") if who else ""
                yield Label(tr("上次失败：", "Last failure: ") + prefix + plain(err["message"]), markup=False)
            yield Label(tr("参辩成员", "Participants"))
            included = set(self.previous.get("participants") or self.members)
            moderator = self.previous.get("moderator")
            selected = [pid for pid in self.members if pid in included]
            options = [
                (plain(label) + (tr("（上次失败）", " (failed last time)") if pid in failed else ""), pid, pid in included)
                for pid, label in self.members.items()
            ]
            yield SelectionList(*options, id="debate-resume-members")
            yield Label(tr("负责总结", "Moderator"))
            yield Select(
                [(plain(self.members[pid]), pid) for pid in selected],
                value=moderator if moderator in selected else next(iter(selected), Select.BLANK),
                id="debate-resume-moderator",
            )
            if stage != "summarizing":
                yield Checkbox(
                    tr("跳过剩余轮次，直接由主持人总结", "Skip remaining rounds and summarize now"),
                    value=False,
                    id="debate-resume-finish",
                )
            with Horizontal(id="debate-resume-actions"):
                yield Button(tr("立即恢复", "Resume Now"), id="debate-resume-start", variant="primary")
                yield Button(tr("取消", "Cancel"), id="debate-resume-cancel")

    @on(SelectionList.SelectedChanged)
    def participants_changed(self, event):
        moderator = self.query_one("#debate-resume-moderator", Select)
        selected = event.selection_list.selected
        previous = moderator.value
        moderator.set_options([(plain(self.members[pid]), pid) for pid in selected])
        if selected:
            moderator.value = previous if previous in selected else selected[0]

    @on(Button.Pressed, "#debate-resume-start")
    def submit_resume(self):
        selected = self.query_one("#debate-resume-members", SelectionList).selected
        moderator = self.query_one("#debate-resume-moderator", Select).value
        finish_boxes = list(self.query("#debate-resume-finish").results(Checkbox))
        finish_now = bool(finish_boxes and finish_boxes[0].value)
        cp = self.previous.get("checkpoint") or {}
        allow_single = finish_now or cp.get("stage") == "summarizing" or self.previous.get("max_rounds") == 0
        if len(selected) < (1 if allow_single else 2) or moderator not in selected:
            self.notify(
                tr(
                    "请至少选择两位参辩成员，或勾选「直接由主持人总结」并保留一位主持人。",
                    "Select at least 2 participants, or check 'Skip remaining rounds and summarize now' with 1 moderator.",
                ),
                severity="warning",
            )
            return
        self.dismiss({"participants": selected, "moderator": moderator, "finish_now": finish_now})

    @on(Button.Pressed, "#debate-resume-cancel")
    def cancel(self):
        self.action_cancel()

    def action_cancel(self):
        self.dismiss()


class HostPicker(ModalScreen):
    BINDINGS = [
        ("escape", "cancel", "取消"),
        ("f5", "refresh", "刷新"),
        ("r", "refresh", "刷新"),
        ("left", "prev_button", "左移按钮"),
        ("right", "next_button", "右移按钮"),
    ]
    DEFAULT_CSS = """
    HostPicker { align: center middle; }
    #host-picker { width: 82; max-width: 96%; height: 22; max-height: 96%;
                   border: $any-border $any-border-color; background: $any-modal-bg; padding: 0 1; }
    #host-options { height: 1fr; }
    #host-link { height: 3; }
    #host-actions { height: auto; margin: 1 0 0 0; }
    #host-actions Button { margin-right: 1; }
    #host-progress { height: auto; color: $warning; }
    """

    def __init__(self, current, hosts, client=None, link=""):
        super().__init__()
        self.current = current
        self.hosts = hosts
        self.client = client
        self.link = link
        self.cancelled = Event()
        self.busy = False
        self._refreshing = False
        self.names: list[Any] = ["local"] + [row["alias"] for row in hosts["hosts"]]

    def check_action(self, action, parameters):
        if action == "refresh" and getattr(self.focused, "id", None) == "host-link":
            return False
        return True

    def _base_options(self) -> tuple[list[Option], list[Any]]:
        options = [Option(Text(tr("本机 · local", "Local · local")))]
        names: list[Any] = ["local"]
        for row in self.hosts["hosts"]:
            options.append(Option(Text(plain(row["alias"] + " · " + (row["base"] or tr("已授权主机", "Authorized host"))))))
            names.append(row["alias"])
        return options, names

    def compose(self):
        with Vertical(id="host-picker"):
            yield Static(
                tr(
                    "当前 " + plain(self.current) + " · 默认 " + plain(self.hosts["default"]),
                    "Current: " + plain(self.current) + " · Default: " + plain(self.hosts["default"]),
                ),
                markup=False,
            )
            options, self.names = self._base_options()
            yield OptionList(*options, id="host-options")
            yield Input(
                self.link,
                placeholder=tr("粘贴主机地址、配对链接或会议邀请", "Paste host URL, pairing link, or room invite"),
                id="host-link",
            )
            with Horizontal(id="host-actions"):
                yield Button(tr("本次打开", "Open Once"), id="host-open-once", variant="primary", compact=True)
                yield Button(tr("设为默认并打开", "Set Default & Open"), id="host-set-default", compact=True)
                yield Button(tr("刷新 F5", "Refresh F5"), id="host-refresh", compact=True)
                yield Button(tr("取消", "Cancel"), id="host-cancel", compact=True)
            yield Static("", id="host-progress", markup=False)

    def on_mount(self):
        if self.link:
            self.query_one("#host-link").focus()
        else:
            self.query_one("#host-options").focus()
        if self.client and not getattr(self.client, "base", ""):
            self.discover(force=False)

    def _move_button(self, delta: int):
        btn_ids = ("host-open-once", "host-set-default", "host-refresh", "host-cancel")
        cur_id = getattr(self.focused, "id", None)
        if cur_id in btn_ids:
            nxt = btn_ids[(btn_ids.index(cur_id) + delta) % len(btn_ids)]
            self.query_one("#" + nxt).focus()

    def action_prev_button(self):
        self._move_button(-1)

    def action_next_button(self):
        self._move_button(1)

    def action_refresh(self):
        if self.busy or self._refreshing:
            return
        if not self.client or bool(getattr(self.client, "base", None)):
            self.status(
                tr(
                    "当前已连接远程主机，请返回本机后再刷新同账号主机。",
                    "Currently connected to a remote host. Return to local first to refresh account hosts.",
                )
            )
            return
        self.discover(force=True)

    def status(self, text):
        if self.is_mounted and not self.cancelled.is_set():
            self.query_one("#host-progress", Static).update(plain(text))

    @work(exclusive=True, group="host-discover")
    async def discover(self, force: bool = False):
        from .terminal_account import account_request
        if self._refreshing:
            return
        self._refreshing = True
        refresh_btn = None
        if self.is_mounted:
            try:
                refresh_btn = self.query_one("#host-refresh", Button)
                refresh_btn.disabled = True
            except Exception:
                refresh_btn = None
        if force:
            self.status(tr("正在刷新同账号主机状态…", "Refreshing same-account hosts…"))
        try:
            ws_hosts: list[dict[str, Any]] = []
            relay_hosts: list[dict[str, Any]] = []
            ws_error = ""
            relay_error = ""
            try:
                dir_path = "/api/workspace/directory?refresh=1" if force else "/api/workspace/directory"
                dir_payload = await asyncio.to_thread(self.client.call, dir_path)
                if isinstance(dir_payload, dict) and isinstance(dir_payload.get("hosts"), list):
                    ws_hosts = [h for h in dir_payload["hosts"] if isinstance(h, dict) and not h.get("is_local")]
            except CliError as err:
                ws_error = str(err)
            try:
                result = await account_request(self.client, "hosts")
                if isinstance(result, dict) and isinstance(result.get("hosts"), list):
                    relay_hosts = [h for h in result["hosts"] if isinstance(h, dict) and not h.get("current")]
            except CliError as err:
                relay_error = str(err)

            if not self.is_mounted or self.cancelled.is_set() or self.busy:
                return

            options_widget = self.query_one("#host-options", OptionList)
            prev_idx = options_widget.highlighted
            base_opts, next_names = self._base_options()
            seen_refs: set[str] = set()
            online_count = 0

            ws_status_labels = {
                "online": tr("在线", "Online"),
                "trust_required": tr("需信任验证", "Trust verification required"),
                "sharing_disabled": tr("未开启共享", "Sharing disabled"),
                "offline": tr("离线", "Offline"),
                "unreachable": tr("暂不可达", "Unreachable"),
                "frozen": tr("访问已冻结", "Access frozen"),
                "revoked": tr("访问已撤销", "Access revoked"),
                "client_too_old": tr("电脑端需更新", "Desktop update required"),
            }
            for host in ws_hosts:
                hid = str(host.get("host_id") or "").strip()
                label = str(host.get("label") or hid or tr("远程主机", "Remote host")).strip()
                hstatus = str(host.get("status") or ("online" if host.get("online") else "offline"))
                url = str(host.get("route_url") or host.get("relay_url") or "").strip().rstrip("/")
                if host.get("host_ref") and hstatus in ("online", "trust_required"):
                    seen_refs.add(host["host_ref"])
                if hstatus == "online":
                    online_count += 1
                    scope_tag = tr("只读", "Read-only") if host.get("sharing_mode") == "view_only" else tr("可发言", "Can post")
                    state_txt = tr(f"在线 ({scope_tag})", f"Online ({scope_tag})")
                else:
                    state_txt = ws_status_labels.get(hstatus, hstatus)
                detail = f"{label} · {url} · {state_txt}" if url and host.get("service_source") == "user" else f"{label} · {state_txt}"
                selectable = hstatus in ("online", "trust_required")
                base_opts.append(Option(Text(plain(detail)), disabled=not selectable))
                next_names.append({"workspace_host": hid, "status": hstatus, "label": label, "url": url})

            for host in relay_hosts:
                ref = str(host.get("host_ref") or "")
                label = str(host.get("label") or tr("远程主机", "Remote host")).strip()
                if not ref or ref in seen_refs:
                    continue
                is_online = bool(host.get("online"))
                if is_online:
                    online_count += 1
                state = tr("申请连接", "Request access") if is_online else tr("离线", "Offline")
                base_opts.append(Option(Text(plain(f"{label} · {state}")), disabled=not is_online))
                next_names.append({"relay_host": ref, "online": is_online})
                seen_refs.add(ref)

            self.names = next_names
            options_widget.set_options(base_opts)
            if prev_idx is not None and 0 <= prev_idx < len(base_opts):
                options_widget.highlighted = prev_idx
            elif base_opts:
                options_widget.highlighted = 0

            if force:
                if online_count:
                    self.status(tr(f"已刷新 · 发现 {online_count} 台在线主机", f"Refreshed · {online_count} online host(s) found"))
                elif ws_hosts or relay_hosts:
                    self.status(tr("已刷新 · 暂无在线远程主机", "Refreshed · No online remote hosts"))
                elif ws_error and relay_error:
                    self.status(tr("刷新失败，仍可粘贴主机地址连接。", "Refresh failed; you can still paste a host URL to connect."))
                else:
                    self.status(tr("已刷新 · 暂无其他同账号主机", "Refreshed · No other same-account hosts found"))
            elif ws_error and relay_error and not ws_hosts and not relay_hosts:
                self.status(tr("查找账号主机失败，仍可输入主机地址。", "Failed to look up account hosts; you can still enter a host URL."))
        finally:
            self._refreshing = False
            if refresh_btn is not None and self.is_mounted:
                refresh_btn.disabled = False

    def _dismiss_index(self, idx: int | None, *, set_default: bool):
        if idx is None or idx < 0 or idx >= len(self.names):
            return
        entry = self.names[idx]
        if isinstance(entry, dict) and entry.get("relay_host"):
            if entry.get("online"):
                self.connect_target("", entry["relay_host"])
            return
        if isinstance(entry, dict) and entry.get("workspace_host"):
            self.dismiss(entry)
            return
        name = str(entry)
        if idx > len(self.hosts["hosts"]):
            self.query_one("#host-link", Input).value = name
            self.query_one("#host-link").focus()
            self.status(tr("按 Enter 申请访问", "Enter to request access"))
        elif set_default:
            self.dismiss(name)
        else:
            self.dismiss({"alias": name, "set_default": False})

    @on(OptionList.OptionSelected, "#host-options")
    def selected(self, event):
        self._dismiss_index(event.option_index, set_default=True)

    @on(Button.Pressed, "#host-open-once")
    def open_once(self):
        self._dismiss_index(self.query_one("#host-options", OptionList).highlighted, set_default=False)

    @on(Button.Pressed, "#host-set-default")
    def open_default(self):
        self._dismiss_index(self.query_one("#host-options", OptionList).highlighted, set_default=True)

    @on(Button.Pressed, "#host-refresh")
    def refresh_btn(self):
        self.action_refresh()

    @on(Button.Pressed, "#host-cancel")
    def cancel_btn(self):
        self.action_cancel()

    @on(Input.Submitted, "#host-link")
    def connect(self, event):
        self.connect_target(event.value.strip())

    @work
    async def connect_target(self, target: str, host_ref: str = ""):
        from .cli_remote import connect_host, join_guest
        from .terminal_account import account_request
        if self.busy or not (target or host_ref):
            return
        self.busy = True
        link = self.query_one("#host-link", Input)
        link.disabled = True
        self.query_one("#host-options").disabled = True
        self.status(tr("正在连接…", "Connecting…"))
        try:
            loop = asyncio.get_running_loop()
            if host_ref:
                response = await account_request(self.client, "resolve_host", host_ref=host_ref)
                target = str(response.get("origin") or "")
                if self.cancelled.is_set():
                    return
                if not target.startswith("https://"):
                    self.status(tr("暂时无法连接，请刷新后重试", "Unable to connect. Refresh and try again."))
                    return
            if urlsplit(target).path == "/join":
                joined = await asyncio.to_thread(join_guest, target)
                if self.cancelled.is_set():
                    return
                self.app.push_screen(GuestRoom(joined.get("room")))
                link.clear()
                self.status(tr("已加入会议", "Joined room"))
            else:
                result = await asyncio.to_thread(connect_host, target, cancelled=self.cancelled, managed=bool(host_ref),
                                                 progress=lambda msg: loop.call_soon_threadsafe(self.status, msg))
                if not self.cancelled.is_set():
                    self.dismiss(result["alias"])
        except (CliError, OSError, ValueError) as error:
            self.status(str(error))
        finally:
            self.busy = False
            if self.is_mounted and not self.cancelled.is_set():
                self.query_one("#host-options").disabled = False
                link.disabled = False

    def action_cancel(self):
        self.cancelled.set()
        self.dismiss()


class GuestRoom(ModalScreen):
    BINDINGS = [("escape", "back", "返回")]
    DEFAULT_CSS = """
    GuestRoom { align: center middle; }
    #guest-room { width: 94%; height: 92%; border: $any-border $any-border-focus; padding: 0 1; background: $any-modal-bg; }
    #guest-options { height: auto; max-height: 5; }
    #guest-feed { height: 1fr; }
    """

    def __init__(self, room):
        from .cli_remote import active_guest_client
        super().__init__()
        self.client, _ = active_guest_client()
        self.room = room
        self.reading = False
        self.cursor = 0
        self.history_from = None
        self.messages = {}

    def compose(self):
        with Vertical(id="guest-room"):
            yield Static(tr("受邀会话", "Invited Room"), markup=False)
            yield OptionList(id="guest-options", compact=True)
            with VerticalScroll(id="guest-feed"):
                yield Static("", id="guest-history", markup=False)
            yield Static(tr("正在读取会话…", "Loading room…"), id="guest-status", markup=False)
            yield Input(placeholder=tr("输入消息…", "Message…"), id="guest-send", disabled=True)

    @work
    async def on_mount(self):
        try:
            data = await asyncio.to_thread(self.client.call, "/api/external/rooms")
            rooms = data.get("rooms", [])
            if not rooms:
                raise CliError(tr("当前邀请没有可访问的会话。", "This invite has no accessible rooms."))
            choices = self.query_one("#guest-options", OptionList)
            for row in rooms:
                choices.add_option(Option(Text(plain(row.get("title") or row["id"])), id=row["id"]))
            choices.highlighted = next((i for i, row in enumerate(rooms) if row["id"] == self.room), 0)
            self.room = rooms[choices.highlighted]["id"]
            self.set_interval(4, self.read_messages)
            await self.read_messages()
        except CliError as error:
            self.query_one("#guest-status", Static).update(plain(error))

    @on(OptionList.OptionSelected, "#guest-options")
    def choose(self, event):
        if self.room == event.option.id:
            return
        self.room = event.option.id
        self.cursor = 0
        self.history_from = None
        self.messages.clear()
        self.query_one("#guest-send", Input).clear()
        self.query_one("#guest-send").disabled = True
        self.query_one("#guest-history", Static).update("")
        self.read_now()

    @work
    async def read_now(self):
        await self.read_messages()

    async def read_messages(self):
        if self.reading:
            return
        self.reading = True
        room = self.room
        status = self.query_one("#guest-status", Static)
        send = self.query_one("#guest-send", Input)
        try:
            path = f"/api/external/messages?since={self.cursor}&room=" + quote(room, safe="")
            data = await asyncio.to_thread(self.client.call, path)
            if room != self.room or not self.is_mounted:
                return
            if self.cursor and self.history_from != data.get("history_from"):
                self.cursor = 0
                self.messages.clear()
                self.query_one("#guest-history", Static).update("")
                self.read_now()
                return
            self.history_from = data.get("history_from")
            self.cursor = data.get("next", 0)
            for row in data.get("messages", []):
                if not row.get("recalled"):
                    self.messages[row.get("id")] = plain(row.get("speaker", "") + "  " + row.get("text", ""))
            for recalled in data.get("recalled", []):
                self.messages.pop(recalled, None)
            text = "\n".join(self.messages.values())
            feed = self.query_one("#guest-feed", VerticalScroll)
            follow = feed.is_vertical_scroll_end
            self.query_one("#guest-history", Static).update(text or tr("暂无可见消息", "No visible messages"))
            if follow:
                feed.scroll_end(animate=False)
            send.disabled = not data.get("permissions", {}).get("post")
            status.update(tr("只读", "Read-only") if send.disabled else tr("可发言", "Can post"))
        except CliError as error:
            if room == self.room and self.is_mounted:
                status.update(plain(error))
                self.cursor = 0
                self.messages.clear()
                send.disabled = True
                self.query_one("#guest-history", Static).update("")
        finally:
            self.reading = False

    @on(Input.Submitted, "#guest-send")
    async def send_message(self, event):
        if not event.value.strip() or event.input.disabled:
            return
        try:
            await asyncio.to_thread(self.client.call, "/api/post", {"room": self.room, "text": event.value})
            event.input.clear()
            await self.read_messages()
        except CliError as error:
            self.query_one("#guest-status", Static).update(plain(error))

    def action_back(self):
        self.dismiss()


class WorkspaceTrustModal(ModalScreen):
    """In-place device trust verification modal for same-account cross-device access."""

    BINDINGS = [("escape", "cancel")]

    def __init__(self, client, host_id: str, host_label: str):
        super().__init__()
        self.client = client
        self.host_id = host_id
        self.host_label = host_label
        self.busy = False

    def compose(self):
        with Vertical(id="confirm-box"):
            yield Label(
                tr(f"验证设备信任 · {plain(self.host_label)}", f"Verify Device Trust · {plain(self.host_label)}"),
                classes="heading",
            )
            yield Static(
                tr("首次跨设备访问需邮箱验证码验证信任。", "Verify device trust via email code for first-time access."),
                id="trust-info",
            )
            yield Input(placeholder=tr("输入验证码", "Verification code"), id="trust-code")
            yield Static("", id="trust-status")
            with Horizontal(id="confirm-actions"):
                yield Button(tr("发送邮箱验证码", "Send Email Code"), id="trust-send", variant="primary")
                yield Button(tr("验证并继续", "Verify & Continue"), id="trust-verify")
                yield Button(tr("取消", "Cancel"), id="trust-cancel")

    def on_mount(self):
        self.query_one("#trust-send", Button).focus()

    def _set_status(self, message: str):
        if self.is_mounted:
            self.query_one("#trust-status", Static).update(plain(message))

    @on(Button.Pressed, "#trust-send")
    async def send_code(self):
        if self.busy:
            return
        self.busy = True
        self._set_status(tr("正在发送验证邮件…", "Sending verification email…"))
        try:
            res = await asyncio.to_thread(self.client.call, "/api/workspace/trust/send", {"host_id": self.host_id})
            if res.get("trusted"):
                self.dismiss(True)
                return
            self._set_status(tr("验证码已发送至邮箱。", "Verification code sent."))
            self.query_one("#trust-code", Input).focus()
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False

    @on(Input.Submitted, "#trust-code")
    @on(Button.Pressed, "#trust-verify")
    async def verify_code(self):
        if self.busy:
            return
        code = self.query_one("#trust-code", Input).value.strip()
        if not code:
            self._set_status(tr("请先输入邮箱收到的验证码。", "Please enter the verification code from your email."))
            return
        self.busy = True
        self._set_status(tr("正在验证…", "Verifying…"))
        try:
            res = await asyncio.to_thread(
                self.client.call,
                "/api/workspace/trust/verify",
                {"host_id": self.host_id, "code": code},
            )
            if res.get("ok") or res.get("trusted"):
                self.dismiss(True)
                return
            self._set_status(str(res.get("error") or tr("验证失败，请重试。", "Verification failed. Please try again.")))
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False

    @on(Button.Pressed, "#trust-cancel")
    def action_cancel(self):
        self.dismiss(False)


def probe_terminal_host(alias, local_port):
    from .cli import LocalClient
    from .cli_autostart import ensure_backend
    from .cli_remote import resolve_remote_client

    target: Any = resolve_remote_client(alias)
    if target is None:
        target = LocalClient(ensure_backend(local_port))
    if not isinstance(target.call("/api/rooms").get("rooms"), list):
        raise CliError(tr("无法读取目标主机的会话，已保留原连接。", "Unable to read rooms from target host; kept existing connection."))
    return target
