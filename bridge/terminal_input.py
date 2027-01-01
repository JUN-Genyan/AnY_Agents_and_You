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

from .i18n import tr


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
    zh_description: str
    en_description: str = ""
    zh_arguments: str = ""
    en_arguments: str = ""
    optional: bool = False

    @property
    def description(self) -> str:
        return tr(self.zh_description, self.en_description or self.zh_description)

    @property
    def arguments(self) -> str:
        return tr(self.zh_arguments, self.en_arguments or self.zh_arguments)


COMMANDS = {
    "new": Command("新建会话", "New session"),
    "resume": Command("搜索并切换会话", "Search and switch session"),
    "model": Command("选择成员的模型和思考强度", "Choose member model and reasoning effort", "[成员 [模型 [强度]]]", "[member [model [effort]]]", optional=True),
    "debate": Command("开启论道，设置议题和参辩成员", "Start debate with topic and participants", "[议题]", "[topic]", optional=True),
    "to": Command("只叫选定成员", "Address selected members", "[成员1,成员2 消息]", "[member1,member2 message]", optional=True),
    "silent": Command("仅记录，不唤醒", "Record note without waking AI", "消息", "message"),
    "preview": Command("预览接收者，不发送", "Preview recipients without sending", "消息", "message"),
    "semantic": Command("本地话题选人建议与对比", "Local topic routing suggestions and comparison", "[status|off|shadow|suggest]", "[status|off|shadow|suggest]", optional=True),
    "routing": Command("设置回复模式和本机讨论替补", "Configure reply routing mode and local backup", "[free|named|lead 主答]", "[free|named|lead primary]", optional=True),
    "takeover": Command("确认由本机替补接手失败的讨论", "Confirm local backup takeover for failed turn", "[失败消息编号 成员]", "[failed-msg-id member]", optional=True),
    "branch": Command("查看、创建、切换或合并任务分支", "List, create, switch, or merge task branches", "[list|create|switch|merge]", "[list|create|switch|merge]", optional=True),
    "check": Command("查看基准、登记已通过项或比对当前条件", "View checks, record passed items, or compare baseline", "[list|record|compare]", "[list|record|compare]", optional=True),
    "relay": Command("批准一次接力", "Approve a relay handoff", "[消息编号 成员]", "[msg-id member]", optional=True),
    "adopt": Command("采用已公开的补交发言并恢复论道", "Adopt a published late reply and resume debate", "[消息编号]", "[msg-id]", optional=True),
    "debate-resume": Command("从断点恢复未完成的论道", "Resume an interrupted debate from checkpoint"),
    "debate-accept": Command("确认并按 Agent 提案开启论道", "Confirm and start a pending debate proposal"),
    "debate-dismiss": Command("忽略待确认的论道提案", "Dismiss a pending debate proposal"),
    "debate-continue": Command("补充意见，继续上一场论道", "Add feedback and continue the last debate", "[补充意见]", "[feedback]", optional=True),
    "debate-finish": Command("结束轮流发言并请主持人总结", "Finish turns and ask moderator to summarize"),
    "mode": Command("切换讨论/干活模式", "Switch discuss/work mode", "[discuss|work]", "[discuss|work]", optional=True),
    "board": Command("开关会话看板", "Toggle session board", "[settings]", "[settings]", optional=True),
    "status": Command("查看目录、成员和执行状态", "View workspace, members, and execution status"),
    "stop": Command("停止当前回复", "Stop current reply", "[成员]", "[member]", optional=True),
    "approve": Command("批准等待确认的工具操作", "Approve pending tool confirmation", "[成员]", "[member]", optional=True),
    "reject": Command("拒绝等待确认的工具操作", "Reject pending tool confirmation", "[成员]", "[member]", optional=True),
    "wrapup": Command("整理本场结论并落盘", "Wrap up session conclusions and save to disk"),
    "undo": Command("撤回最近一步干活文件修改", "Undo recent work-mode file changes", "[步骤号]", "[step]", optional=True),
    "diff": Command("查看步骤改动差异", "Inspect file diff for a work step", "[步骤号 [路径]]", "[step [path]]", optional=True),
    "retry": Command("重试失败的回复", "Retry a failed reply", "[成员]", "[member]", optional=True),
    "recall": Command("撤回最近一条自己发出的消息", "Recall your recent message", "[消息ID]", "[msg-id]", optional=True),
    "rename": Command("修改当前会话名称", "Rename current session", "[新名称]", "[new-name]", optional=True),
    "continue-room": Command("续接创建新独立会话（携带交接摘要与全新原生会话）", "Continue in a new child session with handoff summary", "[新标题]", "[new-title]", optional=True),
    "import-session": Command("导入本机 Harness 原生会话到 AnY", "Import a native Harness session into AnY", "<agent> <session_id> [--fork]", "<agent> <session_id> [--fork]", optional=True),
    "archive": Command("归档当前会话", "Archive current session"),
    "delete": Command("删除当前会话（移入回收站）", "Delete current session (move to trash)"),
    "trash": Command("查看或恢复回收站会话", "View or restore trashed sessions", "[restore ID]", "[restore ID]", optional=True),
    "skills": Command("查看当前会话成员启用的技能与工具", "View enabled skills and tools for session members", "[成员]", "[member]", optional=True),
    "compact": Command("压缩成员上下文", "Compact member context", "[成员]", "[member]", optional=True),
    "agents": Command("查看已配置的联系人", "View configured contacts and agents"),
    "contact-add": Command("添加其他设备上的 Agent 或其他用户", "Add an Agent on another device or another user", "[agent|user 名称]", "[agent|user name]", optional=True),
    "contacts": Command("外部 Agent 接入向导与状态", "External Agent wizard & status"),
    "friends": Command("查看或管理云账号好友、好友申请与定向房间邀请", "View or manage cloud friends, requests, and room invites", "[list|request|accept|reject|invite]", "[list|request|accept|reject|invite]", optional=True),
    "scan": Command("查找本机桌面端 / CLI / ACP Harness", "Scan local Desktop / CLI / ACP harnesses"),
    "connect": Command("接入并检查本机桌面端或 CLI Harness", "Connect a local Desktop or CLI harness", "[成员 cli|acp|mcp|bridge]", "[member cli|acp|mcp|bridge]", optional=True),
    "invite": Command("将联系人加入当前会话", "Invite a contact to current session", "[成员]", "[member]", optional=True),
    "share": Command("生成当前会话的访客邀请链接", "Generate a guest invite link for this session", "[对方能访问的 AnY 地址]", "[reachable AnY URL]", optional=True),
    "share-agent": Command("将本机 Agent 按预设共享给好友或管理共享授权", "Share a local Agent with friends or manage grants", "[Agent 好友 [qa_only|qa_and_approve]]", "[agent friend [qa_only|qa_and_approve]]", optional=True),
    "approvals": Command("查看并审批跨账号资料申请、补丁外发与共享授权", "Review cross-account requests, patches, and share grants"),
    "kick": Command("将成员移出当前会话", "Remove a member from current session", "[成员]", "[member]", optional=True),
    "perm": Command("查看或修改成员权限与预设", "View or update member permissions and presets", "[成员 权限|preset 值]", "[member perm|preset value]", optional=True),
    "claim": Command("占锁文件", "Lock file", "路径 [原因]", "path [reason]"),
    "unclaim": Command("放开文件锁", "Release a file lock", "[路径关键词或编号]", "[path-keyword or index]", optional=True),
    "handoff": Command("交给 Harness 的原生终端", "Hand off session to native harness terminal", "[成员]", "[member]", optional=True),
    "return": Command("从原生终端收回会话", "Return session from native terminal", "[成员]", "[member]", optional=True),
    "project": Command("新建项目", "New project"),
    "announce": Command("更新或清空会议目标", "Update or clear session goal", "[目标]", "[goal]", optional=True),
    "note": Command("添加看板公告", "Add a board note", "内容", "text"),
    "todo": Command("添加看板待办", "Add a board todo", "内容", "text"),
    "done": Command("完成看板待办", "Mark a board todo as done", "[编号]", "[id]", optional=True),
    "undone": Command("取消看板待办完成状态", "Mark a board todo as pending", "[编号]", "[id]", optional=True),
    "board-del": Command("删除看板条目", "Delete a board item", "[编号]", "[id]", optional=True),
    "attach": Command("上传本地文件作为下次发言的附件", "Attach a local file to your next message", "文件路径|clear", "file-path|clear"),
    "reply": Command("引用指定消息回复", "Quote a message to reply to", "[消息ID|clear]", "[msg-id|clear]", optional=True),
    "copy": Command("复制最近 AI 回复或指定消息到剪贴板", "Copy latest AI reply or a specific message", "[消息ID]", "[msg-id]", optional=True),
    "find": Command("在当前会话中搜索消息", "Search messages in current session", "关键词", "keyword"),
    "session-reset": Command("重置成员底层上下文会话", "Reset member underlying context session", "[成员]", "[member]", optional=True),
    "endpoint": Command("切换成员执行端（cli / desktop）", "Switch member execution endpoint (cli / desktop)", "[成员 cli|desktop]", "[member cli|desktop]", optional=True),
    "theme": Command("配置外观与主题预设", "Configure appearance and theme presets", "[cozy|light|sky|clay|midnight|ansi]", "[cozy|light|sky|clay|midnight|ansi]", optional=True),
    "appearance": Command("外观详细配置", "Appearance settings", "[reset|border|transparent|accent]", "[reset|border|transparent|accent]", optional=True),
    "lang": Command("查看或切换界面语言（auto / zh-CN / en）", "View or switch UI language (auto / zh-CN / en)", "[auto|zh-CN|en]", "[auto|zh-CN|en]", optional=True),
    "account": Command("账号、主机授权与云登录设备", "Account, host authorization, and cloud devices"),
    "settings": Command("查看或修改本机应用设置", "View or edit local app settings", "[list|get 字段|set 字段 值]", "[list|get key|set key value]", optional=True),
    "hosts": Command("切换主机 (F6)", "Switch host (F6)", "[别名|local]", "[alias|local]", optional=True),
    "rooms": Command("返回跨设备会话目录", "Return to rooms directory"),
    "refresh": Command("刷新跨设备主机与会话 (F5)", "Refresh hosts & rooms (F5)"),
    "workspace": Command("查看或设置本机跨设备共享策略", "View or set local cross-device sharing policy", "[local_only|view_only|view_post|allow-ai|revoke]", "[local_only|view_only|view_post|allow-ai|revoke]", optional=True),
    "more": Command("加载当前远程会话的更早历史消息", "Load older history for current remote session"),
    "device": Command("查看或审批设备用户登录请求", "View or approve device sign-in requests", "[pending|approve [ID] 6位码|reject ID]", "[pending|approve [ID] 6-digit-code|reject ID]", optional=True),
    "network": Command("查看或切换网络接入模式", "View or switch network access mode", "[local_only|direct|cloud_relay]", "[local_only|direct|cloud_relay]", optional=True),
    "join": Command("连接主机或加入会话 (F6)", "Connect host or join room (F6)", "[主机地址或邀请链接]", "[host-url or invite-link]", optional=True),
    "login": Command("登录 AnY 账号", "Sign in to AnY account"),
    "logout": Command("退出 AnY 账号", "Sign out of AnY account"),
    "update": Command("检查或更新 AnY CLI 终端版", "Check or update AnY CLI", "[check|install]", "[check|install]", optional=True),
    "help": Command("查看键盘操作和命令", "View keyboard shortcuts and commands"),
    "quit": Command("退出终端客户端", "Quit terminal client"),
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
    "语言": "lang",
    "language": "lang",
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


HOME_TOOLS = ("update", "account", "device", "workspace", "network", "settings", "lang", "hosts", "rooms", "refresh", "join", "agents", "contact-add", "contacts", "friends",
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
                   or (not name.isascii() and (name in COMMANDS[key].zh_description or name in COMMANDS[key].description))),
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
        yield Prompt(id="message", placeholder=tr("输入消息…", "Message…"), highlight_cursor_line=False)
        yield Static(tr("/ 命令 · @ 成员 · F1 帮助", "/ Commands · @ Mention · F1 Help"), id="prompt-hint", markup=False)

    def refresh_locale(self):
        self.prompt.placeholder = tr("输入消息…", "Message…")
        self.menu_state = None
        self.refresh_completion()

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
            tr("Tab 补全 · Esc 收起", "Tab Complete · Esc Dismiss") if suggestions
            else tr("/ 命令 · @ 成员 · F1 帮助", "/ Commands · @ Mention · F1 Help")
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
                            items.append(Completion(f"/{sname}", sdesc or tr("Agent 技能", "Agent skill"), f"/{sname} ", False))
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
