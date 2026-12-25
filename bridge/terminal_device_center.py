"""Fullscreen interactive Device Center modal (`/device`) for AnY TUI."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime
from typing import Any

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, OptionList, Select, Static
from textual.widgets.option_list import Option

from .cli import CliError, _parse_ttl_arg, approve_device, pending_line, target_label
from .terminal_input import plain


def _fmt_expiry(ts: Any) -> str:
    if not ts:
        return "永久"
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError, OSError, OverflowError):
        return "期限未知"


class DeviceCenterModal(ModalScreen):
    """Unified fullscreen TUI device management center with host/add/pending/workers/sharing tabs."""

    BINDINGS = [
        ("escape", "close", "关闭"),
        ("left", "prev_tab", "上一页"),
        ("right", "next_tab", "下一页"),
    ]
    TABS = ("host", "add", "pending", "workers", "sharing")
    DEFAULT_CSS = """
    DeviceCenterModal { align: center middle; }
    #dc-box { width: 84; max-width: 96%; height: 90%; max-height: 94%;
              border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    #dc-tabs { height: auto; margin: 1 0; }
    #dc-tabs Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1; background: $any-tab-bg; color: $any-tab-fg; border: none; }
    #dc-tabs Button.active { background: $any-tab-active-bg; color: $any-tab-active-fg; text-style: $any-tab-active-style; }
    #dc-body { height: 1fr; }
    #dc-list, #dc-pending-list, #dc-worker-list { height: auto; max-height: 10; border: none; background: $any-list-bg; margin: 1 0; }
    #dc-status { height: auto; color: $warning; margin: 1 0 0 0; }
    .dc-row { height: auto; margin: 1 0; }
    .dc-row Button { margin-right: 1; }
    """

    def __init__(self, client, *, initial_tab: str = "host"):
        super().__init__()
        self.client = client
        self.tab = initial_tab if initial_tab in self.TABS else "host"
        self.devices_data: dict[str, Any] = {}
        self.host_devices: list[dict[str, Any]] = []
        self.pending_reqs: list[dict[str, Any]] = []
        self.worker_devices: list[dict[str, Any]] = []
        self.active_pair_id: str = ""
        self.busy = False

    @property
    def text(self) -> str:
        lines = [f"{target_label(self.client)} · 已授权设备（共 {len(self.host_devices)} 台）"]
        for dev in self.host_devices:
            st = "已过期" if dev.get("expired") else ("在线" if dev.get("online") else "离线")
            lines.append(f"  · {dev.get('label') or '未命名设备'}  ({dev.get('id', '')})  ·  {st}")
        if self.pending_reqs:
            lines.append(f"待审批：{len(self.pending_reqs)} 项")
            for req in self.pending_reqs:
                lines.append("  " + pending_line(req))
        return "\n".join(lines)

    def compose(self):
        with Vertical(id="dc-box"):
            yield Label(f"设备中心 · {plain(target_label(self.client))}", classes="heading")
            with Horizontal(id="dc-tabs"):
                yield Button("本机访问", id="dc-tab-host", compact=True)
                yield Button("添加设备", id="dc-tab-add", compact=True)
                yield Button("待审批", id="dc-tab-pending", compact=True)
                yield Button("执行设备", id="dc-tab-workers", compact=True)
                yield Button("跨设备共享", id="dc-tab-sharing", compact=True)
            with VerticalScroll(id="dc-body"):
                # Tab 1: host devices
                with Vertical(id="dc-pane-host"):
                    yield Static("", id="dc-host-summary", markup=False)
                    yield OptionList(id="dc-list", compact=True)
                    yield Input(placeholder="新设备名称（留空则不改名）", id="dc-rename-input")
                    yield Select(
                        [("不调整有效期", ""), ("7 天", "7d"), ("30 天", "30d"), ("90 天", "90d"), ("永不过期", "never")],
                        value="",
                        id="dc-ttl-select",
                    )
                    with Horizontal(classes="dc-row"):
                        yield Button("保存改名/有效期", id="dc-save-device", variant="primary", compact=True)
                        yield Button("撤销选中设备", id="dc-revoke-device", variant="error", compact=True)
                        yield Button("刷新", id="dc-refresh-host", compact=True)
                # Tab 2: add device
                with Vertical(id="dc-pane-add"):
                    yield Static("生成同账号添加链接，或生成一次性手工配对码/链接。", markup=False)
                    yield Input("我的新设备", placeholder="新设备备注名", id="dc-add-label")
                    yield Select(
                        [("30 天", "30d"), ("7 天", "7d"), ("90 天", "90d"), ("永不过期", "never")],
                        value="30d",
                        id="dc-add-ttl",
                    )
                    with Horizontal(classes="dc-row"):
                        yield Button("生成手工配对链接", id="dc-gen-manual", variant="primary", compact=True)
                        yield Button("生成同账号配对链接", id="dc-gen-cloud", compact=True)
                        yield Button("作废当前配对码", id="dc-cancel-pair", variant="error", compact=True)
                    yield Static("", id="dc-pair-output", markup=False)
                # Tab 3: pending approvals
                with Vertical(id="dc-pane-pending"):
                    yield Static("", id="dc-pending-summary", markup=False)
                    yield OptionList(id="dc-pending-list", compact=True)
                    yield Input(placeholder="输入新设备上显示的 6 位验证码", id="dc-pending-code")
                    with Horizontal(classes="dc-row"):
                        yield Button("批准为新设备", id="dc-approve-new", variant="primary", compact=True)
                        yield Button("替换已有设备重连", id="dc-approve-replace", compact=True)
                        yield Button("拒绝请求", id="dc-reject-req", variant="error", compact=True)
                        yield Button("刷新", id="dc-refresh-pending", compact=True)
                # Tab 4: worker devices
                with Vertical(id="dc-pane-workers"):
                    yield Static("", id="dc-workers-summary", markup=False)
                    yield OptionList(id="dc-worker-list", compact=True)
                    with Horizontal(classes="dc-row"):
                        yield Button("撤销选中执行设备", id="dc-revoke-worker", variant="error", compact=True)
                        yield Button("刷新", id="dc-refresh-workers", compact=True)
                # Tab 5: workspace sharing policy
                with Vertical(id="dc-pane-sharing"):
                    yield Static("控制同账号其他电脑、终端和手机是否能直接查看或回复本机会话（默认仅本机）。", markup=False)
                    yield Select(
                        [
                            ("仅本机（不共享）", "local_only"),
                            ("仅查看历史（只读）", "view_only"),
                            ("查看并发言（默认不自动唤起 AI）", "view_post"),
                        ],
                        value="local_only",
                        id="dc-share-mode",
                    )
                    yield Checkbox("允许跨设备发言唤起 AI（单独授权）", value=False, id="dc-share-ai")
                    yield Checkbox("允许跨设备在已有项目下新建会话", value=False, id="dc-share-create")
                    yield Static("", id="dc-share-info", markup=False)
                    with Horizontal(classes="dc-row"):
                        yield Button("保存共享策略", id="dc-share-save", variant="primary", compact=True)
                        yield Button("立即断开所有跨设备访问", id="dc-share-revoke", variant="error", compact=True)
            yield Static("", id="dc-status", markup=False)
            with Horizontal(classes="dc-row"):
                yield Button("关闭 (Esc)", id="dc-close", compact=True)

    def on_mount(self):
        self._sync_tabs()
        self.reload_all()

    def _set_status(self, text: str):
        if self.is_attached:
            with suppress(Exception):
                self.query_one("#dc-status", Static).update(plain(text))

    def _focus_active_tab(self):
        if not self.is_attached:
            return
        target_map = {
            "host": "#dc-list",
            "add": "#dc-add-label",
            "pending": "#dc-pending-list",
            "workers": "#dc-worker-list",
            "sharing": "#dc-share-mode",
        }
        widget_id = target_map.get(self.tab)
        if widget_id:
            widget = self.query_one(widget_id)
            if isinstance(widget, OptionList) and widget.option_count > 0 and widget.highlighted is None:
                widget.highlighted = 0
            widget.focus()

    def _sync_tabs(self):
        for tab in self.TABS:
            self.query_one(f"#dc-tab-{tab}", Button).set_class(self.tab == tab, "active")
            self.query_one(f"#dc-pane-{tab}").display = (self.tab == tab)
        self._focus_active_tab()

    @on(OptionList.OptionSelected, "#dc-list")
    def on_host_device_enter(self, event):
        did = str(event.option_id or "")
        if not did:
            return
        dev = next((d for d in self.host_devices if str(d.get("id") or "") == did), None)
        label = plain((dev or {}).get("label") or did)
        from .terminal_pickers import ChoicePickerModal
        from .terminal_settings import TextPromptModal

        def on_action(act: str | None):
            if act == "rename":
                def do_rename(new_name: str | None):
                    if new_name:
                        self.query_one("#dc-rename-input", Input).value = new_name
                        self.save_device_config()
                    else:
                        self._focus_active_tab()
                self.app.push_screen(TextPromptModal(f"重命名设备「{label}」", initial=label), do_rename)
            elif act == "ttl":
                def do_ttl(ttl_val: str | None):
                    if ttl_val:
                        self.query_one("#dc-ttl-select", Select).value = ttl_val
                        self.save_device_config()
                    else:
                        self._focus_active_tab()
                self.app.push_screen(
                    ChoicePickerModal(
                        f"调整有效期 · {label}",
                        [("7d", "7 天", ""), ("30d", "30 天", ""), ("90d", "90 天", ""), ("never", "永不过期", "")],
                    ),
                    do_ttl,
                )
            elif act == "revoke":
                self.revoke_host_device()
            else:
                self._focus_active_tab()

        self.app.push_screen(
            ChoicePickerModal(
                f"管理设备 · {label}",
                [
                    ("rename", "重命名设备", f"当前名称：{label}"),
                    ("ttl", "调整有效期", "7 天 / 30 天 / 90 天 / 永不过期"),
                    ("revoke", "撤销本机访问权限", "断开该设备对本机的访问"),
                ],
            ),
            on_action,
        )

    @on(OptionList.OptionSelected, "#dc-pending-list")
    def on_pending_enter(self, event):
        if event.option_id:
            self.query_one("#dc-pending-code", Input).focus()

    @on(OptionList.OptionSelected, "#dc-worker-list")
    def on_worker_enter(self, event):
        if not event.option_id:
            return
        from .terminal_modals import ConfirmModal
        wid = str(event.option_id)
        def _confirm_worker(ok: bool | None) -> None:
            if ok:
                self.revoke_worker()
            else:
                self._focus_active_tab()
        self.app.push_screen(
            ConfirmModal("撤销执行设备", f"撤销执行设备 {wid}？撤销后对应远端 Agent 将断开连接。", confirm_label="确认撤销", danger=True, default_cancel=True),
            _confirm_worker,
        )

    def action_prev_tab(self):
        if isinstance(self.focused, Input):
            return
        idx = self.TABS.index(self.tab)
        self.tab = self.TABS[(idx - 1) % len(self.TABS)]
        self._sync_tabs()

    def action_next_tab(self):
        if isinstance(self.focused, Input):
            return
        idx = self.TABS.index(self.tab)
        self.tab = self.TABS[(idx + 1) % len(self.TABS)]
        self._sync_tabs()

    @on(Button.Pressed, "#dc-tab-host, #dc-tab-add, #dc-tab-pending, #dc-tab-workers, #dc-tab-sharing")
    def switch_tab(self, event):
        self.tab = event.button.id[len("dc-tab-"):]
        self._sync_tabs()

    @work(exclusive=True, group="dc-load")
    async def reload_all(self):
        try:
            data = await asyncio.to_thread(self.client.call, "/api/devices")
        except CliError as error:
            self._set_status(f"读取设备列表失败：{error}")
            return
        if not self.is_mounted:
            return
        self.devices_data = data
        self.host_devices = list(data.get("devices") or [])
        self.pending_reqs = list(data.get("pending_requests") or [])
        self.worker_devices = list(data.get("workers") or [])

        # Host devices
        host_list = self.query_one("#dc-list", OptionList)
        host_list.clear_options()
        for dev in self.host_devices:
            state = "已过期" if dev.get("expired") else ("在线" if dev.get("online") else "离线")
            if dev.get("current"):
                state += " · 当前"
            label = plain(dev.get("label") or dev.get("id") or "未命名设备")
            host_list.add_option(Option(
                Text.assemble((f"{label}", "bold"), f"  ({dev.get('id', '')})  ·  {state}  ·  {_fmt_expiry(dev.get('expires_at'))}"),
                id=str(dev.get("id") or ""),
            ))
        self.query_one("#dc-host-summary", Static).update(
            f"已授权访问本机的设备：{len(self.host_devices)} 台 · 待审批：{len(self.pending_reqs)} 项"
        )

        # Pending approvals
        pend_list = self.query_one("#dc-pending-list", OptionList)
        pend_list.clear_options()
        for req in self.pending_reqs:
            pend_list.add_option(Option(Text(plain(pending_line(req))), id=str(req.get("id") or "")))
        self.query_one("#dc-pending-summary", Static).update(
            f"当前有 {len(self.pending_reqs)} 项待审批请求。请核对设备名称和 6 位验证码。"
            if self.pending_reqs else "当前没有待审批的设备登录请求。"
        )

        # Worker devices
        w_list = self.query_one("#dc-worker-list", OptionList)
        w_list.clear_options()
        for w in self.worker_devices:
            wlabel = plain(w.get("label") or w.get("id") or "执行设备")
            agents = ", ".join(str(a) for a in (w.get("agents") or [])) or "无挂载 Agent"
            online = "在线" if w.get("online") else "离线"
            w_list.add_option(Option(Text(f"{wlabel} ({w.get('id', '')}) · {online} · 挂载：{agents}"), id=str(w.get("id") or "")))
        self.query_one("#dc-workers-summary", Static).update(
            f"已接入执行设备：{len(self.worker_devices)} 台（撤销后对应远端 Agent 将断开连接）。"
            if self.worker_devices else "暂无已接入的执行设备。"
        )

        # Sharing policy
        try:
            pol = await asyncio.to_thread(self.client.call, "/api/workspace/policy")
            if self.is_mounted and isinstance(pol, dict):
                mode = str(pol.get("sharing_mode") or "local_only")
                if mode in ("local_only", "view_only", "view_post"):
                    self.query_one("#dc-share-mode", Select).value = mode
                self.query_one("#dc-share-ai", Checkbox).value = bool(pol.get("allow_ai"))
                self.query_one("#dc-share-create", Checkbox).value = bool(pol.get("allow_create"))
                raw_active = pol.get("active_sessions")
                active_n = len(raw_active) if isinstance(raw_active, (list, tuple, set)) else (
                    int(raw_active) if isinstance(raw_active, (int, float)) and not isinstance(raw_active, bool) else 0
                )
                self.query_one("#dc-share-info", Static).update(
                    f"活跃跨设备会话：{active_n} 个 · 私人隐藏会话：{len(pol.get('private_rooms') or [])} 个"
                )
        except CliError:
            if self.is_mounted:
                self.query_one("#dc-share-info", Static).update("跨设备共享策略请在运行 AnY 的本机管理。")

        if self.is_mounted:
            self._focus_active_tab()

    def _selected_id(self, widget_id: str) -> str:
        opt = self.query_one(widget_id, OptionList).highlighted_option
        return str(opt.id) if (opt and opt.id) else ""

    @on(Button.Pressed, "#dc-refresh-host, #dc-refresh-pending, #dc-refresh-workers")
    def on_refresh(self):
        self._set_status("正在刷新…")
        self.reload_all()

    @on(Button.Pressed, "#dc-save-device")
    @work(group="dc-op")
    async def save_device_config(self):
        did = self._selected_id("#dc-list")
        if not did:
            self._set_status("请先选中一台设备。")
            return
        payload: dict[str, Any] = {"id": did}
        new_label = self.query_one("#dc-rename-input", Input).value.strip()
        if new_label:
            payload["label"] = new_label
        ttl_val = str(self.query_one("#dc-ttl-select", Select).value or "")
        if ttl_val:
            payload["ttl_seconds"] = _parse_ttl_arg(ttl_val)
        if len(payload) == 1:
            self._set_status("请填写新名称或选择新的有效期。")
            return
        try:
            await asyncio.to_thread(self.client.call, "/api/devices/config", payload)
            self.query_one("#dc-rename-input", Input).clear()
            self._set_status("已更新设备配置。")
            self.reload_all()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-revoke-device")
    @work(group="dc-op")
    async def revoke_host_device(self):
        did = self._selected_id("#dc-list")
        if not did:
            self._set_status("请先选中要撤销的设备。")
            return
        try:
            await asyncio.to_thread(self.client.call, "/api/devices/revoke", {"id": did})
            self._set_status(f"已撤销设备 {did} 的本机访问权限。")
            self.reload_all()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-gen-manual")
    @work(group="dc-op")
    async def gen_manual_pair(self):
        label = self.query_one("#dc-add-label", Input).value.strip() or "我的设备"
        ttl_val = str(self.query_one("#dc-add-ttl", Select).value or "30d")
        try:
            net = await asyncio.to_thread(self.client.call, "/api/settings/network")
            base = (net.get("preferred_public_base") or net.get("tailscale_serve_url")
                    or net.get("tailscale_url") or net.get("lan_url") or "")
            if not base:
                self._set_status("未检测到可用远程入口，请先在 /network 配置局域网/Tailscale/云中继。")
                return
            res = await asyncio.to_thread(self.client.call, "/api/devices/code", {
                "base": base,
                "label": label,
                "personal": True,
                "ttl_seconds": _parse_ttl_arg(ttl_val),
            })
            self.active_pair_id = str(res.get("id") or "")
            lines = [
                f"配对 ID：{self.active_pair_id}",
                f"配对链接：{res.get('url') or ''}",
                f"一次性接入码：{res.get('code') or ''}",
                "请在另一台设备打开链接或运行 `any connect <链接>`，随后回到「待审批」标签页核对 6 位码批准。",
            ]
            self.query_one("#dc-pair-output", Static).update("\n".join(lines))
            self._set_status("已生成一次性配对链接。")
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-gen-cloud")
    @work(group="dc-op")
    async def gen_cloud_pair(self):
        from .cli_account import cloud
        try:
            res = await asyncio.to_thread(cloud, self.client, "pair")
            if res.get("error"):
                self._set_status("请先登录云账号（F4）再生成同账号配对链接。")
                return
            self.query_one("#dc-pair-output", Static).update(
                f"同账号添加链接：{res.get('url') or res.get('link') or ''}\n在另一台设备打开并登录同一 AnY 云账号即可。"
            )
            self._set_status("已生成同账号配对链接。")
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-cancel-pair")
    @work(group="dc-op")
    async def cancel_pair(self):
        if not self.active_pair_id:
            self._set_status("当前没有由本窗口生成的待用配对码。")
            return
        try:
            await asyncio.to_thread(self.client.call, "/api/devices/code/cancel", {"id": self.active_pair_id})
            self.active_pair_id = ""
            self.query_one("#dc-pair-output", Static).update("已作废配对码，已授权设备不受影响。")
            self._set_status("配对码已作废。")
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-approve-new")
    def on_approve_new(self):
        self._approve_selected(replace=False)

    @on(Button.Pressed, "#dc-approve-replace")
    def on_approve_replace(self):
        self._approve_selected(replace=True)

    @work(group="dc-op")
    async def _approve_selected(self, *, replace: bool):
        rid = self._selected_id("#dc-pending-list")
        code = self.query_one("#dc-pending-code", Input).value.strip()
        if not rid:
            self._set_status("请先选中一条待审批请求。")
            return
        if not code:
            self._set_status("请输入 6 位验证码。")
            return
        try:
            res = await asyncio.to_thread(
                approve_device,
                self.client,
                rid,
                code,
                replace="__auto__" if replace else "",
            )
            dev = res.get("device") or {}
            verb = "已替换并重连设备" if res.get("replaced") else "已批准为新设备"
            self.query_one("#dc-pending-code", Input).clear()
            self._set_status(f"{verb}：{dev.get('label', '我的设备')}（{dev.get('id', '')}）")
            self.reload_all()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-reject-req")
    @work(group="dc-op")
    async def reject_selected(self):
        rid = self._selected_id("#dc-pending-list")
        if not rid:
            self._set_status("请先选中要拒绝的请求。")
            return
        try:
            await asyncio.to_thread(self.client.call, "/api/devices/pending/reject", {"id": rid})
            self._set_status(f"已拒绝请求 {rid}。")
            self.reload_all()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-revoke-worker")
    @work(group="dc-op")
    async def revoke_worker(self):
        wid = self._selected_id("#dc-worker-list")
        if not wid:
            self._set_status("请先选中要撤销的执行设备。")
            return
        worker = next((w for w in self.worker_devices if str(w.get("id")) == wid), {})
        affected = ", ".join(str(a) for a in (worker.get("agents") or [])) or "无"
        try:
            await asyncio.to_thread(self.client.call, "/api/devices/workers/revoke", {"id": wid})
            self._set_status(f"已撤销执行设备 {wid}（受影响 Agent：{affected}）。")
            self.reload_all()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-share-save")
    @work(group="dc-op")
    async def save_sharing(self):
        mode = str(self.query_one("#dc-share-mode", Select).value or "local_only")
        allow_ai = bool(self.query_one("#dc-share-ai", Checkbox).value)
        allow_create = bool(self.query_one("#dc-share-create", Checkbox).value)
        try:
            await asyncio.to_thread(self.client.call, "/api/workspace/policy", {
                "sharing_mode": mode,
                "allow_ai": allow_ai,
                "allow_create": allow_create,
            })
            self._set_status(f"跨设备共享策略已更新为 {mode}。")
            self.reload_all()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-share-revoke")
    @work(group="dc-op")
    async def revoke_all_sharing(self):
        try:
            res = await asyncio.to_thread(self.client.call, "/api/workspace/sessions/revoke", {})
            self._set_status(f"已立即断开 {res.get('revoked', 0)} 个跨设备访问会话。")
            self.reload_all()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#dc-close")
    def action_close(self):
        self.dismiss()


class ExternalAgentWizardModal(ModalScreen):
    """5-stage real external Agent onboarding wizard & contact identity viewer (`/contacts`)."""

    BINDINGS = [("escape", "close", "关闭")]
    DEFAULT_CSS = """
    ExternalAgentWizardModal { align: center middle; }
    #ew-box { width: 84; max-width: 96%; height: 90%; max-height: 94%;
              border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    #ew-list { height: auto; max-height: 10; border: none; background: $any-list-bg; margin: 1 0; }
    #ew-cmd { height: auto; padding: 1; background: $any-list-bg; color: $text; margin: 1 0; }
    #ew-status { height: auto; color: $warning; margin: 1 0 0 0; }
    .ew-row { height: auto; margin: 1 0; }
    .ew-row Button { margin-right: 1; }
    """

    def __init__(self, client, *, room_id: str = "", prefill: str = ""):
        super().__init__()
        self.client = client
        self.room_id = room_id
        self.prefill = prefill
        self.contacts_rows: list[dict[str, Any]] = []

    def compose(self):
        with Vertical(id="ew-box"):
            yield Label("联系人与外部 Agent 接入向导", classes="heading")
            yield Static("真实 5 阶段验证：已保存 → 等待对方接入 → 已连接 → 自动接收已启动 → 测试回复成功（严格区分「账号联系人」与「访客」）", markup=False)
            yield OptionList(id="ew-list", compact=True)
            yield Input(self.prefill, placeholder="外部 Agent 名称或已有 ID（例如：办公室 Codex）", id="ew-target")
            with Horizontal(classes="ew-row"):
                yield Button("生成接入命令", id="ew-onboard", variant="primary", compact=True)
                yield Button("环回探针测试", id="ew-probe", compact=True)
                yield Button("撤销凭据", id="ew-revoke", variant="error", compact=True)
                yield Button("刷新状态", id="ew-refresh", compact=True)
            yield Static("", id="ew-cmd", markup=False)
            yield Static("", id="ew-status", markup=False)
            with Horizontal(classes="ew-row"):
                yield Button("关闭 (Esc)", id="ew-close", compact=True)

    def on_mount(self):
        self.reload_contacts()
        self.query_one("#ew-list", OptionList).focus()

    def _set_status(self, msg: str):
        if self.is_mounted:
            self.query_one("#ew-status", Static).update(plain(msg))

    @work(exclusive=True, group="ew-load")
    async def reload_contacts(self):
        try:
            res = await asyncio.to_thread(self.client.call, "/api/contacts/status")
        except CliError as error:
            self._set_status(str(error))
            return
        if not self.is_mounted:
            return
        self.contacts_rows = list(res.get("contacts") or [])
        ol = self.query_one("#ew-list", OptionList)
        ol.clear_options()
        for row in self.contacts_rows:
            badge = plain(row.get("identity_badge") or row.get("identity_kind") or "")
            stage = plain(row.get("stage_label") or "")
            label = plain(row.get("label") or row.get("id") or "")
            ol.add_option(Option(Text(f"{label}  ({row.get('id', '')})  [{badge}]  ·  {stage}"), id=str(row.get("id") or "")))
        if not self.contacts_rows:
            ol.add_option(Option("暂无外部联系人，可在下方输入名称点击「生成接入命令」。", disabled=True))
            self.query_one("#ew-target", Input).focus()
        else:
            ol.highlighted = 0
            ol.focus()

    @on(OptionList.OptionSelected, "#ew-list")
    def pick_contact(self, event):
        if not event.option_id:
            return
        cid = str(event.option_id)
        self.query_one("#ew-target", Input).value = cid
        from .terminal_pickers import ChoicePickerModal

        def on_act(act: str | None):
            if act == "onboard":
                self.on_onboard()
            elif act == "probe":
                self.on_probe()
            elif act == "revoke":
                self.on_revoke()
            else:
                self.query_one("#ew-list", OptionList).focus()

        self.app.push_screen(
            ChoicePickerModal(
                f"管理外部联系人 · {cid}",
                [
                    ("onboard", "生成接入命令", "在对方设备执行一键接入"),
                    ("probe", "环回探针测试", "发送真实测试消息并验证自动回复"),
                    ("revoke", "撤销凭据", "重置接入凭据并断开旧连接"),
                ],
            ),
            on_act,
        )

    def _current_target(self) -> str:
        val = self.query_one("#ew-target", Input).value.strip()
        if val:
            return val
        opt = self.query_one("#ew-list", OptionList).highlighted_option
        return str(opt.id) if (opt and opt.id) else ""

    @on(Button.Pressed, "#ew-refresh")
    def on_refresh(self):
        self._set_status("正在刷新…")
        self.reload_contacts()

    @on(Button.Pressed, "#ew-onboard")
    @work(group="ew-op")
    async def on_onboard(self):
        target = self._current_target()
        if not target:
            self._set_status("请填写外部 Agent 名称或选择已有外部 Agent。")
            return
        try:
            res = await asyncio.to_thread(self.client.call, "/api/contacts/onboard", {"id": target, "room": self.room_id})
            self.query_one("#ew-target", Input).value = str(res.get("id") or target)
            self.query_one("#ew-cmd", Static).update("在对方设备运行：\n" + str(res.get("command") or ""))
            self._set_status(f"当前阶段：{res.get('stage_label', '等待对方接入')}。对方接入后点击「环回探针测试」。")
            self.reload_contacts()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#ew-probe")
    @work(group="ew-op")
    async def on_probe(self):
        target = self._current_target()
        if not target:
            self._set_status("请先选中外部 Agent。")
            return
        self._set_status("正在发送环回探针并等待对方真实回复…")
        try:
            res = await asyncio.to_thread(self.client.call, "/api/contacts/probe", {"id": target, "room": self.room_id, "timeout": 8})
            self._set_status(f"测试回复成功！耗时 {res.get('latency_ms', 0)} ms · 回复：{plain(res.get('reply', ''))[:80]}")
            self.reload_contacts()
        except CliError as error:
            self._set_status(f"环回探针未通过：{error}")
            self.reload_contacts()

    @on(Button.Pressed, "#ew-revoke")
    @work(group="ew-op")
    async def on_revoke(self):
        target = self._current_target()
        if not target:
            self._set_status("请先选中要撤销凭据的联系人。")
            return
        try:
            res = await asyncio.to_thread(self.client.call, "/api/contacts/revoke", {"id": target})
            self.query_one("#ew-cmd", Static).update("")
            self._set_status(f"已撤销凭据，当前阶段重置为「{res.get('stage_label', '已保存')}」。")
            self.reload_contacts()
        except CliError as error:
            self._set_status(str(error))

    @on(Button.Pressed, "#ew-close")
    def action_close(self):
        self.dismiss()
