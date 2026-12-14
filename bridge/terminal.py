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

from . import cli_updater
from .cli import (CliError, approve_device, external_contact, pending_line, room_path, settings_result,
                  settings_text, share_options, share_room, target_label)
from .terminal_account import ACCOUNT_LABELS, AccountScreen, account_label, account_state
from .terminal_brand import (
    AGENT_FALLBACKS, CORAL, GOLD, INK, MINT, MUTED_TEXT,
    PAPER, RAISED, RED, SILVER, TERMINAL_ANSI_THEME, TERMINAL_LIGHT_THEME, TERMINAL_THEME,
    Splash, WelcomeMark, splash_enabled,
)
from .terminal_input import COMMANDS, Completion, Composer, plain, resolve_command_name
from .version import CLI_VERSION


CLI_VIAS = ("cli", "codex", "claude")


def motion_enabled(app):
    return not app.no_color and app.animation_level != "none"


def readable_agent_color(raw_color, index=0):
    if re.fullmatch(r"#[0-9a-fA-F]{6}", raw_color or ""):
        r, g, b = int(raw_color[1:3], 16), int(raw_color[3:5], 16), int(raw_color[5:7], 16)
        # Keep colors with sufficient contrast on #0b0e13; brighten overly dark presets (e.g. #111827).
        if (0.299 * r + 0.587 * g + 0.114 * b) >= 85:
            return raw_color
    return AGENT_FALLBACKS[index % len(AGENT_FALLBACKS)]


def agent_colors(state):
    return {
        agent["id"]: readable_agent_color(agent.get("color"), idx)
        for idx, agent in enumerate(state.get("agents", []))
    }


def elapsed_text(seconds):
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    return f"{seconds // 3600}h {seconds % 3600 // 60}m"


def _message_body_items(message, *, markdown=False):
    items: list[Any] = []
    if duration := message.get("duration"):
        items.append(Text(f"› 已工作 {elapsed_text(duration)}", style=f"dim {MUTED_TEXT}"))
    if reply := message.get("reply_to"):
        items.append(Text(f"↳ {plain(reply.get('speaker', ''))}：{plain(reply.get('text', ''))}", style=f"dim {MUTED_TEXT}"))
    if message.get("recalled"):
        items.append(Text("消息已撤回", style=f"dim {MUTED_TEXT}"))
    elif text := message.get("text"):
        items.append(Markdown(plain(text), hyperlinks=False, code_theme="github-dark") if markdown else Text(plain(text), style=PAPER))
    for attachment in message.get("attachments", []):
        items.append(Text("📎 " + plain(attachment.get("name", "文件")), style=f"bold {SILVER}"))
    return items


class Barred:
    """Render a child with a vertical bar prefix on every line, optionally over a background."""

    def __init__(self, renderable, prefix="▌ ", style=SILVER, *, bg=None):
        self.renderable = renderable
        self.prefix = prefix
        self.style = style
        self.bg = bg

    def __rich_console__(self, console, options):
        width = max(4, options.max_width - cell_len(self.prefix))
        lines = console.render_lines(self.renderable, options.update(width=width), pad=False)
        bar = Segment(self.prefix, Style.parse(self.style))
        bg = Style(bgcolor=self.bg) if self.bg else None
        newline = Segment.line()
        for line in lines:
            yield bar
            used = 0
            for seg in line:
                used += cell_len(seg.text)
                if bg is not None:
                    yield Segment(seg.text, (seg.style or Style()) + bg)
                else:
                    yield seg
            if bg is not None and used < width:
                yield Segment(" " * (width - used), bg)
            yield newline

    def __rich_measure__(self, console, options):
        measurement = Measurement.get(console, options, self.renderable)
        extra = cell_len(self.prefix)
        return Measurement(measurement.minimum + extra, measurement.maximum + extra)


def transcript_entry(message, agents, colors, members):
    speaker = message["speaker"]
    agent = agents.get(speaker, {})
    name = plain(agent.get("label") or speaker)
    time_str = plain(message.get("time") or "")
    if speaker == "系统":
        text = plain(message.get("text") or "系统通知")
        if text.startswith(("开始论道：", "继续论道：")):
            lead = "继续了论道" if text.startswith("继续论道：") else "开始了论道"
            first_line = (text.split("：", 1)[1].strip().splitlines() or [""])[0].strip()
            snippet = (first_line[:24] + "…") if len(first_line) > 24 else first_line
            summary = f"{lead} · {snippet}" if snippet else f"{lead}（议题见上方论道栏）"
            return Padding(Rule(f" ─ 系统 · {summary} ", style=f"dim {MUTED_TEXT}", characters="─"), (0, 2, 1, 2))
        if message.get("approval"):
            body_items = _message_body_items(message, markdown=False)
            body_items.append(Text("→ 输入 /approve 批准（F7）或 /reject 拒绝（F8）", style=f"bold {CORAL}"))
            header = Text.assemble(("─ 系统 · 等待确认", f"bold {CORAL}"), (f"  {time_str}" if time_str else "", f"dim {MUTED_TEXT}"))
            return Padding(Group(header, *(Padding(item, (0, 0, 0, 2)) for item in body_items)), (0, 2, 1, 2))
        if "\n" not in text and len(text) <= 44 and not message.get("attachments") and not message.get("reply_to"):
            return Padding(Rule(f" ─ 系统 · {text} ", style=f"dim {MUTED_TEXT}", characters="─"), (0, 2, 1, 2))
        body_items = _message_body_items(message, markdown=False)
        header = Text.assemble(("─ 系统", f"bold {MUTED_TEXT}"), (f"  {time_str}" if time_str else "", f"dim {MUTED_TEXT}"))
        return Padding(Group(header, *(Padding(item, (0, 0, 0, 2)) for item in body_items)), (0, 2, 1, 2))

    is_human = agent.get("kind") == "user" or members.get(speaker, {}).get("transport") == "human"
    body_items = _message_body_items(message, markdown=True)
    content = Group(*body_items) if body_items else Text("")

    if speaker == "你" or is_human:
        marker = "◆ 你" if speaker == "你" else f"○ {name} · 成员"
        header = Text(marker, style=f"bold {SILVER}")
        if time_str:
            header.append(f"  {time_str}", style=f"dim {MUTED_TEXT}")
        bar_style = SILVER if speaker == "你" else MUTED_TEXT
        block = Barred(Group(header, content), prefix="▌ ", style=bar_style, bg=RAISED)
        return Padding(block, (0, 0, 1, 0))

    color = colors.get(speaker) or GOLD
    if message.get("origin") == "debate-summary" and not message.get("recalled"):
        title = Text.assemble(("✦ 论道总结", f"bold {GOLD}"), (f" · 由 {name} 综合结论", f"dim {PAPER}"))
        subtitle = Text(time_str, style=f"dim {MUTED_TEXT}") if time_str else None
        panel = Panel(
            content,
            title=title,
            title_align="left",
            subtitle=subtitle,
            subtitle_align="right",
            border_style=GOLD,
            box=box.ROUNDED,
            padding=(1, 2),
        )
        return Padding(panel, (1, 0, 1, 0))
    header = Text.assemble((f"● {name}", f"bold {color}"), (" · AI", f"dim {GOLD}"))
    if name.casefold() != speaker.casefold():
        header.append(f"  @{plain(speaker)}", style=f"dim {MUTED_TEXT}")
    if message.get("to_user"):
        header.append("  → 用户", style=f"bold {SILVER}")
    if time_str:
        header.append(f"  {time_str}", style=f"dim {MUTED_TEXT}")
    return Padding(Group(header, Padding(content, (0, 0, 0, 2))), (0, 0, 1, 0))


def _format_ctx_line(ctx):
    if not isinstance(ctx, dict):
        return None
    used = ctx.get("used") or 0
    win = ctx.get("window") or 0
    ratio = ctx.get("ratio") or 0
    win_src = str(ctx.get("window_source") or "")
    tag = "·参考" if win_src == "reference" else ("·自定义" if win_src == "custom" else "")
    if used and win:
        pct = min(100, max(0, round(used * 100 / win)))
        filled = min(10, max(0, round(pct / 10)))
        bar = "█" * filled + "░" * (10 - filled)
        ctx_style = f"bold {RED}" if pct >= 80 else (GOLD if pct >= 60 else f"dim {MUTED_TEXT}")
        used_k = f"{used / 1000:.0f}k" if used < 1_000_000 else f"{used / 1_000_000:.1f}M"
        win_k = f"{win / 1000:.0f}k" if win < 1_000_000 else f"{win / 1_000_000:.1f}M"
        return f"上下文 {pct}% [{bar}] {used_k}/{win_k}{tag}", ctx_style
    if isinstance(ratio, (int, float)) and ratio > 0:
        pct = min(100, max(0, round(ratio * 100)))
        filled = min(10, max(0, round(pct / 10)))
        bar = "█" * filled + "░" * (10 - filled)
        ctx_style = f"bold {RED}" if pct >= 80 else (GOLD if pct >= 60 else f"dim {MUTED_TEXT}")
        return f"上下文 {pct}% [{bar}]", ctx_style
    if used:
        used_k = f"{used / 1000:.0f}k" if used < 1_000_000 else f"{used / 1_000_000:.1f}M"
        return f"上下文 已用 {used_k} tokens · 上限未知", f"dim {MUTED_TEXT}"
    return None


def append_details_header(details, title, bg_color, count=None, right_note="", *, first=False):
    if not first:
        details.append("\n\n")
    details.append(title, style=f"bold {bg_color}")
    if count is not None:
        details.append(f"  {count}", style=f"dim {bg_color}")
    elif right_note:
        details.append(f"  {right_note}", style=f"dim {bg_color}")
    details.append("\n")


def _wrap_cells(text, first_width, rest_width):
    lines = []
    for raw_line in plain(text).splitlines() or [""]:
        limit = max(8, first_width)
        buf: list[str] = []
        width = 0
        for ch in raw_line:
            cw = max(0, get_character_cell_size(ch))
            if buf and width + cw > limit:
                lines.append("".join(buf).rstrip())
                buf = [] if ch == " " else [ch]
                width = 0 if ch == " " else cw
                limit = max(8, rest_width)
            else:
                buf.append(ch)
                width += cw
        lines.append("".join(buf).rstrip())
    return lines


def _append_wrapped_row(details, prefix, prefix_style, body, body_style, *,
                        id_prefix="", id_style="", cont_indent="  ", total_width=35):
    first_w = total_width - cell_len(prefix) - cell_len(id_prefix)
    rest_w = total_width - cell_len(cont_indent)
    wrapped = _wrap_cells(body, first_w, rest_w)
    details.append(prefix, style=prefix_style)
    if id_prefix:
        details.append(id_prefix, style=id_style)
    details.append(wrapped[0], style=body_style)
    for cont in wrapped[1:]:
        details.append("\n" + cont_indent, style=prefix_style)
        details.append(cont, style=body_style)


class ReplyActivity(Static):
    BEATS = ("·", "✦", "●", "✦")

    def on_mount(self):
        self.lines = []
        self.color = None
        self.leading = False
        self.beat = 0
        self.timer = self.set_interval(0.35, self.advance, pause=True)

    def show(self, lines, *, color=None, leading=False):
        self.lines = lines
        self.color = color
        self.leading = leading
        if color and motion_enabled(self.app):
            self.timer.resume()
        else:
            self.timer.pause()
            self.beat = 0
        self.draw_activity()

    def advance(self):
        self.beat = (self.beat + 1) % len(self.BEATS)
        self.draw_activity()

    def draw_activity(self):
        status = Text()
        if self.lines and self.leading:
            beat = self.BEATS[self.beat] if self.color and motion_enabled(self.app) else "●"
            status.append(beat + " ", style=self.color or GOLD)
        status.append(plain("\n".join(self.lines)))
        self.update(status)


def room_status(room):
    if room.get("archived"):
        return "已归档", "dim"
    if room.get("running"):
        return "回复中", f"bold {GOLD}"
    if room.get("queued"):
        return "排队中", f"bold {SILVER}"
    return "空闲", MUTED_TEXT


class SessionSearch(Input):
    BINDINGS = [("up", "previous_room"), ("down", "next_room")]

    def action_previous_room(self):
        self.screen.query_one(OptionList).action_cursor_up()

    def action_next_room(self):
        self.screen.query_one(OptionList).action_cursor_down()


def parse_room_filter_query(value: str) -> dict[str, Any]:
    """Parse TUI room filter string supporting keywords plus p:/@/a:/m:/s: tokens."""
    tokens: list[str] = []
    project = ""
    agent = ""
    mode = ""
    status = "all"
    for raw in str(value or "").split():
        low = raw.casefold()
        if low.startswith(("p:", "project:")):
            project = raw.split(":", 1)[1].strip().casefold()
        elif low.startswith("@") and len(raw) > 1:
            agent = raw[1:].strip().casefold()
        elif low.startswith(("a:", "agent:")):
            agent = raw.split(":", 1)[1].strip().casefold()
        elif low.startswith(("m:", "mode:")):
            val = raw.split(":", 1)[1].strip().casefold()
            if val in ("work", "干活"):
                mode = "work"
            elif val in ("discuss", "讨论"):
                mode = "discuss"
        elif low.startswith(("s:", "status:")):
            val = raw.split(":", 1)[1].strip().casefold()
            if val in ("running", "运行", "运行中"):
                status = "running"
            elif val in ("archived", "归档", "已归档"):
                status = "archived"
            elif val in ("all", "全部"):
                status = "all"
            elif val in ("active", "活跃"):
                status = "active"
        else:
            tokens.append(low)
    return {"words": tokens, "project": project, "agent": agent, "mode": mode, "status": status}


def filter_tui_rooms(rooms, projects_map, value: str):
    """Filter TUI room list using structured filter query."""
    parsed = parse_room_filter_query(value)
    out = []
    for item in rooms or ():
        archived = bool(item.get("archived"))
        if parsed["status"] == "active" and archived:
            continue
        if parsed["status"] == "archived" and not archived:
            continue
        if parsed["status"] == "running":
            running = [x for x in (item.get("running") or ()) if not str(x).startswith("compact:")]
            if archived or not running:
                continue
        if parsed["mode"] and str(item.get("mode") or "discuss").casefold() != parsed["mode"]:
            continue
        participants = [str(p).casefold() for p in (item.get("participants") or ())]
        if parsed["agent"] and parsed["agent"] not in participants:
            continue
        project_name = projects_map.get(item.get("project"), "独立会话")
        if parsed["project"]:
            if parsed["project"] in ("standalone", "独立", "独立会话"):
                if item.get("project"):
                    continue
            elif parsed["project"] not in project_name.casefold() and parsed["project"] != str(item.get("project") or "").casefold():
                continue
        searchable = " ".join((
            str(item.get("title") or ""),
            project_name,
            str(item.get("workdir") or ""),
            str(item.get("id") or ""),
            " ".join(participants),
        )).casefold()
        if not all(word in searchable for word in parsed["words"]):
            continue
        out.append(item)
    return out


class SessionPicker(ModalScreen):
    BINDINGS = [("escape", "cancel")]

    def __init__(self, rooms, projects, current):
        super().__init__()
        self.rooms = rooms
        self.projects = {p["id"]: p["name"] for p in projects}
        self.current = current

    def compose(self):
        with Vertical(id="session-picker"):
            yield Label("筛选与切换会话", classes="heading")
            yield SessionSearch(placeholder="搜索或筛选：关键词 / p:项目 / @成员 / m:work / s:running", id="session-search")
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
            project = self.projects.get(item.get("project"), "独立会话")
            status, color = room_status(item)
            marker = "› " if item["id"] == self.current else "  "
            mode_tag = "  干活" if item.get("mode") == "work" else ""
            results.append(Option(Text.assemble(marker + plain(item["title"]), ("  " + plain(project), "dim"),
                                                (mode_tag, "dim"), ("  " + status, color)), id=item["id"]))
        options = self.query_one(OptionList)
        options.set_options(results or [Option("没有匹配的会话或项目", disabled=True)])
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
            yield Static("↑↓ 移动 · Enter 确认 · Esc 返回/取消", id="mp-hint", markup=False)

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
            heading.update("选择要配置的 AI 成员")
            sub.update("之后再选模型与思考强度")
            for pid, label, summary in self.members:
                options.append(Option(Text.assemble((plain(label), "bold"), ("  " + plain(summary), "dim")), id=pid))
        elif self.step == "model":
            info = self.model_info.get(self.member, {})
            cur_model, _ = self.current_of(info)
            heading.update(self.label_of(self.member) + "：选择模型")
            sub.update("当前：" + (cur_model or "默认"))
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
            options.append(Option(Text.assemble(("↻ 刷新模型索引", "dim")), id="m:refresh"))
        else:
            info = self.model_info.get(self.member, {})
            _, cur_effort = self.current_of(info)
            efforts = (info.get("efforts_by_model") or {}).get(self.model, []) or list(info.get("efforts") or [])
            heading.update(self.label_of(self.member) + "：选择思考强度")
            sub.update("模型：" + (self.model or "默认") + " · 当前强度：" + (CLI_EFFORT_LABELS.get(cur_effort, cur_effort) or "默认"))
            for level in efforts:
                marker = "● " if level == cur_effort else "○ "
                label = CLI_EFFORT_LABELS.get(level, level)
                desc = CLI_EFFORT_DESCS.get(level, "")
                options.append(Option(Text.assemble((marker + plain(label) + " ", "bold" if level == cur_effort else ""),
                                                    (plain(level), "dim"), ("  " + plain(desc), "dim")), id="e:" + level))
                if level == cur_effort:
                    current_at[0] = len(options) - 1
        menu.set_options(options or [Option("没有可选项", disabled=True)])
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
    BINDINGS = [("escape", "close", "关闭"), ("q", "close", "关闭"), ("f1", "close", "关闭")]

    def compose(self):
        lines = [
            "快捷键：",
            "  F1 帮助弹窗 · F2 会话列表 · F3/Tab 右侧看板 · F4 账号与设备 · F6 主机 · Ctrl+R 搜索切换",
            "  Ctrl+N 新建会话 · Ctrl+F 会话内搜索 · PageUp/PageDown 翻看历史",
            "  首页：Enter/→ 打开 · a 归档 · x 删除进回收站",
            "  会话内：Enter 发送 · Shift+Enter 换行 · F7 批准 / F8 拒绝 · 双按 Esc 停止",
            "  完整 CLI 使用文档：https://lugen4570-hash.github.io/AnY_Agents_and_You/cli.html",
            "",
            "常用命令：",
        ]
        for name, spec in COMMANDS.items():
            args = f" {spec.arguments}" if spec.arguments else ""
            lines.append(f"  /{name}{args}  —  {spec.description}")
        with VerticalScroll(id="help-box"):
            yield Label("AnY CLI 快捷键与命令速查", classes="heading")
            yield Static("\n".join(lines), id="help-body", markup=False)
            yield Button("关闭 (Esc)", id="help-close", variant="primary")

    @on(Button.Pressed, "#help-close")
    def action_close(self):
        self.dismiss()


class ConfirmModal(ModalScreen[bool]):
    BINDINGS = [
        ("escape", "cancel", "取消"),
        ("n", "cancel", "取消"),
        ("y", "confirm", "确认"),
    ]

    def __init__(self, title: str, body: str, *, confirm_label: str = "确认", danger: bool = False):
        super().__init__()
        self._title = title
        self._body = body
        self._confirm_label = confirm_label
        self._danger = danger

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
                yield Button("取消", id="confirm-cancel")

    def on_mount(self):
        self.query_one("#confirm-ok", Button).focus()

    @on(Button.Pressed, "#confirm-ok")
    def action_confirm(self):
        self.dismiss(True)

    @on(Button.Pressed, "#confirm-cancel")
    def action_cancel(self):
        self.dismiss(False)


class CreateForm(ModalScreen):
    BINDINGS = [("escape", "cancel", "取消")]

    def __init__(self, projects, current_project, *, create_project=False, contacts=None):
        super().__init__()
        self.projects = projects
        self.current_project = current_project
        self.create_project = create_project
        self.contacts = [c for c in (contacts or []) if isinstance(c, dict) and c.get("enabled")]

    def compose(self) -> ComposeResult:
        with Vertical(id="new-form"):
            yield Label("新建项目" if self.create_project else "新建会话")
            yield Input(placeholder="项目名称" if self.create_project else "会话标题", id="new-title")
            if not self.create_project:
                choices = [("独立会话（不绑定项目）", "")] + [(plain(p["name"]), p["id"]) for p in self.projects]
                yield Select(choices, value=self.current_project, allow_blank=False, id="new-project")
                yield Input(placeholder="会话目标（可选）", id="new-goal")
                if self.contacts:
                    items = [
                        (f"{plain(c.get('label') or c['id'])} (@{c['id']})", c["id"], c.get("default_join") is True)
                        for c in self.contacts
                    ]
                    yield Label("邀请成员（空格勾选）")
                    yield SelectionList[str](*items, id="new-members")
            yield Input(os.getcwd(), placeholder="工作目录", id="new-directory")
            with Horizontal(id="new-actions"):
                yield Button("创建", id="create", variant="primary")
                yield Button("取消", id="cancel")

    def on_mount(self):
        self.query_one("#new-title", Input).focus()

    @on(Select.Changed, "#new-project")
    def show_directory(self, event):
        self.query_one("#new-directory", Input).disabled = bool(event.value)

    @on(Input.Submitted, "#new-title")
    @on(Input.Submitted, "#new-goal")
    @on(Button.Pressed, "#create")
    def submit(self):
        title = self.query_one("#new-title", Input).value.strip()
        if not title:
            self.notify("请填写项目名称。" if self.create_project else "请填写会话标题。", severity="warning")
            return
        folder = self.query_one("#new-directory", Input).value.strip().strip('"')
        if folder:
            folder = os.path.abspath(os.path.expandvars(os.path.expanduser(folder)))
        if self.create_project:
            if not folder:
                self.notify("请填写工作目录。", severity="warning")
                return
            self.dismiss({"name": title, "workdir": folder})
            return
        project = self.query_one("#new-project", Select).value
        body: dict[str, Any] = {"title": title, "project": project}
        goal = self.query_one("#new-goal", Input).value.strip()
        if goal:
            body["announcement"] = goal
        if self.contacts:
            chosen = list(self.query_one("#new-members", SelectionList).selected)
            if chosen:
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

    def __init__(self, members, topic, previous=None):
        super().__init__()
        self.members = members
        self.topic = topic
        self.previous = previous

    def compose(self):
        with VerticalScroll(id="debate-form"):
            resume = self.previous is not None
            yield Label("继续论道" if resume else "开始论道", classes="heading")
            if resume:
                yield Label("原议题  " + plain(self.previous["topic"]), markup=False)
            yield Input(self.topic, placeholder="补充意见" if resume else "议题", id="debate-topic")
            with Horizontal(id="debate-rounds"):
                with Vertical():
                    yield Label("最少轮数")
                    yield Input("1" if resume else "0", type="integer", id="debate-min")
                with Vertical():
                    yield Label("最少有效轮")
                    yield Input("", placeholder="留空不需要", type="integer", id="debate-min-effective")
                with Vertical():
                    yield Label("最多轮数 · 留空不限")
                    yield Input("3", type="integer", id="debate-max")
            yield Checkbox(
                "再辩首轮独立盲发（全员完成后一并公开）" if resume else "首轮独立盲发（全员完成后一并公开）",
                value=True,
                id="debate-blind",
            )
            yield Label("参辩成员 · 空格切换")
            included = set(self.previous["participants"] if resume else self.members)
            moderator = (self.previous or {}).get("moderator")
            selected = [pid for pid in self.members if pid in included]
            yield SelectionList(*((plain(label), pid, pid in included) for pid, label in self.members.items()), id="debate-members")
            yield Label("负责总结")
            yield Select([(plain(self.members[pid]), pid) for pid in selected],
                         value=moderator if moderator in selected else next(iter(selected), Select.BLANK),
                         id="debate-moderator")
            with Horizontal(id="debate-actions"):
                yield Button("继续论道" if resume else "开始论道", id="debate-start", variant="primary")
                yield Button("取消", id="debate-cancel")

    @on(SelectionList.SelectedChanged)
    def participants_changed(self, event):
        moderator = self.query_one("#debate-moderator", Select)
        selected = event.selection_list.selected
        previous = moderator.value
        moderator.set_options([(plain(self.members[pid]), pid) for pid in selected])
        if selected:
            moderator.value = previous if previous in selected else selected[0]

    @on(Button.Pressed, "#debate-start")
    def submit_debate(self):
        topic = self.query_one("#debate-topic", Input).value.strip()
        min_eff_raw = self.query_one("#debate-min-effective", Input).value.strip()
        ceiling = self.query_one("#debate-max", Input).value.strip()
        selected = self.query_one("#debate-members", SelectionList).selected
        moderator = self.query_one("#debate-moderator", Select).value
        try:
            minimum = int(self.query_one("#debate-min", Input).value.strip())
            min_effective = int(min_eff_raw) if min_eff_raw else None
            maximum = int(ceiling) if ceiling else None
            if minimum < 0 or (maximum is not None and maximum < minimum):
                raise ValueError
            if min_effective is not None and (min_effective < 0 or (maximum is not None and min_effective > maximum)):
                raise ValueError
        except ValueError:
            self.notify("轮数须为非负整数，最少/最少有效轮数不能大于最多轮数。", severity="warning")
            return
        if not topic or len(selected) < (1 if maximum == 0 else 2) or moderator not in selected:
            self.notify("请填写议题，选择参辩成员和总结人。论道至少需要两位，直接总结时需要一位。", severity="warning")
            return
        self.dismiss({"feedback" if self.previous is not None else "topic": topic,
                      "min_rounds": minimum, "min_effective_rounds": min_effective, "max_rounds": maximum,
                      "blind_first": self.query_one("#debate-blind", Checkbox).value,
                      "moderator": moderator, "participants": selected})

    @on(Button.Pressed, "#debate-cancel")
    def cancel(self):
        self.action_cancel()

    def action_cancel(self):
        self.dismiss()


class HostPicker(ModalScreen[str]):
    BINDINGS = [("escape", "cancel", "取消")]
    DEFAULT_CSS = """
    HostPicker { align: center middle; }
    #host-picker { width: 78; max-width: 96%; height: 18; max-height: 96%;
                   border: round #9f7523; background: $surface; padding: 0 1; }
    #host-options { height: 1fr; }
    """

    def __init__(self, current, hosts):
        super().__init__()
        self.current = current
        self.hosts = hosts
        self.names = ["local"] + [row["alias"] for row in hosts["hosts"]]

    def compose(self):
        with Vertical(id="host-picker"):
            yield Static("当前 " + plain(self.current) + " · 默认 " + plain(self.hosts["default"]), markup=False)
            options = [Option(Text("本机 · local"))]
            for row in self.hosts["hosts"]:
                options.append(Option(Text(plain(row["alias"] + " · " + row["base"]))))
            yield OptionList(*options, id="host-options")
            yield Static("Enter 切换并设为默认 · Esc 返回 · 用 any connect 添加主机")

    @on(OptionList.OptionSelected)
    def selected(self, event):
        self.dismiss(self.names[event.option_index])

    def action_cancel(self):
        self.dismiss()


def probe_terminal_host(alias, local_port):
    from .cli import LocalClient
    from .cli_autostart import ensure_backend
    from .cli_remote import resolve_remote_client

    target: Any = resolve_remote_client(alias)
    if target is None:
        target = LocalClient(ensure_backend(local_port))
    if not isinstance(target.call("/api/rooms").get("rooms"), list):
        raise CliError("无法读取目标主机的会话，已保留原连接。")
    return target


class AnYTerminal(App):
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

    @on(Button.Pressed, "#back-projects")
    def action_show_projects(self):
        previous = self.room
        self.select_room(None)
        rooms = self.query_one("#rooms", OptionList)
        if previous and any(row["id"] == previous for row in self.rooms):
            with suppress(Exception):
                rooms.highlighted = rooms.get_option_index(previous)
        self.focus_main()

    def action_switch_to_rooms(self):
        if self.room is None:
            return
        prompt = self.composer.prompt
        if self.focused is prompt and (bool(getattr(prompt, "text", "")) or self.composer.menu.display):
            return
        self.action_show_projects()

    def action_switch_to_chat(self):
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
    def action_toggle_details(self):
        if self.room is not None:
            self.set_details(not self.show_details)

    def action_board_tab(self):
        self.action_toggle_details()

    def set_details(self, visible):
        self.show_details = visible
        self.query_one("#layout").set_class(visible, "expanded")
        self.focus_main()
        if visible and self.state:
            self.call_after_refresh(self._refresh_details_layout)
        elif not visible:
            self.call_after_refresh(self._sync_transcript_width)

    def _details_wrap_width(self) -> int:
        width = 0
        with suppress(Exception):
            details_widget = self.query_one("#details", Static)
            region_w = getattr(details_widget.content_region, "width", 0) or 0
            if region_w > 0:
                width = region_w
        if width <= 0:
            total = max(40, getattr(self.size, "width", 100) or 100)
            if self.show_details and total < 100:
                width = total - 4
            else:
                width = min(42, int(total * 0.44)) - 5
        return max(20, width - 1)

    def _refresh_details_layout(self):
        if self.show_details and self.state:
            self.render_state(self.state)
        self.call_after_refresh(self._sync_transcript_width)

    def focus_main(self):
        if self.room is None:
            self.query_one("#rooms").focus()
        elif self.show_details and self.size.width < 100:
            self.query_one("#hide-members").focus()
        else:
            self.query_one("#message").focus()

    def action_compose_message(self):
        if self.room is not None and self.show_details and self.size.width < 100:
            self.set_details(False)
        else:
            self.focus_main()

    def action_help(self):
        self.push_screen(HelpModal())

    def action_find_in_room(self):
        if self.room is None:
            self.action_resume()
            return
        self.composer.set_text("/find ")
        self.composer.prompt.focus()

    def action_scroll_transcript_up(self):
        if self.room is not None and self.screen is self.default_screen:
            self.query_one("#transcript", RichLog).scroll_page_up(animate=False)

    def action_scroll_transcript_down(self):
        if self.room is not None and self.screen is self.default_screen:
            self.query_one("#transcript", RichLog).scroll_page_down(animate=False)

    def action_home_archive(self):
        if self.room is not None or self.screen is not self.default_screen:
            return
        opt = self.query_one("#rooms", OptionList).highlighted_option
        if opt and opt.id:
            title = next((r["title"] for r in self.rooms if r["id"] == opt.id), opt.id)
            self._confirm_archive(opt.id, title)

    def action_home_delete(self):
        if self.room is not None or self.screen is not self.default_screen:
            return
        opt = self.query_one("#rooms", OptionList).highlighted_option
        if opt and opt.id:
            title = next((r["title"] for r in self.rooms if r["id"] == opt.id), opt.id)
            self._confirm_delete_room(opt.id, title)

    def _pending_approvals(self):
        pending = []
        for member in self.state.get("participants", []):
            approval = (self.state.get("ais") or {}).get(member, {}).get("approval")
            if isinstance(approval, dict) and approval.get("id"):
                pending.append((member, approval))
        return pending

    def _resolve_approval_target(self, argument, command):
        pending = self._pending_approvals()
        if not pending:
            raise CliError("当前没有等待确认的操作。")
        target = argument.strip().lstrip("@")
        if not target:
            if len(pending) == 1:
                return pending[0]
            names = "、".join(member for member, _ in pending)
            raise CliError(f"有多个成员等待确认（{names}），请指定：/{command} 成员ID")
        for member, approval in pending:
            if member.casefold() == target.casefold():
                return member, approval
        names = "、".join(member for member, _ in pending)
        raise CliError(f"{target} 当前没有等待确认的操作（等待中：{names}）。")

    def _trigger_approval_shortcut(self, decision):
        if self.room is None or self.sending:
            return
        command = "approve" if decision == "allow" else "reject"
        try:
            _, approval = self._resolve_approval_target("", command)
        except CliError as error:
            self.notify(str(error), severity="warning")
            return
        self.submit(room_path(self.room, "turn/approval"), {"id": approval["id"], "decision": decision})

    def action_approve_pending(self):
        self._trigger_approval_shortcut("allow")

    def action_reject_pending(self):
        self._trigger_approval_shortcut("deny")

    @on(Button.Pressed, "#terminal-account")
    def action_account(self):
        self.open_account()

    def open_account(self, *, logout=False):
        if isinstance(self.screen, AccountScreen):
            return
        self.push_screen(AccountScreen(self.client, self.account_changed, logout=logout), self.account_changed)

    def account_changed(self, _result=None) -> None:
        self.refresh_account()

    @work(exclusive=True, group="account-status")
    async def refresh_account(self):
        caps = {}
        try:
            state, caps = await account_state(self.client)
        except CliError:
            state = "unavailable"
        self.screen_stack[0].query_one("#terminal-account", Button).label = account_label(state, caps) + " F4"

    def action_resume(self):
        self.push_screen(SessionPicker(self.rooms, self.projects, self.room), self.resume_room)

    def resume_room(self, room):
        if room is not None:
            self.open_room(room)
        self.action_compose_message()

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

    def action_interrupt(self):
        now = time.monotonic()
        if now > self._esc_stop_until:
            self._esc_stop_until = now + 2.5
            self.notify("再次按 Esc（2.5 秒内）确认停止当前全部进行中的回复", severity="warning", timeout=3)
            return
        self._esc_stop_until = 0.0
        self.submit(room_path(self.room, "stop"), {})

    @on(Button.Pressed, "#home-new")
    def action_new_room(self):
        if self.sending:
            return
        option = self.query_one("#rooms", OptionList).highlighted_option
        current = self.room if self.room is not None else option.id if option else None
        project = next((r["project"] for r in self.rooms if r["id"] == current), "")
        self.open_room_form(project)

    @on(Button.Pressed, "#home-project")
    def action_new_project(self):
        if not self.sending:
            self.push_screen(CreateForm([], "", create_project=True), self.create_project)

    def open_room_form(self, project):
        contacts = self.state.get("agents") or []
        self.push_screen(CreateForm(self.projects, project, contacts=contacts), self.create_room)

    def create_room(self, data):
        if data is not None:
            self.submit("/api/rooms/new", data, created=True)

    def create_project(self, data):
        if data is not None:
            self.submit("/api/projects/new", data, project_created=True)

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

    def _append_transcript(self, item, *, scroll_end=None, message=None):
        self._transcript_items.append(item)
        self._transcript_records.append(dict(message) if isinstance(message, dict) else None)
        if len(self._transcript_items) > 1000:
            del self._transcript_items[:-1000]
            del self._transcript_records[:-1000]
            if not self._trimmed_notice_shown:
                self._trimmed_notice_shown = True
                self.notify("当前会话已超过 1000 条，较早记录已自动折叠以保持流畅。", timeout=4)
        log = self.query_one("#transcript", RichLog)
        width = log.scrollable_content_region.width
        if width > 0:
            self._transcript_width = width
        log.write(item, expand=True, scroll_end=scroll_end)

    def _rebuild_transcript(self, *, force_width=False):
        log = self.query_one("#transcript", RichLog)
        follow = log.is_vertical_scroll_end
        max_y = getattr(log, "max_scroll_y", 0) or 0
        ratio = (log.scroll_y / max_y) if (not follow and max_y > 0) else None
        if force_width:
            width = log.scrollable_content_region.width
            if width > 0:
                self._transcript_width = width
        log.clear()
        for item in self._transcript_items:
            log.write(item, expand=True, scroll_end=False)
        if follow:
            log.scroll_end(animate=False)
        elif ratio is not None:
            def _restore_scroll():
                new_max = getattr(log, "max_scroll_y", 0) or 0
                if new_max > 0:
                    log.scroll_to(y=ratio * new_max, animate=False)
            self.call_after_refresh(_restore_scroll)

    def _sync_transcript_width(self):
        if self.room is None or (self.show_details and self.size.width < 100) or not self._transcript_items:
            return
        log = self.query_one("#transcript", RichLog)
        width = log.scrollable_content_region.width
        if width <= 0 or width == self._transcript_width:
            return
        self._rebuild_transcript(force_width=True)

    def write(self, value, style=None):
        log = self.query_one("#transcript", RichLog)
        self._append_transcript(Text(plain(value), style=style), scroll_end=log.is_vertical_scroll_end)

    def status(self, message):
        widget = self.query_one("#status", Static)
        widget.update(plain(target_label(self.client) + (" · " + str(message) if message else "")))
        widget.display = True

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

    def render_rooms(self, payload, *, force=False):
        rooms = payload["rooms"]
        projects = payload["projects"]
        self.last_room = payload.get("last", self.last_room)
        if not force and rooms == self.rooms and projects == self.projects:
            widget = self.query_one("#rooms", OptionList)
            if not widget.option_count:
                widget.add_option(Option("暂无会话，可先新建项目或会话。", disabled=True))
            return
        self.rooms, self.projects = rooms, projects
        groups = {p["id"]: p["name"] for p in projects}
        archived_projects = {room.get("project", "") for room in rooms if room.get("archived")}
        buckets: dict[str, list[dict[str, Any]]] = {pid: [] for pid in groups}
        for room in rooms:
            if not room.get("archived"):
                buckets.setdefault(room.get("project", ""), []).append(room)
        options = []
        for project, rows in buckets.items():
            if not rows and project in archived_projects:
                continue
            name = groups.get(project, "独立会话")
            heading = name if rows else f"{name} · 暂无会话"
            options.append(Option(Text(plain(heading), style=f"bold {SILVER}"), disabled=True))
            for row in rows:
                state, color = room_status(row)
                options.append(Option(Text.assemble(("  ● " if row.get("running") else "  ○ ", color),
                                                    (plain(row["title"]), PAPER), ("  ·  " + state, color)), id=row["id"]))
        widget = self.query_one("#rooms", OptionList)
        previous = widget.highlighted_option
        selected = previous.id if not force and previous and previous.id else self.room or self.last_room
        widget.set_options(options or [Option("暂无会话，可先新建项目或会话。", disabled=True)])
        widget.highlighted = next((i for i, opt in enumerate(options) if opt.id and opt.id == selected),
                                  next((i for i, opt in enumerate(options) if opt.id), None))

    def render_state(self, state):
        self.state = state
        title = plain(state["title"])
        mode = " 干活 " if state.get("mode") == "work" else " 讨论 "
        mode_bg = GOLD if state.get("mode") == "work" else SILVER
        project_id = state.get("project") or next((r["project"] for r in self.rooms if r["id"] == self.room), "")
        project = next((p["name"] for p in self.projects if p["id"] == project_id), "")
        heading = Text.assemble((plain(project) + " / " if project else "", f"dim {MUTED_TEXT}"), (title, f"bold {PAPER}"))
        self.query_one("#title", Static).update(heading)
        self.query_one("#meeting-mode", Static).update(Text(mode, style=f"bold {INK} on {mode_bg}"))
        names = {a["id"]: a["label"] for a in state.get("agents", [])}
        colors = agent_colors(state)
        roster = Text("◆ 你", style=f"bold {SILVER}", no_wrap=True, overflow="ignore")
        running = state.get("running", [])
        member_rows = []
        for member in state.get("participants", []):
            info = state.get("ais", {}).get(member, {})
            connection = state.get("members", {}).get(member, {})
            transport = connection.get("transport")
            tag = {"local": "本机", "desktop": "桌面", "member": "远端", "human": "人类", "http": "HTTP"}.get(transport, "")
            member_color = SILVER if transport == "human" else colors.get(member, MINT)
            if info.get("handed_off"):
                status, status_color = "已交接", MUTED_TEXT
            elif info.get("approval"):
                status, status_color = "等你确认", CORAL
            elif member in running:
                status, status_color = "回复中", f"bold {GOLD}"
            elif info.get("busy"):
                status, status_color = "排队", SILVER
            elif info.get("failure") is not None:
                status, status_color = "执行失败", RED
            elif transport in ("desktop", "member") and not connection.get("automatic"):
                status, status_color = "未连接", "dim"
            elif transport == "human":
                status, status_color = "在线", SILVER
            else:
                status, status_color = "空闲", member_color
            name = names.get(member, member)
            roster.append("  ·  ", style="dim")
            roster.append(f"{'○' if transport == 'human' else '●'} {plain(name)}", style=member_color)
            if status not in ("空闲", "在线"):
                roster.append(" " + status, style=status_color)
            model = info.get("model", {}).get("label") if transport != "human" else ""
            member_rows.append((transport == "human", member, name, member_color, tag, status, status_color, model))
        self.query_one("#roster", Static).update(roster)

        board = state.get("board") or []
        notes = [i for i in board if i.get("kind") == "note"]
        todos = [i for i in board if i.get("kind") != "note"]
        pending_todos = [i for i in todos if not i.get("done")]
        done_todos = [i for i in todos if i.get("done")]
        self.query_one("#details-label", Label).update(
            f"看板({len(pending_todos)} 待办) · 成员" if pending_todos else "看板与成员"
        )

        details = Text()
        wrap_w = self._details_wrap_width()
        pending_approvals = self._pending_approvals()
        first_section = True
        if pending_approvals:
            append_details_header(details, "等待确认", CORAL, count=len(pending_approvals), first=True)
            first_section = False
            for idx, (member, approval) in enumerate(pending_approvals):
                if idx:
                    details.append("\n")
                rem = approval.get("remaining")
                rem_tag = f"（约 {rem}s）" if isinstance(rem, int) else ""
                _append_wrapped_row(
                    details, "  ! ", f"bold {CORAL}",
                    f"{names.get(member, member)}：{approval.get('title', '')}{rem_tag}", PAPER,
                    cont_indent="    ", total_width=wrap_w,
                )
            details.append("\n  F7 或 /approve 批准 · F8 或 /reject 拒绝", style=f"bold {CORAL}")

        # 1. 会议目标
        append_details_header(details, "会议目标", SILVER, first=first_section)
        announcement = (state.get("announcement") or "").strip()
        if announcement:
            _append_wrapped_row(details, "  ▌ ", f"bold {SILVER}", announcement, f"bold {PAPER}", cont_indent="  ▌ ", total_width=wrap_w)
        else:
            details.append("  ▌ ", style=f"dim {SILVER}")
            details.append("用 /announce 设置会议目标", style=f"dim {MUTED_TEXT}")

        # 2. 待办
        append_details_header(details, "待办", SILVER, count=len(pending_todos))
        if pending_todos:
            for idx, item in enumerate(pending_todos):
                if idx:
                    details.append("\n")
                _append_wrapped_row(
                    details, "  [ ] ", f"bold {SILVER}", item["text"], PAPER,
                    id_prefix=f"#{item['id']} ", id_style=f"bold {SILVER}", cont_indent="      ", total_width=wrap_w,
                )
        else:
            details.append("  暂无", style=f"dim {MUTED_TEXT}")

        # 3. 公告
        append_details_header(details, "公告", SILVER, count=len(notes))
        if notes:
            for idx, item in enumerate(notes):
                if idx:
                    details.append("\n")
                _append_wrapped_row(
                    details, "  › ", f"bold {SILVER}", item["text"], PAPER,
                    id_prefix=f"#{item['id']} ", id_style=f"bold {SILVER}", cont_indent="    ", total_width=wrap_w,
                )
        else:
            details.append("  暂无", style=f"dim {MUTED_TEXT}")

        # 4. 已完成
        append_details_header(details, "已完成", MUTED_TEXT, count=len(done_todos))
        if done_todos:
            for idx, item in enumerate(done_todos):
                if idx:
                    details.append("\n")
                _append_wrapped_row(
                    details, "  [x] ", f"dim {SILVER}", f"#{item['id']} {item['text']}", f"dim strike {MUTED_TEXT}",
                    cont_indent="      ", total_width=wrap_w,
                )
        else:
            details.append("  暂无", style=f"dim {MUTED_TEXT}")

        # 5. 正在改的文件（仅在存在占锁时展示）
        claims = state.get("claims") or []
        if claims:
            append_details_header(details, "正在改的文件", MUTED_TEXT, count=len(claims))
            for idx, claim in enumerate(claims):
                if idx:
                    details.append("\n")
                _append_wrapped_row(
                    details, "  ▸ ", f"bold {MUTED_TEXT}", f"{claim['shown']} · {claim['who']}", PAPER,
                    cont_indent="    ", total_width=wrap_w,
                )

        # 6. 论道
        debate = state.get("debate") or {}
        debate_state = debate.get("status") or ""
        blind_done = [a for a in (debate.get("blind_done") or ()) if a not in running] if debate_state == "running" and debate.get("blind_active") else []
        blind_pending = [a for a in (debate.get("blind_pending") or ()) if a not in blind_done] if debate_state == "running" and debate.get("blind_active") else []
        if debate.get("topic"):
            phase = {"running": "进行中", "summarizing": "总结中", "completed": "已完成", "interrupted": "已中断",
                     "cancelled": "已取消", "failed": "未完成"}.get(debate_state, "")
            append_details_header(details, "论道", GOLD, right_note=phase)
            _append_wrapped_row(details, "  ▌ ", f"bold {GOLD}", debate["topic"], f"bold {PAPER}", cont_indent="  ▌ ", total_width=wrap_w)
            done_r = int(debate.get("completed_rounds") or 0)
            eff_r = int(debate.get("effective_rounds") or 0)
            min_eff_r = debate.get("min_effective_rounds")
            if min_eff_r is not None:
                round_label = f"\n  已完成 {done_r} 轮 · 有效 {eff_r}/{min_eff_r} 轮"
            elif eff_r > 0 and eff_r != done_r:
                round_label = f"\n  已完成 {done_r} 轮 · 有效 {eff_r} 轮"
            else:
                round_label = f"\n  已完成 {done_r} 轮"
            details.append(round_label, style=GOLD)
            if blind_done:
                done_names = "、".join(names.get(a, a) for a in blind_done)
                wait_names = "、".join(names.get(a, a) for a in blind_pending) or "其他成员"
                details.append(f"\n  已完成独立表态：{done_names}（等 {wait_names} 完成后一并公开）", style=MINT)

        # 6.5 工作区与 Git 状态
        git_info = state.get("git")
        workdir = state.get("workdir") or ""
        if workdir or git_info:
            append_details_header(details, "环境与 Git", SILVER)
            if git_info:
                branch = plain(git_info.get("branch") or "HEAD")
                changed = git_info.get("changed", 0)
                details.append(f"  ⎇ {branch}", style=f"bold {MINT}")
                details.append(f"  ·  {changed} 处改动", style=GOLD if changed else f"dim {MUTED_TEXT}")
                if workdir:
                    details.append("\n")
            if workdir:
                _append_wrapped_row(details, "  ▸ ", f"dim {MUTED_TEXT}", os.path.basename(workdir.rstrip("\\/")) or workdir, f"dim {MUTED_TEXT}", cont_indent="    ", total_width=wrap_w)

        # 7. 成员
        append_details_header(details, "成员", MINT, count=1 + len(member_rows))
        details.append("  ◆ ", style=f"bold {SILVER}")
        details.append("你", style=f"bold {PAPER}")
        details.append(" · 主持人", style=f"dim {MUTED_TEXT}")
        if member_rows:
            for is_human, member, name, member_color, tag, status, status_color, model in member_rows:
                details.append("\n")
                details.append("  ○ " if is_human else "  ● ", style=f"bold {member_color}")
                details.append(plain(name), style=f"bold {PAPER}")
                details.append(f" @{plain(member)}", style=f"dim {MUTED_TEXT}")
                meta = " · ".join(filter(None, (tag, status)))
                if meta:
                    details.append(f"  {meta}", style=status_color)
                if model:
                    details.append(f"\n    {plain(model)}", style=f"dim {MUTED_TEXT}")
                ctx = (state.get("ais", {}).get(member) or {}).get("ctx") or {}
                ctx_row = _format_ctx_line(ctx)
                if ctx_row:
                    details.append(f"\n    {ctx_row[0]}", style=ctx_row[1])
        else:
            details.append("\n  用 /agents 查看并邀请联系人", style=f"dim {MUTED_TEXT}")

        self.query_one("#details", Static).update(details)
        self._sync_debate_bar(debate, names)
        self._sync_approval_bar()
        live = [f"{names.get(member, member)} · 工作中 {elapsed_text(entry.get('secs'))} · {entry['text']}"
                for member, entry in state.get("live", {}).items() if entry.get("text")]
        if pending_approvals:
            for member, approval in reversed(pending_approvals):
                rem = approval.get("remaining")
                rem_tag = f" · 剩 {rem}s" if isinstance(rem, int) else ""
                live.insert(0, f"等待确认 · {names.get(member, member)}：{approval.get('title', '')}{rem_tag}（F7 /approve 批准 · F8 /reject 拒绝）")
        if debate_state in ("running", "summarizing"):
            stage = "总结中" if debate_state == "summarizing" else f"第 {debate.get('completed_rounds', 0) + 1} 轮"
            speaker = debate.get("speaker") or ""
            finish = " · 已请求收尾" if debate.get("finish_requested") and debate_state == "running" else ""
            if debate_state == "running" and debate.get("blind_active") and blind_done:
                done_names = "、".join(names.get(a, a) for a in blind_done)
                wait_names = "、".join(names.get(a, a) for a in blind_pending) or "其他成员"
                live.insert(0, f"论道 · {stage}（独立表态） · 已完成 {done_names}，等 {wait_names} 完成后一并公开{finish}")
            else:
                live.insert(0, f"论道 · {stage}" + (" · " + names.get(speaker, speaker) if speaker else "") + finish)
        if not live and state.get("running"):
            live.append("工作中 · " + "、".join(
                f"{names.get(member, member)} {elapsed_text(state.get('live', {}).get(member, {}).get('secs'))}"
                for member in state["running"]))
        if state.get("queued"):
            live.append(f"排队 {state['queued']}")
        active = next((member for member in state.get("live", {})
                       if member in running and state["live"][member].get("text")),
                      running[0] if running else None)
        self.query_one(ReplyActivity).show(
            live, color=CORAL if pending_approvals else (GOLD if active else None),
            leading=bool(pending_approvals or running or state.get("queued")),
        )
        self.composer.refresh_completion()

    def _sync_debate_bar(self, debate, names):
        with suppress(Exception):
            bar = self.query_one("#debate-bar")
            summary = self.query_one("#debate-bar-summary", Static)
            toggle = self.query_one("#debate-bar-toggle", Button)
            body = self.query_one("#debate-bar-body", Static)
            topic = (debate or {}).get("topic") or ""
            st = ((debate or {}).get("status") or "").strip()
            if not self.room or not topic or st not in ("running", "summarizing"):
                bar.display = False
                bar.remove_class("expanded")
                summary.update("")
                body.update("")
                return
            bar.display = True
            opened = bool(self._debate_bar_open.get(self.room, False))
            bar.set_class(opened, "expanded")
            toggle.label = "收起 ▴" if opened else "展开 ▾"
            phase = {"running": "论道中", "summarizing": "总结中"}.get(st, "论道")
            done_r = int(debate.get("completed_rounds") or 0)
            eff_r = int(debate.get("effective_rounds") or 0)
            min_eff = debate.get("min_effective_rounds")
            max_r = debate.get("max_rounds")
            round_head = f"第 {done_r + 1}" + (f"/{max_r}" if max_r is not None else "") + " 轮" if st == "running" else f"已完成 {done_r}" + (f"/{max_r}" if max_r is not None else "") + " 轮"
            eff_note = f" · 有效 {eff_r}/{min_eff}" if min_eff is not None else (f" · 有效 {eff_r}" if eff_r and eff_r != done_r else "")
            first_line = (plain(topic).strip().splitlines() or [""])[0].strip()
            head_text = Text()
            head_text.append(f"[{phase}] ", style=f"bold {GOLD}" if st in ("running", "summarizing") else f"bold {SILVER}")
            head_text.append(f"{round_head}{eff_note}  ", style=GOLD if min_eff is not None else f"dim {MUTED_TEXT}")
            head_text.append(first_line, style=PAPER)
            summary.update(head_text)
            if opened:
                meta = []
                parts = debate.get("participants") or []
                if parts:
                    meta.append("参辩：" + "、".join(plain(names.get(a, a)) for a in parts))
                mod = debate.get("moderator")
                if mod:
                    meta.append("总结：" + plain(names.get(mod, mod)))
                meta.append(f"最少 {int(debate.get('min_rounds') or 0)} 轮")
                if min_eff is not None:
                    meta.append(f"最少有效 {int(min_eff)} 轮")
                if max_r is not None:
                    meta.append(f"最多 {int(max_r)} 轮")
                meta.append("首轮盲发：" + ("关" if debate.get("blind_first") is False else "开"))
                body_text = Text()
                body_text.append("  " + " · ".join(meta) + "\n", style=f"dim {MUTED_TEXT}")
                body_text.append(plain(topic), style=PAPER)
                fb = (debate.get("feedback") or "").strip()
                if fb:
                    body_text.append("\n  补充反馈：" + plain(fb), style=MINT)
                body.update(body_text)
            else:
                body.update("")

    @on(Button.Pressed, "#debate-bar-toggle")
    def toggle_debate_bar(self):
        if not self.room:
            return
        self._debate_bar_open[self.room] = not self._debate_bar_open.get(self.room, False)
        debate = (self.state or {}).get("debate") or {}
        names = {a["id"]: a["label"] for a in (self.state or {}).get("agents", [])}
        self._sync_debate_bar(debate, names)
        self.focus_main()

    def _sync_approval_bar(self):
        with suppress(Exception):
            bar = self.query_one("#approval-bar")
            text_widget = self.query_one("#approval-text", Static)
            pending = self._pending_approvals() if self.room else []
            if not pending:
                bar.display = False
                text_widget.update("")
                return
            now = time.monotonic()
            names = {a["id"]: a["label"] for a in self.state.get("agents", [])}
            lines = []
            for member, ap in pending:
                aid = str(ap.get("id") or "")
                rem = ap.get("remaining")
                if aid and isinstance(rem, (int, float)):
                    self._approval_deadlines[aid] = now + max(0.0, float(rem))
                if aid and aid not in self._notified_approvals:
                    self._notified_approvals.add(aid)
                    self._ring_terminal_alert(f"待确认：{names.get(member, member)} {ap.get('title', '')}")
                left = max(0, int(round(self._approval_deadlines.get(aid, now) - now))) if aid in self._approval_deadlines else rem
                rem_tag = f"（剩 {left}s）" if isinstance(left, int) else ""
                lines.append(f"! 等待确认 · {names.get(member, member)}：{plain(ap.get('title', ''))}{rem_tag}")
            extra = f"（共 {len(pending)} 项，用 /approve 成员ID 区分）" if len(pending) > 1 else ""
            text_widget.update(lines[0] + extra)
            bar.display = True

    def _tick_approval_bar(self):
        if self.room and self._pending_approvals():
            self._sync_approval_bar()

    def _ring_terminal_alert(self, message: str):
        try:
            import sys as _sys
            if _sys.stdout and _sys.stdout.isatty():
                _sys.stdout.write("\a")
                _sys.stdout.write(f"\033]9;{plain(message)[:120]}\007")
                _sys.stdout.flush()
        except OSError:
            # Expected: non-interactive or redirected stdout may reject terminal control writes
            pass

    @on(Button.Pressed, "#approval-allow")
    def _click_approval_allow(self):
        self.action_approve_pending()

    @on(Button.Pressed, "#approval-deny")
    def _click_approval_deny(self):
        self.action_reject_pending()

    def _render_live_preview(self, live_map):
        widget = self.query_one("#live-preview", Static)
        if not isinstance(live_map, dict):
            widget.update("")
            widget.display = False
            return
        names = {a["id"]: a["label"] for a in self.state.get("agents", [])}
        colors = agent_colors(self.state)
        blocks = Text()
        shown = 0
        for member, entry in live_map.items():
            if not isinstance(entry, dict):
                continue
            answer = plain(entry.get("answer") or "").strip()
            if not answer:
                continue
            if shown:
                blocks.append("\n")
            label = plain(names.get(member, member))
            color = colors.get(member) or GOLD
            secs = elapsed_text(entry.get("secs"))
            blocks.append(f"● {label} · 输出中 {secs}\n", style=f"bold {color}")
            tail_lines = answer.splitlines()[-5:]
            snippet = "\n".join(tail_lines)
            if len(snippet) > 400:
                snippet = "…" + snippet[-399:]
            blocks.append("  " + snippet.replace("\n", "\n  "), style=PAPER)
            shown += 1
        widget.update(blocks)
        widget.display = shown > 0

    def render_messages(self, batch):
        log = self.query_one("#transcript", RichLog)
        if batch["next"] < self.cursor:
            self.cursor = 0
            self._transcript_items.clear()
            self._transcript_records.clear()
            self._recalled_ids.clear()
            log.clear()
            self.composer.history.clear()
            return
        follow = log.is_vertical_scroll_end
        colors = agent_colors(self.state)
        agents = {agent["id"]: agent for agent in self.state.get("agents", [])}
        members = self.state.get("members") or {}
        recalled_set = {int(mid) for mid in (batch.get("recalled") or []) if isinstance(mid, int) or str(mid).isdigit()}
        newly_recalled = recalled_set - self._recalled_ids
        if newly_recalled:
            self._recalled_ids.update(newly_recalled)
            changed = False
            for idx, rec in enumerate(self._transcript_records):
                if rec and rec.get("id") in newly_recalled and not rec.get("recalled"):
                    rec["recalled"] = True
                    rec["text"] = "消息已撤回"
                    rec["attachments"] = []
                    self._transcript_items[idx] = transcript_entry(rec, agents, colors, members)
                    changed = True
            if changed:
                self._rebuild_transcript()
        for message in batch["messages"]:
            if message.get("quiet"):
                continue
            speaker = message["speaker"]
            text = message.get("text")
            if speaker == "你" and text and (not self.composer.history or self.composer.history[-1] != text):
                self.composer.history.append(text)
                if len(self.composer.history) > 50:
                    del self.composer.history[0]
            if message.get("id") in self._recalled_ids:
                message = {**message, "recalled": True, "text": "消息已撤回", "attachments": []}
            self._append_transcript(transcript_entry(message, agents, colors, members), scroll_end=False, message=message)
        if follow and batch["messages"]:
            log.scroll_end(animate=False)
        self._render_live_preview(batch.get("live") or {})
        self.cursor = batch["next"]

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

    def complete_argument(self, command, argument):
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

    def argument_values(self, command, args, index, participants):
        if command == "model":
            # /model 使用交互式选择器（成员→模型→思考强度），不再走行内补全；
            # 否则补全菜单会吃掉 Enter，选择器永远打不开。完整参数仍可直接执行。
            return {}, " "
        if command == "connect" and index == 0:
            return self.discovered, " "
        if command == "connect" and index == 1:
            return {"cli": "原生命令行", "acp": "Agent Client Protocol"}, ""
        if index == 0:
            if command == "mode":
                return {"discuss": "讨论模式", "work": "干活模式"}, ""
            if command == "device":
                return {"pending": "查看待审批设备登录请求", "approve": "输入 6 位码批准登录", "reject": "拒绝待审批请求"}, " "
            if command == "update":
                return {"check": "检查 CLI 新版本", "install": "下载并安装 CLI 新版本"}, ""
            if command == "invite":
                return {row["id"]: row["label"] for row in self.state.get("agents", [])
                        if row["enabled"] and row["id"] not in participants}, ""
            if command in ("handoff", "return", "stop", "compact", "skills", "retry", "kick", "perm", "session-reset", "endpoint"):
                return participants, ""
            if command == "theme":
                return {"dark": "深色主题", "light": "浅色主题", "ansi": "终端原生 ANSI"}, ""
            if command in ("approve", "reject"):
                return {member: approval.get("title", "等待确认") for member, approval in self._pending_approvals()}, ""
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
    def send_message(self, event):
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
                self.notify("没有这个命令。输入 / 查看候选，发送以 / 开头的文字时用 //。", severity="warning")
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
            self.submit("/api/agents", None, draft=event.text)
            return
        if command == "contact-add":
            parts = argument.split(maxsplit=1)
            if len(parts) != 2 or parts[0] not in ("agent", "user"):
                self.notify("用法 /contact-add agent 名称 或 /contact-add user 名称", severity="warning")
                return
            spec = external_contact(parts[1], parts[0])
            self.submit("/api/agents/add", {"spec": spec}, draft=event.text)
            return
        if command == "scan":
            self.submit("/api/discovery/scan", {}, draft=event.text)
            return
        if command in ("account", "login", "logout"):
            self.composer.set_text("")
            self.open_account(logout=command == "logout")
            return
        if command == "connect":
            parts = argument.split()
            if len(parts) != 2 or parts[1] not in ("cli", "acp"):
                self.notify("用法 /connect ID cli 或 /connect ID acp。先用 /scan 查找程序。", severity="warning")
                return
            self.submit("/api/discovery/connect", {"id": parts[0], "via": parts[1]}, draft=event.text)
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
            self._run_host_command(command, argument.strip())
            return
        if command == "device":
            self.composer.set_text("")
            self._run_device_command(argument.strip())
            return
        if command == "network":
            self.composer.set_text("")
            self._run_network_command()
            return
        if command == "update":
            sub = argument.strip().lower()
            if sub not in ("", "check", "install"):
                self.notify("用法 /update、/update check 或 /update install", severity="warning")
                return
            if self.updating_cli:
                self.notify("正在检查或更新 CLI，请稍候…", severity="warning")
                return
            self.composer.set_text("")
            self.run_cli_update(install=(sub == "install"))
            return
        if not self.room:
            self.notify("请先选择或创建会话。", severity="warning")
            return
        if command == "share":
            self.submit("/api/invites", {"room": self.room, "base": argument}, draft=event.text)
            return
        if command in ("debate", "debate-continue"):
            self.open_debate(argument, resume=command == "debate-continue")
            return
        if command == "skills":
            self.composer.set_text("")
            self.show_skills(argument.strip().lstrip("@"))
            return
        if command == "theme":
            self.composer.set_text("")
            self._switch_theme(argument.strip().lower())
            return
        if command == "find":
            self.composer.set_text("")
            self._run_find(argument.strip())
            return
        if command == "copy":
            self.composer.set_text("")
            self._run_copy(argument.strip())
            return
        if command == "reply":
            self.composer.set_text("")
            self._set_reply(argument.strip())
            return
        if command == "attach":
            self.composer.set_text("")
            self._run_attach(argument.strip())
            return
        if command == "session-reset":
            target = argument.strip().lstrip("@")
            if not target or target not in self.state.get("participants", []):
                self.notify("用法 /session-reset 成员ID", severity="warning")
                return
            self._confirm_session_reset(target, draft=event.text)
            return
        if command == "endpoint":
            parts = argument.split()
            if len(parts) != 2 or parts[1].lower() not in ("cli", "desktop"):
                self.notify("用法 /endpoint 成员ID cli|desktop", severity="warning")
                return
            target = parts[0].lstrip("@")
            cur_ver = int(((self.state.get("execution") or {}).get(target) or {}).get("version") or 0)
            self.submit(room_path(self.room, "execution"),
                        {"ai": target, "endpoint": parts[1].lower(), "version": cur_ver}, draft=event.text)
            return
        if command == "diff":
            self.composer.set_text("")
            self._run_diff(argument.strip())
            return
        if command == "trash":
            self.composer.set_text("")
            self._run_trash(argument.strip())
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
            if not target or target not in self.state.get("participants", []):
                self.notify("用法 /kick 成员ID（成员需在当前会话中）。", severity="warning")
                return
            self._confirm_kick(target, draft=event.text)
            return
        if command == "perm" and len(argument.split()) <= 1:
            self.composer.set_text("")
            self._show_permissions(argument.strip().lstrip("@"))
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
                    clear_pending_send=(action == "send"))

    @work(group="confirm-undo")
    async def _confirm_undo(self, seq: int, *, draft: str):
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
            self.notify(plain(preview.get("error") or "无法撤回此步骤。"), severity="warning", markup=False)
            return
        plan = preview.get("plan") or {}
        lines = [f"将撤回第 #{seq} 步（{plan.get('ai') or 'AI'}）："]
        for item in (plan.get("items") or [])[:15]:
            lines.append(f"  · [{item.get('act', '')}] {item.get('path', '')}")
        extra = len(plan.get("items") or []) - 15
        if extra > 0:
            lines.append(f"  … 另有 {extra} 个文件")
        outside = plan.get("outside") or []
        if outside:
            lines.append(f"注意：以下工作区外文件不会自动撤回：{', '.join(outside[:5])}")

        def on_confirm(confirmed: bool | None):
            if confirmed and self.room == room:
                self.submit(room_path(room, "undo"), {"step": seq}, draft=draft)

        self.push_screen(
            ConfirmModal("确认撤回文件修改", "\n".join(lines), confirm_label="确认撤回", danger=True),
            on_confirm,
        )

    def _confirm_recall(self, mid: int, *, draft: str):
        room = self.room
        if not room:
            return
        target = next((rec for rec in reversed(self._transcript_records) if rec and rec.get("id") == mid), None)
        snippet = plain((target or {}).get("text") or "").strip().replace("\n", " ")
        if len(snippet) > 80:
            snippet = snippet[:79] + "…"
        body = f"确认撤回消息 #{mid}？\n撤回后会停止该消息触发的进行中回复，并将原文回填到输入框。"
        if snippet:
            body += f"\n\n原文预览：{snippet}"

        def on_confirm(confirmed: bool | None):
            if confirmed and self.room == room:
                self.submit(room_path(room, "recall"), {"id": mid}, draft=draft, restore_recall_draft=True)

        self.push_screen(
            ConfirmModal("确认撤回消息", body, confirm_label="确认撤回", danger=True),
            on_confirm,
        )

    def _confirm_wrapup(self, *, draft: str):
        room = self.room
        if not room:
            return

        def on_confirm(confirmed: bool | None):
            if confirmed and self.room == room:
                self.submit(room_path(room, "wrapup"), {}, draft=draft)

        self.push_screen(
            ConfirmModal("确认整理并落盘", "将把本场会话的结论与待办整理并落盘到工作区。确认继续？", confirm_label="确认落盘"),
            on_confirm,
        )

    @work(group="diff")
    async def _run_diff(self, argument: str):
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
                self.write("当前会话暂无可查看的文件改动步骤。", MUTED_TEXT)
                return
            seq = int(steps[-1]["seq"])
            target_path = argument.strip()
        try:
            info = await self.request(room_path(room, "step/info"), {"step": seq})
            step = info.get("step") or {}
            files = [f.get("path") for f in (step.get("files") or []) if f.get("path")]
            chosen = [target_path] if target_path else files[:3]
            if not chosen:
                self.write(f"第 #{seq} 步没有可展示的文本文件改动。", MUTED_TEXT)
                return
            out = Text()
            out.append(f"─ 第 #{seq} 步文件差异（{step.get('ai') or 'AI'}）", style=f"bold {GOLD}")
            for fpath in chosen:
                res = await self.request(room_path(room, "step/diff"), {"step": seq, "path": fpath})
                out.append(f"\n── {plain(fpath)} ──\n", style=f"bold {SILVER}")
                diff_text = str(res.get("diff") or res.get("reason") or "（无文本差异）")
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
                out.append(f"… 共 {len(files)} 个文件，输入 /diff {seq} <路径> 查看其余文件。", style=f"dim {MUTED_TEXT}")
            self._append_transcript(out, scroll_end=True)
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    def action_hosts(self):
        from .cli_remote import list_hosts
        if not self.switching_host:
            def selected(name):
                if name:
                    self._switch_host(name)
            self.push_screen(HostPicker(target_label(self.client), list_hosts()), selected)

    @work(group="switch-host")
    async def _switch_host(self, alias):
        from .cli_remote import use_host
        if self.switching_host:
            return
        if self.sending or self.updating_cli or self._pending_attachments or self._pending_reply is not None:
            self.notify("请先完成发送、更新或取消附件与引用，再切换主机。", severity="warning")
            return
        self.switching_host = True
        try:
            self.notify("正在连接 " + plain(alias), markup=False)
            target = await asyncio.to_thread(probe_terminal_host, alias, self.local_port)
            if (not self.is_running or self.screen is not self.default_screen or self.sending
                    or self._pending_attachments or self._pending_reply is not None or self.updating_cli):
                self.notify("当前操作尚未结束，已保留原连接。", severity="warning")
                return
            use_host(alias)
            self.drafts[self.room] = self.composer.prompt.text
            # The runner creates a fresh screen tree. Old requests retain the old client.
            self.exit(result=target)
        except (CliError, OSError, ValueError) as error:
            self.notify(plain(error), severity="error", markup=False)
        finally:
            self.switching_host = False

    @work(group="host-command")
    async def _run_host_command(self, command, argument):
        try:
            parts = argument.split(maxsplit=2) or ["list"]
            if {"list": 1, "get": 2, "set": 3}.get(parts[0]) != len(parts):
                raise CliError("用法 /settings list | get 字段 | set 字段 值")
            result = await asyncio.to_thread(settings_result, self.client, *parts)
            self.write(settings_text(result), SILVER)
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    @work(group="pending-devices", exclusive=True)
    async def _poll_pending_devices(self):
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
            label = plain(req.get("label") or "新设备")
            self.notify(f"设备「{label}」正在请求登录，输入 /device approve {rid} <6位验证码> 或 /device pending 查看。",
                        title="设备用户登录请求", markup=False, timeout=15)

    @work(group="device-cmd")
    async def _run_device_command(self, argument: str):
        parts = argument.split()
        sub = parts[0].lower() if parts else "pending"
        try:
            if sub in ("pending", "list", "待审批"):
                res = await self.request("/api/devices/pending")
                reqs = res.get("requests") or []
                if not reqs:
                    self.write("当前没有待审批的设备登录请求。", MUTED_TEXT)
                    return
                lines = [f"{target_label(self.client)} · /device approve <请求ID或配对ID> <6位码> [--replace]"]
                lines.extend(pending_line(req) for req in reqs)
                self.write("\n".join(lines), SILVER)
                return
            if sub in ("approve", "批准") and len(parts) >= 2:
                replace = parts[-1] == "--replace"
                params = parts[1:-1] if replace else parts[1:]
                if len(params) not in (1, 2):
                    raise CliError("用法 /device approve [请求ID或配对ID] <6位码> [--replace]")
                res = await asyncio.to_thread(approve_device, self.client, params[0],
                                              params[1] if len(params) > 1 else "", replace="__auto__" if replace else "")
                dev = res.get("device") or {}
                verb = "已替换并重连设备" if res.get("replaced") else "已允许新设备登录"
                self.write(f"{verb}：「{dev.get('label', '我的设备')}」（{dev.get('id', '')}）", MINT)
                return
            if sub in ("reject", "拒绝") and len(parts) >= 2:
                await self.request("/api/devices/pending/reject", {"id": parts[1]})
                self.write(f"已拒绝设备登录请求：{parts[1]}", SILVER)
                return
            self.notify("用法 /device pending | /device approve [请求ID或配对ID] <6位验证码> [--replace] | /device reject <请求ID>", severity="warning")
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    @work(group="network-cmd")
    async def _run_network_command(self):
        try:
            res = await self.request("/api/settings/network")
            lines = [
                f"网络模式：{res.get('mode') or 'direct'}",
                f"首选主入口：{res.get('preferred_public_base') or '（仅本机）'}",
            ]
            if res.get("lan_url"):
                lines.append(f"局域网：{res['lan_url']}")
            if res.get("tailscale_serve_url"):
                lines.append(f"Tailscale Serve：{res['tailscale_serve_url']}")
            elif res.get("tailscale_url"):
                lines.append(f"Tailscale：{res['tailscale_url']}")
            hint = res.get("hostname_hint")
            if isinstance(hint, dict) and hint.get("message"):
                lines.append(f"提示：{hint['message']}")
            self.write("\n".join(lines), SILVER)
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    @work(group="trash")
    async def _run_trash(self, argument: str):
        parts = argument.split(maxsplit=1) if argument else []
        try:
            if len(parts) == 2 and parts[0].lower() in ("restore", "恢复"):
                tid = parts[1].strip()
                res = await self.request("/api/trash/restore", {"id": tid})
                if not res.get("ok"):
                    self.notify(plain(res.get("error") or "恢复失败"), severity="warning", markup=False)
                    return
                self.render_rooms(await self.request("/api/rooms"), force=True)
                self.write(f"已从回收站恢复会话：{tid}", MINT)
                return
            payload = await self.request("/api/rooms")
            trash = payload.get("trash") or []
            if not trash:
                self.write("回收站为空。", MUTED_TEXT)
                return
            lines = ["回收站会话（输入 /trash restore <ID> 恢复）："]
            for row in trash[:20]:
                lines.append(f"  · {row.get('id')}  ·  {row.get('title') or '未命名'}")
            self.write("\n".join(lines), SILVER)
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    @work(group="claim")
    async def _run_claim(self, argument: str, *, draft: str):
        if not argument:
            self.notify("用法 /claim <路径> [原因]", severity="warning")
            return
        parts = argument.split(maxsplit=1)
        raw_path = parts[0].strip().strip('"')
        reason = parts[1].strip() if len(parts) > 1 else "用户自己在改"
        wd = self.state.get("workdir") or os.getcwd()
        abs_path = raw_path if os.path.isabs(raw_path) else os.path.normpath(os.path.join(wd, raw_path))
        try:
            res = await self.request("/api/claims/mine", {"paths": [abs_path], "reason": reason})
            if self.composer.prompt.text == draft:
                self.composer.set_text("")
            claimed = res.get("claimed") or []
            blocked = res.get("blocked") or []
            if claimed:
                self.write(f"已占锁：{', '.join(claimed)}", MINT)
            if blocked:
                self.write("占锁冲突：" + "、".join(f"{b['path']}（被 {b['by']} 占用）" for b in blocked), CORAL)
            if self.room:
                self.render_state(await self.request(room_path(self.room, "state")))
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    @work(group="unclaim")
    async def _run_unclaim(self, argument: str, *, draft: str):
        claims = self.state.get("claims") or []
        if not claims:
            self.notify("当前没有活动中的文件锁。", severity="warning")
            return
        target = None
        if not argument:
            if len(claims) == 1:
                target = claims[0]
            else:
                listing = "\n".join(f"  {i}. {c.get('shown')}（{c.get('who')}）" for i, c in enumerate(claims, 1))
                self.write("当前文件锁（输入 /unclaim <编号或路径关键词> 解锁）：\n" + listing, SILVER)
                return
        elif argument.isdecimal() and 1 <= int(argument) <= len(claims):
            target = claims[int(argument) - 1]
        else:
            needle = argument.casefold()
            target = next((c for c in claims if needle in str(c.get("shown") or "").casefold()
                           or needle == str(c.get("key") or "").casefold()), None)
        if not target:
            self.notify(f"未找到匹配的文件锁：{argument}", severity="warning")
            return
        try:
            await self.request("/api/claims/release", {"key": target["key"]})
            if self.composer.prompt.text == draft:
                self.composer.set_text("")
            self.write(f"已放开文件锁：{target.get('shown')}", MINT)
            if self.room:
                self.render_state(await self.request(room_path(self.room, "state")))
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    def _confirm_archive(self, room_id: str, title: str, *, draft: str | None = None):
        if not room_id:
            return
        def on_confirm(confirmed: bool | None):
            if confirmed:
                self._do_room_lifecycle("/api/rooms/archive", {"id": room_id, "on": True}, room_id, draft=draft)
        self.push_screen(
            ConfirmModal("确认归档会话", f"将归档会话「{title}」，归档后仍可在 Ctrl+R 中查看。", confirm_label="确认归档"),
            on_confirm,
        )

    def _confirm_delete_room(self, room_id: str, title: str, *, draft: str | None = None):
        if not room_id:
            return
        def on_confirm(confirmed: bool | None):
            if confirmed:
                self._do_room_lifecycle("/api/rooms/delete", {"id": room_id}, room_id, draft=draft)
        self.push_screen(
            ConfirmModal("确认删除会话", f"将会话「{title}」移入回收站？（可用 /trash restore 恢复）", confirm_label="移入回收站", danger=True),
            on_confirm,
        )

    @work(group="room-lifecycle")
    async def _do_room_lifecycle(self, endpoint: str, payload: dict[str, Any], room_id: str, *, draft: str | None = None):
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

    def _confirm_kick(self, target: str, *, draft: str):
        room = self.room
        if not room:
            return
        def on_confirm(confirmed: bool | None):
            if confirmed and self.room == room:
                parts = [p for p in self.state.get("participants", []) if p != target]
                perms = {k: v for k, v in (self.state.get("permissions") or {}).items() if k != target}
                self.submit(room_path(room, "members"), {"participants": parts, "permissions": perms}, draft=draft)
        self.push_screen(
            ConfirmModal("确认移出成员", f"将 @{target} 移出当前会话？历史发言会保留。", confirm_label="确认移出", danger=True),
            on_confirm,
        )

    def _show_permissions(self, target: str = ""):
        perms = self.state.get("permissions") or {}
        targets = [target] if target and target in perms else list(self.state.get("participants") or [])
        if not targets:
            self.write("当前会话暂无成员。", MUTED_TEXT)
            return
        lines = ["当前会话成员权限（修改用法：/perm 成员 work|files|board|trigger on|off）："]
        for pid in targets:
            p = perms.get(pid) or {}
            flags = " ".join(f"{k}:{'✓' if p.get(k) else '✗'}" for k in ("read", "post", "trigger", "board", "files", "work"))
            lines.append(f"  @{pid}  {flags}")
        self.write("\n".join(lines), SILVER)

    def show_status(self):
        if self.room:
            self.set_details(True)

    def _sync_quote_bar(self):
        with suppress(Exception):
            bar = self.query_one("#quote-bar", Static)
            bits = []
            if self._pending_reply is not None:
                rec = next((r for r in reversed(self._transcript_records) if r and r.get("id") == self._pending_reply), None)
                snippet = plain((rec or {}).get("text") or "").replace("\n", " ")[:48]
                bits.append(f"引用 #{self._pending_reply}（{snippet}）  [/reply clear 取消]")
            if self._pending_attachments:
                names = "、".join(a.get("name") or "附件" for a in self._pending_attachments)
                bits.append(f"附件({len(self._pending_attachments)})：{names}  [/attach clear 清空]")
            bar.update("  ·  ".join(bits))
            bar.display = bool(bits)

    def _switch_theme(self, name: str):
        mapping = {"dark": "any", "light": "any-light", "ansi": "any-ansi"}
        if not name:
            order = ["any", "any-light", "any-ansi"]
            nxt = order[(order.index(self.theme) + 1) % len(order)] if self.theme in order else "any"
            self.theme = nxt
        elif name in mapping:
            self.theme = mapping[name]
        else:
            self.notify("用法 /theme dark | light | ansi", severity="warning")
            return
        self.notify(f"已切换终端主题：{self.theme}", timeout=3)

    def _run_find(self, keyword: str):
        if not keyword:
            self.notify("用法 /find <关键词>", severity="warning")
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
            self.write(f"未找到包含「{keyword}」的消息。", MUTED_TEXT)
            return
        self.write(f"搜索「{keyword}」共命中 {len(hits)} 条：\n" + "\n".join(hits[-20:]), SILVER)

    def _run_copy(self, argument: str):
        target = None
        if argument.isdecimal():
            mid = int(argument)
            target = next((r for r in reversed(self._transcript_records) if r and r.get("id") == mid), None)
        else:
            target = next((r for r in reversed(self._transcript_records)
                           if r and not r.get("recalled") and r.get("speaker") not in ("你", "系统") and r.get("text")), None)
        if not target or not target.get("text"):
            self.notify("没有可复制的消息内容。", severity="warning")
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
        self.notify(f"已复制消息 #{target.get('id')}（{len(text)} 字）到剪贴板。", timeout=3)

    def _set_reply(self, argument: str):
        if argument.lower() in ("clear", "off", "取消"):
            self._pending_reply = None
            self._sync_quote_bar()
            return
        if argument.isdecimal():
            mid = int(argument)
        else:
            last = next((r for r in reversed(self._transcript_records) if r and not r.get("recalled") and r.get("id") is not None), None)
            if not last:
                self.notify("当前没有可引用的消息。", severity="warning")
                return
            mid = int(last["id"])
        self._pending_reply = mid
        self._sync_quote_bar()

    @work(group="attach")
    async def _run_attach(self, argument: str):
        if argument.lower() in ("clear", "清空"):
            self._pending_attachments.clear()
            self._sync_quote_bar()
            return
        if not argument or not self.room:
            self.notify("用法 /attach <本地文件路径> 或 /attach clear", severity="warning")
            return
        raw_path = argument.strip().strip('"').strip("'")
        wd = self.state.get("workdir") or os.getcwd()
        full = raw_path if os.path.isabs(raw_path) else os.path.normpath(os.path.join(wd, raw_path))
        try:
            uploaded = await asyncio.to_thread(self.client.upload, self.room, full)
            self._pending_attachments.append(uploaded)
            self._sync_quote_bar()
            self.notify(f"已添加附件：{uploaded.get('name') or os.path.basename(full)}", timeout=3)
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)

    def _confirm_session_reset(self, target: str, *, draft: str):
        room = self.room
        if not room:
            return
        def on_confirm(confirmed: bool | None):
            if confirmed and self.room == room:
                self.submit(room_path(room, "session/reset"), {"ai": target}, draft=draft)
        self.push_screen(
            ConfirmModal("确认重置底层会话", f"重置 @{target} 的底层上下文会话？聊天记录保留，下轮将开启全新上下文。", confirm_label="确认重置", danger=True),
            on_confirm,
        )

    def show_skills(self, target=""):
        if not self.room:
            return
        ais = self.state.get("ais") or {}
        targets = [target] if target and target in ais else list(ais.keys())
        if not targets:
            self.write("当前会话暂无 AI 成员。", MUTED_TEXT)
            return
        lines = []
        for ai in targets:
            tools = (ais.get(ai) or {}).get("tools") or {}
            mcp_n = tools.get("mcp", 0)
            plug_n = tools.get("plugins", 0)
            skill_n = tools.get("skills", 0)
            lines.append(f"@{ai} · MCP {mcp_n} · 插件 {plug_n} · 技能 {skill_n}")
        self.write("当前会话已启用扩展概览：\n" + "\n".join(lines), SILVER)
        self._load_room_skills()

    @work(group="skills")
    async def _load_room_skills(self):
        room = self.room
        if not room:
            return
        try:
            res = await self.request(room_path(room, "tools"))
            skills = [(str(s.get("name") or ""), str(s.get("description") or ""))
                      for s in (res.get("skills") or []) if isinstance(s, dict) and s.get("name")]
            if self.room == room and skills:
                self.composer.extra_skills = skills
                self.write("可用技能（可直接输入 /<技能名> 补全）：" + "、".join("/" + n for n, _ in skills[:15]), MINT)
        except CliError:
            # Expected: room tools endpoint is optional when agent tools are unavailable
            pass

    def open_debate(self, topic, *, resume=False):
        previous = self.state.get("debate") if resume else None
        if resume and (not previous or previous.get("status") in ("running", "summarizing")):
            self.notify("当前没有可继续的论道。", severity="warning")
            return
        permissions = self.state.get("permissions", {})
        participants = self.state.get("participants", [])
        agents = self.state.get("agents", [])
        members = {a["id"]: a["label"] for a in agents if a["id"] in participants and a.get("kind") != "user"
                   and permissions.get(a["id"], {}).get("read") and permissions.get(a["id"], {}).get("post")
                   and not self.state.get("ais", {}).get(a["id"], {}).get("handed_off")
                   and self.state.get("execution", {}).get(a["id"], {}).get("phase", "ready") == "ready"}
        if not members:
            self.notify("当前会话没有可参加论道的 Agent。", severity="warning")
            return
        room = self.room
        draft = self.composer.prompt.text
        action = "debate/continue" if resume else "debate/start"

        def start_debate(data):
            if data is not None:
                self.submit(room_path(room, action), data, draft=draft)

        self.push_screen(DebateForm(members, topic, previous), start_debate)

    def open_model_picker(self, member):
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
                             or (info.get("observed") or {}).get("model") or "默认")
                cur_effort = (info.get("effort") or info.get("effective_effort") or info.get("default_effort")
                              or (info.get("observed") or {}).get("effort") or "")
                summary = cur_model + ((" · " + CLI_EFFORT_LABELS.get(cur_effort, cur_effort)) if cur_effort else "")
                configurable.append((pid, labels.get(pid, pid), summary))
        if not configurable:
            self.notify("这场会话里没有可配置模型的成员。输入 /model 成员 模型 [强度] 手动指定。", severity="warning")
            return
        model_info = {pid: (ais.get(pid) or {}).get("model") or {} for pid, _, _ in configurable}
        if member:
            if member not in model_info:
                self.notify("%s 不在可配置的成员里（可选：%s）" % (member, "、".join(pid for pid, _, _ in configurable)), severity="warning")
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

    def message_action(self, command, argument, value):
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
                raise CliError("用法 /rename 新会话名称")
            return "rename", {"title": title}
        if command == "undo":
            undone = set(self.state.get("steps_undone") or [])
            steps = [s for s in (self.state.get("steps") or []) if s.get("seq") not in undone]
            if argument.strip():
                if not argument.strip().isdecimal():
                    raise CliError("用法 /undo [步骤编号]")
                seq = int(argument.strip())
            elif steps:
                seq = int(steps[-1]["seq"])
            else:
                raise CliError("当前会话暂无可撤回的文件修改步骤。")
            return "undo", {"step": seq}
        if command == "recall":
            if argument.strip():
                if not argument.strip().isdecimal():
                    raise CliError("用法 /recall [消息ID]")
                mid = int(argument.strip())
            else:
                mine = [rec for rec in reversed(self._transcript_records)
                        if rec and rec.get("speaker") == "你" and not rec.get("recalled") and rec.get("id") is not None]
                if not mine:
                    raise CliError("当前没有可撤回的发言。")
                mid = int(mine[0]["id"])
            return "recall", {"id": mid}
        if command in ("handoff", "return"):
            target = argument.strip().lstrip("@")
            if not target:
                raise CliError(f"用法 /{command} 成员ID")
            return "handoff", {"ai": target, "on": command == "handoff"}
        if command == "model":
            parts = argument.split()
            if len(parts) == 2 and parts[1].lower() == "refresh":
                return "models/refresh", {"ai": parts[0].lstrip("@")}
            if len(parts) not in (2, 3):
                raise CliError("用法 /model 成员 模型 [强度]，或 /model 成员 refresh 刷新索引。")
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
                raise CliError("用法 /mode [discuss|work]")
            return "mode", {"mode": resolved_mode}
        if command == "invite":
            target = argument.strip().lstrip("@")
            contact = next((a for a in self.state.get("agents", []) if a["id"] == target and a["enabled"]), None)
            if contact is None:
                raise CliError("请用 /agents 查看已启用的联系人 ID。")
            if target in self.state.get("participants", []):
                raise CliError("此联系人已经加入会话。")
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
                raise CliError("当前没有可重试的失败任务。")
            return "turn/retry", {"id": msg_id}
        if command == "perm":
            parts = argument.split()
            if len(parts) != 3:
                raise CliError("用法 /perm 成员 work|files|board|trigger on|off")
            target = parts[0].lstrip("@")
            key = parts[1].lower()
            val_str = parts[2].lower()
            if target not in self.state.get("participants", []):
                raise CliError(f"成员 @{target} 不在当前会话中。")
            if key not in ("read", "post", "trigger", "board", "files", "work"):
                raise CliError("可调整权限项：work、files、board、trigger、read、post")
            if val_str not in ("on", "off", "true", "false", "1", "0"):
                raise CliError("开关请填 on 或 off。")
            enabled = val_str in ("on", "true", "1")
            perms = {pid: dict(cfg) for pid, cfg in (self.state.get("permissions") or {}).items()}
            perms.setdefault(target, {"read": True, "post": True, "trigger": True})[key] = enabled
            return "members", {"participants": list(self.state.get("participants") or []), "permissions": perms}
        if command == "announce":
            return "announcement", {"text": argument}
        if command == "note":
            if not argument:
                raise CliError("用法 /note 公告内容")
            return "board", {"op": "add", "kind": "note", "text": argument}
        if command == "todo":
            if not argument:
                raise CliError("用法 /todo 待办内容")
            return "board", {"op": "add", "kind": "todo", "text": argument}
        if command == "done":
            if not argument.isascii() or not argument.isdecimal() or len(argument) > 15:
                raise CliError("用法 /done 待办编号")
            return "board", {"op": "done", "id": int(argument)}
        if command == "undone":
            if not argument.isascii() or not argument.isdecimal() or len(argument) > 15:
                raise CliError("用法 /undone 待办编号")
            return "board", {"op": "undone", "id": int(argument)}
        if command == "board-del":
            if not argument.isascii() or not argument.isdecimal() or len(argument) > 15:
                raise CliError("用法 /board-del 条目编号")
            return "board", {"op": "del", "id": int(argument)}
        payload: dict[str, Any] = {"text": value}
        if self._pending_reply is not None:
            payload["reply_to"] = self._pending_reply
        if self._pending_attachments:
            payload["attachments"] = list(self._pending_attachments)
        return "send", payload

    @work(group="send")
    async def submit(self, path, data, *, draft=None, created=False, project_created=False, handoff=None,
                     restore_recall_draft=False, clear_pending_send=False):
        if self.sending:
            return
        self.sending = True
        room = self.room
        try:
            if clear_pending_send:
                attempt = self._send_attempts.get(path)
                if not attempt or attempt[0] != data:
                    attempt = (data, secrets.token_hex(16))
                    self._send_attempts[path] = attempt
                data = {**data, "request_id": attempt[1]}
            if path == "/api/discovery/connect":
                result = await self.connect_harness(data)
            elif path == "/api/invites":
                options = await asyncio.to_thread(share_options, self.client.call, data["base"])
                result = await asyncio.to_thread(share_room, self.client.call, data["room"], options)
            else:
                result = await self.request(path, data)
            if clear_pending_send:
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
            if project_created:
                project = result["project"]
                self.render_rooms(await self.request("/api/rooms"))
                self.open_room_form(project["id"])
            elif created:
                self.select_room(result["id"])
                self.render_rooms(await self.request("/api/rooms"))
                self.action_compose_message()
            elif path == "/api/agents":
                self.write("\n".join(f"{a['id']}  ·  {a['label']}  ·  {'启用' if a['enabled'] else '未启用'}"
                                     for a in result["agents"]) or "没有已配置的联系人。", "cyan")
            elif path == "/api/agents/add":
                contact = data["spec"]["id"]
                self.write(f"已添加联系人 {contact}\n用 /invite {contact} 加入会话。", "cyan")
                if self.room:
                    selected = self.room
                    state = await self.request(room_path(selected, "state"))
                    if self.room == selected:
                        self.render_state(state)
            elif path == "/api/invites":
                if room == self.room:
                    self.write(f"邀请链接（有效期 7 天）\n{result['url']}", "cyan")
                else:
                    self.notify(result["url"], title=f"会话 {room} 的邀请链接", markup=False, timeout=45)
            elif path == "/api/discovery/scan":
                lines = []
                self.discovered = {}
                for item in result.get("detected", []):
                    options = item.get("options", [])
                    modes = ["cli"] if any(mode in CLI_VIAS for mode in options) else []
                    if "acp" in options:
                        modes.append("acp")
                    if modes:
                        self.discovered[item["id"]] = item["label"]
                        lines.append(f"{item['id']}  ·  {item['label']}  ·  {' / '.join(modes)}")
                self.write("\n".join(lines) or "没有发现可直连的本机 CLI 或 ACP 程序。", "cyan")
            elif path == "/api/discovery/connect":
                self.write(f"{result['id']}  ·  {result.get('msg') or '接入成功'}\n用 /invite {result['id']} 加入当前会话。", "cyan")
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
                        self.write(f"在另一个终端运行\n{command}\n完成后在这里输入 /return {handoff}", "cyan")
        except CliError as error:
            self.notify(plain(error), severity="error", markup=False)
        finally:
            self.sending = False

    @work(group="cli-update")
    async def run_cli_update(self, *, install: bool):
        if self.updating_cli:
            return
        self.updating_cli = True
        self.write("正在检查 AnY CLI 更新（与桌面端更新独立）…", "dim")
        try:
            result = await asyncio.to_thread(cli_updater.check)
            state = result.get("state")
            if state == "error":
                msg = f"检查 AnY CLI 更新失败：{result.get('error') or '请检查网络后重试'}"
                self.write(msg, RED)
                self.notify(plain(msg), severity="error", markup=False)
                return
            if state != "available":
                msg = f"AnY CLI 当前已是最新版本（v{result.get('current')}，独立于桌面端更新）。"
                self.write(msg, "cyan")
                return

            notes = f"\n{result['notes']}" if result.get("notes") else ""
            if not install:
                hint = (
                    "\n输入 /update install 即可下载并安装新版 CLI（不影响桌面端）。"
                    if result.get("can_install")
                    else "\n当前为源码运行模式，请在源码目录执行 git pull 更新。"
                )
                self.write(
                    f"发现 AnY CLI 新版本 v{result['latest']}（当前 v{result['current']}）{notes}{hint}",
                    GOLD,
                )
                return

            if not result.get("can_install") or not result.get("release"):
                msg = (
                    f"发现 AnY CLI 新版本 v{result['latest']}（当前 v{result['current']}）。\n"
                    "当前不是通过官方终端安装脚本部署的环境，请在源码目录执行 git pull 更新。"
                )
                self.write(msg, CORAL)
                return

            self.write(f"正在下载并安装 AnY CLI v{result['latest']}…", "cyan")
            installed = await asyncio.to_thread(cli_updater.install_update, result["release"])
            msg = (
                f"AnY CLI 已更新至 v{installed['installed']}（{installed['commit'][:7]}），桌面端未受影响。\n"
                "退出后重新运行 any 即可启用新版（可输入 /quit 退出）。"
            )
            self.write(msg, MINT)
            self.notify("AnY CLI 更新完成，重新运行 any 即可生效。", timeout=6)
        except Exception as error:
            msg = f"AnY CLI 更新失败：{error}"
            self.write(msg, RED)
            self.notify(plain(msg), severity="error", markup=False)
        finally:
            self.updating_cli = False
