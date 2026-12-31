"""Interactive global settings, network, workspace sharing, theme, and CLI update modals."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import replace
import re
from typing import Any

from rich.cells import cell_len
from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from . import app_settings
from .cli import CliError, target_label
from .i18n import get_lang_pref, save_lang_pref, tr
from .terminal_appearance import (
    ACCENT_SWATCHES,
    BG_MODES,
    BORDER_STYLES,
    BUTTON_STYLES,
    CODE_THEMES,
    COLOR_MODES,
    DENSITIES,
    ICON_PACKS,
    INPUT_STYLES,
    MESSAGE_STYLES,
    MOTION_MODES,
    PRESETS,
    PRESET_ORDER,
    SELECT_STYLES,
    AppearanceConfig,
    build_preview_panel,
    default_appearance,
    format_accent_label,
    format_option_label,
    sanitize_appearance,
)
from .terminal_input import plain

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _pad_cells(text: str, width: int) -> str:
    pad = width - cell_len(text)
    return text + (" " * pad if pad > 0 else "")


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
    ("custom_domain", "自建服务 / 自定义域名 (custom_domain)", "使用自行部署的反代域名或自建中继入口"),
    ("cloud_relay", "官方云中继 (cloud_relay)", "免配置加密通道，允许已授权设备通过互联网访问"),
]

_SHARING_MODES: list[tuple[str, str]] = [
    ("local_only", "仅本机（不共享给其他设备）"),
    ("view_only", "同账号只读查看历史"),
    ("view_post", "同账号查看并发言"),
]

_THEME_ITEMS: list[tuple[str, str, str]] = [
    (pid, PRESETS[pid].label, PRESETS[pid].desc) for pid in PRESET_ORDER
]

_APPEARANCE_CYCLE_FIELDS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("bg_mode", "背景模式", BG_MODES),
    ("border_style", "边框形状", BORDER_STYLES),
    ("input_style", "输入框风格", INPUT_STYLES),
    ("select_style", "选中高亮风格", SELECT_STYLES),
    ("button_style", "按钮风格", BUTTON_STYLES),
    ("icon_pack", "图标字符集", ICON_PACKS),
    ("message_style", "消息呈现风格", MESSAGE_STYLES),
    ("density", "界面留白密度", DENSITIES),
    ("color_mode", "色彩兼容模式", COLOR_MODES),
    ("motion", "动效风格", MOTION_MODES),
    ("code_theme", "代码高亮主题", CODE_THEMES),
]


_SETTING_LABEL_EN: dict[str, str] = {
    "response_language": "Default reply language",
    "default_room_mode": "Default new room mode",
    "non_git_work_policy": "Non-Git work policy",
    "invite_default_post": "Guest invite: allow post",
    "invite_default_trigger": "Guest invite: allow AI",
    "approval_timeout_seconds": "Approval timeout (sec)",
    "file_guard_auto_idle_minutes": "Auto file lock idle (min)",
    "file_claim_default_minutes": "Default file lock (min)",
    "file_claim_max_minutes": "Max file lock (min)",
    "invite_expiry_days": "Guest invite expiry (days)",
    "trash_retention_days": "Trash retention (0=forever)",
    "default_workdir": "Default working directory",
    "global_instructions": "Global collaboration notes",
}

_SETTING_HINT_EN: dict[str, str] = {
    "approval_timeout_seconds": "30–600 seconds",
    "file_guard_auto_idle_minutes": "5–240 minutes",
    "file_claim_default_minutes": "5–720 minutes",
    "file_claim_max_minutes": "30–720 minutes",
    "invite_expiry_days": "1–30 days",
    "trash_retention_days": "0–90 days, 0 keeps forever",
    "default_workdir": "Leave blank to use launch dir, or enter a full path",
    "global_instructions": "Shared preferences across all sessions; leave blank to clear",
}

_ENUM_EN: dict[str, str] = {
    "自动跟随对话": "Auto (match conversation)",
    "讨论模式": "Discuss mode",
    "干活模式": "Work mode",
    "提醒后继续": "Warn and continue",
    "禁止干活修改": "Block edits",
}

_APPEARANCE_FIELD_EN: dict[str, str] = {
    "bg_mode": "Background mode",
    "border_style": "Border shape",
    "input_style": "Input style",
    "select_style": "Selection highlight",
    "button_style": "Button style",
    "icon_pack": "Icon pack",
    "message_style": "Message style",
    "density": "Layout density",
    "color_mode": "Color mode",
    "motion": "Motion style",
    "code_theme": "Code highlight theme",
}


def _format_ui_lang_pref(pref: str) -> str:
    if pref == "en":
        return "English"
    if pref == "zh-CN":
        return "简体中文"
    return tr("自动跟随系统 (Auto)", "Auto (System)")


def _network_modes() -> list[tuple[str, str, str]]:
    return [
        ("local_only", tr("仅本机 (local_only)", "Local only (local_only)"), tr("仅 127.0.0.1", "127.0.0.1 only")),
        ("direct", tr("局域网 / 私有网络 (direct)", "LAN / Private (direct)"), tr("局域网或 Tailscale", "LAN or Tailscale")),
        ("custom_domain", tr("自建服务 / 自定义域名 (custom_domain)", "Self-hosted / Custom URL (custom_domain)"), tr("自行部署的反代或中继地址", "Your own reverse proxy or relay URL")),
        ("cloud_relay", tr("官方云中继 (cloud_relay)", "Official Cloud Relay (cloud_relay)"), tr("免配置互联网远程访问", "Zero-config internet access")),
    ]


def _sharing_modes() -> list[tuple[str, str]]:
    return [
        ("local_only", tr("仅本机", "Local only")),
        ("view_only", tr("仅查看历史", "View history only")),
        ("view_post", tr("查看并发言", "View & post")),
    ]


def _format_setting_value(key: str, val: Any, kind: str, meta: Any) -> str:
    if kind == "bool":
        return tr("✓ 开启", "✓ On") if bool(val) else tr("✗ 关闭", "✗ Off")
    if kind == "enum":
        mapping = dict(meta)
        zh = str(mapping.get(str(val), str(val)))
        return tr(zh, _ENUM_EN.get(zh, zh))
    if key == "trash_retention_days" and int(val or 0) == 0:
        return tr("0（永久保留）", "0 (keep forever)")
    text = str(val or "").strip()
    if not text:
        return tr("（未设置）", "(not set)")
    return text if len(text) <= 34 else text[:33] + "…"


class TextPromptModal(ModalScreen[str | None]):
    """Reusable single-line input prompt modal with Enter submit and Esc cancel."""

    BINDINGS = [("escape", "cancel", "取消")]
    DEFAULT_CSS = """
    TextPromptModal { align: center middle; }
    #tp-panel { width: 68; max-width: 94%; height: auto;
                background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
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
        confirm_label: str | None = None,
    ):
        super().__init__()
        self.title_text = title
        self.subtitle_text = subtitle
        self.initial_value = initial
        self.placeholder_text = placeholder
        self.allow_empty = allow_empty
        self.confirm_label = confirm_label if confirm_label is not None else tr("保存", "Save")

    def compose(self):
        with Vertical(id="tp-panel"):
            yield Label(plain(self.title_text), classes="heading")
            if self.subtitle_text:
                yield Static(plain(self.subtitle_text), id="tp-subtitle", markup=False)
            yield Input(self.initial_value, placeholder=self.placeholder_text, id="tp-input")
            with Horizontal(id="tp-actions"):
                yield Button(self.confirm_label, id="tp-ok", variant="primary", compact=True)
                yield Button(tr("取消", "Cancel"), id="tp-cancel", compact=True)
            yield Static("", id="tp-hint")

    def on_mount(self):
        inp = self.query_one("#tp-input", Input)
        inp.focus()
        inp.cursor_position = len(inp.value)

    @on(Input.Submitted, "#tp-input")
    @on(Button.Pressed, "#tp-ok")
    def submit(self):
        val = self.query_one("#tp-input", Input).value.strip()
        if not val and not self.allow_empty:
            self.notify(tr("请输入内容", "Please enter a value"), severity="warning")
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
        "theme": "外观与主题",
    }
    _TAB_LABELS_EN = {
        "app": "General",
        "network": "Network",
        "workspace": "Sharing",
        "theme": "Appearance",
    }
    DEFAULT_CSS = """
    SettingsCenterModal { align: center middle; }
    #sc-box { width: 88; max-width: 96%; height: 92%; max-height: 96%;
              border: $any-border $any-border-color; background: $any-modal-bg; padding: 0 2; }
    #sc-tabs { height: auto; margin: 1 0 0 0; overflow-x: auto; }
    #sc-tabs Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1;
                      background: $any-tab-bg; color: $any-tab-fg; border: none; }
    #sc-tabs Button.active { background: $any-tab-active-bg; color: $any-tab-active-fg; text-style: $any-tab-active-style; }
    #sc-summary { height: auto; color: $text-muted; margin: 0; }
    #sc-preview { display: none; height: auto; margin: 0; background: $any-modal-bg; }
    #sc-list { height: 1fr; border: none; background: $any-modal-bg; }
    #sc-status { height: auto; color: $warning; margin: 0; }
    #sc-hint { height: auto; color: $text-muted; margin-top: 0; }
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

    def _tab_label(self, tab_id: str) -> str:
        return tr(self.TAB_LABELS[tab_id], self._TAB_LABELS_EN[tab_id])

    def _refresh_locale_chrome(self):
        if not self.is_attached:
            return
        with suppress(Exception):
            self.query_one("#sc-heading", Label).update(
                tr(f"设置中心 · {plain(target_label(self.client))}", f"Settings · {plain(target_label(self.client))}")
            )
            for tab_id in self.TABS:
                self.query_one(f"#sc-tab-{tab_id}", Button).label = self._tab_label(tab_id)
            self.query_one("#sc-hint", Static).update(
                tr("← → 切分类", "← → Tabs")
            )

    def compose(self):
        with Vertical(id="sc-box"):
            yield Label(tr(f"设置中心 · {plain(target_label(self.client))}", f"Settings · {plain(target_label(self.client))}"), id="sc-heading", classes="heading")
            with Horizontal(id="sc-tabs"):
                for tab_id in self.TABS:
                    yield Button(self._tab_label(tab_id), id=f"sc-tab-{tab_id}", compact=True)
            yield Static(tr("正在加载设置…", "Loading settings…"), id="sc-summary", markup=False)
            yield Static("", id="sc-preview")
            yield OptionList(id="sc-list", compact=True)
            yield Static("", id="sc-status", markup=False)
            yield Static(tr("← → 切分类", "← → Tabs"), id="sc-hint")

    def on_mount(self):
        self._sync_tab_buttons()
        self.query_one("#sc-list", OptionList).focus()
        if self.tab == "theme":
            self._tab_loaded.add("theme")
            self._render_current_tab()
        else:
            self.reload_tab()

    def _sync_tab_buttons(self):
        for tab_id in self.TABS:
            self.query_one(f"#sc-tab-{tab_id}", Button).set_class(self.tab == tab_id, "active")

    def _set_status(self, msg: str):
        if self.is_attached:
            with suppress(Exception):
                self.query_one("#sc-status", Static).update(plain(msg))

    def _set_summary(self, msg: str):
        self._last_summary = plain(msg)
        if self.is_attached:
            with suppress(Exception):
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
        except Exception as error:
            if self.tab == tab:
                self._set_status(str(error))
        if not self.is_attached or self.tab != tab:
            return
        self._tab_loaded.add(tab)
        self._render_current_tab(preserve_id=preserve_id)

    def _render_current_tab(self, *, preserve_id: str = ""):
        ol = self.query_one("#sc-list", OptionList)
        options: list[Option] = []

        if self.tab == "app":
            self._set_summary(tr("本机应用设置", "Local app settings"))
            for idx, (key, label, kind, meta) in enumerate(APP_SETTING_ITEMS):
                loc_label = tr(label, _SETTING_LABEL_EN.get(key, label))
                val_str = _format_setting_value(key, self.app_cfg.get(key), kind, meta)
                options.append(Option(
                    Text.assemble((_pad_cells(loc_label, 30), "bold"), f"  {val_str}"),
                    id=f"app:{key}",
                ))
                if idx == 0:
                    ui_lang_label = tr("界面语言 (Language)", "UI Language")
                    options.append(Option(
                        Text.assemble((_pad_cells(ui_lang_label, 30), "bold"), f"  {_format_ui_lang_pref(get_lang_pref())}"),
                        id="app:__ui_lang__",
                    ))
            options.append(Option(Text(tr("↺ 恢复全部默认设置", "↺ Reset all defaults"), style="bold yellow"), id="app:__reset__"))

        elif self.tab == "network":
            mode = str(self.net_cfg.get("mode") or "direct")
            is_official = bool(self.net_cfg.get("is_official_relay") or mode == "cloud_relay")
            lines = [
                tr(f"网络模式：{mode}", f"Network mode: {mode}"),
            ]
            relay = self.net_cfg.get("cloud_relay")
            if is_official:
                r_raw = str((relay or {}).get("state") or "disabled") if isinstance(relay, dict) else "disabled"
                relay_state = {
                    "connected": tr("已连接", "Connected"),
                    "connecting": tr("正在连接", "Connecting"),
                    "reconnecting": tr("正在恢复连接", "Reconnecting"),
                    "signed_out": tr("需要登录", "Sign in required"),
                    "disabled": tr("未启用", "Disabled"),
                    "unreachable": tr("暂时无法连接", "Unable to connect"),
                    "unavailable": tr("服务暂不可用", "Service unavailable"),
                }.get(r_raw, tr("暂时无法连接", "Unable to connect"))
                lines.append(tr(f"官方云中继：{relay_state}", f"Official Cloud Relay: {relay_state}"))
                if isinstance(relay, dict) and relay.get("public_error_message") and r_raw != "connected":
                    lines.append(tr(f"说明：{relay['public_error_message']}", f"Details: {relay['public_error_message']}"))
                if isinstance(relay, dict) and relay.get("public_error_code") and r_raw not in ("connected", "disabled"):
                    lines.append(tr(f"错误编号：{relay['public_error_code']}", f"Error code: {relay['public_error_code']}"))
            else:
                lines.append(tr(
                    f"自建 / 局域网入口：{self.net_cfg.get('preferred_public_base') or '（仅本机）'}",
                    f"Self-hosted / LAN endpoint: {self.net_cfg.get('preferred_public_base') or '(local only)'}",
                ))
                if self.net_cfg.get("custom_base_url"):
                    lines.append(tr(f"自定义域名：{self.net_cfg['custom_base_url']}", f"Custom domain: {self.net_cfg['custom_base_url']}"))
                if self.net_cfg.get("lan_url"):
                    lines.append(tr(f"局域网：{self.net_cfg['lan_url']}", f"LAN: {self.net_cfg['lan_url']}"))
                if self.net_cfg.get("tailscale_serve_url"):
                    lines.append(f"Tailscale Serve: {self.net_cfg['tailscale_serve_url']}")
                elif self.net_cfg.get("tailscale_url"):
                    lines.append(f"Tailscale: {self.net_cfg['tailscale_url']}")
            self._set_summary("\n".join(lines))
            for m_id, m_label, m_desc in _network_modes():
                mark = "● " if m_id == mode else "○ "
                options.append(Option(
                    Text.assemble((mark + m_label, "bold" if m_id == mode else ""), f"  ·  {m_desc}"),
                    id=f"net:{m_id}",
                ))

        elif self.tab == "workspace":
            mode = str(self.ws_cfg.get("sharing_mode") or "local_only")
            s_modes = _sharing_modes()
            mode_label = dict(s_modes).get(mode, mode)
            allow_ai = bool(self.ws_cfg.get("allow_ai"))
            allow_create = bool(self.ws_cfg.get("allow_create"))
            raw_active = self.ws_cfg.get("active_sessions")
            active_n = len(raw_active) if isinstance(raw_active, (list, tuple, set)) else (
                int(raw_active) if isinstance(raw_active, (int, float)) and not isinstance(raw_active, bool) else 0
            )
            yes_no = (tr("是", "Yes"), tr("否", "No"))
            self._set_summary(tr(
                f"共享模式：{mode_label} ({mode})\n"
                f"活跃跨设备会话：{active_n} 个 · 允许唤起 AI：{yes_no[0] if allow_ai else yes_no[1]} · 允许新建会话：{yes_no[0] if allow_create else yes_no[1]}",
                f"Sharing mode: {mode_label} ({mode})\n"
                f"Active sessions: {active_n} · Allow AI: {yes_no[0] if allow_ai else yes_no[1]} · Allow new rooms: {yes_no[0] if allow_create else yes_no[1]}",
            ))
            for m_id, m_label in s_modes:
                mark = "● " if m_id == mode else "○ "
                options.append(Option(
                    Text.assemble((mark + m_label, "bold" if m_id == mode else ""), f"  ({m_id})"),
                    id=f"ws:mode:{m_id}",
                ))
            on_l, off_l = tr("✓ 开启", "✓ On"), tr("✗ 关闭", "✗ Off")
            options.append(Option(
                Text.assemble((tr("允许跨设备发言唤起 AI", "Allow cross-device posts to wake AI"), "bold"), f"    {on_l if allow_ai else off_l}"),
                id="ws:toggle:allow_ai",
            ))
            options.append(Option(
                Text.assemble((tr("允许跨设备新建会话", "Allow cross-device room creation"), "bold"), f"      {on_l if allow_create else off_l}"),
                id="ws:toggle:allow_create",
            ))
            options.append(Option(
                Text(tr(f"✕ 立即断开所有活跃跨设备会话（当前 {active_n} 个）", f"✕ Disconnect all active cross-device sessions ({active_n})"), style="bold red"),
                id="ws:revoke",
            ))

        preview = self.query_one("#sc-preview", Static)
        preview.display = (self.tab == "theme")
        if self.tab == "theme":
            cfg = self._current_appearance()
            preview.update(build_preview_panel(cfg))
            cur = str(getattr(self.app, "theme", cfg.preset) or cfg.preset)
            self._set_summary(tr(
                f"当前主题：{PRESETS.get(cur, PRESETS['any']).label}",
                f"Theme: {PRESETS.get(cur, PRESETS['any']).label}",
            ))
            for pid in PRESET_ORDER:
                spec = PRESETS[pid]
                mark = "● " if pid == cur else "○ "
                options.append(Option(
                    Text.assemble((mark + spec.label, "bold" if pid == cur else ""), f"  ·  {spec.desc}"),
                    id=f"theme:{pid}",
                ))
            options.append(Option(Text(tr("── 细节外观定制 ──", "── Fine-tuned Appearance ──"), style="dim"), disabled=True))
            options.append(Option(
                Text.assemble((_pad_cells(tr("主强调色", "Accent color"), 20), "bold"), f"  {format_accent_label(cfg.accent)}"),
                id="appearance:accent",
            ))
            options.append(Option(
                Text.assemble((_pad_cells(tr("自定义强调色", "Custom accent"), 20), "bold"), tr("  输入 #RRGGBB 十六进制色", "  Enter #RRGGBB hex color")),
                id="appearance:accent_custom",
            ))
            for field_name, label, choices in _APPEARANCE_CYCLE_FIELDS:
                val = str(getattr(cfg, field_name))
                loc_field = tr(label, _APPEARANCE_FIELD_EN.get(field_name, label))
                options.append(Option(
                    Text.assemble((_pad_cells(loc_field, 20), "bold"), f"  {format_option_label(choices, val)}"),
                    id=f"appearance:{field_name}",
                ))
            options.append(Option(
                Text.assemble((_pad_cells(tr("启动动画", "Startup splash"), 20), "bold"), f"  {tr('✓ 开启', '✓ On') if cfg.splash else tr('✗ 关闭', '✗ Off')}"),
                id="appearance:splash",
            ))
            options.append(Option(Text(tr("↺ 恢复默认外观", "↺ Reset appearance"), style="bold yellow"), id="appearance:__reset__"))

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
        if oid == "app:__ui_lang__":
            cycle = ("auto", "en", "zh-CN")
            cur_pref = get_lang_pref()
            nxt_pref = cycle[(cycle.index(cur_pref) + 1) % len(cycle)] if cur_pref in cycle else "auto"
            save_lang_pref(nxt_pref)
            self._refresh_locale_chrome()
            refresh_fn = getattr(self.app, "refresh_locale", None)
            if callable(refresh_fn):
                refresh_fn()
            self._set_status(tr(
                f"界面语言已切换：{_format_ui_lang_pref(nxt_pref)}",
                f"UI language switched to: {_format_ui_lang_pref(nxt_pref)}",
            ))
            self._render_current_tab(preserve_id=oid)
            return

        if oid == "app:__reset__":
            from .terminal_modals import ConfirmModal

            def do_reset(ok):
                if ok:
                    self._reset_app_settings()
                else:
                    self.query_one("#sc-list", OptionList).focus()

            self.app.push_screen(
                ConfirmModal(
                    tr("恢复默认设置", "Reset default settings"),
                    tr("将所有本机应用设置恢复为默认值，确认继续？", "Reset all local app settings to defaults?"),
                    confirm_label=tr("确认恢复", "Reset"),
                    danger=True,
                    default_cancel=True,
                ),
                do_reset,
            )
            return

        if oid.startswith("app:"):
            key = oid[4:]
            spec = next((item for item in APP_SETTING_ITEMS if item[0] == key), None)
            if not spec:
                return
            _, label, kind, meta = spec
            loc_label = tr(label, _SETTING_LABEL_EN.get(key, label))
            loc_meta = tr(str(meta or ""), _SETTING_HINT_EN.get(key, str(meta or ""))) if not isinstance(meta, list) else meta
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
                            self._set_status(tr(f"「{loc_label}」需要填写整数（{loc_meta}）", f'"{loc_label}" requires an integer ({loc_meta})'))
                            self.query_one("#sc-list", OptionList).focus()
                            return
                        self._save_app_setting(key, parsed, oid)
                    else:
                        self._save_app_setting(key, val, oid)

                self.app.push_screen(
                    TextPromptModal(
                        tr(f"修改 {loc_label}", f"Edit {loc_label}"),
                        subtitle=str(loc_meta or ""),
                        initial="" if cur is None else str(cur),
                        allow_empty=(kind == "text"),
                    ),
                    on_value,
                )
            return

        if oid.startswith("net:"):
            mode = oid[4:]
            if mode == "custom_domain":
                def on_custom_url(val: str | None):
                    if val is None:
                        self.query_one("#sc-list", OptionList).focus()
                        return
                    self._save_network_mode("custom_domain", oid, custom_url=val.strip())

                self.app.push_screen(
                    TextPromptModal(
                        tr("配置自建服务 / 自定义域名", "Configure Self-Hosted / Custom URL"),
                        subtitle=tr(
                            "输入你自行部署的完整 https:// 或 http:// 地址（如 https://any.example.com）",
                            "Enter your self-hosted https:// or http:// base URL (e.g. https://any.example.com)",
                        ),
                        initial=str(self.net_cfg.get("custom_base_url") or ""),
                        placeholder="https://any.example.com",
                        allow_empty=False,
                    ),
                    on_custom_url,
                )
                return
            if mode == str(self.net_cfg.get("mode") or ""):
                self._set_status(tr(f"当前已是 {mode} 模式。", f"Already in {mode} mode."))
                return
            from .terminal_modals import ConfirmModal

            def confirm_net(ok):
                if ok:
                    self._save_network_mode(mode, oid)
                else:
                    self.query_one("#sc-list", OptionList).focus()

            self.app.push_screen(
                ConfirmModal(
                    tr("切换网络访问模式", "Switch network mode"),
                    f"{target_label(self.client)} → {mode}",
                    confirm_label=tr("确认切换", "Switch"),
                    default_cancel=True,
                ),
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
                ConfirmModal(
                    tr("断开跨设备访问", "Disconnect cross-device access"),
                    tr("立即断开所有活跃的同账号跨设备会话？", "Disconnect all active same-account cross-device sessions now?"),
                    confirm_label=tr("确认断开", "Disconnect"),
                    danger=True,
                    default_cancel=True,
                ),
                confirm_revoke,
            )
            return

        if oid.startswith("theme:"):
            theme_id = oid[len("theme:"):]
            cfg = replace(self._current_appearance(), preset=theme_id)
            self._apply_appearance_update(
                cfg,
                tr(f"已切换外观预设：{PRESETS.get(theme_id, PRESETS['any']).label}", f"Switched theme preset: {PRESETS.get(theme_id, PRESETS['any']).label}"),
                preserve_id=oid,
            )
            return

        if oid == "appearance:__reset__":
            self._apply_appearance_update(default_appearance(), tr("已恢复默认外观配置。", "Appearance reset to defaults."), preserve_id=oid)
            return

        if oid == "appearance:splash":
            cfg = self._current_appearance()
            nxt_cfg = replace(cfg, splash=not cfg.splash)
            self._apply_appearance_update(
                nxt_cfg,
                tr(f"启动动画：{'开启' if nxt_cfg.splash else '关闭'}", f"Startup splash: {'On' if nxt_cfg.splash else 'Off'}"),
                preserve_id=oid,
            )
            return

        if oid == "appearance:accent":
            cfg = self._current_appearance()
            swatch_keys = [k for k, _, _ in ACCENT_SWATCHES]
            nxt = swatch_keys[(swatch_keys.index(cfg.accent) + 1) % len(swatch_keys)] if cfg.accent in swatch_keys else swatch_keys[1]
            nxt_cfg = replace(cfg, accent=nxt)
            self._apply_appearance_update(
                nxt_cfg,
                tr(f"主强调色：{format_accent_label(nxt)}", f"Accent color: {format_accent_label(nxt)}"),
                preserve_id=oid,
            )
            return

        if oid == "appearance:accent_custom":
            cfg = self._current_appearance()

            def on_hex(val: str | None):
                if val is None:
                    self.query_one("#sc-list", OptionList).focus()
                    return
                cleaned = val.strip().lower()
                if not cleaned:
                    self._apply_appearance_update(
                        replace(cfg, accent="auto"),
                        tr("主强调色已恢复跟随主题。", "Accent color reset to follow theme."),
                        preserve_id="appearance:accent",
                    )
                    return
                if not cleaned.startswith("#") and len(cleaned) == 6:
                    cleaned = "#" + cleaned
                if not _HEX_COLOR_RE.match(cleaned):
                    self._set_status(tr("请输入 6 位十六进制颜色，例如 #ff9e6d 或留空恢复自动。", "Enter a 6-digit hex color like #ff9e6d, or leave blank for auto."))
                    self.query_one("#sc-list", OptionList).focus()
                    return
                self._apply_appearance_update(
                    replace(cfg, accent=cleaned),
                    tr(f"已设置自定义强调色：{cleaned}", f"Custom accent color set: {cleaned}"),
                    preserve_id="appearance:accent",
                )

            self.app.push_screen(
                TextPromptModal(
                    tr("自定义主强调色", "Custom accent color"),
                    subtitle=tr("输入 #RRGGBB（例如 #ff9e6d 蜜桃橙、#7cc6fe 晴空蓝），留空恢复跟随主题", "Enter #RRGGBB (e.g. #ff9e6d Peach, #7cc6fe Sky), leave blank for auto"),
                    initial=cfg.accent if cfg.accent.startswith("#") else "",
                    placeholder="#ff9e6d",
                    allow_empty=True,
                ),
                on_hex,
            )
            return

        if oid.startswith("appearance:"):
            field_name = oid[len("appearance:"):]
            field_spec = next((item for item in _APPEARANCE_CYCLE_FIELDS if item[0] == field_name), None)
            if not field_spec:
                return
            _, label, choices = field_spec
            loc_field = tr(label, _APPEARANCE_FIELD_EN.get(field_name, label))
            cfg = self._current_appearance()
            keys = [k for k, _ in choices]
            cur_val = str(getattr(cfg, field_name))
            nxt_val = keys[(keys.index(cur_val) + 1) % len(keys)] if cur_val in keys else keys[0]
            nxt_cfg = sanitize_appearance({**cfg.to_dict(), field_name: nxt_val})
            self._apply_appearance_update(
                nxt_cfg,
                tr(f"{loc_field}：{format_option_label(choices, nxt_val)}", f"{loc_field}: {format_option_label(choices, nxt_val)}"),
                preserve_id=oid,
            )

    def _current_appearance(self) -> AppearanceConfig:
        cfg = getattr(self.app, "appearance", None)
        return cfg if isinstance(cfg, AppearanceConfig) else default_appearance()

    def _apply_appearance_update(self, cfg: AppearanceConfig, status_msg: str, *, preserve_id: str = ""):
        apply_fn = getattr(self.app, "apply_appearance", None)
        if callable(apply_fn):
            apply_fn(cfg, persist=True)
        else:
            self.app.theme = cfg.preset
        self._set_status(status_msg)
        self._render_current_tab(preserve_id=preserve_id)

    @work(group="sc-save")
    async def _save_app_setting(self, key: str, value: Any, preserve_id: str):
        self.busy = True
        try:
            res = await asyncio.to_thread(self.client.call, "/api/settings/app", {key: value})
            if isinstance(res, dict) and isinstance(res.get("settings"), dict):
                self.app_cfg = {**app_settings.DEFAULTS, **res["settings"]}
            else:
                self.app_cfg[key] = value
            self._set_status(tr(f"已保存：{key}", f"Saved: {key}"))
            if self.is_attached and self.tab == "app":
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
            self._set_status(tr("已恢复全部默认设置。", "All default settings restored."))
            if self.is_attached and self.tab == "app":
                self._render_current_tab()
        except CliError as error:
            self._set_status(str(error))
        finally:
            self.busy = False

    @work(group="sc-save")
    async def _save_network_mode(self, mode: str, preserve_id: str, *, custom_url: str = ""):
        self.busy = True
        self._set_status(tr(f"正在切换网络模式为 {mode}…", f"Switching network mode to {mode}…"))
        try:
            body: dict[str, Any] = {"mode": mode}
            if mode == "custom_domain" and custom_url:
                body["custom_base_url"] = custom_url
            await asyncio.to_thread(self.client.call, "/api/settings/network", body)
            self._set_status(tr(f"已切换网络模式：{mode}", f"Network mode switched to: {mode}"))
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
            self._set_status(tr("已保存跨设备共享策略。", "Cross-device sharing policy saved."))
            if self.is_attached and self.tab == "workspace":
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
            self._set_status(tr(
                f"已断开所有活跃跨设备会话（共 {res.get('revoked', 0)} 个）。",
                f"Disconnected all active cross-device sessions ({res.get('revoked', 0)}).",
            ))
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
                 background: $any-modal-bg; border: $any-border $any-border-color; padding: 1 2; }
    #upd-body { height: auto; margin: 1 0; color: $text; }
    #upd-list { height: auto; max-height: 4; border: none; background: $any-list-bg; }
    #upd-hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, summary: str, *, can_install: bool):
        super().__init__()
        self.text = plain(summary)
        self.can_install = can_install

    def compose(self):
        with Vertical(id="upd-panel"):
            yield Label(tr("AnY CLI 更新", "AnY CLI Update"), classes="heading")
            yield Static(self.text, id="upd-body", markup=False)
            opts = []
            if self.can_install:
                opts.append(Option(tr("立即更新 CLI", "Update CLI now"), id="install"))
            opts.append(Option(tr("稍后再说", "Later"), id="later"))
            yield OptionList(*opts, id="upd-list", compact=True)
            yield Static("", id="upd-hint")

    def on_mount(self):
        ol = self.query_one("#upd-list", OptionList)
        ol.highlighted = 0
        ol.focus()

    @on(OptionList.OptionSelected, "#upd-list")
    def choose(self, event):
        self.dismiss(event.option_id == "install")

    def action_cancel(self):
        self.dismiss(False)
