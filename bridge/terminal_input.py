"""Prompt editing and contextual completion for the AnY terminal."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, cast

from rich.cells import cell_len, set_cell_size
from rich.text import Text
from textual import on
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import OptionList, Static, TextArea
from textual.widgets.option_list import Option


def plain(value):
    return "".join(c for c in str(value) if c in "\n\t" or (ord(c) >= 32 and not 127 <= ord(c) <= 159))


def composer_mention(text, members, picked=None):
    """Preserve multiple @mentions; toggle or append when a member is explicitly picked."""
    raw_ids = list(dict.fromkeys([*members, "用户", "user"]))
    id_map = {("user" if mid.lower() == "user" else mid.lower()): ("用户" if mid.lower() == "user" else mid) for mid in raw_ids}
    ids = sorted(raw_ids, key=len, reverse=True)
    pattern = r"(^|[\s(（])@(" + "|".join(map(re.escape, ids)) + r")(?![A-Za-z0-9_])"
    found: list[str] = []
    for match in re.finditer(pattern, text, flags=re.I):
        member = id_map.get(match[2].lower(), match[2].lower())
        if member not in found:
            found.append(member)
    if not picked:
        return text
    target = id_map.get(str(picked).lower(), str(picked))
    if target in found:
        if target == "用户":
            remove_pat = r"(^|[\s(（])@(?:用户|user)(?![A-Za-z0-9_])[ \t]?"
        else:
            remove_pat = r"(^|[\s(（])@" + re.escape(target) + r"(?![A-Za-z0-9_])[ \t]?"
        return re.sub(remove_pat, lambda m: m[1], text, flags=re.I).lstrip(" \t")
    lead_pat = r"^(?:@(?:" + "|".join(map(re.escape, ids)) + r")(?![A-Za-z0-9_])[ \t]*)+"
    lead = re.match(lead_pat, text, flags=re.I)
    if lead:
        prefix = lead[0].rstrip(" \t")
        rest = text[lead.end():]
        return f"{prefix} @{target} {rest}"
    return f"@{target} " + text.lstrip(" \t")


@dataclass(frozen=True)
class Command:
    description: str
    arguments: str = ""
    optional: bool = False


COMMANDS = {
    "new": Command("新建会话"),
    "resume": Command("搜索并切换会话"),
    "model": Command("选择成员的模型和思考强度", "[成员 [模型 [强度]]]", optional=True),
    "debate": Command("开启论道，设置议题和参辩成员", "[议题]", optional=True),
    "to": Command("只叫选定成员（无参弹窗选择）", "[成员1,成员2 消息]", optional=True),
    "silent": Command("仅记录，不唤醒", "消息"),
    "preview": Command("预览接收者，不发送", "消息"),
    "semantic": Command("本地话题选人建议与对比", "[status|off|shadow|suggest]", optional=True),
    "routing": Command("设置回复模式和本机讨论替补", "[free|named|lead 主答]", optional=True),
    "takeover": Command("确认由本机替补接手失败的讨论", "[失败消息编号 成员]", optional=True),
    "branch": Command("查看、创建、切换或合并任务分支", "[list|create|switch|merge]", optional=True),
    "check": Command("查看基准、登记已通过项或比对当前条件", "[list|record|compare]", optional=True),
    "relay": Command("批准一次接力", "[消息编号 成员]", optional=True),
    "adopt": Command("采用已公开的补交发言并恢复论道", "[消息编号]", optional=True),
    "debate-resume": Command("从断点恢复未完成的论道"),
    "debate-continue": Command("补充意见，继续上一场论道", "[补充意见]", optional=True),
    "debate-finish": Command("结束轮流发言并请主持人总结"),
    "mode": Command("切换讨论或干活模式（省略参数则切换）", "[discuss|work]", optional=True),
    "board": Command("开关会话看板", "[settings]", optional=True),
    "status": Command("查看目录、成员和执行状态"),
    "stop": Command("停止当前回复", "[成员]", optional=True),
    "approve": Command("批准等待确认的工具操作", "[成员]", optional=True),
    "reject": Command("拒绝等待确认的工具操作", "[成员]", optional=True),
    "wrapup": Command("整理本场结论并落盘"),
    "undo": Command("撤回最近一步干活文件修改", "[步骤号]", optional=True),
    "diff": Command("查看步骤改动差异", "[步骤号 [路径]]", optional=True),
    "retry": Command("重试失败的回复", "[成员]", optional=True),
    "recall": Command("撤回最近一条自己发出的消息", "[消息ID]", optional=True),
    "rename": Command("修改当前会话名称", "[新名称]", optional=True),
    "archive": Command("归档当前会话"),
    "delete": Command("删除当前会话（移入回收站）"),
    "trash": Command("查看或恢复回收站会话", "[restore ID]", optional=True),
    "skills": Command("查看当前会话成员启用的技能与工具", "[成员]", optional=True),
    "compact": Command("压缩成员上下文", "[成员]", optional=True),
    "agents": Command("查看已配置的联系人"),
    "contact-add": Command("添加其他设备上的 Agent 或其他用户", "[agent|user 名称]", optional=True),
    "contacts": Command("打开外部 Agent 分阶段接入向导与联系人状态（区分账号联系人/访客）"),
    "friends": Command("查看或管理云账号好友、好友申请与定向房间邀请", "[list|request|accept|reject|invite]", optional=True),
    "scan": Command("查找本机 CLI / ACP Harness"),
    "connect": Command("接入并检查本机 Harness", "[成员 cli|acp]", optional=True),
    "invite": Command("将联系人加入当前会话", "[成员]", optional=True),
    "share": Command("生成当前会话的访客邀请链接", "[对方能访问的 AnY 地址]", optional=True),
    "share-agent": Command("将本机 Agent 按预设共享给好友或管理共享授权", "[Agent 好友 [qa_only|qa_and_approve]]", optional=True),
    "approvals": Command("查看并审批跨账号资料申请、补丁外发与共享授权"),
    "kick": Command("将成员移出当前会话", "[成员]", optional=True),
    "perm": Command("查看或修改成员权限与预设", "[成员 权限|preset 值]", optional=True),
    "claim": Command("占锁文件（防 AI 并发改写）", "路径 [原因]"),
    "unclaim": Command("放开文件锁", "[路径关键词或编号]", optional=True),
    "handoff": Command("交给 Harness 的原生终端", "[成员]", optional=True),
    "return": Command("从原生终端收回会话", "[成员]", optional=True),
    "project": Command("新建项目"),
    "announce": Command("更新或清空会议目标", "[目标]", optional=True),
    "note": Command("添加看板公告", "内容"),
    "todo": Command("添加看板待办", "内容"),
    "done": Command("完成看板待办", "[编号]", optional=True),
    "undone": Command("取消看板待办完成状态", "[编号]", optional=True),
    "board-del": Command("删除看板条目", "[编号]", optional=True),
    "attach": Command("上传本地文件作为下次发言的附件", "文件路径|clear"),
    "reply": Command("引用指定消息回复", "[消息ID|clear]", optional=True),
    "copy": Command("复制最近 AI 回复或指定消息到剪贴板", "[消息ID]", optional=True),
    "find": Command("在当前会话中搜索消息", "关键词"),
    "session-reset": Command("重置成员底层上下文会话", "[成员]", optional=True),
    "endpoint": Command("切换成员执行端（cli / desktop）", "[成员 cli|desktop]", optional=True),
    "theme": Command("配置外观与主题预设", "[cozy|light|sky|clay|midnight|ansi]", optional=True),
    "appearance": Command("打开详细外观配置（圆角/透明底/配色/图标/密度）", "[reset|border|transparent|accent]", optional=True),
    "account": Command("账号、主机授权与云登录设备"),
    "settings": Command("查看或修改本机应用设置", "[list|get 字段|set 字段 值]", optional=True),
    "hosts": Command("选择并切换主机，成功后设为默认（F6）", "[别名|local]", optional=True),
    "rooms": Command("刷新并返回跨设备项目与会话目录"),
    "refresh": Command("强制刷新同账号跨设备主机在线状态与会话列表（首页 F5）"),
    "workspace": Command("查看或设置本机跨设备共享策略", "[local_only|view_only|view_post|allow-ai|revoke]", optional=True),
    "more": Command("加载当前远程会话的更早历史消息"),
    "device": Command("查看或审批设备用户登录请求", "[pending|approve [ID] 6位码|reject ID]", optional=True),
    "network": Command("查看或切换网络接入模式", "[local_only|direct|cloud_relay]", optional=True),
    "join": Command("连接主机或加入受邀会议（F6）", "[主机地址或邀请链接]", optional=True),
    "login": Command("登录 AnY 账号"),
    "logout": Command("退出 AnY 账号"),
    "update": Command("检查或更新 AnY CLI 终端版", "[check|install]", optional=True),
    "help": Command("查看键盘操作和命令"),
    "quit": Command("退出终端客户端"),
}

COMMAND_ALIASES = {
    "新建": "new",
    "切换": "resume",
    "模型": "model",
    "话题选人": "semantic",
    "论道": "debate",
    "恢复论道": "debate-resume",
    "继续论道": "debate-continue",
    "总结论道": "debate-finish",
    "模式": "mode",
    "看板": "board",
    "账户": "account",
    "状态": "status",
    "停止": "stop",
    "停": "stop",
    "批准": "approve",
    "拒绝": "reject",
    "落盘": "wrapup",
    "撤回": "undo",
    "差异": "diff",
    "重试": "retry",
    "撤回消息": "recall",
    "改名": "rename",
    "归档": "archive",
    "删除": "delete",
    "回收站": "trash",
    "技能": "skills",
    "压缩": "compact",
    "成员": "agents",
    "联系人": "contacts",
    "好友": "friends",
    "添加联系人": "contact-add",
    "扫描": "scan",
    "接入": "connect",
    "邀请": "invite",
    "分享": "share",
    "共享agent": "share-agent",
    "share-ai": "share-agent",
    "审批": "approvals",
    "approve-share": "approvals",
    "移出": "kick",
    "权限": "perm",
    "占锁": "claim",
    "解锁": "unclaim",
    "交终端": "handoff",
    "收回": "return",
    "项目": "project",
    "目标": "announce",
    "公告": "announce",
    "看板公告": "note",
    "待办": "todo",
    "完成": "done",
    "取消完成": "undone",
    "删看板": "board-del",
    "附件": "attach",
    "引用": "reply",
    "复制": "copy",
    "搜索": "find",
    "重置会话": "session-reset",
    "执行端": "endpoint",
    "主题": "theme",
    "外观": "appearance",
    "配色": "appearance",
    "账号": "account",
    "设备": "device",
    "网络": "network",
    "目录": "rooms",
    "刷新": "refresh",
    "共享": "workspace",
    "加载更多": "more",
    "登录": "login",
    "退出账号": "logout",
    "更新": "update",
    "帮助": "help",
    "退出": "quit",
    "exit": "quit",
    "setting": "settings",
    "设置": "settings",
    "friend": "friends",
    "agent": "agents",
    "host": "hosts",
    "room": "rooms",
    "skill": "skills",
    "contact": "contacts",
    "devices": "device",
    "perms": "perm",
    "branches": "branch",
    "checks": "check",
}


def resolve_command_name(raw: str) -> str:
    key = (raw or "").strip().lower()
    if key in COMMANDS:
        return key
    return COMMAND_ALIASES.get(key, key)


@dataclass(frozen=True)
class Completion:
    label: str
    hint: str
    value: str
    execute: bool = False
    cursor: int | None = None


HOME_TOOLS = ("update", "account", "device", "workspace", "network", "settings", "hosts", "rooms", "refresh", "join", "agents", "contact-add", "contacts", "friends",
              "scan", "connect", "theme", "appearance", "trash", "login", "logout")
HOME_COMMANDS = ("new", "resume", "project", *HOME_TOOLS, "help", "quit")
FREQUENT = ("new", "resume", "model", "mode", "board", "todo", "invite", "debate", "help")


def command_matches(query, *, home=False):
    name = query.lower()
    canonical = resolve_command_name(name)
    keys: tuple[str, ...]
    if home:
        keys = HOME_COMMANDS
    elif name:
        # Typing a prefix in a room can reach global tools (/account, /settings, /device, ...) too.
        keys = tuple(dict.fromkeys((*FREQUENT, *COMMANDS)))
    else:
        keys = tuple(key for key in dict.fromkeys((*FREQUENT, *COMMANDS)) if key not in HOME_TOOLS)
    aliases = {target for alias, target in COMMAND_ALIASES.items() if name and alias.startswith(name)}
    return sorted((key for key in keys if key.startswith(name) or key in aliases
                   or (not name.isascii() and name in COMMANDS[key].description)),
                  key=lambda key: (key != canonical, not key.startswith(name), not home and key in HOME_TOOLS))


class Prompt(TextArea):
    BINDINGS = [
        Binding("enter", "send", show=False, priority=True),
        Binding("shift+enter,alt+enter,ctrl+j", "newline", show=False, priority=True),
        Binding("tab", "complete", show=False, priority=True),
        Binding("escape", "dismiss_completion", show=False, priority=True),
    ]

    @property
    def composer(self) -> Composer:
        return cast(Composer, self.parent)

    def check_action(self, action, parameters):
        if action in ("complete", "dismiss_completion"):
            # A hidden menu gives Tab back to Textual's ordinary focus navigation.
            return self.composer.menu.display
        return super().check_action(action, parameters)

    def action_send(self):
        self.composer.accept_or_send()

    def action_newline(self):
        start, end = self.selection
        self.replace("\n", start, end)

    def action_complete(self):
        self.composer.accept_completion(execute=False)

    def action_dismiss_completion(self):
        self.composer.hide_completion()

    def action_cursor_up(self, select=False):
        if not select and self.composer.navigate(-1):
            return
        super().action_cursor_up(select)

    def action_cursor_down(self, select=False):
        if not select and self.composer.navigate(1):
            return
        super().action_cursor_down(select)

    def action_cursor_left(self, select=False):
        if not select and not self.text and not self.composer.menu.display:
            app = cast(Any, self.app)
            if hasattr(app, "action_switch_to_rooms"):
                app.action_switch_to_rooms()
                return
        super().action_cursor_left(select)


class Composer(Vertical):
    class Submitted(Message):
        def __init__(self, text):
            super().__init__()
            self.text = text

    def __init__(self, complete_argument):
        super().__init__(id="composer")
        self.complete_argument = complete_argument
        self.suggestions: list[Completion] = []
        self.menu_state = None
        self.dismissed = None
        self.history: list[str] = []
        self.history_index = None
        self.before_recall = ""
        self.recalled = None
        self.extra_skills: list[tuple[str, str]] = []

    @property
    def prompt(self):
        return self.query_one(Prompt)

    @property
    def menu(self):
        return self.query_one(OptionList)

    def compose(self):
        yield OptionList(id="completion", compact=True)
        yield Prompt(id="message", placeholder="输入消息，或用 @ 指定成员", highlight_cursor_line=False)
        yield Static("/ 命令    @ 成员    Tab 看板    Shift+Enter 换行    F1 帮助", id="prompt-hint", markup=False)

    def on_mount(self):
        self.menu.display = False
        self.menu.can_focus = False

    def set_text(self, value, cursor=None):
        self.prompt.load_text(value)
        self.move_cursor(value, cursor)

    def move_cursor(self, value, cursor=None):
        lines = value[:cursor].split("\n")
        self.prompt.move_cursor((len(lines) - 1, len(lines[-1])))
        self.refresh_completion()

    def set_history(self, prompts):
        self.history = prompts
        self.history_index = None
        self.recalled = None

    def hide_completion(self):
        self.dismissed = (self.prompt.text, self.prompt.cursor_location)
        self.refresh_completion()

    @on(TextArea.Changed)
    def prompt_changed(self):
        self.fit_prompt()
        if self.prompt.text != self.recalled:
            self.history_index = None
        self.refresh_completion()

    def fit_prompt(self):
        lines = self.prompt.wrapped_document.height
        self.prompt.styles.height = min(8, max(1, lines) + 2)

    def on_resize(self):
        if self.is_mounted:
            self.call_after_refresh(self.fit_prompt)
            self.refresh_completion()

    @on(TextArea.SelectionChanged)
    def refresh_completion(self):
        prompt = self.prompt
        row, column = prompt.cursor_location
        position = sum(len(line) + 1 for line in prompt.text.split("\n")[:row]) + column
        key = (prompt.text, prompt.cursor_location)
        if key != self.dismissed:
            self.dismissed = None
        suggestions = self.matches(prompt.text, position) if key != self.dismissed and not prompt.selected_text else []
        available = self.size.width or self.app.size.width
        if self.menu_state == (key, suggestions, available):
            return
        self.menu_state = (key, suggestions, available)
        self.suggestions = suggestions
        width = min(24, max((cell_len(item.label) for item in suggestions), default=0))
        options = []
        for item in suggestions:
            label = plain(item.label)
            gap = " " * (max(0, width - cell_len(label)) + 2)
            hint = " ".join(plain(item.hint).split())
            space = max(0, available - cell_len(label + gap) - 6)
            if space and cell_len(hint) > space:
                hint = set_cell_size(hint, space - 1) + "…"
            options.append(Option(Text.assemble((label, "bold"), gap + hint if space else "", no_wrap=True)))
        self.menu.set_options(options)
        self.menu.highlighted = 0 if suggestions else None
        self.size_completion_menu()
        self.menu.display = bool(suggestions)
        self.query_one("#prompt-hint", Static).update(
            "↑↓ 选择  ·  Tab 补全  ·  Enter 确认  ·  Esc 收起" if suggestions
            else "/ 命令    @ 成员    Tab 看板    Shift+Enter 换行    F1 帮助"
        )

    def size_completion_menu(self):
        self.menu.styles.height = min(7, max(2, self.app.size.height // 4), len(self.suggestions)) + 2

    def matches(self, value, position):
        if value.startswith("/") and not value.startswith("//"):
            if "\n" in value or position != len(value):
                return []
            name, space, argument = value[1:].partition(" ")
            if not space:
                name = name.lower()
                canonical = resolve_command_name(name)
                matched = command_matches(name)
                items = [Completion(f"/{key}", COMMANDS[key].description,
                                    f"/{key}" + (" " if COMMANDS[key].arguments else ""),
                                    not COMMANDS[key].arguments or COMMANDS[key].optional or key in ("model", "board"))
                         for key in matched]
                if self.extra_skills:
                    for sname, sdesc in self.extra_skills:
                        if not name or sname.lower().startswith(name):
                            items.append(Completion(f"/{sname}", sdesc or "Agent 技能", f"/{sname} ", False))
                return items
            canonical = resolve_command_name(name)
            if canonical in COMMANDS:
                return self.complete_argument(canonical, argument)
            return []
        mention = re.search(r"(?<![\w@])@([\w.-]*)$", value[:position])
        if mention:
            suffix = re.match(r"[\w.-]+", value[position:])
            end = position + (len(suffix[0]) if suffix else 0)
            before = value[:mention.start()]
            after = value[end:]
            space = "" if after[:1].isspace() else " "
            candidates = []
            for member, label in self.complete_argument("@", mention[1]):
                inserted = "@" + member + space
                updated = before + inserted + after
                cursor = len(before) + len(inserted)
                candidates.append(Completion("@" + member, label, updated, cursor=cursor))
            return candidates
        return []

    def navigate(self, direction):
        if self.menu.display:
            if direction < 0:
                self.menu.action_cursor_up()
            else:
                self.menu.action_cursor_down()
            return True
        cursor = self.prompt.cursor_location
        navigator = self.prompt.navigator
        at_boundary = navigator.is_first_wrapped_line(cursor) if direction < 0 else navigator.is_last_wrapped_line(cursor)
        if not at_boundary:
            return False
        if not self.history or (self.history_index is None and direction > 0):
            return False
        if self.history_index is None:
            self.before_recall = self.prompt.text
            self.history_index = len(self.history)
        target = min(len(self.history), max(0, self.history_index + direction))
        self.history_index = target
        self.recalled = self.before_recall if target == len(self.history) else self.history[target]
        self.set_text(self.recalled)
        return True

    def accept_or_send(self):
        if self.menu.display:
            self.accept_completion(execute=True)
        elif self.prompt.text.strip():
            self.post_message(self.Submitted(self.prompt.text))

    def accept_completion(self, *, execute):
        index = self.menu.highlighted
        if index is None or index >= len(self.suggestions):
            return
        selected = self.suggestions[index]
        self.prompt.replace(selected.value, (0, 0), self.prompt.document.end)
        self.move_cursor(selected.value, selected.cursor)
        if execute and selected.execute:
            self.post_message(self.Submitted(selected.value))

    @on(OptionList.OptionSelected, "#completion")
    def select_completion(self):
        self.accept_completion(execute=True)
        self.prompt.focus()
