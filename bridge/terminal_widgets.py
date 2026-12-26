"""Rich transcript, board, status and live rendering."""
import os
import re
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Any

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
from textual import on
from textual.widgets import Button, Input, Label, OptionList, RichLog, Static
from textual.widgets.option_list import Option

from .cli import target_label
from .i18n import tr
from .terminal_appearance import (
    GlyphSet,
    TerminalPalette,
    default_appearance,
    resolve_glyphs,
    resolve_palette,
)
from .terminal_filter import filter_tui_rooms
from .terminal_filter import parse_room_filter_query as parse_room_filter_query
from .terminal_input import COMMANDS, HOME_COMMANDS, command_matches, plain, resolve_command_name

if TYPE_CHECKING:
    from .terminal import AnYTerminal


CLI_VIAS = ("cli", "codex", "claude")

_DEFAULT_PALETTE = resolve_palette(default_appearance())
_DEFAULT_GLYPHS = resolve_glyphs(default_appearance())


def _app_palette(app: Any = None) -> TerminalPalette:
    pal = getattr(app, "palette", None)
    return pal if isinstance(pal, TerminalPalette) else _DEFAULT_PALETTE


def _app_glyphs(app: Any = None) -> GlyphSet:
    glyphs = getattr(app, "glyphs", None)
    return glyphs if isinstance(glyphs, GlyphSet) else _DEFAULT_GLYPHS


def _app_message_style(app: Any = None) -> str:
    cfg = getattr(app, "appearance", None)
    return str(getattr(cfg, "message_style", "airy") or "airy")


def motion_enabled(app):
    cfg = getattr(app, "appearance", None)
    if cfg is not None and cfg.motion == "none":
        return False
    return not app.no_color and app.animation_level != "none"


def readable_agent_color(raw_color, index=0, *, palette: TerminalPalette | None = None):
    pal = palette or _DEFAULT_PALETTE
    if pal.ansi_safe:
        return pal.agent_fallbacks[index % len(pal.agent_fallbacks)]
    if re.fullmatch(r"#[0-9a-fA-F]{6}", raw_color or ""):
        r, g, b = int(raw_color[1:3], 16), int(raw_color[3:5], 16), int(raw_color[5:7], 16)
        luma = 0.299 * r + 0.587 * g + 0.114 * b
        if pal.dark and luma >= 85:
            return raw_color
        if (not pal.dark) and luma <= 155:
            return raw_color
    return pal.agent_fallbacks[index % len(pal.agent_fallbacks)]


def agent_colors(state, *, palette: TerminalPalette | None = None):
    return {
        agent["id"]: readable_agent_color(agent.get("color"), idx, palette=palette)
        for idx, agent in enumerate(state.get("agents", []))
    }


def elapsed_text(seconds):
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    return f"{seconds // 3600}h {seconds % 3600 // 60}m"


def _message_body_items(message, *, markdown=False, palette: TerminalPalette | None = None,
                        glyphs: GlyphSet | None = None):
    pal = palette or _DEFAULT_PALETTE
    gl = glyphs or _DEFAULT_GLYPHS
    items: list[Any] = []
    if duration := message.get("duration"):
        items.append(Text(tr(f"{gl.duration} 已工作 {elapsed_text(duration)}", f"{gl.duration} Worked {elapsed_text(duration)}"), style=f"dim {pal.muted}"))
    if reply := message.get("reply_to"):
        items.append(Text(f"{gl.reply} {plain(reply.get('speaker', ''))}{tr('：', ': ')}{plain(reply.get('text', ''))}", style=f"dim {pal.muted}"))
    if message.get("recalled"):
        items.append(Text(tr("消息已撤回", "Message recalled"), style=f"dim {pal.muted}"))
    elif text := message.get("text"):
        items.append(
            Markdown(plain(text), hyperlinks=False, code_theme=pal.code_theme)
            if markdown else Text(plain(text), style=pal.paper)
        )
    for attachment in message.get("attachments", []):
        items.append(Text(f"{gl.attach} " + plain(attachment.get("name", tr("文件", "file"))), style=f"bold {pal.silver}"))
    return items


class Barred:
    """Render a child with a vertical bar prefix on every line, optionally over a background."""

    def __init__(self, renderable, prefix="│ ", style="cyan", *, bg=None):
        self.renderable = renderable
        self.prefix = prefix
        self.style = style
        self.bg = bg

    def __rich_console__(self, console, options):
        width = max(4, options.max_width - cell_len(self.prefix))
        lines = console.render_lines(self.renderable, options.update(width=width), pad=False)
        bar = Segment(self.prefix, Style.parse(self.style))
        bg = Style(bgcolor=self.bg) if (self.bg and self.bg != "default") else None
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


def transcript_entry(message, agents, colors, members, *,
                     palette: TerminalPalette | None = None,
                     glyphs: GlyphSet | None = None,
                     message_style: str = "airy"):
    pal = palette or _DEFAULT_PALETTE
    gl = glyphs or _DEFAULT_GLYPHS
    speaker = message["speaker"]
    agent = agents.get(speaker, {})
    name = plain(agent.get("label") or speaker)
    time_str = plain(message.get("time") or "")
    if message.get("branch_name"):
        time_str += " · " + plain(message["branch_name"])
    if speaker == "系统":
        text = plain(message.get("text") or tr("系统通知", "System notice"))
        sys_label = tr("系统", "System")
        if text.startswith(("开始论道：", "继续论道：", "恢复论道：")):
            lead = (
                tr("继续了论道", "Continued debate") if text.startswith("继续论道：")
                else (tr("恢复了论道", "Resumed debate") if text.startswith("恢复论道：")
                      else tr("开始了论道", "Started debate"))
            )
            first_line = (text.split("：", 1)[1].strip().splitlines() or [""])[0].strip()
            snippet = (first_line[:24] + "…") if len(first_line) > 24 else first_line
            summary = f"{lead} · {snippet}" if snippet else tr(f"{lead}（议题见上方论道栏）", f"{lead} (see debate bar above)")
            return Padding(Rule(f" {gl.system} {sys_label} · {summary} ", style=f"dim {pal.muted}", characters="─"), (0, 2, 1, 2))
        if message.get("approval"):
            body_items = _message_body_items(message, markdown=False, palette=pal, glyphs=gl)
            body_items.append(Text(tr("→ 输入 /approve 批准（F7）或 /reject 拒绝（F8）", "→ Type /approve (F7) to approve or /reject (F8) to reject"), style=f"bold {pal.coral}"))
            header = Text.assemble((tr(f"{gl.system} 系统 · 等待确认", f"{gl.system} System · Approval needed"), f"bold {pal.coral}"), (f"  {time_str}" if time_str else "", f"dim {pal.muted}"))
            return Padding(Group(header, *(Padding(item, (0, 0, 0, 2)) for item in body_items)), (0, 2, 1, 2))
        if "\n" not in text and len(text) <= 44 and not message.get("attachments") and not message.get("reply_to"):
            is_err = "错误" in text or "error" in text.lower()
            return Padding(Text(f"{gl.system} {sys_label} · " + text, style=pal.coral if is_err else pal.muted), (0, 0, 1, 0))
        body_items = _message_body_items(message, markdown=False, palette=pal, glyphs=gl)
        header = Text.assemble((f"{gl.system} {sys_label}", f"bold {pal.muted}"), (f"  {time_str}" if time_str else "", f"dim {pal.muted}"))
        return Padding(Group(header, *(Padding(item, (0, 0, 0, 2)) for item in body_items)), (0, 2, 1, 2))

    is_human = agent.get("kind") == "user" or members.get(speaker, {}).get("transport") == "human"
    body_items = _message_body_items(message, markdown=True, palette=pal, glyphs=gl)
    content = Group(*body_items) if body_items else Text("")

    if speaker == "你" or is_human:
        marker = tr(f"{gl.user} 你", f"{gl.user} You") if speaker == "你" else tr(f"{gl.human} {name} · 成员", f"{gl.human} {name} · Member")
        header = Text(marker, style=f"bold {pal.silver}")
        src = message.get("source_device")
        if isinstance(src, dict) and src.get("label"):
            header.append(tr(f" · 来自 {plain(src['label'])}", f" · from {plain(src['label'])}"), style=f"dim {pal.muted}")
        if time_str:
            header.append(f"  {time_str}", style=f"dim {pal.muted}")
        bar_style = pal.primary if speaker == "你" else pal.muted
        if message_style == "bubble":
            card = Panel(
                Padding(content, (0, 1, 0, 0)),
                title=header,
                title_align="left",
                box=box.ROUNDED,
                border_style=bar_style,
                padding=(0, 1),
            )
            return Padding(card, (0, 0, 1, 0))
        if message_style == "classic":
            block = Barred(Group(header, Padding(content, (1, 1, 0, 0))), prefix="▌ ", style=pal.silver if speaker == "你" else pal.muted, bg=pal.raised)
            return Padding(block, (0, 0, 1, 0))
        # Default "airy": lightweight vertical hairline without heavy dark background block
        block = Barred(Group(header, Padding(content, (1, 1, 0, 0))), prefix=gl.user_bar, style=bar_style, bg=None)
        return Padding(block, (0, 0, 1, 0))

    color = colors.get(speaker) or pal.gold
    if message.get("origin") == "debate-summary" and not message.get("recalled"):
        title = Text.assemble((tr(f"{gl.debate} 论道总结", f"{gl.debate} Debate Summary"), f"bold {pal.gold}"), (tr(f" · 由 {name} 综合结论", f" · Synthesized by {name}"), f"dim {pal.paper}"))
        if time_str:
            title.append("  " + time_str, style=pal.muted)
        end = Text(tr(f"{gl.system} 论道总结结束  ·  ", f"{gl.system} End of Debate Summary  ·  ") + name, style=f"bold {pal.gold}")
        block = Barred(Group(title, Padding(content, (1, 1, 1, 0)), end), prefix=gl.debate_bar, style=pal.gold)
        return Padding(block, (0, 0, 1, 0))
    header = Text.assemble((f"{gl.ai} {name}", f"bold {color}"), (" · AI", f"dim {pal.gold}"))
    if name.casefold() != speaker.casefold():
        header.append(f"  @{plain(speaker)}", style=f"dim {pal.muted}")
    if message.get("to_user"):
        header.append(tr("  → 用户", "  → User"), style=f"bold {pal.silver}")
    if time_str:
        header.append(f"  {time_str}", style=f"dim {pal.muted}")
    return Padding(Group(header, Padding(content, (1, 0, 0, 2))), (0, 0, 1, 0))


def _format_ctx_line(ctx, *, palette: TerminalPalette | None = None):
    pal = palette or _DEFAULT_PALETTE
    if not isinstance(ctx, dict):
        return None
    used = ctx.get("used") or 0
    win = ctx.get("window") or 0
    ratio = ctx.get("ratio") or 0
    win_src = str(ctx.get("window_source") or "")
    tag = tr("·参考", "·ref") if win_src == "reference" else (tr("·自定义", "·custom") if win_src == "custom" else "")
    ctx_word = tr("上下文", "Context")
    if used and win:
        pct = min(100, max(0, round(used * 100 / win)))
        ctx_style = f"bold {pal.red}" if pct >= 80 else (pal.gold if pct >= 60 else f"dim {pal.muted}")
        used_k = f"{used / 1000:.0f}k" if used < 1_000_000 else f"{used / 1_000_000:.1f}M"
        win_k = f"{win / 1000:.0f}k" if win < 1_000_000 else f"{win / 1_000_000:.1f}M"
        return f"{ctx_word} {pct}% {used_k}/{win_k}{tag}", ctx_style
    if isinstance(ratio, (int, float)) and ratio > 0:
        pct = min(100, max(0, round(ratio * 100)))
        ctx_style = f"bold {pal.red}" if pct >= 80 else (pal.gold if pct >= 60 else f"dim {pal.muted}")
        return f"{ctx_word} {pct}%", ctx_style
    if used:
        used_k = f"{used / 1000:.0f}k" if used < 1_000_000 else f"{used / 1_000_000:.1f}M"
        return tr(f"上下文 已用 {used_k} tokens · 上限未知", f"Context used {used_k} tokens · limit unknown"), f"dim {pal.muted}"
    return None


def append_details_header(details, title, bg_color, count=None, right_note="", *, first=False):
    if details:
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

    def _beats(self):
        gl = _app_glyphs(self.app)
        return gl.beats or self.BEATS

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
        beats = self._beats()
        self.beat = (self.beat + 1) % len(beats)
        self.draw_activity()

    def draw_activity(self):
        pal = _app_palette(self.app)
        gl = _app_glyphs(self.app)
        beats = self._beats()
        status = Text()
        if self.lines and self.leading:
            beat = beats[self.beat % len(beats)] if self.color and motion_enabled(self.app) else gl.running
            status.append(beat + " ", style=self.color or pal.gold)
        status.append(plain("\n".join(self.lines)))
        self.update(status)


def room_status(room, *, palette: TerminalPalette | None = None):
    pal = palette or _DEFAULT_PALETTE
    if room.get("archived"):
        return tr("已归档", "Archived"), "dim"
    if room.get("running"):
        return tr("回复中", "Replying"), f"bold {pal.gold}"
    if room.get("queued"):
        return tr("排队中", "Queued"), f"bold {pal.silver}"
    return tr("空闲", "Idle"), pal.muted



def _append_transcript(self: "AnYTerminal", item, *, scroll_end=None, message=None):
    self._transcript_items.append(item)
    self._transcript_records.append(dict(message) if isinstance(message, dict) else None)
    if len(self._transcript_items) > 1000:
        del self._transcript_items[:-1000]
        del self._transcript_records[:-1000]
        if not self._trimmed_notice_shown:
            self._trimmed_notice_shown = True
            self.notify(tr("当前会话已超过 1000 条，较早记录已自动折叠以保持流畅。", "Session exceeds 1,000 entries; older history was trimmed for smoothness."), timeout=4)
    log = self.query_one("#transcript", RichLog)
    width = log.scrollable_content_region.width
    if width > 0:
        self._transcript_width = width
    log.write(item, expand=True, scroll_end=scroll_end)


def _rebuild_transcript(self: "AnYTerminal", *, force_width=False, restyle=False):
    log = self.query_one("#transcript", RichLog)
    follow = log.is_vertical_scroll_end
    max_y = getattr(log, "max_scroll_y", 0) or 0
    ratio = (log.scroll_y / max_y) if (not follow and max_y > 0) else None
    if force_width:
        width = log.scrollable_content_region.width
        if width > 0:
            self._transcript_width = width
    if restyle and self._transcript_records:
        pal = _app_palette(self)
        gl = _app_glyphs(self)
        msg_style = _app_message_style(self)
        colors = agent_colors(self.state, palette=pal)
        agents = {agent["id"]: agent for agent in self.state.get("agents", [])}
        members = self.state.get("members") or {}
        for idx, rec in enumerate(self._transcript_records):
            if isinstance(rec, dict):
                self._transcript_items[idx] = transcript_entry(
                    rec, agents, colors, members,
                    palette=pal, glyphs=gl, message_style=msg_style,
                )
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


def _sync_transcript_width(self: "AnYTerminal"):
    if self.room is None or (self.show_details and self.size.width < 100) or not self._transcript_items:
        return
    log = self.query_one("#transcript", RichLog)
    width = log.scrollable_content_region.width
    if width <= 0 or width == self._transcript_width:
        return
    self._rebuild_transcript(force_width=True)


def write(self: "AnYTerminal", value, style=None):
    log = self.query_one("#transcript", RichLog)
    self._append_transcript(Text(plain(value), style=style), scroll_end=log.is_vertical_scroll_end)


def status(self: "AnYTerminal", message):
    widget = self.query_one("#status", Static)
    widget.update(plain(target_label(self.client) + (" · " + str(message) if message else "")))
    widget.display = True


def render_rooms(self: "AnYTerminal", payload, *, force=False):
    rooms = payload["rooms"]
    projects = payload["projects"]
    self.last_room = payload.get("last", self.last_room)
    widget = self.query_one("#rooms", OptionList)
    if not force and widget.option_count and rooms == self.rooms and projects == self.projects:
        return
    self.rooms, self.projects = rooms, projects
    groups = {p["id"]: p["name"] for p in projects}
    raw = self.query_one("#home-search", Input).value.lstrip()
    query = raw.strip()
    commands = query.startswith("/")
    self.query_one("#home-tools").set_class(bool(query), "hidden")
    self.query_one("#projects-heading", Label).update(
        tr("快捷命令", "Commands") if commands else tr("搜索结果", "Search Results") if query else tr("项目与会话", "Projects & Sessions")
    )
    self.query_one("#home-help", Static).update(
        tr("↑↓ 选择    Tab 补全    Enter 执行    Esc 返回", "↑↓ Select    Tab Complete    Enter Run    Esc Back") if commands else
        tr("↑↓ 选择    Enter 打开    Esc 返回", "↑↓ Select    Enter Open    Esc Back") if query else
        tr("↑↓ 选择  Enter 打开  / 命令  输入文字搜索  F4 账号  F6 主机", "↑↓ Select  Enter Open  / Commands  Type to filter  F4 Account  F6 Hosts")
    )
    if commands:
        name, space, argument = raw[1:].partition(" ")
        key = resolve_command_name(name)
        choices = []
        if not space:
            choices = [Option(Text.assemble((f"/{cmd:<15}", "bold"), COMMANDS[cmd].description), id="/" + cmd)
                       for cmd in command_matches(name, home=True)]
        elif key in HOME_COMMANDS:
            spec = COMMANDS[key]
            candidates = self.complete_argument(key, argument)
            choices = [Option(Text.assemble((f"{c.label:<16}", "bold"), c.hint), id=c.value) for c in candidates]
            if not choices:
                choices.append(Option(Text(f"/{key} {spec.arguments}    {spec.description}"), id=query))
        widget.set_options(choices or [Option(tr("没有匹配的命令 · Esc 返回", "No matching commands · Esc Back"), disabled=True)])
        widget.highlighted = 0 if choices else None
        return
    if query:
        rooms = filter_tui_rooms(rooms, groups, query)
    archived_projects = {room.get("project", "") for room in rooms if room.get("archived")}
    buckets: dict[str, list[dict[str, Any]]] = {pid: [] for pid in groups}
    for room in rooms:
        if not room.get("archived"):
            buckets.setdefault(room.get("project", ""), []).append(room)
    options = []
    pal = _app_palette(self)
    gl = _app_glyphs(self)
    remote_hosts = [h for h in getattr(self, "workspace_hosts", []) if not h.get("is_local")]
    has_offline_or_unshared = any(h.get("status") != "online" for h in remote_hosts)
    if remote_hosts:
        options.append(Option(Text(tr("本机", "Local"), style=f"bold {pal.primary}"), disabled=True))
    for project, rows in buckets.items():
        if not rows and (query or project in archived_projects):
            continue
        name = groups.get(project, tr("独立会话", "Standalone"))
        heading = name if rows else tr(f"{name} · 暂无会话", f"{name} · No sessions")
        options.append(Option(Text(plain(heading), style=f"bold {pal.silver}"), disabled=True))
        for row in rows:
            state, color = room_status(row, palette=pal)
            bullet = f"  {gl.running} " if row.get("running") else f"  {gl.idle} "
            options.append(Option(Text.assemble((bullet, color),
                                                (plain(row["title"]), pal.paper), ("  ·  " + state, color)), id=row["id"]))
    for host in remote_hosts:
        hid = str(host.get("host_id") or "")
        hlabel = plain(host.get("label") or hid or tr("远程主机", "Remote host"))
        hstatus = str(host.get("status") or "offline")
        if hstatus == "online":
            scope_tag = tr("只读", "Read-only") if host.get("sharing_mode") == "view_only" else tr("可发言", "Can post")
            h_groups = {p["id"]: p["name"] for p in (host.get("projects") or []) if isinstance(p, dict) and p.get("id")}
            h_rooms = list(host.get("rooms") or [])
            if query:
                h_rooms = filter_tui_rooms(h_rooms, h_groups, query)
                if not h_rooms:
                    continue
            options.append(Option(Text(tr(f"{hlabel} · 在线 ({scope_tag})", f"{hlabel} · Online ({scope_tag})"), style=f"bold {pal.mint}"), disabled=True))
            h_buckets: dict[str, list[dict[str, Any]]] = {pid: [] for pid in h_groups}
            for row in h_rooms:
                if not row.get("archived"):
                    h_buckets.setdefault(row.get("project", ""), []).append(row)
            shown_any = False
            for project, rows in h_buckets.items():
                if not rows:
                    continue
                shown_any = True
                pname = h_groups.get(project, tr("独立会话", "Standalone"))
                options.append(Option(Text("  " + plain(pname), style=f"bold {pal.silver}"), disabled=True))
                for row in rows:
                    state, color = room_status(row, palette=pal)
                    bullet = f"    {gl.running} " if row.get("running") else f"    {gl.idle} "
                    options.append(Option(
                        Text.assemble((bullet, color),
                                      (plain(row.get("title") or row.get("id")), pal.paper),
                                      ("  ·  " + state, color)),
                        id=f"ws::{hid}::{row['id']}",
                    ))
            if not shown_any and not query:
                options.append(Option(Text(tr("  暂无可见会话", "  No visible sessions"), style=pal.muted), disabled=True))
        elif not query:
            if hstatus == "trust_required":
                options.append(Option(Text(tr(f"{hlabel} · 需信任验证", f"{hlabel} · Trust required"), style=f"bold {pal.gold}"), disabled=True))
                options.append(Option(
                    Text(tr(f"  {gl.pointer} 按 Enter 验证这台设备并查看会话", f"  {gl.pointer} Press Enter to verify this device and view sessions"), style=f"bold {pal.silver}"),
                    id=f"ws-trust::{hid}",
                ))
            else:
                badge = {
                    "offline": tr("离线", "Offline"),
                    "sharing_disabled": tr("未开启共享", "Sharing off"),
                    "client_too_old": tr("电脑端需更新", "Host update needed"),
                    "frozen": tr("访问已冻结", "Access frozen"),
                    "revoked": tr("访问已撤销", "Access revoked"),
                    "unreachable": tr("暂不可达", "Unreachable"),
                }.get(hstatus, hstatus)
                options.append(Option(Text(f"{hlabel} · {badge}", style=f"dim {pal.muted}"), disabled=True))
    if query and has_offline_or_unshared:
        options.append(Option(Text(tr("提示：部分同账号主机离线、未验证或未开启共享，搜索结果不含其会话", "Note: Some hosts on your account are offline, unverified, or not sharing; their sessions are excluded."), style=f"dim {pal.muted}"), disabled=True))
    previous = widget.highlighted_option
    rhost = getattr(self, "remote_host", None)
    active_opt_id = f"ws::{rhost['host_id']}::{self.room}" if (isinstance(rhost, dict) and self.room) else (self.room or self.last_room)
    selected = previous.id if not force and previous and previous.id else active_opt_id
    empty = (
        tr("没有匹配的会话 · Esc 清空搜索", "No matching sessions · Esc Clear search") if query
        else tr("Ctrl+N 创建第一场会话，或输入 /project 新建项目。", "Ctrl+N to start a session, or /project to create a project.")
    )
    widget.set_options(options or [Option(empty, disabled=True)])
    widget.highlighted = next((i for i, opt in enumerate(options) if opt.id and opt.id == selected),
                              next((i for i, opt in enumerate(options) if opt.id), None))


def render_state(self: "AnYTerminal", state):
    self.state = state
    pal = _app_palette(self)
    gl = _app_glyphs(self)
    title = plain(state["title"])
    branches = state.get("task_branches") or {}
    for branch in branches.get("items", []):
        if branch["id"] == branches["active"]:
            title += " · " + plain(branch["name"])
    mode = tr(" 干活 ", " Work ") if state.get("mode") == "work" else tr(" 讨论 ", " Discuss ")
    mode_bg = pal.primary if state.get("mode") == "work" else pal.silver
    project_id = state.get("project") or next((r["project"] for r in self.rooms if r["id"] == self.room), "")
    project = next((p["name"] for p in self.projects if p["id"] == project_id), "")
    heading = Text.assemble((plain(project) + " / " if project else "", f"dim {pal.muted}"), (title, f"bold {pal.paper}"))
    self.query_one("#title", Static).update(heading)
    mode_style = "bold reverse" if pal.ansi_safe else f"bold {pal.badge_fg} on {mode_bg}"
    self.query_one("#meeting-mode", Static).update(Text(mode, style=mode_style))
    names = {a["id"]: a["label"] for a in state.get("agents", [])}
    colors = agent_colors(state, palette=pal)
    roster = Text(tr(f"{gl.user} 你", f"{gl.user} You"), style=f"bold {pal.silver}", no_wrap=True, overflow="ignore")
    running = state.get("running", [])
    member_rows = []
    for member in state.get("participants", []):
        info = state.get("ais", {}).get(member, {})
        connection = state.get("members", {}).get(member, {})
        transport = connection.get("transport")
        tag = {
            "local": tr("本机", "Local"),
            "desktop": tr("桌面", "Desktop"),
            "member": tr("远端", "Remote"),
            "human": tr("人类", "Human"),
            "http": "HTTP",
        }.get(transport, "")
        member_color = pal.silver if transport == "human" else colors.get(member, pal.mint)
        if info.get("handed_off"):
            status_key, status, status_color = "handed_off", tr("已交接", "Handed off"), pal.muted
        elif info.get("approval"):
            status_key, status, status_color = "approval", tr("等你确认", "Needs approval"), pal.coral
        elif member in running:
            status_key, status, status_color = "running", tr("回复中", "Replying"), f"bold {pal.gold}"
        elif info.get("busy"):
            status_key, status, status_color = "busy", tr("排队", "Queued"), pal.silver
        elif info.get("failure") is not None:
            status_key, status, status_color = "failed", tr("执行失败", "Failed"), pal.red
        elif transport in ("desktop", "member") and not connection.get("automatic"):
            status_key, status, status_color = "disconnected", tr("未连接", "Disconnected"), "dim"
        elif transport == "human":
            status_key, status, status_color = "online", tr("在线", "Online"), pal.silver
        else:
            status_key, status, status_color = "idle", tr("空闲", "Idle"), member_color
        name = names.get(member, member)
        roster.append("  ·  ", style="dim")
        roster.append(f"{gl.human if transport == 'human' else gl.ai} {plain(name)}", style=member_color)
        if status_key not in ("idle", "online"):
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
        tr(f"看板 · {len(pending_todos)} 待办", f"Board · {len(pending_todos)} todo") if pending_todos and "todo" in self.board_sections else tr("会话看板", "Session Board")
    )

    details = Text()
    sections = self.board_sections
    wrap_w = self._details_wrap_width()
    pending_approvals = self._pending_approvals()
    if pending_approvals:
        append_details_header(details, tr("等待确认", "Pending Approval"), pal.coral, count=len(pending_approvals), first=True)
        for idx, (member, approval) in enumerate(pending_approvals):
            if idx:
                details.append("\n")
            rem = approval.get("remaining")
            rem_tag = tr(f"（约 {rem}s）", f" (~{rem}s)") if isinstance(rem, int) else ""
            _append_wrapped_row(
                details, "  ! ", f"bold {pal.coral}",
                f"{names.get(member, member)}{tr('：', ': ')}{approval.get('title', '')}{rem_tag}", pal.paper,
                cont_indent="    ", total_width=wrap_w,
            )
        details.append(tr("\n  F7 或 /approve 批准 · F8 或 /reject 拒绝", "\n  F7 or /approve to allow · F8 or /reject to deny"), style=f"bold {pal.coral}")

    announcement = (state.get("announcement") or "").strip()
    if announcement and "goal" in sections:
        append_details_header(details, tr("会议目标", "Session Goal"), pal.primary)
        _append_wrapped_row(details, "  ", pal.primary, announcement, pal.paper, cont_indent="  ", total_width=wrap_w)

    # 2. 待办
    if pending_todos and "todo" in sections:
        append_details_header(details, tr("待办", "Todos"), pal.silver, count=len(pending_todos))
        for idx, item in enumerate(pending_todos):
            if idx:
                details.append("\n")
            _append_wrapped_row(
                details, f"  {gl.todo_open} ", f"bold {pal.silver}", item["text"], pal.paper,
                id_prefix=f"#{item['id']} ", id_style=f"bold {pal.silver}", cont_indent="      ", total_width=wrap_w,
            )

    # 3. 公告
    if notes and "notes" in sections:
        append_details_header(details, tr("公告", "Notes"), pal.silver, count=len(notes))
        for idx, item in enumerate(notes):
            if idx:
                details.append("\n")
            _append_wrapped_row(
                details, f"  {gl.note} ", f"bold {pal.silver}", item["text"], pal.paper,
                id_prefix=f"#{item['id']} ", id_style=f"bold {pal.silver}", cont_indent="    ", total_width=wrap_w,
            )

    # 4. 已完成
    if done_todos and "done" in sections:
        append_details_header(details, tr("已完成", "Completed"), pal.muted, count=len(done_todos))
        for idx, item in enumerate(done_todos):
            if idx:
                details.append("\n")
            _append_wrapped_row(
                details, f"  {gl.todo_done} ", f"dim {pal.silver}", f"#{item['id']} {item['text']}", f"dim strike {pal.muted}",
                cont_indent="      ", total_width=wrap_w,
            )

    # 5. 正在改的文件（仅在存在占锁时展示）
    claims = state.get("claims") or []
    if claims and "files" in sections:
        append_details_header(details, tr("正在改的文件", "Locked Files"), pal.muted, count=len(claims))
        for idx, claim in enumerate(claims):
            if idx:
                details.append("\n")
            _append_wrapped_row(
                details, f"  {gl.file_lock} ", f"bold {pal.muted}", f"{claim['shown']} · {claim['who']}", pal.paper,
                cont_indent="    ", total_width=wrap_w,
            )

    # 6. 论道
    debate = state.get("debate") or {}
    debate_state = debate.get("status") or ""
    blind_done = [a for a in (debate.get("blind_done") or ()) if a not in running] if debate_state == "running" and debate.get("blind_active") else []
    blind_pending = [a for a in (debate.get("blind_pending") or ()) if a not in blind_done] if debate_state == "running" and debate.get("blind_active") else []
    sep = tr("、", ", ")
    if debate.get("topic") and "debate" in sections:
        phase = {
            "running": tr("进行中", "Running"),
            "summarizing": tr("总结中", "Summarizing"),
            "completed": tr("已完成", "Completed"),
            "interrupted": tr("已中断", "Interrupted"),
            "cancelled": tr("已取消", "Cancelled"),
            "failed": tr("未完成", "Incomplete"),
        }.get(debate_state, "")
        append_details_header(details, tr("论道", "Debate"), pal.gold, right_note=phase)
        topic = " ".join(plain(debate["topic"]).split())
        preview = Text(topic)
        preview.truncate(2 * (wrap_w - 3), overflow="ellipsis")
        _append_wrapped_row(details, "  ", pal.gold, preview.plain, pal.paper, cont_indent="  ", total_width=wrap_w)
        done_r = int(debate.get("completed_rounds") or 0)
        eff_r = int(debate.get("effective_rounds") or 0)
        min_eff_r = debate.get("min_effective_rounds")
        if min_eff_r is not None:
            round_label = tr(
                f"\n  已完成 {done_r} 轮 · 有效 {eff_r} 轮（至少 {min_eff_r}）",
                f"\n  Completed {done_r} round(s) · Effective {eff_r} (min {min_eff_r})",
            )
        elif eff_r > 0 and eff_r != done_r:
            round_label = tr(f"\n  已完成 {done_r} 轮 · 有效 {eff_r} 轮", f"\n  Completed {done_r} round(s) · Effective {eff_r}")
        else:
            round_label = tr(f"\n  已完成 {done_r} 轮", f"\n  Completed {done_r} round(s)")
        details.append(round_label, style=pal.gold)
        if blind_done:
            done_names = sep.join(names.get(a, a) for a in blind_done)
            wait_names = sep.join(names.get(a, a) for a in blind_pending) or tr("其他成员", "others")
            details.append(tr(
                f"\n  已完成独立表态：{done_names}（等 {wait_names} 完成后一并公开）",
                f"\n  Blind replies ready: {done_names} (waiting for {wait_names} to reveal)",
            ), style=pal.mint)
        retrying = debate.get("retrying") or []
        if debate_state in ("running", "summarizing") and retrying:
            retry_text = sep.join(f"{names.get(r.get('ai'), r.get('ai'))}({r.get('attempt')}/{r.get('max_retries')})" for r in retrying)
            details.append(tr(f"\n  自动重试中：{retry_text}", f"\n  Auto-retrying: {retry_text}"), style=pal.coral)
        if debate.get("can_resume"):
            cp = debate.get("checkpoint") or {}
            if cp.get("stage") == "summarizing":
                cp_note = tr("断点：总结阶段", "Checkpoint: Summarizing")
            else:
                rnum = int(cp.get("round") or done_r) + 1
                cp_note = (
                    tr(f"断点：第 {rnum} 轮", f"Checkpoint: Round {rnum}")
                    + (tr("（独立盲发）", " (blind)") if cp.get("stage") == "blind" else "")
                )
            if cp.get("done"):
                cp_note += tr(" · 已完成 ", " · Done: ") + sep.join(names.get(a, a) for a in cp["done"])
            details.append(f"\n  {cp_note}", style=pal.coral)
            err = debate.get("last_error") or {}
            if err.get("message"):
                who = names.get(err.get("ai"), err.get("ai") or "")
                who_prefix = (who + tr("：", ": ")) if who else ""
                details.append(tr(f"\n  失败原因：{who_prefix}{plain(err['message'])}", f"\n  Failure: {who_prefix}{plain(err['message'])}"), style=pal.coral)
            details.append(tr("\n  输入 /恢复论道 可从断点继续", "\n  Run /debate-resume to continue from checkpoint"), style=pal.mint)

    # 6.5 工作区与 Git 状态
    git_info = state.get("git")
    workdir = state.get("workdir") or ""
    if (workdir or git_info) and "git" in sections:
        append_details_header(details, tr("环境与 Git", "Workspace & Git"), pal.silver)
        if git_info:
            branch = plain(git_info.get("branch") or "HEAD")
            changed = git_info.get("changed", 0)
            details.append(f"  {gl.git_branch} {branch}", style=f"bold {pal.mint}")
            details.append(tr(f"  ·  {changed} 处改动", f"  ·  {changed} change(s)"), style=pal.gold if changed else f"dim {pal.muted}")
            if workdir:
                details.append("\n")
        if workdir:
            _append_wrapped_row(details, f"  {gl.pointer} ", f"dim {pal.muted}", os.path.basename(workdir.rstrip("\\/")) or workdir, f"dim {pal.muted}", cont_indent="    ", total_width=wrap_w)

    if "todo" in sections and not pending_todos and not done_todos:
        append_details_header(details, tr("待办", "Todos"), pal.silver)
        details.append(tr("  /todo 添加任务", "  /todo to add a task"), style=pal.muted)

    if "members" in sections:
        append_details_header(details, tr("成员", "Members"), pal.mint, count=1 + len(member_rows))
        details.append(tr(f"  {gl.user} 你 · 主持人", f"  {gl.user} You · Host"), style=pal.muted)
        for is_human, member, name, member_color, tag, status, status_color, model in member_rows:
            details.append(f"\n\n  {gl.human} " if is_human else f"\n\n  {gl.ai} ", style=member_color)
            details.append(plain(name), style=pal.paper)
            details.append("  " + status, style=status_color)
            identity = ("@" + plain(member)) if name.casefold() != member.casefold() else ""
            meta = " · ".join(filter(None, (identity, tag)))
            if meta:
                details.append("\n    " + meta, style=pal.muted)
            if model:
                details.append("\n    " + plain(model), style=pal.muted)
            ctx_row = _format_ctx_line((state.get("ais", {}).get(member) or {}).get("ctx") or {}, palette=pal)
            if ctx_row:
                details.append("\n    " + ctx_row[0], style=ctx_row[1])
        if not member_rows:
            details.append(tr("\n\n  /agents 查看联系人", "\n\n  /agents to view contacts"), style=pal.muted)

    if not details:
        details.append(tr("暂无内容 · F5 选择显示项目", "Nothing to display · F5 to configure sections"), style=pal.muted)
    self.query_one("#details", Static).update(details)
    self._sync_debate_bar(debate, names)
    self._sync_approval_bar()
    live = [
        tr(
            f"{names.get(member, member)} · 工作中 {elapsed_text(entry.get('secs'))} · {entry['text']}",
            f"{names.get(member, member)} · Working {elapsed_text(entry.get('secs'))} · {entry['text']}",
        )
        for member, entry in state.get("live", {}).items() if entry.get("text")
    ]
    if pending_approvals:
        for member, approval in reversed(pending_approvals):
            rem = approval.get("remaining")
            rem_tag = tr(f" · 剩 {rem}s", f" · {rem}s left") if isinstance(rem, int) else ""
            live.insert(0, tr(
                f"等待确认 · {names.get(member, member)}：{approval.get('title', '')}{rem_tag}（F7 /approve 批准 · F8 /reject 拒绝）",
                f"Approval needed · {names.get(member, member)}: {approval.get('title', '')}{rem_tag} (F7 /approve · F8 /reject)",
            ))
    if debate_state in ("running", "summarizing"):
        stage = (
            tr("总结中", "Summarizing") if debate_state == "summarizing"
            else tr(f"第 {debate.get('completed_rounds', 0) + 1} 轮", f"Round {debate.get('completed_rounds', 0) + 1}")
        )
        speaker = debate.get("speaker") or ""
        finish = tr(" · 已请求收尾", " · Finishing soon") if debate.get("finish_requested") and debate_state == "running" else ""
        retrying = debate.get("retrying") or []
        retry_note = (
            tr(" · 自动重试 ", " · Retrying ") + sep.join(f"{names.get(r.get('ai'), r.get('ai'))}({r.get('attempt')}/{r.get('max_retries')})" for r in retrying)
            if retrying else ""
        )
        if debate_state == "running" and debate.get("blind_active") and blind_done:
            done_names = sep.join(names.get(a, a) for a in blind_done)
            wait_names = sep.join(names.get(a, a) for a in blind_pending) or tr("其他成员", "others")
            live.insert(0, tr(
                f"论道 · {stage}（独立表态） · 已完成 {done_names}，等 {wait_names} 完成后一并公开{retry_note}{finish}",
                f"Debate · {stage} (blind) · Ready: {done_names}, waiting for {wait_names}{retry_note}{finish}",
            ))
        else:
            live.insert(0, tr("论道", "Debate") + f" · {stage}" + (" · " + names.get(speaker, speaker) if speaker else "") + retry_note + finish)
    if not live and state.get("running"):
        live.append(tr("工作中 · ", "Working · ") + sep.join(
            f"{names.get(member, member)} {elapsed_text(state.get('live', {}).get(member, {}).get('secs'))}"
            for member in state["running"]))
    if state.get("queued"):
        live.append(tr(f"排队 {state['queued']}", f"Queued {state['queued']}"))
    active = next((member for member in state.get("live", {})
                   if member in running and state["live"][member].get("text")),
                  running[0] if running else None)
    self.query_one(ReplyActivity).show(
        live, color=pal.coral if pending_approvals else (pal.gold if active else None),
        leading=bool(pending_approvals or running or state.get("queued")),
    )
    self.composer.refresh_completion()


def _sync_debate_bar(self: "AnYTerminal", debate, names):
    with suppress(Exception):
        pal = _app_palette(self)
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
        toggle.label = tr("F9 收起", "F9 Collapse") if opened else tr("F9 展开", "F9 Expand")
        phase = {"running": tr("论道中", "Debating"), "summarizing": tr("总结中", "Summarizing")}.get(st, tr("论道", "Debate"))
        done_r = int(debate.get("completed_rounds") or 0)
        eff_r = int(debate.get("effective_rounds") or 0)
        min_eff = debate.get("min_effective_rounds")
        max_r = debate.get("max_rounds")
        sep = tr("、", ", ")
        round_head = (
            tr(f"第 {done_r + 1}" + (f"/{max_r}" if max_r is not None else "") + " 轮", f"Round {done_r + 1}" + (f"/{max_r}" if max_r is not None else ""))
            if st == "running" else
            tr(f"已完成 {done_r}" + (f"/{max_r}" if max_r is not None else "") + " 轮", f"Done {done_r}" + (f"/{max_r}" if max_r is not None else ""))
        )
        eff_note = (
            tr(f" · 有效 {eff_r}/{min_eff}", f" · Effective {eff_r}/{min_eff}") if min_eff is not None
            else (tr(f" · 有效 {eff_r}", f" · Effective {eff_r}") if eff_r and eff_r != done_r else "")
        )
        first_line = (plain(topic).strip().splitlines() or [""])[0].strip()
        retrying = debate.get("retrying") or []
        retry_note = (
            tr(" · 自动重试 ", " · Retrying ") + sep.join(f"{plain(names.get(r.get('ai'), r.get('ai')))}({r.get('attempt')}/{r.get('max_retries')})" for r in retrying)
            if retrying else ""
        )
        head_text = Text()
        head_text.append(f"[{phase}] ", style=f"bold {pal.gold}" if st in ("running", "summarizing") else f"bold {pal.silver}")
        head_text.append(f"{round_head}{eff_note}{retry_note}  ", style=pal.coral if retrying else (pal.gold if min_eff is not None else f"dim {pal.muted}"))
        head_text.append(first_line, style=pal.paper)
        summary.update(head_text)
        if opened:
            meta = []
            parts = debate.get("participants") or []
            if parts:
                meta.append(tr("参辩：", "Participants: ") + sep.join(plain(names.get(a, a)) for a in parts))
            mod = debate.get("moderator")
            if mod:
                meta.append(tr("总结：", "Moderator: ") + plain(names.get(mod, mod)))
            meta.append(tr(f"最少 {int(debate.get('min_rounds') or 0)} 轮", f"Min {int(debate.get('min_rounds') or 0)} round(s)"))
            if min_eff is not None:
                meta.append(tr(f"最少有效 {int(min_eff)} 轮", f"Min effective {int(min_eff)}"))
            if max_r is not None:
                meta.append(tr(f"最多 {int(max_r)} 轮", f"Max {int(max_r)} round(s)"))
            meta.append(tr("首轮盲发：", "Blind round 1: ") + (tr("关", "Off") if debate.get("blind_first") is False else tr("开", "On")))
            body_text = Text()
            body_text.append("  " + " · ".join(meta) + "\n", style=f"dim {pal.muted}")
            body_text.append(plain(topic), style=pal.paper)
            fb = (debate.get("feedback") or "").strip()
            if fb:
                body_text.append(tr("\n  补充反馈：", "\n  Feedback: ") + plain(fb), style=pal.mint)
            body.update(body_text)
        else:
            body.update("")


@on(Button.Pressed, "#debate-bar-toggle")
def toggle_debate_bar(self: "AnYTerminal"):
    if not self.room:
        return
    self._debate_bar_open[self.room] = not self._debate_bar_open.get(self.room, False)
    debate = (self.state or {}).get("debate") or {}
    names = {a["id"]: a["label"] for a in (self.state or {}).get("agents", [])}
    self._sync_debate_bar(debate, names)
    self.focus_main()


def _sync_approval_bar(self: "AnYTerminal"):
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
                self._ring_terminal_alert(tr(
                    f"待确认：{names.get(member, member)} {ap.get('title', '')}",
                    f"Approval needed: {names.get(member, member)} {ap.get('title', '')}",
                ))
            left = max(0, int(round(self._approval_deadlines.get(aid, now) - now))) if aid in self._approval_deadlines else rem
            rem_tag = tr(f"（剩 {left}s）", f" ({left}s left)") if isinstance(left, int) else ""
            lines.append(tr(
                f"! 等待确认 · {names.get(member, member)}：{plain(ap.get('title', ''))}{rem_tag}",
                f"! Approval needed · {names.get(member, member)}: {plain(ap.get('title', ''))}{rem_tag}",
            ))
        extra = tr(f"（共 {len(pending)} 项，用 /approve 成员ID 区分）", f" ({len(pending)} total; use /approve <member-id>)") if len(pending) > 1 else ""
        text_widget.update(lines[0] + extra)
        bar.display = True


def _tick_approval_bar(self: "AnYTerminal"):
    if self.room and self._pending_approvals():
        self._sync_approval_bar()


def _ring_terminal_alert(self: "AnYTerminal", message: str):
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
def _click_approval_allow(self: "AnYTerminal"):
    self.action_approve_pending()


@on(Button.Pressed, "#approval-deny")
def _click_approval_deny(self: "AnYTerminal"):
    self.action_reject_pending()


def _render_live_preview(self: "AnYTerminal", live_map):
    widget = self.query_one("#live-preview", Static)
    if not isinstance(live_map, dict):
        widget.update("")
        widget.display = False
        return
    pal = _app_palette(self)
    gl = _app_glyphs(self)
    names = {a["id"]: a["label"] for a in self.state.get("agents", [])}
    colors = agent_colors(self.state, palette=pal)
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
        color = colors.get(member) or pal.gold
        secs = elapsed_text(entry.get("secs"))
        blocks.append(tr(f"{gl.ai} {label} · 输出中 {secs}\n", f"{gl.ai} {label} · Streaming {secs}\n"), style=f"bold {color}")
        tail_lines = answer.splitlines()[-5:]
        snippet = "\n".join(tail_lines)
        if len(snippet) > 400:
            snippet = "…" + snippet[-399:]
        blocks.append("  " + snippet.replace("\n", "\n  "), style=pal.paper)
        shown += 1
    widget.update(blocks)
    widget.display = shown > 0


def render_messages(self: "AnYTerminal", batch):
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
    pal = _app_palette(self)
    gl = _app_glyphs(self)
    msg_style = _app_message_style(self)
    colors = agent_colors(self.state, palette=pal)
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
                self._transcript_items[idx] = transcript_entry(
                    rec, agents, colors, members,
                    palette=pal, glyphs=gl, message_style=msg_style,
                )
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
        self._append_transcript(
            transcript_entry(
                message, agents, colors, members,
                palette=pal, glyphs=gl, message_style=msg_style,
            ),
            scroll_end=False, message=message,
        )
    if follow and batch["messages"]:
        log.scroll_end(animate=False)
    self._render_live_preview(batch.get("live") or {})
    self.cursor = batch["next"]
