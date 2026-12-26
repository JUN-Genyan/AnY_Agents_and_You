"""Interactive keyboard-first modals for collaboration, board, permissions, friends, routing, branches, and checks."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any

from rich.text import Text
from textual import on, work
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, SelectionList, Static
from textual.widgets.option_list import Option

from .cli import CliError, room_path
from .i18n import tr
from .terminal_input import plain
from .terminal_settings import TextPromptModal
from .terminal_widgets import CLI_VIAS


class ChoicePickerModal(ModalScreen[str | None]):
    """Reusable keyboard-first single-option picker (`↑↓` select, `Enter` confirm, `Esc` cancel)."""

    BINDINGS = [("escape", "cancel", "取消")]
    DEFAULT_CSS = """
    ChoicePickerModal { align: center middle; }
    #cp-box { width: 76; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #cp-sub { color: $text-muted; margin: 0 0 1 0; height: auto; }
    #cp-list { height: auto; max-height: 18; border: none; background: $any-modal-bg; }
    #cp-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(
        self,
        title: str,
        options: list[tuple[str, str, str]],
        *,
        subtitle: str = "",
        empty_text: str | None = None,
        initial_id: str = "",
    ):
        super().__init__()
        self.title_text = title
        self.subtitle_text = subtitle
        self.items = options
        self.empty_text = empty_text if empty_text is not None else tr("没有可选项。", "No options available.")
        self.initial_id = initial_id

    def compose(self):
        with Vertical(id="cp-box"):
            yield Label(plain(self.title_text), classes="heading")
            if self.subtitle_text:
                yield Static(plain(self.subtitle_text), id="cp-sub", markup=False)
            opts: list[Option] = []
            seen_ids: set[str] = set()
            for oid, label, hint in self.items:
                sid = str(oid)
                if sid in seen_ids:
                    continue
                seen_ids.add(sid)
                if hint:
                    opts.append(Option(Text.assemble((plain(label), "bold"), f"  ·  {plain(hint)}"), id=sid))
                else:
                    opts.append(Option(Text(plain(label), style="bold"), id=sid))
            if not opts:
                opts.append(Option(plain(self.empty_text), disabled=True))
            yield OptionList(*opts, id="cp-list", compact=True)
            yield Static(tr("↑↓ 选择    Enter 确认    Esc 取消", "↑↓ Select    Enter Confirm    Esc Cancel"), id="cp-hint")

    def on_mount(self):
        ol = self.query_one("#cp-list", OptionList)
        if self.items:
            idx = next((i for i, (oid, _, _) in enumerate(self.items) if oid == self.initial_id), 0)
            ol.highlighted = idx
        ol.focus()

    @on(OptionList.OptionSelected, "#cp-list")
    def choose(self, event):
        if event.option_id:
            self.dismiss(str(event.option_id))

    def action_cancel(self):
        self.dismiss(None)


class MultiSelectPickerModal(ModalScreen[list[str] | None]):
    """Reusable keyboard-first multi-select picker (`↑↓` move, `Space` toggle, `Enter` confirm, `Esc` cancel)."""

    BINDINGS = [Binding("enter", "apply", priority=True), ("escape", "cancel", "取消")]
    DEFAULT_CSS = """
    MultiSelectPickerModal { align: center middle; }
    #ms-box { width: 72; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #ms-sub { color: $text-muted; margin: 0 0 1 0; height: auto; }
    #ms-list { height: auto; max-height: 16; border: none; background: $any-modal-bg; margin-bottom: 1; }
    #ms-hint { color: $text-muted; }
    """

    def __init__(
        self,
        title: str,
        items: list[tuple[str, str, bool]],
        *,
        subtitle: str = "",
        allow_empty: bool = True,
    ):
        super().__init__()
        self.title_text = title
        self.subtitle_text = subtitle
        self.items = items
        self.allow_empty = allow_empty

    def compose(self):
        with Vertical(id="ms-box"):
            yield Label(plain(self.title_text), classes="heading")
            if self.subtitle_text:
                yield Static(plain(self.subtitle_text), id="ms-sub", markup=False)
            yield SelectionList[str](*[(plain(label), key, checked) for key, label, checked in self.items], id="ms-list")
            yield Static(
                tr("↑↓ 移动    空格 勾选/取消    Enter 确认    Esc 取消", "↑↓ Move    Space Toggle    Enter Confirm    Esc Cancel"),
                id="ms-hint",
            )

    def on_mount(self):
        self.query_one("#ms-list", SelectionList).focus()

    def action_apply(self):
        selected = list(self.query_one("#ms-list", SelectionList).selected)
        if not selected and not self.allow_empty:
            self.notify(tr("请至少勾选一项。", "Please select at least one item."), severity="warning")
            return
        self.dismiss(selected)

    def action_cancel(self):
        self.dismiss(None)


class TrashModal(ModalScreen[bool]):
    """Interactive trash browser (`/trash`): `↑↓` select a deleted room, `Enter` restores it."""

    BINDINGS = [("escape", "close", "返回")]
    DEFAULT_CSS = """
    TrashModal { align: center middle; }
    #tr-box { width: 78; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #tr-list { height: auto; max-height: 18; border: none; background: $any-modal-bg; margin: 1 0; }
    #tr-status { color: $warning; height: auto; }
    #tr-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.rows: list[dict[str, Any]] = []
        self.changed = False

    def compose(self):
        with Vertical(id="tr-box"):
            yield Label(tr("回收站", "Trash"), classes="heading")
            yield Static(
                tr("选择已删除的会话并按 Enter 立即恢复。", "Select a deleted room and press Enter to restore it immediately."),
                markup=False,
            )
            yield OptionList(id="tr-list", compact=True)
            yield Static("", id="tr-status", markup=False)
            yield Static(tr("↑↓ 选择    Enter 恢复会话    Esc 返回", "↑↓ Select    Enter Restore    Esc Back"), id="tr-hint")

    def on_mount(self):
        self.query_one("#tr-list", OptionList).focus()
        self.reload()

    @work(exclusive=True, group="tr-load")
    async def reload(self):
        try:
            payload = await asyncio.to_thread(self.client.call, "/api/rooms")
            self.rows = list(payload.get("trash") or [])
        except CliError as error:
            if self.is_mounted:
                self.query_one("#tr-status", Static).update(plain(error))
            return
        if not self.is_mounted:
            return
        ol = self.query_one("#tr-list", OptionList)
        opts = [
            Option(
                Text.assemble((plain(row.get("title") or tr("未命名", "Untitled")), "bold"), f"  ({row.get('id', '')})"),
                id=str(row.get("id") or ""),
            )
            for row in self.rows if row.get("id")
        ]
        ol.set_options(opts or [Option(tr("回收站为空。", "Trash is empty."), disabled=True)])
        if opts:
            ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#tr-list")
    @work(group="tr-restore")
    async def restore(self, event):
        tid = str(event.option_id or "")
        if not tid:
            return
        try:
            res = await asyncio.to_thread(self.client.call, "/api/trash/restore", {"id": tid})
            if not res.get("ok"):
                self.query_one("#tr-status", Static).update(plain(res.get("error") or tr("恢复失败", "Restore failed")))
                return
            self.changed = True
            self.query_one("#tr-status", Static).update(tr(f"已恢复会话：{tid}", f"Restored room: {tid}"))
            self.reload()
        except CliError as error:
            self.query_one("#tr-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss(self.changed)


class ScanConnectModal(ModalScreen[dict[str, Any] | None]):
    """Interactive local CLI/ACP harness scanner & connector (`/scan`, `/connect`)."""

    BINDINGS = [("escape", "close", "返回"), ("r", "rescan", "重新扫描")]
    DEFAULT_CSS = """
    ScanConnectModal { align: center middle; }
    #scn-box { width: 80; max-width: 94%; height: auto; max-height: 88%;
               background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #scn-list { height: auto; max-height: 16; border: none; background: $any-modal-bg; margin: 1 0; }
    #scn-status { color: $warning; height: auto; }
    #scn-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, detected: list[dict[str, Any]], *, rescan_cb=None):
        super().__init__()
        self.detected: list[dict[str, Any]] = []
        self.rescan_cb = rescan_cb
        self._text = ""
        self._set_detected(detected)

    def _set_detected(self, raw: list[dict[str, Any]]):
        items: list[dict[str, Any]] = []
        lines: list[str] = []
        for item in raw:
            options = item.get("options") or []
            modes = ["cli"] if any(m in CLI_VIAS for m in options) else []
            if "acp" in options:
                modes.append("acp")
            if modes:
                items.append({"id": str(item["id"]), "label": str(item.get("label") or item["id"]), "modes": modes})
                lines.append(f"{item['id']}  ·  {item.get('label') or item['id']}  ·  {' / '.join(modes)}")
        self.detected = items
        self._text = "\n".join(lines) if lines else tr(
            "没有发现可直连的本机 CLI 或 ACP 程序。",
            "No directly connectable local CLI or ACP tools found.",
        )

    @property
    def text(self) -> str:
        return self._text

    def compose(self):
        with Vertical(id="scn-box"):
            yield Label(tr("本机接入 · CLI / ACP Harness", "Local Connect · CLI / ACP Harness"), classes="heading")
            yield Static(
                tr(
                    "按 ↑↓ 选择检测到的本机程序，按 Enter 立即接入并检查。",
                    "Use ↑↓ to select a detected local tool and press Enter to connect and check.",
                ),
                markup=False,
            )
            yield OptionList(id="scn-list", compact=True)
            yield Static("", id="scn-status", markup=False)
            yield Static(tr("↑↓ 选择    Enter 接入    r 重新扫描    Esc 返回", "↑↓ Select    Enter Connect    r Rescan    Esc Back"), id="scn-hint")

    def on_mount(self):
        self._render_list()

    def _render_list(self):
        ol = self.query_one("#scn-list", OptionList)
        opts = [
            Option(
                Text.assemble((plain(row["label"]), "bold"), f"  ({row['id']})  ·  {' / '.join(row['modes'])}"),
                id=row["id"],
            )
            for row in self.detected
        ]
        ol.set_options(opts or [Option(tr("没有发现可直连的本机 CLI 或 ACP 程序。", "No directly connectable local CLI or ACP tools found."), disabled=True)])
        if opts:
            ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#scn-list")
    def pick_harness(self, event):
        hid = str(event.option_id or "")
        row = next((r for r in self.detected if r["id"] == hid), None)
        if not row:
            return
        if len(row["modes"]) == 1:
            self.dismiss({"id": row["id"], "via": row["modes"][0]})
            return
        def _picked_via(via: str | None) -> None:
            if via:
                self.dismiss({"id": row["id"], "via": via})
            else:
                self.query_one("#scn-list", OptionList).focus()
        self.app.push_screen(
            ChoicePickerModal(
                tr(f"选择接入方式 · {row['label']}", f"Choose Connection Mode · {row['label']}"),
                [
                    ("cli", tr("原生命令行 (cli)", "Native CLI (cli)"), tr("直接驱动命令行客户端", "Run the native command-line client directly")),
                    ("acp", tr("ACP 协议 (acp)", "ACP Protocol (acp)"), tr("通过 Agent Client Protocol 接入", "Connect via Agent Client Protocol")),
                ],
            ),
            _picked_via,
        )

    @work(group="scn-rescan")
    async def action_rescan(self):
        if not self.rescan_cb:
            return
        self.query_one("#scn-status", Static).update(tr("正在重新扫描本机 Harness…", "Rescanning local harnesses…"))
        try:
            res = await self.rescan_cb()
            self._set_detected(list((res or {}).get("detected") or []))
            if self.is_mounted:
                self._render_list()
                self.query_one("#scn-status", Static).update(
                    tr(
                        f"扫描完成，发现 {len(self.detected)} 个可接入程序。",
                        f"Scan complete. Found {len(self.detected)} connectable tool(s).",
                    )
                )
        except CliError as error:
            if self.is_mounted:
                self.query_one("#scn-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss(None)


class AgentsModal(ModalScreen[dict[str, str] | None]):
    """Interactive contacts viewer (`/agents`): select a contact to invite or manage."""

    BINDINGS = [("escape", "close", "返回")]
    DEFAULT_CSS = """
    AgentsModal { align: center middle; }
    #ag-box { width: 80; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #ag-list { height: auto; max-height: 18; border: none; background: $any-modal-bg; margin: 1 0; }
    #ag-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, agents: list[dict[str, Any]], *, in_room: bool = False, participants: list[str] | None = None):
        super().__init__()
        self.agents = agents
        self.in_room = in_room
        self.participants = set(participants or [])

    @property
    def text(self) -> str:
        return "\n".join(
            f"{a.get('id')}  ·  {a.get('label')}  ·  {tr('启用', 'Enabled') if a.get('enabled') else tr('未启用', 'Disabled')}"
            for a in self.agents
        ) or tr("没有已配置的联系人。", "No configured contacts.")

    def compose(self):
        with Vertical(id="ag-box"):
            yield Label(tr("联系人列表", "Contacts"), classes="heading")
            yield Static(
                tr(
                    "按 ↑↓ 选择联系人，按 Enter 邀请进会话或管理外部接入。",
                    "Use ↑↓ to select a contact and press Enter to invite or manage external connection.",
                ),
                markup=False,
            )
            opts: list[Option] = []
            for a in self.agents:
                aid = str(a.get("id") or "")
                label = plain(a.get("label") or aid)
                st = (
                    tr("已在当前会话", "In this room")
                    if aid in self.participants
                    else (tr("启用", "Enabled") if a.get("enabled") else tr("未启用", "Disabled"))
                )
                kind = tr("人类", "Human") if a.get("kind") == "user" else "Agent"
                opts.append(Option(Text.assemble((label, "bold"), f"  ({aid})  ·  {kind}  ·  {st}"), id=f"agent:{aid}"))
            opts.append(Option(Text(tr("+ 添加新联系人 (/contact-add)", "+ Add new contact (/contact-add)"), style="bold cyan"), id="act:add"))
            opts.append(Option(Text(tr("⚙ 打开外部 Agent 接入向导 (/contacts)", "⚙ Open external Agent setup wizard (/contacts)"), style="bold cyan"), id="act:wizard"))
            yield OptionList(*opts, id="ag-list", compact=True)
            yield Static(tr("↑↓ 选择    Enter 操作    Esc 返回", "↑↓ Select    Enter Actions    Esc Back"), id="ag-hint")

    def on_mount(self):
        ol = self.query_one("#ag-list", OptionList)
        ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#ag-list")
    def selected(self, event):
        oid = str(event.option_id or "")
        if oid == "act:add":
            self.dismiss({"action": "add"})
            return
        if oid == "act:wizard":
            self.dismiss({"action": "wizard"})
            return
        if not oid.startswith("agent:"):
            return
        aid = oid[6:]
        row = next((a for a in self.agents if str(a.get("id")) == aid), None)
        if not row:
            return
        actions: list[tuple[str, str, str]] = []
        if self.in_room and row.get("enabled") and aid not in self.participants:
            actions.append((
                "invite",
                tr("邀请加入当前会话", "Invite to current room"),
                tr(f"将 {row.get('label') or aid} 拉入当前房间", f"Add {row.get('label') or aid} to this room"),
            ))
        actions.append((
            "wizard",
            tr("管理外部接入 / 探针测试", "Manage external connection / probe"),
            tr("打开外部 Agent 5 阶段接入向导", "Open the 5-step external Agent setup wizard"),
        ))
        if len(actions) == 1:
            self.dismiss({"action": actions[0][0], "id": aid})
            return
        def _picked_agent_act(act: str | None) -> None:
            if act:
                self.dismiss({"action": act, "id": aid})
            else:
                self.query_one("#ag-list", OptionList).focus()
        self.app.push_screen(
            ChoicePickerModal(
                tr(f"操作联系人 · {row.get('label') or aid}", f"Contact Actions · {row.get('label') or aid}"),
                actions,
            ),
            _picked_agent_act,
        )

    def action_close(self):
        self.dismiss(None)


class BoardTodoModal(ModalScreen):
    """Interactive room board manager (`/done`, `/undone`, `/board-del`): toggle done or delete items without typing IDs."""

    BINDINGS = [
        ("escape", "close", "返回"),
        ("space", "toggle_current", "切换完成"),
        ("d", "delete_current", "删除条目"),
        ("a", "add_todo", "新增待办"),
    ]
    DEFAULT_CSS = """
    BoardTodoModal { align: center middle; }
    #bt-box { width: 80; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #bt-list { height: auto; max-height: 18; border: none; background: $any-modal-bg; margin: 1 0; }
    #bt-status { color: $warning; height: auto; }
    #bt-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client, room_id: str, board: list[dict[str, Any]], *, mode: str = "done"):
        super().__init__()
        self.client = client
        self.room_id = room_id
        self.board = [dict(r) for r in board]
        self.mode = mode  # "done" | "undone" | "del"

    def compose(self):
        title = {
            "done": tr("看板待办 · 标记完成", "Board To-Do · Mark Done"),
            "undone": tr("看板待办 · 取消完成", "Board To-Do · Mark Undone"),
            "del": tr("看板条目 · 删除", "Board Items · Delete"),
        }[self.mode]
        with Vertical(id="bt-box"):
            yield Label(title, classes="heading")
            yield OptionList(id="bt-list", compact=True)
            yield Static("", id="bt-status", markup=False)
            yield Static(
                tr("↑↓ 选择    Enter/空格 执行    d 删除    a 新增待办    Esc 返回", "↑↓ Select    Enter/Space Apply    d Delete    a Add To-Do    Esc Back"),
                id="bt-hint",
            )

    def on_mount(self):
        self._render_list()

    def _visible_rows(self) -> list[dict[str, Any]]:
        if self.mode == "done":
            return [r for r in self.board if r.get("kind") == "todo" and not r.get("done")] + [
                r for r in self.board if r.get("kind") == "todo" and r.get("done")
            ]
        if self.mode == "undone":
            return [r for r in self.board if r.get("kind") == "todo" and r.get("done")] + [
                r for r in self.board if r.get("kind") == "todo" and not r.get("done")
            ]
        return list(self.board)

    def _render_list(self, preserve_id: int | None = None):
        ol = self.query_one("#bt-list", OptionList)
        rows = self._visible_rows()
        opts: list[Option] = []
        for r in rows:
            rid = int(r.get("id") or 0)
            if r.get("kind") == "todo":
                mark = "[x] " if r.get("done") else "[ ] "
            else:
                mark = tr("公告 ", "Note ")
            opts.append(Option(Text.assemble((mark, "bold"), f"#{rid}  {plain(r.get('text') or '')}"), id=str(rid)))
        ol.set_options(opts or [Option(tr("当前没有可操作的看板条目（按 a 可新增待办）。", "No board items available (press a to add a to-do)."), disabled=True)])
        if opts:
            idx = next((i for i, o in enumerate(opts) if o.id == str(preserve_id)), 0)
            ol.highlighted = idx
        ol.focus()

    def _highlighted_row(self) -> dict[str, Any] | None:
        opt = self.query_one("#bt-list", OptionList).highlighted_option
        if not opt or not opt.id:
            return None
        rid = int(opt.id)
        return next((r for r in self.board if int(r.get("id") or 0) == rid), None)

    @on(OptionList.OptionSelected, "#bt-list")
    def on_enter(self):
        if self.mode == "del":
            self.action_delete_current()
        else:
            self.action_toggle_current()

    def action_toggle_current(self):
        row = self._highlighted_row()
        if not row:
            return
        if row.get("kind") != "todo":
            self.query_one("#bt-status", Static).update(
                tr("公告条目不能标记完成，按 d 可删除。", "Notes cannot be marked done; press d to delete.")
            )
            return
        op = "undone" if row.get("done") else "done"
        self._apply_board_op(op, int(row["id"]))

    def action_delete_current(self):
        row = self._highlighted_row()
        if not row:
            return
        self._apply_board_op("del", int(row["id"]))

    def action_add_todo(self):
        def submitted(text: str | None):
            if text:
                self._add_todo_item(text)
            else:
                self.query_one("#bt-list", OptionList).focus()
        self.app.push_screen(TextPromptModal(tr("新增看板待办", "Add Board To-Do"), placeholder=tr("输入待办内容", "Enter to-do item")), submitted)

    @work(group="bt-op")
    async def _apply_board_op(self, op: str, rid: int):
        try:
            await asyncio.to_thread(self.client.call, room_path(self.room_id, "board"), {"op": op, "id": rid})
            state = await asyncio.to_thread(self.client.call, room_path(self.room_id, "state"))
            self.board = [dict(r) for r in (state.get("board") or [])]
            if self.is_mounted:
                self.query_one("#bt-status", Static).update(tr(f"已更新条目 #{rid}。", f"Updated item #{rid}."))
                self._render_list(preserve_id=rid)
        except CliError as error:
            if self.is_mounted:
                self.query_one("#bt-status", Static).update(plain(error))

    @work(group="bt-op")
    async def _add_todo_item(self, text: str):
        try:
            await asyncio.to_thread(self.client.call, room_path(self.room_id, "board"), {"op": "add", "kind": "todo", "text": text})
            state = await asyncio.to_thread(self.client.call, room_path(self.room_id, "state"))
            self.board = [dict(r) for r in (state.get("board") or [])]
            if self.is_mounted:
                self.query_one("#bt-status", Static).update(tr("已添加待办。", "To-do added."))
                self._render_list()
        except CliError as error:
            if self.is_mounted:
                self.query_one("#bt-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss(True)


_PERM_DEFS: list[tuple[str, str, str]] = [
    ("read", "阅读消息 (read)", "查看本会话消息与上下文"),
    ("post", "公开发言 (post)", "在会话中发送回复"),
    ("trigger", "转派/唤起其他 AI", "回复中 @ 其他成员时继续触发接力"),
    ("board", "修改看板 (board)", "新增或更新看板待办与公告"),
    ("files", "分享本机附件 (files)", "把工作区文件作为附件发到会话"),
    ("work", "允许干活 (work)", "干活模式下改文件/跑命令（按 p 可切预设）"),
]

_HUMAN_PERM_DEFS: list[tuple[str, str, str]] = [
    ("read", "阅读消息 (read)", "查看获准范围的会话消息"),
    ("post", "公开发言 (post)", "在会话中发消息"),
    ("trigger", "点名调用开放 AI", "允许 @ 获准开放的 Agent"),
]


def _perm_defs() -> list[tuple[str, str, str]]:
    return [
        ("read", tr("阅读消息 (read)", "Read messages (read)"), tr("查看本会话消息与上下文", "View messages and context in this room")),
        ("post", tr("公开发言 (post)", "Post replies (post)"), tr("在会话中发送回复", "Send replies in this room")),
        ("trigger", tr("转派/唤起其他 AI", "Relay / trigger AIs"), tr("回复中 @ 其他成员时继续触发接力", "Trigger other members when mentioning @them")),
        ("board", tr("修改看板 (board)", "Edit board (board)"), tr("新增或更新看板待办与公告", "Add or update board to-dos and notes")),
        ("files", tr("分享本机附件 (files)", "Share files (files)"), tr("把工作区文件作为附件发到会话", "Attach workspace files to messages")),
        ("work", tr("允许干活 (work)", "Allow work (work)"), tr("干活模式下改文件/跑命令（按 p 可切预设）", "Edit files/run commands in work mode (press p for presets)")),
    ]


def _human_perm_defs() -> list[tuple[str, str, str]]:
    return [
        ("read", tr("阅读消息 (read)", "Read messages (read)"), tr("查看获准范围的会话消息", "View permitted room messages")),
        ("post", tr("公开发言 (post)", "Post messages (post)"), tr("在会话中发消息", "Send messages in this room")),
        ("trigger", tr("点名调用开放 AI", "Mention allowed AIs"), tr("允许 @ 获准开放的 Agent", "Allow @mentioning permitted agents")),
    ]


class PermissionsModal(ModalScreen):
    """Interactive per-member permission & preset manager (`/perm`): `← →` switch member, `p` cycle preset, `Space/Enter` toggle."""

    BINDINGS = [
        ("escape", "close", "返回"),
        ("left", "prev_member", "上一成员"),
        ("right", "next_member", "下一成员"),
        ("space", "toggle_current", "开关权限"),
        ("p", "cycle_preset", "切换预设"),
    ]
    DEFAULT_CSS = """
    PermissionsModal { align: center middle; }
    #pm-box { width: 82; max-width: 96%; height: auto; max-height: 90%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #pm-tabs { height: auto; margin: 1 0; }
    #pm-tabs Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1;
                      background: $any-tab-bg; color: $any-tab-fg; border: none; }
    #pm-tabs Button.active { background: $any-tab-active-bg; color: $any-tab-active-fg; text-style: $any-tab-active-style; }
    #pm-preset { color: $accent; height: auto; margin-bottom: 1; }
    #pm-list { height: auto; max-height: 12; border: none; background: $any-modal-bg; }
    #pm-status { color: $warning; height: auto; margin-top: 1; }
    #pm-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(
        self,
        client,
        room_id: str,
        participants: list[str],
        permissions: dict[str, dict[str, Any]],
        *,
        initial_member: str = "",
        agents_meta: list[dict[str, Any]] | None = None,
        driver_caps: dict[str, dict[str, Any]] | None = None,
    ):
        super().__init__()
        self.client = client
        self.room_id = room_id
        self.participants = list(participants)
        self.permissions = {pid: dict(permissions.get(pid) or {}) for pid in self.participants}
        self.agents_by_id = {str(a.get("id") or ""): dict(a) for a in (agents_meta or []) if a.get("id")}
        self.driver_caps = dict(driver_caps or {})
        self.member = initial_member if initial_member in self.participants else (self.participants[0] if self.participants else "")
        self.busy = False

    def _is_human(self, pid: str) -> bool:
        return (self.agents_by_id.get(pid) or {}).get("kind") == "user"

    def _can_split_work(self, pid: str) -> bool:
        caps = self.driver_caps.get(pid) or {}
        if "split_write_exec" in caps:
            return bool(caps["split_write_exec"])
        return (self.agents_by_id.get(pid) or {}).get("driver") == "claude"

    def _preset_label(self, pid: str, cfg: dict[str, Any]) -> str:
        if self._is_human(pid):
            if not cfg.get("post", True):
                return tr("仅旁观", "Observer")
            return tr("可提问指定 AI", "Can mention AIs") if cfg.get("trigger") else tr("参与讨论", "Discuss")
        if not cfg.get("work"):
            return tr("仅讨论", "Discuss only")
        if cfg.get("ws_write") is True and cfg.get("ws_exec") is False:
            return tr("只改代码（禁命令）", "Code only (no shell)")
        return tr("完整干活", "Full work")

    def compose(self):
        with Vertical(id="pm-box"):
            yield Label(tr("会话成员与权限（预设 + 细项）", "Room Members & Permissions (Presets + Fine-Grained)"), classes="heading")
            with Horizontal(id="pm-tabs"):
                for i, pid in enumerate(self.participants):
                    yield Button(f"@{pid}", id=f"pm-tab-{i}", compact=True)
            yield Static("", id="pm-preset", markup=False)
            yield OptionList(id="pm-list", compact=True)
            yield Static("", id="pm-status", markup=False)
            yield Static(
                tr(
                    "← → 切成员   p 切角色预设   ↑↓ 选细项   Space/Enter 即时开关   Esc 返回",
                    "← → Switch Member   p Cycle Preset   ↑↓ Select   Space/Enter Toggle   Esc Back",
                ),
                id="pm-hint",
            )

    def on_mount(self):
        self._render_member()

    def _render_member(self, preserve_key: str = ""):
        for i, pid in enumerate(self.participants):
            with suppress(Exception):
                self.query_one(f"#pm-tab-{i}", Button).set_class(pid == self.member, "active")
        ol = self.query_one("#pm-list", OptionList)
        preset_el = self.query_one("#pm-preset", Static)
        if not self.member:
            preset_el.update("")
            ol.set_options([Option(tr("当前会话暂无成员。", "No members in this room."), disabled=True)])
            ol.focus()
            return
        cfg = self.permissions.get(self.member) or {}
        is_human = self._is_human(self.member)
        note = str((self.driver_caps.get(self.member) or {}).get("note") or "")
        kind_tag = tr("外部成员", "External member") if is_human else "Agent"
        preset_el.update(
            tr(
                f"当前预设：[{self._preset_label(self.member, cfg)}] · {kind_tag}",
                f"Preset: [{self._preset_label(self.member, cfg)}] · {kind_tag}",
            )
            + (f" · {note}" if note else "")
        )
        defs = _human_perm_defs() if is_human else _perm_defs()
        opts = []
        for key, label, desc in defs:
            on_flag = bool(cfg.get(key))
            opts.append(Option(
                Text.assemble(("✓ " if on_flag else "✗ ", "bold green" if on_flag else "dim"), (f"{label:<22}", "bold"), f"  ·  {desc}"),
                id=key,
            ))
        if not is_human and self._can_split_work(self.member):
            split_on = bool(cfg.get("work")) and cfg.get("ws_write") is True and cfg.get("ws_exec") is False
            opts.append(Option(
                Text.assemble(
                    ("✓ " if split_on else "✗ ", "bold yellow" if split_on else "dim"),
                    (tr("只改代码禁Shell       ", "Code only (no shell)  "), "bold"),
                    tr("  ·  Claude 专用：可编辑文件但禁用 Bash 命令", "  ·  Claude only: edit files without running Bash commands"),
                ),
                id="code_only_toggle",
            ))
        ol.set_options(opts)
        idx = next((i for i, o in enumerate(opts) if o.id == preserve_key), 0)
        ol.highlighted = idx
        ol.focus()

    def action_prev_member(self):
        if len(self.participants) > 1:
            self.member = self.participants[(self.participants.index(self.member) - 1) % len(self.participants)]
            self._render_member()

    def action_next_member(self):
        if len(self.participants) > 1:
            self.member = self.participants[(self.participants.index(self.member) + 1) % len(self.participants)]
            self._render_member()

    @on(Button.Pressed)
    def on_tab_pressed(self, event):
        bid = str(event.button.id or "")
        if bid.startswith("pm-tab-"):
            idx = int(bid[len("pm-tab-"):])
            if 0 <= idx < len(self.participants):
                self.member = self.participants[idx]
                self._render_member()

    @on(OptionList.OptionSelected, "#pm-list")
    def on_select_perm(self, event):
        if event.option_id:
            self._toggle_perm(str(event.option_id))

    def action_toggle_current(self):
        opt = self.query_one("#pm-list", OptionList).highlighted_option
        if opt and opt.id:
            self._toggle_perm(str(opt.id))

    @work(group="pm-save")
    async def action_cycle_preset(self):
        if self.busy or not self.member:
            return
        self.busy = True
        member = self.member
        cfg = self.permissions.setdefault(member, {"read": True, "post": True, "trigger": not self._is_human(member)})
        prev = dict(cfg)
        if self._is_human(member):
            if not cfg.get("post", True):
                cfg.update(read=True, post=True, trigger=False)
            elif not cfg.get("trigger"):
                cfg.update(read=True, post=True, trigger=True)
            else:
                cfg.update(read=True, post=False, trigger=False)
        else:
            if not cfg.get("work"):
                if self._can_split_work(member):
                    cfg.update(read=True, post=True, work=True, ws_write=True, ws_exec=False)
                else:
                    cfg.update(read=True, post=True, work=True)
                    cfg.pop("ws_write", None)
                    cfg.pop("ws_exec", None)
            elif cfg.get("ws_write") is True and cfg.get("ws_exec") is False:
                cfg.update(read=True, post=True, work=True)
                cfg.pop("ws_write", None)
                cfg.pop("ws_exec", None)
            else:
                cfg.update(work=False)
                cfg.pop("ws_write", None)
                cfg.pop("ws_exec", None)
        try:
            await asyncio.to_thread(
                self.client.call,
                room_path(self.room_id, "members"),
                {"participants": list(self.participants), "permissions": self.permissions},
            )
            if self.is_mounted:
                self.query_one("#pm-status", Static).update(
                    tr(
                        f"已切换 @{member} 预设 → {self._preset_label(member, cfg)}",
                        f"Switched @{member} preset → {self._preset_label(member, cfg)}",
                    )
                )
                self._render_member()
        except CliError as error:
            self.permissions[member] = prev
            if self.is_mounted:
                self.query_one("#pm-status", Static).update(plain(error))
        finally:
            self.busy = False

    @work(group="pm-save")
    async def _toggle_perm(self, key: str):
        if self.busy or not self.member:
            return
        self.busy = True
        member = self.member
        cfg = self.permissions.setdefault(member, {"read": True, "post": True, "trigger": not self._is_human(member)})
        prev = dict(cfg)
        if key == "code_only_toggle":
            split_on = bool(cfg.get("work")) and cfg.get("ws_write") is True and cfg.get("ws_exec") is False
            if split_on:
                cfg.update(work=False)
                cfg.pop("ws_write", None)
                cfg.pop("ws_exec", None)
            else:
                cfg.update(work=True, ws_write=True, ws_exec=False)
            status_text = tr(
                f"已更新 @{member} · 只改代码（禁命令）→ {'开启' if not split_on else '关闭'}",
                f"Updated @{member} · Code only (no shell) → {'ON' if not split_on else 'OFF'}",
            )
        else:
            new_val = not bool(cfg.get(key))
            cfg[key] = new_val
            if key == "work":
                cfg.pop("ws_write", None)
                cfg.pop("ws_exec", None)
            status_text = tr(
                f"已更新 @{member} · {key} → {'开启' if new_val else '关闭'}",
                f"Updated @{member} · {key} → {'ON' if new_val else 'OFF'}",
            )
        try:
            await asyncio.to_thread(
                self.client.call,
                room_path(self.room_id, "members"),
                {"participants": list(self.participants), "permissions": self.permissions},
            )
            if self.is_mounted:
                self.query_one("#pm-status", Static).update(status_text)
                self._render_member(preserve_key=key)
        except CliError as error:
            self.permissions[member] = prev
            if self.is_mounted:
                self.query_one("#pm-status", Static).update(plain(error))
        finally:
            self.busy = False

    def action_close(self):
        self.dismiss(True)


class ShareApprovalsModal(ModalScreen):
    """Keyboard-first cross-account share & approvals center (`/approvals`, `/share-agent`)."""

    BINDINGS = [
        ("escape", "close", "返回"),
        ("left", "prev_tab", "上一页"),
        ("right", "next_tab", "下一页"),
    ]
    TABS = ("approvals", "issued", "received")
    TAB_LABELS = {"approvals": "待审批/审核", "issued": "我共享出的", "received": "我收到的"}
    DEFAULT_CSS = """
    ShareApprovalsModal { align: center middle; }
    #sa-box { width: 84; max-width: 96%; height: 88%; max-height: 92%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #sa-tabs { height: auto; margin: 1 0; }
    #sa-tabs Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1;
                      background: $any-tab-bg; color: $any-tab-fg; border: none; }
    #sa-tabs Button.active { background: $any-tab-active-bg; color: $any-tab-active-fg; text-style: $any-tab-active-style; }
    #sa-summary { color: $text-muted; height: auto; margin-bottom: 1; }
    #sa-list { height: 1fr; border: none; background: $any-modal-bg; }
    #sa-status { color: $warning; height: auto; margin-top: 1; }
    #sa-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client, *, initial_tab: str = "approvals"):
        super().__init__()
        self.client = client
        self.tab = initial_tab if initial_tab in self.TABS else "approvals"
        self.approvals: list[dict[str, Any]] = []
        self.issued: list[dict[str, Any]] = []
        self.received: list[dict[str, Any]] = []

    @staticmethod
    def _tab_label(tid: str) -> str:
        return {
            "approvals": tr("待审批/审核", "Approvals / Review"),
            "issued": tr("我共享出的", "Shared by Me"),
            "received": tr("我收到的", "Shared with Me"),
        }.get(tid, tid)

    def compose(self):
        with Vertical(id="sa-box"):
            yield Label(tr("跨账号 Agent 共享与审批中心", "Cross-Account Agent Sharing & Approvals"), classes="heading")
            with Horizontal(id="sa-tabs"):
                for tid in self.TABS:
                    yield Button(self._tab_label(tid), id=f"sa-tab-{tid}", compact=True)
            yield Static(tr("正在加载共享与审批记录…", "Loading sharing & approval records…"), id="sa-summary", markup=False)
            yield OptionList(id="sa-list", compact=True)
            yield Static("", id="sa-status", markup=False)
            yield Static(
                tr("← → 切分页    ↑↓ 选条目    Enter 审批/外发/撤权    Esc 返回", "← → Switch Tab    ↑↓ Select    Enter Approve/Send/Revoke    Esc Back"),
                id="sa-hint",
            )

    def on_mount(self):
        self._sync_tabs()
        self.reload()

    def _sync_tabs(self):
        for tid in self.TABS:
            self.query_one(f"#sa-tab-{tid}", Button).set_class(self.tab == tid, "active")
        self._render_list()

    def action_prev_tab(self):
        self.tab = self.TABS[(self.TABS.index(self.tab) - 1) % len(self.TABS)]
        self._sync_tabs()

    def action_next_tab(self):
        self.tab = self.TABS[(self.TABS.index(self.tab) + 1) % len(self.TABS)]
        self._sync_tabs()

    @on(Button.Pressed, "#sa-tab-approvals, #sa-tab-issued, #sa-tab-received")
    def on_tab_btn(self, event):
        self.tab = event.button.id[len("sa-tab-"):]
        self._sync_tabs()

    @work(exclusive=True, group="sa-load")
    async def reload(self):
        try:
            res = await asyncio.to_thread(self.client.call, "/api/shares")
            self.approvals = list(res.get("approvals") or [])
            self.issued = list(res.get("issued") or [])
            self.received = list(res.get("received") or [])
        except CliError as error:
            if self.is_mounted:
                self.query_one("#sa-status", Static).update(plain(error))
            return
        if self.is_mounted:
            self._render_list()

    def _render_list(self):
        ol = self.query_one("#sa-list", OptionList)
        opts: list[Option] = []
        if self.tab == "approvals":
            self.query_one("#sa-summary", Static).update(
                tr(f"待处理审批/待审核结果：{len(self.approvals)} 条", f"Pending approvals / reviews: {len(self.approvals)}")
            )
            for t in self.approvals:
                tag = tr("[待审核外发]", "[Pending Review]") if t.get("state") == "pending_review" else tr("[待审批]", "[Pending Approval]")
                who = plain(t.get("caller_label") or t.get("caller_account") or "")
                prompt = plain(t.get("prompt") or "").replace("\n", " ")[:40]
                opts.append(Option(Text.assemble((tag + " ", "bold yellow"), (who, "bold"), f" · @{t.get('agent_id')} · {prompt}"), id=f"task:{t.get('id')}"))
            ol.set_options(opts or [Option(tr("当前没有待处理的跨账号审批或待审核补丁。", "No pending cross-account approvals or output reviews."), disabled=True)])
        elif self.tab == "issued":
            self.query_one("#sa-summary", Static).update(
                tr(f"我共享出去的 Agent：{len(self.issued)} 项", f"Agents shared by me: {len(self.issued)}")
            )
            for s in self.issued:
                st = (
                    tr("已撤销", "Revoked")
                    if s.get("revoked")
                    else (
                        tr("已过期", "Expired")
                        if s.get("expired")
                        else tr(
                            f"有效 · 今日 {s.get('today_used', 0)}/{s.get('daily_limit', 20)}",
                            f"Active · Today {s.get('today_used', 0)}/{s.get('daily_limit', 20)}",
                        )
                    )
                )
                opts.append(Option(Text.assemble((f"@{s.get('agent_id')} → {plain(s.get('grantee_label') or s.get('grantee_account'))}", "bold"), f"  ·  {st}"), id=f"share:{s.get('id')}"))
            ol.set_options(opts or [Option(tr("尚未共享任何本机 Agent（可用 /share-agent 发起）。", "No local agents shared yet (use /share-agent to share)."), disabled=True)])
        else:
            self.query_one("#sa-summary", Static).update(
                tr(f"我收到的共享 Agent：{len(self.received)} 项", f"Shared agents received: {len(self.received)}")
            )
            for s in self.received:
                st = tr("已撤销", "Revoked") if s.get("revoked") else (tr("已过期", "Expired") if s.get("expired") else tr("有效", "Active"))
                opts.append(Option(Text.assemble((plain(s.get("display_label") or s.get("agent_label") or ""), "bold"), f"  (@{s.get('contact_id', '')})  ·  {st}"), id=f"share:{s.get('id')}"))
            ol.set_options(opts or [Option(tr("尚未接收好友的共享 Agent。", "No shared agents received from friends yet."), disabled=True)])
        if opts:
            ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#sa-list")
    def on_pick(self, event):
        oid = str(event.option_id or "")
        if oid.startswith("share:"):
            sid = oid[6:]
            def on_act(act: str | None):
                if act == "revoke":
                    self._op("/api/shares/revoke", {"id": sid}, tr(f"已撤销共享 {sid}", f"Revoked share {sid}"))
            self.app.push_screen(
                ChoicePickerModal(
                    tr(f"管理共享 · {sid}", f"Manage Share · {sid}"),
                    [(
                        "revoke",
                        tr("立即撤销共享权限", "Revoke share access now"),
                        tr("立刻停用并中止该共享下的执行任务", "Immediately disable and abort tasks under this share"),
                    )],
                ),
                on_act,
            )
            return
        if oid.startswith("task:"):
            tid = oid[5:]
            task = next((t for t in self.approvals if str(t.get("id")) == tid), None)
            if not task:
                return
            if task.get("state") == "pending_review":
                leaks = (task.get("result") or {}).get("leak_warnings") or []
                sub = (
                    tr(f"⚠ 敏感提示：{len(leaks)} 处", f"⚠ Sensitive warnings: {len(leaks)}")
                    if leaks
                    else tr("✓ 敏感扫描通过", "✓ Sensitivity scan passed")
                )
                def on_rev(act: str | None):
                    if act == "deliver":
                        self._op(
                            "/api/shares/deliver",
                            {"id": tid, "deliver": True, "include_text": True},
                            tr("已放行并发送结果", "Approved and delivered result"),
                        )
                    elif act == "discard":
                        self._op("/api/shares/deliver", {"id": tid, "deliver": False}, tr("已丢弃结果", "Result discarded"))
                self.app.push_screen(
                    ChoicePickerModal(
                        tr(f"审核外发 · {tid}", f"Review Outbound Result · {tid}"),
                        [
                            ("deliver", tr("确认发给对方", "Confirm & send to caller"), sub),
                            ("discard", tr("丢弃此结果", "Discard result"), tr("不发给对方", "Do not send to caller")),
                        ],
                        subtitle=sub,
                    ),
                    on_rev,
                )
            else:
                def on_app(act: str | None):
                    if act == "approve_plain":
                        self._op(
                            "/api/shares/approve",
                            {"id": tid, "allow": True, "approved_paths": []},
                            tr("已批准并在沙箱运行", "Approved; running in sandbox"),
                        )
                    elif act == "approve_paths":
                        def got_paths(raw: str | None):
                            if raw is not None:
                                paths = [p.strip() for p in raw.split(",") if p.strip()]
                                self._op(
                                    "/api/shares/approve",
                                    {"id": tid, "allow": True, "approved_paths": paths},
                                    tr("已批准所选资料并在沙箱运行", "Approved selected paths; running in sandbox"),
                                )
                        self.app.push_screen(
                            TextPromptModal(tr("输入允许读取的文件/目录路径（逗号分隔）", "Enter allowed file/directory paths (comma-separated)")),
                            got_paths,
                        )
                    elif act == "deny":
                        self._op("/api/shares/approve", {"id": tid, "allow": False}, tr("已拒绝此次申请", "Request denied"))
                self.app.push_screen(
                    ChoicePickerModal(
                        tr(f"审批申请 · {tid}", f"Approve Request · {tid}"),
                        [
                            (
                                "approve_paths",
                                tr("指定资料路径并批准执行", "Select allowed paths & approve"),
                                tr("自动过滤 .env / 密钥 / .git", "Automatically filters .env / secrets / .git"),
                            ),
                            (
                                "approve_plain",
                                tr("不附带额外资料直接批准", "Approve without extra files"),
                                tr("仅使用对方随附内容在沙箱执行", "Run in sandbox using only caller-provided content"),
                            ),
                            ("deny", tr("拒绝此次申请", "Deny request"), ""),
                        ],
                    ),
                    on_app,
                )

    @work(group="sa-op")
    async def _op(self, path: str, payload: dict[str, Any], ok_msg: str):
        try:
            await asyncio.to_thread(self.client.call, path, payload)
            if self.is_mounted:
                self.query_one("#sa-status", Static).update(ok_msg)
                self.reload()
        except CliError as error:
            if self.is_mounted:
                self.query_one("#sa-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss(True)


class FriendsModal(ModalScreen):
    """Interactive cloud friends, requests, and directed room invite center (`/friends`)."""

    BINDINGS = [
        ("escape", "close", "返回"),
        ("left", "prev_tab", "上一页"),
        ("right", "next_tab", "下一页"),
    ]
    TABS = ("friends", "requests", "add")
    TAB_LABELS = {"friends": "好友列表", "requests": "待处理申请", "add": "添加好友"}
    DEFAULT_CSS = """
    FriendsModal { align: center middle; }
    #fr-box { width: 84; max-width: 96%; height: 88%; max-height: 92%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #fr-tabs { height: auto; margin: 1 0; }
    #fr-tabs Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1;
                      background: $any-tab-bg; color: $any-tab-fg; border: none; }
    #fr-tabs Button.active { background: $any-tab-active-bg; color: $any-tab-active-fg; text-style: $any-tab-active-style; }
    #fr-summary { color: $text-muted; height: auto; margin-bottom: 1; }
    #fr-list { height: 1fr; border: none; background: $any-modal-bg; }
    #fr-add-pane { height: auto; }
    #fr-add-pane Input { margin-bottom: 1; }
    #fr-status { color: $warning; height: auto; margin-top: 1; }
    #fr-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client, *, room_id: str = "", initial_tab: str = "friends"):
        super().__init__()
        self.client = client
        self.room_id = room_id
        self.tab = initial_tab if initial_tab in self.TABS else "friends"
        self.friends: list[dict[str, Any]] = []
        self.incoming: list[dict[str, Any]] = []
        self.outgoing: list[dict[str, Any]] = []

    @staticmethod
    def _tab_label(tid: str) -> str:
        return {
            "friends": tr("好友列表", "Friends"),
            "requests": tr("待处理申请", "Pending Requests"),
            "add": tr("添加好友", "Add Friend"),
        }.get(tid, tid)

    def compose(self):
        with Vertical(id="fr-box"):
            yield Label(tr("云账号好友与定向邀请", "Cloud Account Friends & Directed Invites"), classes="heading")
            with Horizontal(id="fr-tabs"):
                for tid in self.TABS:
                    yield Button(self._tab_label(tid), id=f"fr-tab-{tid}", compact=True)
            yield Static(tr("正在加载好友数据…", "Loading friends…"), id="fr-summary", markup=False)
            yield OptionList(id="fr-list", compact=True)
            with Vertical(id="fr-add-pane"):
                yield Input(placeholder=tr("对方的用户名 (@handle) 或账号 ID", "Username (@handle) or account ID"), id="fr-target")
                yield Input(placeholder=tr("附言（可选）", "Message (optional)"), id="fr-msg")
                yield Button(tr("发送好友申请", "Send Friend Request"), id="fr-send-req", variant="primary", compact=True)
            yield Static("", id="fr-status", markup=False)
            yield Static(tr("← → 切分页    ↑↓ 选条目    Enter 操作    Esc 返回", "← → Switch Tab    ↑↓ Select    Enter Actions    Esc Back"), id="fr-hint")

    def on_mount(self):
        self._sync_tabs()
        self.reload()

    def _sync_tabs(self):
        for tid in self.TABS:
            self.query_one(f"#fr-tab-{tid}", Button).set_class(self.tab == tid, "active")
        is_add = self.tab == "add"
        self.query_one("#fr-list").display = not is_add
        self.query_one("#fr-add-pane").display = is_add
        if is_add:
            self.query_one("#fr-summary", Static).update(
                tr("输入对方用户名或账号 ID 发送好友申请。", "Enter a username or account ID to send a friend request.")
            )
            self.query_one("#fr-target", Input).focus()
        else:
            self._render_list()

    def action_prev_tab(self):
        if isinstance(self.focused, Input):
            return
        self.tab = self.TABS[(self.TABS.index(self.tab) - 1) % len(self.TABS)]
        self._sync_tabs()

    def action_next_tab(self):
        if isinstance(self.focused, Input):
            return
        self.tab = self.TABS[(self.TABS.index(self.tab) + 1) % len(self.TABS)]
        self._sync_tabs()

    @on(Button.Pressed, "#fr-tab-friends, #fr-tab-requests, #fr-tab-add")
    def on_tab_click(self, event):
        self.tab = event.button.id[len("fr-tab-"):]
        self._sync_tabs()

    @work(exclusive=True, group="fr-load")
    async def reload(self):
        try:
            res = await asyncio.to_thread(self.client.call, "/api/social/friends")
            self.friends = list(res.get("friends") or [])
            self.incoming = list(res.get("incoming_requests") or [])
            self.outgoing = list(res.get("outgoing_requests") or [])
        except CliError as error:
            if self.is_mounted:
                self.query_one("#fr-status", Static).update(plain(error))
            return
        if self.is_mounted and self.tab != "add":
            self._render_list()

    def _render_list(self):
        ol = self.query_one("#fr-list", OptionList)
        opts: list[Option] = []
        if self.tab == "friends":
            self.query_one("#fr-summary", Static).update(
                tr(
                    f"好友 {len(self.friends)} 位 · 待处理申请 {len(self.incoming)} 条 · 已发出 {len(self.outgoing)} 条",
                    f"Friends: {len(self.friends)} · Incoming: {len(self.incoming)} · Sent: {len(self.outgoing)}",
                )
            )
            for f in self.friends:
                name = plain(f.get("display_name") or f.get("handle") or f.get("account_id") or "")
                handle = plain(f.get("handle") or f.get("account_id") or "")
                opts.append(Option(Text.assemble((name, "bold"), f"  (@{handle})"), id=f"friend:{handle}"))
            ol.set_options(
                opts or [Option(tr("暂无好友，按 → 切到「添加好友」发送申请。", "No friends yet. Press → for Add Friend to send a request."), disabled=True)]
            )
        else:
            self.query_one("#fr-summary", Static).update(
                tr(
                    f"待处理好友申请 {len(self.incoming)} 条 · 选中后按 Enter 同意或拒绝",
                    f"Pending friend requests: {len(self.incoming)} · Press Enter to accept or reject",
                )
            )
            for req in self.incoming:
                rid = str(req.get("id") or "")
                who = plain(req.get("display_name") or req.get("handle") or req.get("from_account") or "")
                msg = plain(req.get("message") or "")
                opts.append(Option(Text.assemble((who, "bold"), f"  ·  {msg or tr('请求添加好友', 'Friend request')}"), id=f"req:{rid}"))
            ol.set_options(opts or [Option(tr("当前没有待处理的好友申请。", "No pending friend requests."), disabled=True)])
        if opts:
            ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#fr-list")
    def on_list_enter(self, event):
        oid = str(event.option_id or "")
        if oid.startswith("friend:"):
            target = oid[7:]
            actions: list[tuple[str, str, str]] = []
            if self.room_id:
                actions.append((
                    "invite",
                    tr("定向邀请加入当前会话", "Send directed invite to current room"),
                    tr(f"创建账号绑定邀请（会话 {self.room_id}）", f"Create account-bound invite (room {self.room_id})"),
                ))
            actions.append(("remove", tr("移除好友", "Remove friend"), tr("解除双方好友关系", "Remove from friends list")))
            actions.append(("block", tr("拉黑该用户", "Block user"), tr("拉黑后无法收到对方申请与邀请", "Block future requests and invites from this user")))

            def on_act(act: str | None):
                if act:
                    self._friend_action(act, target)
                else:
                    self.query_one("#fr-list", OptionList).focus()

            self.app.push_screen(ChoicePickerModal(tr(f"好友操作 · @{target}", f"Friend Actions · @{target}"), actions), on_act)
        elif oid.startswith("req:"):
            rid = oid[4:]
            def _on_req_act(act: str | None) -> None:
                if act:
                    self._req_action(act, rid)
                else:
                    self.query_one("#fr-list", OptionList).focus()
            self.app.push_screen(
                ChoicePickerModal(
                    tr("处理好友申请", "Handle Friend Request"),
                    [
                        ("accept", tr("同意申请", "Accept"), tr("成为好友并允许定向邀请", "Add as friend and allow directed invites")),
                        ("reject", tr("拒绝申请", "Reject"), tr("拒绝此条申请", "Decline this request")),
                    ],
                ),
                _on_req_act,
            )

    @on(Button.Pressed, "#fr-send-req")
    @on(Input.Submitted, "#fr-target")
    @on(Input.Submitted, "#fr-msg")
    @work(group="fr-op")
    async def send_request(self):
        target = self.query_one("#fr-target", Input).value.strip().lstrip("@")
        msg = self.query_one("#fr-msg", Input).value.strip()
        if not target:
            self.query_one("#fr-status", Static).update(tr("请先输入对方用户名或账号 ID。", "Please enter a username or account ID."))
            return
        try:
            res = await asyncio.to_thread(self.client.call, "/api/social/friends/request", {"target": target, "message": msg})
            self.query_one("#fr-target", Input).clear()
            self.query_one("#fr-msg", Input).clear()
            self.query_one("#fr-status", Static).update(
                tr(f"已发送好友申请（ID: {res.get('request_id', '')}）。", f"Friend request sent (ID: {res.get('request_id', '')}).")
            )
            self.reload()
        except CliError as error:
            self.query_one("#fr-status", Static).update(plain(error))

    @work(group="fr-op")
    async def _req_action(self, act: str, rid: str):
        try:
            await asyncio.to_thread(self.client.call, f"/api/social/friends/{act}", {"request_id": rid})
            self.query_one("#fr-status", Static).update(
                tr("已同意好友申请。", "Friend request accepted.") if act == "accept" else tr("已拒绝好友申请。", "Friend request rejected.")
            )
            self.reload()
        except CliError as error:
            self.query_one("#fr-status", Static).update(plain(error))

    @work(group="fr-op")
    async def _friend_action(self, act: str, target: str):
        try:
            if act == "invite":
                res = await asyncio.to_thread(self.client.call, "/api/social/invites/create", {"room": self.room_id, "target": target})
                self.query_one("#fr-status", Static).update(
                    tr(
                        f"已创建定向邀请 · 邀请码：{res.get('code', '')} · 受邀账号：{res.get('to_account', target)}",
                        f"Directed invite created · Code: {res.get('code', '')} · Account: {res.get('to_account', target)}",
                    )
                )
            elif act == "remove":
                await asyncio.to_thread(self.client.call, "/api/social/friends/remove", {"target": target})
                self.query_one("#fr-status", Static).update(tr(f"已移除好友 @{target}。", f"Removed friend @{target}."))
                self.reload()
            elif act == "block":
                await asyncio.to_thread(self.client.call, "/api/social/blocks/add", {"target": target})
                self.query_one("#fr-status", Static).update(tr(f"已拉黑 @{target}。", f"Blocked @{target}."))
                self.reload()
        except CliError as error:
            self.query_one("#fr-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss()


class RoutingModal(ModalScreen[dict[str, Any] | None]):
    """Interactive reply-routing & backup selector (`/routing`)."""

    BINDINGS = [("escape", "cancel", "取消")]
    DEFAULT_CSS = """
    RoutingModal { align: center middle; }
    #rt-box { width: 76; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #rt-list { height: auto; max-height: 12; border: none; background: $any-modal-bg; margin: 1 0; }
    #rt-hint { color: $text-muted; }
    """

    def __init__(self, participants: list[str], labels: dict[str, str], current: dict[str, Any]):
        super().__init__()
        self.participants = participants
        self.labels = labels
        self.current = current or {}

    def compose(self):
        cur_mode = str(self.current.get("mode") or "free")
        lead = str(self.current.get("lead") or "")
        backups = list(self.current.get("backups") or [])
        summary = (
            tr(f"当前模式：{cur_mode}", f"Current mode: {cur_mode}")
            + (tr(f" · 主答 @{lead}", f" · Lead @{lead}") if lead else "")
            + (tr(f" · 替补 {', '.join(backups)}", f" · Backups {', '.join(backups)}") if backups else "")
        )
        with Vertical(id="rt-box"):
            yield Label(tr("回复模式与本机替补 (/routing)", "Reply Routing & Local Backups (/routing)"), classes="heading")
            yield Static(plain(summary), markup=False)
            yield OptionList(
                Option(Text.assemble(("● " if cur_mode == "free" else "○ ") + tr("自由讨论 (free)", "Free discussion (free)"), "bold"), id="free"),
                Option(Text.assemble(("● " if cur_mode == "named" else "○ ") + tr("点名才答 (named)", "Mention-only (named)"), "bold"), id="named"),
                Option(Text.assemble(("● " if cur_mode == "lead" else "○ ") + tr("主答领衔 + 替补 (lead)", "Lead + backups (lead)"), "bold"), id="lead"),
                id="rt-list",
                compact=True,
            )
            yield Static(
                tr(
                    "↑↓ 选择模式    Enter 确认（选 lead 将继续选主答与替补）    Esc 取消",
                    "↑↓ Select mode    Enter Confirm (lead prompts for lead & backups)    Esc Cancel",
                ),
                id="rt-hint",
            )

    def on_mount(self):
        ol = self.query_one("#rt-list", OptionList)
        ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#rt-list")
    def picked_mode(self, event):
        mode = str(event.option_id or "")
        if mode in ("free", "named"):
            self.dismiss({"mode": mode, "lead": "", "backups": []})
            return
        if mode == "lead":
            if not self.participants:
                self.notify(tr("当前会话暂无可选主答成员。", "No members available to set as lead."), severity="warning")
                return
            member_opts = [(pid, f"@{pid}", self.labels.get(pid, "")) for pid in self.participants]

            def on_lead(lead: str | None):
                if not lead:
                    self.query_one("#rt-list", OptionList).focus()
                    return
                others = [p for p in self.participants if p != lead]
                if not others:
                    self.dismiss({"mode": "lead", "lead": lead, "backups": []})
                    return
                cur_backups = set(self.current.get("backups") or [])
                def _on_bks(bks: list[str] | None) -> None:
                    if bks is not None:
                        self.dismiss({"mode": "lead", "lead": lead, "backups": list(bks)})
                    else:
                        self.query_one("#rt-list", OptionList).focus()
                self.app.push_screen(
                    MultiSelectPickerModal(
                        tr(f"选择本机讨论替补（主答：@{lead}）", f"Select Local Discussion Backups (Lead: @{lead})"),
                        [(p, f"@{p}  {self.labels.get(p, '')}".strip(), p in cur_backups) for p in others],
                        subtitle=tr("可选 0 位或多位替补，按空格勾选、Enter 保存。", "Choose 0 or more backups. Space to toggle, Enter to save."),
                        allow_empty=True,
                    ),
                    _on_bks,
                )

            self.app.push_screen(
                ChoicePickerModal(tr("选择主答成员", "Select Lead Member"), member_opts, initial_id=str(self.current.get("lead") or "")),
                on_lead,
            )

    def action_cancel(self):
        self.dismiss(None)


class SemanticModal(ModalScreen):
    """Interactive local topic-routing configurator (`/semantic`)."""

    BINDINGS = [("escape", "close", "返回")]
    DEFAULT_CSS = """
    SemanticModal { align: center middle; }
    #sm-box { width: 82; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #sm-summary { color: $text-muted; height: auto; margin-bottom: 1; }
    #sm-list { height: auto; max-height: 16; border: none; background: $any-modal-bg; }
    #sm-status { color: $warning; height: auto; margin-top: 1; }
    #sm-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client, room_id: str, participants: list[str], labels: dict[str, str]):
        super().__init__()
        self.client = client
        self.room_id = room_id
        self.participants = list(participants)
        self.labels = labels
        self.mode = "off"
        self.topics: dict[str, str] = {}
        self.owners: dict[str, str] = {}
        self.stats: dict[str, Any] = {}

    def compose(self):
        with Vertical(id="sm-box"):
            yield Label(tr("本地话题选人建议 (/semantic)", "Local Topic Routing Suggestions (/semantic)"), classes="heading")
            yield Static(tr("正在读取话题选人配置…", "Loading topic routing settings…"), id="sm-summary", markup=False)
            yield OptionList(id="sm-list", compact=True)
            yield Static("", id="sm-status", markup=False)
            yield Static(tr("↑↓ 选择模式或话题    Enter 切换/指派成员    Esc 返回", "↑↓ Select mode or topic    Enter Toggle / Assign    Esc Back"), id="sm-hint")

    def on_mount(self):
        self.query_one("#sm-list", OptionList).focus()
        self.reload()

    @work(exclusive=True, group="sm-load")
    async def reload(self, preserve_id: str = ""):
        try:
            res = await asyncio.to_thread(self.client.call, room_path(self.room_id, "dispatch/semantic"), {})
            self.mode = str(res.get("mode") or "off")
            self.topics = dict(res.get("topics") or {})
            self.owners = dict(res.get("owners") or {})
            self.stats = dict(res.get("stats") or {})
        except CliError as error:
            if self.is_mounted:
                self.query_one("#sm-status", Static).update(plain(error))
            return
        if self.is_mounted:
            self._render_view(preserve_id=preserve_id)

    def _render_view(self, preserve_id: str = ""):
        mode_label = {"off": tr("关闭", "Off"), "shadow": tr("仅对比", "Shadow"), "suggest": tr("发送前建议", "Suggest before send")}.get(self.mode, self.mode)
        self.query_one("#sm-summary", Static).update(
            tr(
                f"当前模式：{mode_label}（仅自由讨论 · 不自动改派）\n"
                f"本轮已对比 {self.stats.get('evaluated', 0)} 条，建议 {self.stats.get('suggested', 0)} 条，与手选一致 {self.stats.get('agreed', 0)}/{self.stats.get('manual', 0)}",
                f"Mode: {mode_label} (free discussion only · never auto-reroutes)\n"
                f"Evaluated: {self.stats.get('evaluated', 0)}, Suggested: {self.stats.get('suggested', 0)}, Matched manual: {self.stats.get('agreed', 0)}/{self.stats.get('manual', 0)}",
            )
        )
        opts: list[Option] = [
            Option(Text.assemble(("● " if self.mode == "off" else "○ ") + tr("模式：关闭并清空分工 (off)", "Mode: Off & clear owners (off)"), "bold"), id="mode:off"),
            Option(Text.assemble(("● " if self.mode == "shadow" else "○ ") + tr("模式：仅对比已发消息 (shadow)", "Mode: Shadow compare only (shadow)"), "bold"), id="mode:shadow"),
            Option(Text.assemble(("● " if self.mode == "suggest" else "○ ") + tr("模式：发送前给出建议 (suggest)", "Mode: Suggest before send (suggest)"), "bold"), id="mode:suggest"),
        ]
        for tk, tlabel in self.topics.items():
            owner = self.owners.get(tk) or ""
            owner_txt = f"  →  @{owner}" if owner else tr("  →  未指定", "  →  Unassigned")
            opts.append(Option(Text.assemble((tr(f"话题 {tk} ({tlabel})", f"Topic {tk} ({tlabel})"), "bold"), owner_txt), id=f"topic:{tk}"))
        ol = self.query_one("#sm-list", OptionList)
        ol.set_options(opts)
        idx = next((i for i, o in enumerate(opts) if o.id == preserve_id), 0)
        ol.highlighted = idx
        ol.focus()

    @on(OptionList.OptionSelected, "#sm-list")
    def on_pick(self, event):
        oid = str(event.option_id or "")
        if oid == "mode:off":
            self._save({"mode": "off"}, oid)
        elif oid in ("mode:shadow", "mode:suggest"):
            target_mode = oid.split(":", 1)[1]
            if not self.owners:
                self.query_one("#sm-status", Static).update(
                    tr("请先为至少一个话题指定负责成员，再开启此模式。", "Assign at least one topic owner before enabling this mode.")
                )
                return
            self._save({"mode": target_mode, "owners": dict(self.owners)}, oid)
        elif oid.startswith("topic:"):
            tk = oid[6:]
            choices = [("", tr("不指定（清除）", "Unassigned (clear)"), tr("移除此话题负责人", "Remove owner for this topic"))] + [
                (pid, f"@{pid}", self.labels.get(pid, "")) for pid in self.participants
            ]

            def picked_owner(val: str | None):
                if val is None:
                    self.query_one("#sm-list", OptionList).focus()
                    return
                new_owners = dict(self.owners)
                if val:
                    new_owners[tk] = val
                else:
                    new_owners.pop(tk, None)
                self.owners = new_owners
                next_mode = self.mode if self.mode in ("shadow", "suggest") else ("suggest" if new_owners else "off")
                payload: dict[str, Any] = {"mode": next_mode} if next_mode == "off" else {"mode": next_mode, "owners": new_owners}
                self._save(payload, oid)

            self.app.push_screen(
                ChoicePickerModal(
                    tr(f"指派话题「{self.topics.get(tk, tk)}」负责人", f"Assign Owner for Topic '{self.topics.get(tk, tk)}'"),
                    choices,
                    initial_id=self.owners.get(tk, ""),
                ),
                picked_owner,
            )

    @work(group="sm-save")
    async def _save(self, payload: dict[str, Any], preserve_id: str):
        try:
            res = await asyncio.to_thread(self.client.call, room_path(self.room_id, "dispatch/semantic"), payload)
            self.mode = str(res.get("mode") or "off")
            self.topics = dict(res.get("topics") or self.topics)
            self.owners = dict(res.get("owners") or {})
            self.stats = dict(res.get("stats") or self.stats)
            if self.is_mounted:
                self.query_one("#sm-status", Static).update(tr("已保存话题选人设置。", "Topic routing settings saved."))
                self._render_view(preserve_id=preserve_id)
        except CliError as error:
            if self.is_mounted:
                self.query_one("#sm-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss(True)


class BranchModal(ModalScreen):
    """Interactive task branch manager (`/branch`): switch, create, or merge branches without typing branch IDs."""

    BINDINGS = [("escape", "close", "返回")]
    DEFAULT_CSS = """
    BranchModal { align: center middle; }
    #br-box { width: 80; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #br-list { height: auto; max-height: 16; border: none; background: $any-modal-bg; margin: 1 0; }
    #br-status { color: $warning; height: auto; }
    #br-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client, room_id: str, branch_state: dict[str, Any]):
        super().__init__()
        self.client = client
        self.room_id = room_id
        self.branch_state: dict[str, Any] = dict(branch_state or {})

    def compose(self):
        with Vertical(id="br-box"):
            yield Label(tr("任务分支管理 (/branch)", "Task Branch Manager (/branch)"), classes="heading")
            yield Static("", id="br-summary", markup=False)
            yield OptionList(id="br-list", compact=True)
            yield Static("", id="br-status", markup=False)
            yield Static(tr("↑↓ 选择分支或操作    Enter 切换/执行    Esc 返回", "↑↓ Select branch or action    Enter Switch / Run    Esc Back"), id="br-hint")

    def on_mount(self):
        self.query_one("#br-list", OptionList).focus()
        self.reload()

    @work(exclusive=True, group="br-load")
    async def reload(self):
        try:
            res = await asyncio.to_thread(
                self.client.call,
                room_path(self.room_id, "dispatch/branch"),
                {"op": "list", "active": self.branch_state.get("active", ""), "revision": self.branch_state.get("revision", 0)},
            )
            if isinstance(res, dict):
                self.branch_state = res
        except CliError as error:
            if self.is_mounted:
                self.query_one("#br-status", Static).update(plain(error))
            return
        if self.is_mounted:
            self._render_view()

    def _render_view(self):
        active = str(self.branch_state.get("active") or "")
        items = list(self.branch_state.get("items") or [])
        self.query_one("#br-summary", Static).update(
            tr(f"当前所在分支：{active or '主线 (main)'}", f"Active branch: {active or 'main'}")
        )
        opts: list[Option] = [
            Option(Text.assemble(("● " if not active else "○ ") + tr("主线 (main)", "Main (main)"), "bold" if not active else ""), id="switch:"),
        ]
        for b in items:
            bid = str(b.get("id") or "")
            name = plain(b.get("name") or bid)
            opts.append(Option(Text.assemble(("● " if bid == active else "○ ") + name, "bold" if bid == active else "", f"  ({bid})"), id=f"switch:{bid}"))
        opts.append(Option(Text(tr("+ 新建任务分支", "+ New task branch"), style="bold cyan"), id="act:create"))
        if active:
            opts.append(Option(Text(tr("⤴ 合并当前分支到主线", "⤴ Merge current branch to main"), style="bold green"), id="act:merge"))
        ol = self.query_one("#br-list", OptionList)
        ol.set_options(opts)
        ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#br-list")
    def on_pick(self, event):
        oid = str(event.option_id or "")
        if oid.startswith("switch:"):
            target = oid[len("switch:"):]
            self._branch_op({"op": "switch", "target": target})
        elif oid == "act:create":
            def _on_create(name: str | None) -> None:
                if name:
                    self._branch_op({"op": "create", "name": name})
                else:
                    self.query_one("#br-list", OptionList).focus()
            self.app.push_screen(
                TextPromptModal(
                    tr("新建任务分支", "New Task Branch"),
                    placeholder=tr("输入分支名称，例如：修复登录兼容", "Enter branch name, e.g. fix-login-compat"),
                ),
                _on_create,
            )
        elif oid == "act:merge":
            def _on_merge(concl: str | None) -> None:
                if concl:
                    self._branch_op({"op": "merge", "conclusion": concl})
                else:
                    self.query_one("#br-list", OptionList).focus()
            self.app.push_screen(
                TextPromptModal(
                    tr("合并当前分支到主线", "Merge Current Branch to Main"),
                    placeholder=tr("输入公开结论摘要", "Enter summary conclusion to publish"),
                ),
                _on_merge,
            )

    @work(group="br-op")
    async def _branch_op(self, extra: dict[str, Any]):
        payload = {
            "active": self.branch_state.get("active", ""),
            "revision": self.branch_state.get("revision", 0),
            **extra,
        }
        try:
            res = await asyncio.to_thread(self.client.call, room_path(self.room_id, "dispatch/branch"), payload)
            if isinstance(res, dict):
                self.branch_state = res
            if self.is_mounted:
                self.query_one("#br-status", Static).update(
                    tr(
                        f"已更新分支 · 当前：{self.branch_state.get('active') or '主线'}",
                        f"Branch updated · Active: {self.branch_state.get('active') or 'main'}",
                    )
                )
                self._render_view()
        except CliError as error:
            if self.is_mounted:
                self.query_one("#br-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss(self.branch_state)


class CheckModal(ModalScreen):
    """Interactive verification baseline manager (`/check`): list, compare, or record without typing `|` delimiters."""

    BINDINGS = [("escape", "close", "返回")]
    DEFAULT_CSS = """
    CheckModal { align: center middle; }
    #ck-box { width: 82; max-width: 94%; height: auto; max-height: 88%;
              background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #ck-list { height: auto; max-height: 16; border: none; background: $any-modal-bg; margin: 1 0; }
    #ck-status { color: $warning; height: auto; }
    #ck-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client, room_id: str, branch_id: str = ""):
        super().__init__()
        self.client = client
        self.room_id = room_id
        self.branch_id = branch_id
        self.items: list[dict[str, Any]] = []

    def compose(self):
        with Vertical(id="ck-box"):
            yield Label(tr("增量复核与验证基准 (/check)", "Verification Baselines (/check)"), classes="heading")
            yield Static(
                tr(
                    "按 ↑↓ 选择已有基准按 Enter 比对当前条件，或选择底部登记新基准。",
                    "Use ↑↓ to compare an existing baseline on Enter, or select the bottom item to record a new one.",
                ),
                markup=False,
            )
            yield OptionList(id="ck-list", compact=True)
            yield Static("", id="ck-status", markup=False)
            yield Static(tr("↑↓ 选择    Enter 比对 / 登记    Esc 返回", "↑↓ Select    Enter Compare / Record    Esc Back"), id="ck-hint")

    def on_mount(self):
        self.query_one("#ck-list", OptionList).focus()
        self.reload()

    @work(exclusive=True, group="ck-load")
    async def reload(self):
        try:
            res = await asyncio.to_thread(self.client.call, room_path(self.room_id, "dispatch/check"), {"op": "list"})
            self.items = list(res.get("items") or [])
        except CliError as error:
            if self.is_mounted:
                self.query_one("#ck-status", Static).update(plain(error))
            return
        if self.is_mounted:
            self._render_view()

    def _render_view(self):
        opts: list[Option] = []
        for x in self.items:
            name = plain(x.get("name") or "")
            st = tr("待复核", "Needs recheck") if x.get("status") == "recheck" else tr("曾验证通过", "Verified")
            files = ", ".join(x.get("files") or [])
            opts.append(Option(Text.assemble((name, "bold"), f"  ·  {st}  ·  {plain(files)}"), id=f"cmp:{name}"))
        opts.append(Option(Text(tr("+ 登记已通过验证基准", "+ Record verified baseline"), style="bold cyan"), id="act:record"))
        ol = self.query_one("#ck-list", OptionList)
        ol.set_options(opts)
        ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#ck-list")
    def on_pick(self, event):
        oid = str(event.option_id or "")
        if oid.startswith("cmp:"):
            name = oid[4:]
            def _on_cmp(env: str | None) -> None:
                if env:
                    self._do_compare(name, env)
                else:
                    self.query_one("#ck-list", OptionList).focus()
            self.app.push_screen(
                TextPromptModal(
                    tr(f"比对基准「{name}」", f"Compare Baseline '{name}'"),
                    subtitle=tr("填写当前运行命令或环境说明", "Enter current test command or environment"),
                    placeholder=tr("例如：pytest tests/test_cli.py", "e.g. pytest tests/test_cli.py"),
                ),
                _on_cmp,
            )
        elif oid == "act:record":
            def step_name(name: str | None):
                if not name:
                    self.query_one("#ck-list", OptionList).focus()
                    return
                def step_env(env: str | None):
                    if not env:
                        self.query_one("#ck-list", OptionList).focus()
                        return
                    def step_files(files_raw: str | None):
                        if not files_raw:
                            self.query_one("#ck-list", OptionList).focus()
                            return
                        files = [f.strip() for f in files_raw.split(",") if f.strip()]
                        self._do_record(name, env, files)
                    self.app.push_screen(
                        TextPromptModal(
                            tr("登记基准 (3/3)：关联文件", "Record Baseline (3/3): Related Files"),
                            subtitle=tr("多个文件用英文逗号分隔", "Comma-separated file paths"),
                            placeholder="bridge/cli.py, tests/test_cli.py",
                        ),
                        step_files,
                    )
                self.app.push_screen(
                    TextPromptModal(
                        tr("登记基准 (2/3)：命令与环境", "Record Baseline (2/3): Command & Environment"),
                        placeholder=tr("例如：Windows Py3.12 unittest", "e.g. Windows Py3.12 unittest"),
                    ),
                    step_env,
                )
            self.app.push_screen(
                TextPromptModal(
                    tr("登记基准 (1/3)：基准名称", "Record Baseline (1/3): Name"),
                    placeholder=tr("例如：CLI 回归测试", "e.g. CLI regression suite"),
                ),
                step_name,
            )

    @work(group="ck-op")
    async def _do_compare(self, name: str, env: str):
        try:
            res = await asyncio.to_thread(
                self.client.call,
                room_path(self.room_id, "dispatch/check"),
                {"op": "compare", "name": name, "environment": env, "branch_id": self.branch_id, "confirmed": False, "files": []},
            )
            if self.is_mounted:
                self.query_one("#ck-status", Static).update(plain(res.get("message") or tr("比对完成。", "Comparison complete.")))
                self.reload()
        except CliError as error:
            if self.is_mounted:
                self.query_one("#ck-status", Static).update(plain(error))

    @work(group="ck-op")
    async def _do_record(self, name: str, env: str, files: list[str]):
        try:
            res = await asyncio.to_thread(
                self.client.call,
                room_path(self.room_id, "dispatch/check"),
                {"op": "record", "name": name, "environment": env, "branch_id": self.branch_id, "confirmed": True, "files": files},
            )
            if self.is_mounted:
                self.query_one("#ck-status", Static).update(
                    plain(res.get("message") or tr(f"已登记基准「{name}」。", f"Recorded baseline '{name}'."))
                )
                self.reload()
        except CliError as error:
            if self.is_mounted:
                self.query_one("#ck-status", Static).update(plain(error))

    def action_close(self):
        self.dismiss()
