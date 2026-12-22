"""Interactive global settings, network, workspace sharing, theme, and CLI update modals."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from . import app_settings
from .cli import CliError, target_label
from .terminal_input import plain

_LANG_CHOICES: list[tuple[str, str]] = [
    ("auto", "自动跟随对话"),
    ("zh-CN", "简体中文"),
    ("en", "English"),
]
_MODE_CHOICES: list[tuple[str, str]] = [
    ("discuss", "讨论模式"),
    ("work", "干活模式"),
]
_NONGIT_CHOICES: list[tuple[str, str]] = [
    ("warn", "提醒后继续"),
    ("block", "禁止干活修改"),
]

# (key, label, kind, choices_or_hint)
APP_SETTING_ITEMS: list[tuple[str, str, str, Any]] = [
    ("response_language", "默认回答语言", "enum", _LANG_CHOICES),
    ("default_room_mode", "新建会话默认模式", "enum", _MODE_CHOICES),
    ("non_git_work_policy", "非 Git 目录干活策略", "enum", _NONGIT_CHOICES),
    ("invite_default_post", "访客邀请默认允许发言", "bool", None),
    ("invite_default_trigger", "访客邀请默认允许唤起 AI", "bool", None),
    ("approval_timeout_seconds", "工具确认等待时限 (秒)", "int", "30–600 秒"),
    ("file_guard_auto_idle_minutes", "文件自动占锁释放时间 (分钟)", "int", "5–240 分钟"),
    ("file_claim_default_minutes", "文件占锁默认时长 (分钟)", "int", "5–720 分钟"),
    ("file_claim_max_minutes", "文件占锁最长时长 (分钟)", "int", "30–720 分钟"),
    ("invite_expiry_days", "访客邀请链接有效期 (天)", "int", "1–30 天"),
    ("trash_retention_days", "回收站保留天数 (0=永久)", "int", "0–90 天，0 表示不自动清理"),
    ("default_workdir", "默认工作目录", "text", "留空表示使用启动目录，或填写完整目录路径"),
    ("global_instructions", "全局协作约定", "text", "所有会话生效的协作偏好，留空清除"),
]

_NETWORK_MODES: list[tuple[str, str, str]] = [
    ("local_only", "仅本机 (local_only)", "只监听 127.0.0.1，不接受外部设备接入"),
    ("direct", "局域网与 Tailscale 直连 (direct)", "适合同一内网或已配置 Tailscale 的设备"),
    ("cloud_relay", "AnY 加密云中继 (cloud_relay)", "免配置穿透，登录云账号后跨网直连本机"),
]

_SHARING_MODES: list[tuple[str, str]] = [
    ("local_only", "仅本机（不共享给其他设备）"),
    ("view_only", "同账号只读查看历史"),
    ("view_post", "同账号查看并发言"),
]

_THEME_ITEMS: list[tuple[str, str, str]] = [
    ("any", "深色主题 (dark)", "AnY 默认深色配色"),
    ("any-light", "浅色主题 (light)", "适合亮色终端背景"),
    ("any-ansi", "终端原生 ANSI (ansi)", "跟随终端调色板"),
]


def _format_setting_value(key: str, val: Any, kind: str, meta: Any) -> str:
    if kind == "bool":
        return "✓ 开启" if bool(val) else "✗ 关闭"
    if kind == "enum":
        mapping = dict(meta)
        return mapping.get(str(val), str(val))
    if key == "trash_retention_days" and int(val or 0) == 0:
        return "0（永久保留）"
    text = str(val or "").strip()
    if not text:
        return "（未设置）"
    return text if len(text) <= 34 else text[:33] + "…"


class TextPromptModal(ModalScreen[str | None]):
    """Reusable single-line input prompt modal with Enter submit and Esc cancel."""

    BINDINGS = [("escape", "cancel", "取消")]
    DEFAULT_CSS = """
    TextPromptModal { align: center middle; }
    #tp-panel { width: 68; max-width: 94%; height: auto;
                background: $surface; border: solid $panel; padding: 1 2; }
    #tp-subtitle { color: $text-muted; margin: 0 0 1 0; height: auto; }
    #tp-input { margin: 0 0 1 0; }
    #tp-actions { height: auto; }
    #tp-actions Button { margin-right: 1; }
    #tp-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(
        self,
        title: str,
        *,
        subtitle: str = "",
        initial: str = "",
        placeholder: str = "",
        allow_empty: bool = False,
        confirm_label: str = "保存",
    ):
        super().__init__()
        self.title_text = title
        self.subtitle_text = subtitle
        self.initial_value = initial
        self.placeholder_text = placeholder
        self.allow_empty = allow_empty
        self.confirm_label = confirm_label

    def compose(self):
        with Vertical(id="tp-panel"):
            yield Label(plain(self.title_text), classes="heading")
            if self.subtitle_text:
                yield Static(plain(self.subtitle_text), id="tp-subtitle", markup=False)
            yield Input(self.initial_value, placeholder=self.placeholder_text, id="tp-input")
            with Horizontal(id="tp-actions"):
                yield Button(self.confirm_label, id="tp-ok", variant="primary", compact=True)
                yield Button("取消", id="tp-cancel", compact=True)
            yield Static("Enter 确认    Esc 取消", id="tp-hint")

    def on_mount(self):
        inp = self.query_one("#tp-input", Input)
        inp.focus()
        inp.cursor_position = len(inp.value)

    @on(Input.Submitted, "#tp-input")
    @on(Button.Pressed, "#tp-ok")
    def submit(self):
        val = self.query_one("#tp-input", Input).value.strip()
        if not val and not self.allow_empty:
            self.notify("请输入内容", severity="warning")
            return
        self.dismiss(val)

    @on(Button.Pressed, "#tp-cancel")
    def action_cancel(self):
        self.dismiss(None)


class SettingsCenterModal(ModalScreen):
    """Unified keyboard-first TUI settings center (`/settings`, `/network`, `/workspace`, `/theme`)."""

    BINDINGS = [
        ("escape", "close", "返回"),
        ("left", "prev_tab", "上一页"),
        ("right", "next_tab", "下一页"),
        ("space", "activate_current", "切换/修改"),
    ]
    TABS = ("app", "network", "workspace", "theme")
    TAB_LABELS = {
        "app": "本机设置",
        "network": "网络接入",
        "workspace": "跨设备共享",
        "theme": "终端主题",
    }
    DEFAULT_CSS = """
    SettingsCenterModal { align: center middle; }
    #sc-box { width: 84; max-width: 96%; height: 90%; max-height: 94%;
              border: solid $panel; background: $surface; padding: 1 2; }
    #sc-tabs { height: auto; margin: 1 0; }
    #sc-tabs Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1;
                      background: $surface; color: $text-muted; }
    #sc-tabs Button.active { background: $primary 22%; color: $text; text-style: bold; }
    #sc-summary { height: auto; color: $text-muted; margin: 0 0 1 0; }
    #sc-list { height: 1fr; border: none; background: $background; }
    #sc-status { height: auto; color: $warning; margin: 1 0 0 0; }
    #sc-hint { height: auto; color: $text-muted; margin-top: 1; }
    """

    def __init__(self, client, *, initial_tab: str = "app"):
        super().__init__()
        self.client = client
        self.tab = initial_tab if initial_tab in self.TABS else "app"
        self.app_cfg: dict[str, Any] = dict(app_settings.DEFAULTS)
        self.net_cfg: dict[str, Any] = {}
        self.ws_cfg: dict[str, Any] = {}
        self.busy = False
        self._last_summary = ""
        self._tab_loaded: set[str] = set()

    @property
    def text(self) -> str:
        """Expose plain summary text for screen-reader and compatibility checks."""
        return self._last_summary

    def compose(self):
        with Vertical(id="sc-box"):
            yield Label(f"设置中心 · {plain(target_label(self.client))}", classes="heading")
            with Horizontal(id="sc-tabs"):
                for tab_id in self.TABS:
                    yield Button(self.TAB_LABELS[tab_id], id=f"sc-tab-{tab_id}", compact=True)
            yield Static("正在加载设置…", id="sc-summary", markup=False)
            yield OptionList(id="sc-list", compact=True)
            yield Static("", id="sc-status", markup=False)
            yield Static("← → 切分类    ↑↓ 选项目    Enter / 空格 切换或编辑    Esc 关闭", id="sc-hint")

    def on_mount(self):
        self._sync_tab_buttons()
        self.query_one("#sc-list", OptionList).focus()
        self.reload_tab()

    def _sync_tab_buttons(self):
        for tab_id in self.TABS:
            self.query_one(f"#sc-tab-{tab_id}", Button).set_class(self.tab == tab_id, "active")

    def _set_status(self, msg: str):
        if self.is_mounted:
            self.query_one("#sc-status", Static).update(plain(msg))

    def _set_summary(self, msg: str):
        self._last_summary = plain(msg)
        if self.is_mounted:
            self.query_one("#sc-summary", Static).update(self._last_summary)

    def _switch_tab(self, tab_id: str):
        if tab_id not in self.TABS:
            return
        self.tab = tab_id
        self._tab_loaded.discard(tab_id)
        self._sync_tab_buttons()
        self._set_status("")
        if tab_id == "theme":
            self._tab_loaded.add("theme")
            self._render_current_tab()
        else:
            self.reload_tab()

    def action_prev_tab(self):
        idx = self.TABS.index(self.tab)
        self._switch_tab(self.TABS[(idx - 1) % len(self.TABS)])

    def action_next_tab(self):
        idx = self.TABS.index(self.tab)
        self._switch_tab(self.TABS[(idx + 1) % len(self.TABS)])

    @on(Button.Pressed, "#sc-tab-app, #sc-tab-network, #sc-tab-workspace, #sc-tab-theme")
    def on_tab_click(self, event):
        self._switch_tab(event.button.id[len("sc-tab-"):])

    def action_activate_current(self):
        ol = self.query_one("#sc-list", OptionList)
        opt = ol.highlighted_option
        if opt and opt.id:
            self._handle_selection(str(opt.id))

    def action_close(self):
        self.dismiss()

    @work(exclusive=True, group="sc-load")
    async def reload_tab(self, preserve_id: str = ""):
        tab = self.tab
        try:
            if tab == "app":
                res = await asyncio.to_thread(self.client.call, "/api/settings/app")
                if isinstance(res, dict) and isinstance(res.get("settings"), dict):
                    self.app_cfg = {**app_settings.DEFAULTS, **res["settings"]}
            elif tab == "network":
                res = await asyncio.to_thread(self.client.call, "/api/settings/network")
                self.net_cfg = dict(res) if isinstance(res, dict) else {}
            elif tab == "workspace":
                res = await asyncio.to_thread(self.client.call, "/api/workspace/policy")
                pol = res.get("policy") if isinstance(res, dict) and isinstance(res.get("policy"), dict) else res
                self.ws_cfg = dict(pol) if isinstance(pol, dict) else {}
        except CliError as error:
            if self.tab == tab:
                self._set_status(str(error))
        if not self.is_mounted or self.tab != tab:
            return
        self._tab_loaded.add(tab)
        self._render_current_tab(preserve_id=preserve_id)

    def _render_current_tab(self, *, preserve_id: str = ""):
        ol = self.query_one("#sc-list", OptionList)
        options: list[Option] = []

        if self.tab == "app":
            self._set_summary("本机应用设置（与桌面端共用）· 按 Enter 或空格直接切换/修改")
            for key, label, kind, meta in APP_SETTING_ITEMS:
                val_str = _format_setting_value(key, self.app_cfg.get(key), kind, meta)
                options.append(Option(
                    Text.assemble((f"{label:<22}", "bold"), f"  {val_str}"),
                    id=f"app:{key}",
                ))
            options.append(Option(Text("↺ 恢复全部默认设置", style="bold yellow"), id="app:__reset__"))

        elif self.tab == "network":
            mode = str(self.net_cfg.get("mode") or "direct")
            lines = [
                f"网络模式：{mode}",
                f"首选主入口：{self.net_cfg.get('preferred_public_base') or '（仅本机）'}",
            ]
            relay = self.net_cfg.get("cloud_relay")
            if isinstance(relay, dict) and (mode == "cloud_relay" or relay.get("public_url")):
                relay_state = {
                    "connected": "已连接",
                    "connecting": "连接中",
                    "reconnecting": "重连中",
                    "signed_out": "未登录云账号",
                    "disabled": "未启用",
                }.get(str(relay.get("state") or ""), str(relay.get("state") or "未启用"))
                region = f"（{relay['region']}）" if relay.get("region") else ""
                lines.append(f"云中继：{relay_state}{region}")
                if relay.get("public_url"):
                    lines.append(f"云中继入口：{relay['public_url']}")
            if self.net_cfg.get("lan_url"):
                lines.append(f"局域网：{self.net_cfg['lan_url']}")
            if self.net_cfg.get("tailscale_serve_url"):
                lines.append(f"Tailscale Serve：{self.net_cfg['tailscale_serve_url']}")
            elif self.net_cfg.get("tailscale_url"):
                lines.append(f"Tailscale：{self.net_cfg['tailscale_url']}")
            self._set_summary("\n".join(lines))
            for m_id, m_label, m_desc in _NETWORK_MODES:
                mark = "● " if m_id == mode else "○ "
                options.append(Option(
                    Text.assemble((mark + m_label, "bold" if m_id == mode else ""), f"  ·  {m_desc}"),
                    id=f"net:{m_id}",
                ))

        elif self.tab == "workspace":
            mode = str(self.ws_cfg.get("sharing_mode") or "local_only")
            mode_label = dict(_SHARING_MODES).get(mode, mode)
            allow_ai = bool(self.ws_cfg.get("allow_ai"))
            allow_create = bool(self.ws_cfg.get("allow_create"))
            raw_active = self.ws_cfg.get("active_sessions")
            active_n = len(raw_active) if isinstance(raw_active, (list, tuple, set)) else (
                int(raw_active) if isinstance(raw_active, (int, float)) and not isinstance(raw_active, bool) else 0
            )
            self._set_summary(
                f"共享模式：{mode_label} ({mode})\n"
                f"活跃跨设备会话：{active_n} 个 · 允许唤起 AI：{'是' if allow_ai else '否'} · 允许新建会话：{'是' if allow_create else '否'}"
            )
            for m_id, m_label in _SHARING_MODES:
                mark = "● " if m_id == mode else "○ "
                options.append(Option(
                    Text.assemble((mark + m_label, "bold" if m_id == mode else ""), f"  ({m_id})"),
                    id=f"ws:mode:{m_id}",
                ))
            options.append(Option(
                Text.assemble(("允许跨设备发言唤起 AI", "bold"), f"    {'✓ 开启' if allow_ai else '✗ 关闭'}"),
                id="ws:toggle:allow_ai",
            ))
            options.append(Option(
                Text.assemble(("允许跨设备新建会话", "bold"), f"      {'✓ 开启' if allow_create else '✗ 关闭'}"),
                id="ws:toggle:allow_create",
            ))
            options.append(Option(
                Text(f"✕ 立即断开所有活跃跨设备会话（当前 {active_n} 个）", style="bold red"),
                id="ws:revoke",
            ))

        elif self.tab == "theme":
            cur = str(getattr(self.app, "theme", "any") or "any")
            self._set_summary(f"当前终端主题：{cur} · 按 ↑↓ 选择，Enter 立即切换")
            for t_id, t_label, t_desc in _THEME_ITEMS:
                mark = "● " if t_id == cur else "○ "
                options.append(Option(
                    Text.assemble((mark + t_label, "bold" if t_id == cur else ""), f"  ·  {t_desc}"),
                    id=f"theme:{t_id}",
                ))

        ol.set_options(options)
        target_idx = 0
        if preserve_id:
            for i, opt in enumerate(options):
                if opt.id == preserve_id:
                    target_idx = i
                    break
        elif self.tab == "theme":
            cur_theme = str(getattr(self.app, "theme", "any") or "any")
            for i, opt in enumerate(options):
                if opt.id == f"theme:{cur_theme}":
                    target_idx = i
                    break
        if options:
            ol.highlighted = target_idx
        ol.focus()

    @on(OptionList.OptionSelected, "#sc-list")
    def on_item_selected(self, event):
        if event.option_id:
            self._handle_selection(str(event.option_id))

    def _handle_selection(self, oid: str):
        if self.busy:
            return
        if oid == "app:__reset__":
            from .terminal_modals import ConfirmModal

            def do_reset(ok):
                if ok:
                    self._reset_app_settings()
                else:
                    self.query_one("#sc-list", OptionList).focus()

            self.app.push_screen(
                ConfirmModal("恢复默认设置", "将所有本机应用设置恢复为默认值，确认继续？", confirm_label="确认恢复", danger=True, default_cancel=True),
                do_reset,
            )
            return

        if oid.startswith("app:"):
            key = oid[4:]
            spec = next((item for item in APP_SETTING_ITEMS if item[0] == key), None)
            if not spec:
                return
            _, label, kind, meta = spec
            cur = self.app_cfg.get(key)
            if kind == "bool":
                self._save_app_setting(key, not bool(cur), oid)
            elif kind == "enum":
                codes = [c for c, _ in meta]
                nxt = codes[(codes.index(str(cur)) + 1) % len(codes)] if str(cur) in codes else codes[0]
                self._save_app_setting(key, nxt, oid)
            else:
                def on_value(val: str | None):
                    if val is None:
                        self.query_one("#sc-list", OptionList).focus()
                        return
                    if kind == "int":
                        try:
                            parsed: Any = int(val)
                        except ValueError:
                            self._set_status(f"「{label}」需要填写整数（{meta}）")
                            self.query_one("#sc-list", OptionList).focus()
                            return
                        self._save_app_setting(key, parsed, oid)
                    else:
                        self._save_app_setting(key, val, oid)

                self.app.push_screen(
                    TextPromptModal(
                        f"修改 {label}",
                        subtitle=str(meta or ""),
                        initial="" if cur is None else str(cur),
                        allow_empty=(kind == "text"),
                    ),
                    on_value,
                )
            return

        if oid.startswith("net:"):
            mode = oid[4:]
            if mode == str(self.net_cfg.get("mode") or ""):
                self._set_status(f"当前已是 {mode} 模式。")
                return
            from .terminal_modals import ConfirmModal

            def confirm_net(ok):
                if ok:
                    self._save_network_mode(mode, oid)
                else:
                    self.query_one("#sc-list", OptionList).focus()

            self.app.push_screen(
                ConfirmModal("切换网络访问模式", f"{target_label(self.client)} → {mode}", confirm_label="确认切换", default_cancel=True),
                confirm_net,
            )
            return

        if oid.startswith("ws:mode:"):
            mode = oid[len("ws:mode:"):]
            self._save_workspace_policy({"sharing_mode": mode}, oid)
            return

        if oid == "ws:toggle:allow_ai":
            self._save_workspace_policy({"allow_ai": not bool(self.ws_cfg.get("allow_ai"))}, oid)
            return

        if oid == "ws:toggle:allow_create":
            self._save_workspace_policy({"allow_create": not bool(self.ws_cfg.get("allow_create"))}, oid)
            return

        if oid == "ws:revoke":
            from .terminal_modals import ConfirmModal

            def confirm_revoke(ok):
                if ok:
                    self._revoke_workspace_sessions(oid)
                else:
                    self.query_one("#sc-list", OptionList).focus()

            self.app.push_screen(
                ConfirmModal("断开跨设备访问", "立即断开所有活跃的同账号跨设备会话？", confirm_label="确认断开", danger=True, default_cancel=True),
                confirm_revoke,
            )
            return

        if oid.startswith("theme:"):
            theme_id = oid[len("theme:"):]
            self.app.theme = theme_id
            self._set_status(f"已切换终端主题：{theme_id}")
            self._render_current_tab(preserve_id=oid)

    @work(group="sc-save")
    async def _save_app_setting(self, key: str, value: Any, preserve_id: str):
        self.busy = True
        try:
            res = await asyncio.to_thread(self.client.call, "/api/settings/app", {key: value})
            if isinstance(res, dict) and isinstance(res.get("settings"), dict):
                self.app_cfg = {**app_settings.DEFAULTS, **res["settings"]}
            else:
                self.app_cfg[key] = value
            self._set_status(f"已保存：{key}")
            if self.is_mounted and self.tab == "app":
                self._render_current_tab(preserve_id=preserve_id)
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False
            with suppress(Exception):
                self.query_one("#sc-list", OptionList).focus()

    @work(group="sc-save")
    async def _reset_app_settings(self):
        self.busy = True
        try:
            res = await asyncio.to_thread(self.client.call, "/api/settings/app", {"reset": True})
            if isinstance(res, dict) and isinstance(res.get("settings"), dict):
                self.app_cfg = {**app_settings.DEFAULTS, **res["settings"]}
            else:
                self.app_cfg = dict(app_settings.DEFAULTS)
            self._set_status("已恢复全部默认设置。")
            if self.is_mounted and self.tab == "app":
                self._render_current_tab()
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False

    @work(group="sc-save")
    async def _save_network_mode(self, mode: str, preserve_id: str):
        self.busy = True
        self._set_status(f"正在切换网络模式为 {mode}…")
        try:
            await asyncio.to_thread(self.client.call, "/api/settings/network", {"mode": mode})
            self._set_status(f"已切换网络模式：{mode}")
            self.reload_tab(preserve_id=preserve_id)
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False

    @work(group="sc-save")
    async def _save_workspace_policy(self, patch: dict[str, Any], preserve_id: str):
        self.busy = True
        try:
            res = await asyncio.to_thread(self.client.call, "/api/workspace/policy", patch)
            pol = res.get("policy") if isinstance(res, dict) and isinstance(res.get("policy"), dict) else res
            if isinstance(pol, dict):
                self.ws_cfg = dict(pol)
            self._set_status("已保存跨设备共享策略。")
            if self.is_mounted and self.tab == "workspace":
                self._render_current_tab(preserve_id=preserve_id)
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False

    @work(group="sc-save")
    async def _revoke_workspace_sessions(self, preserve_id: str):
        self.busy = True
        try:
            res = await asyncio.to_thread(self.client.call, "/api/workspace/sessions/revoke", {})
            self._set_status(f"已断开所有活跃跨设备会话（共 {res.get('revoked', 0)} 个）。")
            self.reload_tab(preserve_id=preserve_id)
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False


class UpdateModal(ModalScreen[bool]):
    """Interactive CLI update prompt when a newer version is available."""

    BINDINGS = [("escape", "cancel", "稍后")]
    DEFAULT_CSS = """
    UpdateModal { align: center middle; }
    #upd-panel { width: 72; max-width: 94%; height: auto;
                 background: $surface; border: solid $panel; padding: 1 2; }
    #upd-body { height: auto; margin: 1 0; color: $text; }
    #upd-list { height: auto; max-height: 4; border: none; background: $background; }
    #upd-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, summary: str, *, can_install: bool):
        super().__init__()
        self.text = plain(summary)
        self.can_install = can_install

    def compose(self):
        with Vertical(id="upd-panel"):
            yield Label("AnY CLI 更新", classes="heading")
            yield Static(self.text, id="upd-body", markup=False)
            opts = []
            if self.can_install:
                opts.append(Option("立即下载并安装新版 CLI（不影响桌面端）", id="install"))
            opts.append(Option("稍后再说", id="later"))
            yield OptionList(*opts, id="upd-list", compact=True)
            yield Static("↑↓ 选择    Enter 确认    Esc 关闭", id="upd-hint")

    def on_mount(self):
        ol = self.query_one("#upd-list", OptionList)
        ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#upd-list")
    def choose(self, event):
        self.dismiss(event.option_id == "install")

    def action_cancel(self):
        self.dismiss(False)
