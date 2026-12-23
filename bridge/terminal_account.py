"""Cloud account controls for the interactive terminal."""

import asyncio
from contextlib import suppress

from datetime import datetime

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from .terminal_input import plain
from .cli import CliError, target_label
from .cli_account import ERRORS, account_display_label, available_providers, cloud, device_instructions


async def account_request(local_client, action, /, **data):
    return await asyncio.to_thread(cloud, local_client, action, **data)


async def account_state(client):
    if getattr(client, "base", ""):
        return "remote", {}
    caps = dict(await account_request(client, "capabilities") or {})
    if not caps.get("enabled"):
        return "unavailable", caps
    if caps.get("signed_in"):
        session = await account_request(client, "session")
        if session.get("account"):
            label = account_display_label(session)
            if label:
                caps["_account_label"] = label
            return "signed_in", caps
    return "signed_out", caps


ACCOUNT_LABELS = {
    "remote": "远程主机 · 设备",
    "loading": "AnY 账号 · 检查中",
    "unavailable": "AnY 账号 · 暂不可用",
    "signed_in": "AnY 账号 · 已登录",
    "signed_out": "AnY 账号 · 未登录",
}


def account_label(state: str, caps=None) -> str:
    if state == "signed_in" and isinstance(caps, dict):
        label = str(caps.get("_account_label") or "").strip()
        if label:
            return f"AnY 账号 · {label}"
    return ACCOUNT_LABELS.get(state, ACCOUNT_LABELS["unavailable"])


class DeviceVerificationScreen(ModalScreen):
    BINDINGS = [("escape", "cancel", "取消")]
    DEFAULT_CSS = """
    DeviceVerificationScreen { align: center middle; }
    DeviceVerificationScreen > Vertical {
        width: 56; max-width: 94%; height: auto; padding: 1 2;
        background: $any-modal-bg; border: $any-border $any-border-color;
    }
    DeviceVerificationScreen Horizontal { height: auto; }
    """

    def compose(self):
        with Vertical():
            yield Static("验证码已发送到账号邮箱。")
            yield Input(placeholder="邮箱验证码", password=True, max_length=10, id="revoke-code")
            with Horizontal():
                yield Button("验证并下线", id="revoke-confirm", variant="error")
                yield Button("取消", id="revoke-cancel")

    def on_mount(self):
        self.query_one("#revoke-code", Input).focus()

    @on(Input.Submitted, "#revoke-code")
    @on(Button.Pressed, "#revoke-confirm")
    def confirm(self):
        code = self.query_one("#revoke-code", Input).value.strip()
        if code:
            self.dismiss(code)

    @on(Button.Pressed, "#revoke-cancel")
    def action_cancel(self):
        self.dismiss(None)


class AccountScreen(ModalScreen):
    BINDINGS = [("escape", "close", "返回"), ("left", "previous_group"), ("right", "next_group")]
    DEFAULT_CSS = """
    AccountScreen { align: center middle; }
    #account-dialog { width: 70; max-width: 96%; height: auto; max-height: 96%;
                      border: $any-border $any-border-color; background: $any-modal-bg; padding: 1 2; }
    #account-heading { text-style: bold; color: $text; }
    #account-host, #account-help, #account-device-list { color: $text-muted; height: auto; }
    #account-tabs, #account-actions { height: auto; margin-top: 1; }
    #account-dialog Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1; }
    #account-tabs Button { background: $any-tab-bg; color: $any-tab-fg; border: none; }
    #account-tabs Button.active, #account-tabs Button:focus {
        background: $any-tab-active-bg; color: $any-tab-active-fg; text-style: $any-tab-active-style;
    }
    #account-provider { height: auto; max-height: 5; border: none; padding: 0; background: $any-list-bg; }
    #account-feedback { height: auto; color: $warning; }
    #account-device-list { margin: 1 0; }
    #account-revoke-list, #account-revoke-list:focus,
    #account-overview-actions, #account-overview-actions:focus,
    #account-sharing-list, #account-sharing-list:focus { border: none; background: $any-modal-bg;
                      height: auto; max-height: 10; padding: 0; scrollbar-size-vertical: 1; }
    #account-revoke-list > .option-list--option-highlighted,
    #account-overview-actions > .option-list--option-highlighted,
    #account-sharing-list > .option-list--option-highlighted {
        color: $any-select-fg; background: $any-select-bg; text-style: $any-select-style;
    }
    #account-help { margin-top: 1; }
    """

    def __init__(self, client, on_account_changed, *, logout=False):
        super().__init__()
        self.client = client
        self.on_account_changed = on_account_changed
        self.logout_requested = logout
        self.account_status = "loading"
        self.caps = {}
        self.busy = False
        self.cancelled = False
        self.pending_email = ""
        self.provider = ""
        self.group = "overview"
        self.targets: list[tuple[str, str, str, bool]] = []
        self.ws_policy: dict[str, object] = {}

    def compose(self):
        pal = getattr(self.app, "palette", None)
        danger_style = f"bold {pal.red}" if pal is not None else "bold red"
        with VerticalScroll(id="account-dialog"):
            yield Static(ACCOUNT_LABELS["loading"], id="account-heading", markup=False)
            yield Static(target_label(self.client), id="account-host", markup=False)
            with Horizontal(id="account-tabs"):
                yield Button("账号", id="account-overview", compact=True)
                yield Button("本机访问", id="account-devices", compact=True)
                yield Button("账号登录设备", id="account-cloud", compact=True)
                yield Button("跨设备共享", id="account-sharing", compact=True)
            yield OptionList(id="account-provider", compact=True)
            yield OptionList(
                Option(Text.assemble(("  本机访问设备", "bold"), "    查看与管理可访问这台主机的设备"), id="go:host"),
                Option(Text.assemble(("  账号登录设备", "bold"), "    查看或下线其他已登录设备"), id="go:cloud"),
                Option(Text.assemble(("  跨设备共享", "bold"), "      控制同账号跨设备查看与发言"), id="go:sharing"),
                Option(Text.assemble(("  完整设备中心", "bold"), "    配对添加、审批与执行设备 (/device)"), id="open:device"),
                Option(Text.assemble(("  退出 AnY 账号", danger_style), "   退出当前后台的云账号登录"), id="action:logout"),
                id="account-overview-actions",
                compact=True,
            )
            yield Input(placeholder="邮箱", id="account-email")
            yield Input(placeholder="邮箱验证码", password=False, id="account-code")
            yield Static("", id="account-feedback", markup=False)
            yield Static("", id="account-device-list", markup=False)
            yield OptionList(id="account-revoke-list", compact=True)
            yield OptionList(id="account-sharing-list", compact=True)
            with Horizontal(id="account-actions"):
                yield Button("登录", id="account-login", variant="primary", compact=True)
                yield Button("退出账号", id="account-logout", compact=True)
                yield Button("关闭", id="account-close", compact=True)
            yield Static("", id="account-help", markup=False)

    def on_mount(self):
        self.query_one("#account-revoke-list").display = False
        self.query_one("#account-overview-actions").display = False
        self.query_one("#account-sharing-list").display = False
        self.update_controls()
        self.load_account()

    def action_previous_group(self):
        self.change_group(-1)

    def action_next_group(self):
        self.change_group(1)

    def change_group(self, direction):
        if isinstance(self.focused, Input) or self.pending_email:
            return
        groups = ["overview", "host"] + (["cloud", "sharing"] if self.account_status == "signed_in" else [])
        if self.group not in groups:
            self.group = groups[0]
        self.select_group(groups[(groups.index(self.group) + direction) % len(groups)])

    @on(Button.Pressed, "#account-overview, #account-devices, #account-cloud, #account-sharing")
    def choose_group(self, event):
        self.select_group({"account-overview": "overview", "account-devices": "host",
                           "account-cloud": "cloud", "account-sharing": "sharing"}[event.button.id])

    def select_group(self, group):
        if self.busy or self.pending_email or self.account_status == "loading":
            return
        self.group = group
        self.feedback("")
        self.query_one("#account-revoke-list").display = False
        self.query_one("#account-sharing-list").display = False
        self.query_one("#account-device-list", Static).update(
            "正在读取跨设备共享策略…" if group == "sharing" else "正在读取设备…" if group != "overview" else ""
        )
        self.update_controls()
        if group == "overview":
            if self.account_status == "signed_in" and not self.logout_requested:
                actions = self.query_one("#account-overview-actions", OptionList)
                actions.highlighted = 0
                actions.focus()
            else:
                self.query_one("#account-tabs .active").focus()
        elif group == "sharing":
            self.show_sharing()
        else:
            self.query_one("#account-tabs .active").focus()
            self.show_devices()

    def feedback(self, message):
        self.query_one("#account-feedback", Static).update(message)

    def update_controls(self):
        email = self.provider == "email"
        overview = self.group == "overview"
        for tab, key in (("overview", "overview"), ("devices", "host"), ("cloud", "cloud"), ("sharing", "sharing")):
            button = self.query_one("#account-" + tab, Button)
            button.display = key not in ("cloud", "sharing") or self.account_status == "signed_in"
            button.disabled = self.busy or bool(self.pending_email) or self.account_status == "loading"
            button.set_class(self.group == key, "active")
        self.query_one("#account-device-list").display = not overview
        self.query_one("#account-help", Static).update(
            "↑↓ 选择登录方式    Enter 确认    Tab 切换控件    Esc 关闭" if overview and self.account_status != "signed_in"
            else "← → 切分页    ↑↓ 选操作    Enter 执行    Esc 关闭" if overview
            else "← → 切分页    ↑↓ 选策略项    Enter 切换/保存    Esc 关闭" if self.group == "sharing"
            else "← → 切分页    ↑↓ 选设备    Enter 管理/下线    Esc 关闭")
        show_login = overview and self.account_status == "signed_out" and bool(available_providers(self.caps))
        show_overview_actions = overview and self.account_status == "signed_in" and not self.logout_requested
        self.query_one("#account-heading", Static).update(account_label(self.account_status, self.caps))
        self.query_one("#account-overview-actions").display = show_overview_actions
        self.query_one("#account-overview-actions").disabled = self.busy
        if self.group != "sharing":
            self.query_one("#account-sharing-list").display = False
        for widget in self.query("#account-provider, #account-login"):
            widget.display = show_login
            widget.disabled = self.busy or bool(self.pending_email)
        self.query_one("#account-email", Input).display = show_login and email
        self.query_one("#account-code", Input).display = show_login and email and bool(self.pending_email)
        self.query_one("#account-email", Input).disabled = self.busy or bool(self.pending_email)
        self.query_one("#account-code", Input).disabled = self.busy
        login = self.query_one("#account-login", Button)
        login.display = show_login and email
        login.disabled = self.busy
        login.label = "验证并登录" if self.pending_email else "发送验证码" if email else "登录"
        logout = self.query_one("#account-logout", Button)
        logout.display = overview and self.account_status == "signed_in"
        logout.disabled = self.busy

    @work(exclusive=True, group="account-devices")
    async def show_devices(self):
        group = self.group
        choices = self.query_one("#account-revoke-list", OptionList)
        choices.display = False
        choices.clear_options()
        self.targets = []
        panel = self.query_one("#account-device-list", Static)
        try:
            host = group == "host"
            result = (await asyncio.to_thread(self.client.call, "/api/devices") if host
                      else await account_request(self.client, "devices"))
            if group != self.group or self.cancelled:
                return
            if result.get("error"):
                raise CliError(ERRORS["signed_out"])
            rows = result.get("devices", [])
            pending = len(result.get("pending_requests", []))
            summary = (f"访问此主机 · {len(rows)} 台设备" if host else
                       f"已登录 · {len(rows)} 台设备    下线不会撤销主机授权")
            if host and pending:
                summary += f"\n待审批 {pending} 项 · 选中下方「待审批请求」按 Enter 直接处理"
            panel.update(summary if rows or (host and pending) else summary + "\n\n暂无设备")
            for row in rows:
                current = bool(row.get("current"))
                name = plain(row.get("label" if host else "name") or "未命名设备")
                device_id = row["id"]
                state = "当前设备" if current else "已登录"
                detail = name + "\n" + plain(device_id)
                if host:
                    state = "已过期" if row.get("expired") else "在线" if row.get("online") else "离线"
                    if current:
                        state += " · 当前设备"
                    expiry = row.get("expires_at")
                    try:
                        until = datetime.fromtimestamp(expiry).strftime("%Y-%m-%d %H:%M") if expiry else "永久"
                    except (ValueError, TypeError, OSError, OverflowError):
                        until = "期限未知"
                    detail += f"\n有效期 · {until}"
                    state += " · " + until.split()[0]
                allowed = not current and (not host or bool(result.get("can_manage")))
                self.targets.append((group, device_id, detail, allowed))
                choices.add_option(Option(Text.assemble(("  " + name, "bold"), "    " + state)))
            if host and pending:
                self.targets.append(("pending", "", f"待审批设备登录请求（{pending} 项）", True))
                choices.add_option(Option(Text.assemble((f"  待审批设备登录请求（{pending} 项）", "bold yellow"), "    按 Enter 立即审批")))
            has_items = bool(self.targets)
            choices.display = has_items
            if has_items:
                choices.highlighted = 0
                choices.focus()
        except CliError as error:
            if group == self.group:
                panel.update(str(error))

    @on(OptionList.OptionSelected, "#account-overview-actions")
    def overview_action_selected(self, event):
        oid = str(event.option_id or "")
        if oid.startswith("go:"):
            self.select_group(oid[3:])
        elif oid == "open:device":
            from .terminal_device_center import DeviceCenterModal
            self.app.push_screen(DeviceCenterModal(self.client, initial_tab="host"))
        elif oid == "action:logout":
            self.submit_logout()

    @work(exclusive=True, group="account-sharing")
    async def show_sharing(self, preserve_id: str = ""):
        panel = self.query_one("#account-device-list", Static)
        slist = self.query_one("#account-sharing-list", OptionList)
        slist.display = False
        try:
            res = await asyncio.to_thread(self.client.call, "/api/workspace/policy")
            pol = res.get("policy") if isinstance(res, dict) and isinstance(res.get("policy"), dict) else res
            self.ws_policy = dict(pol) if isinstance(pol, dict) else {}
        except CliError as error:
            if self.group == "sharing":
                panel.update(str(error))
            return
        if self.group != "sharing" or self.cancelled:
            return
        mode = str(self.ws_policy.get("sharing_mode") or "local_only")
        allow_ai = bool(self.ws_policy.get("allow_ai"))
        allow_create = bool(self.ws_policy.get("allow_create"))
        raw_active = self.ws_policy.get("active_sessions")
        active_n = len(raw_active) if isinstance(raw_active, (list, tuple, set)) else (
            int(raw_active) if isinstance(raw_active, (int, float)) and not isinstance(raw_active, bool) else 0
        )
        panel.update(f"跨设备共享策略 · 活跃会话 {active_n} 个")
        opts = [
            Option(Text.assemble(("● " if mode == "local_only" else "○ ") + "仅本机（不共享）", "bold" if mode == "local_only" else ""), id="mode:local_only"),
            Option(Text.assemble(("● " if mode == "view_only" else "○ ") + "同账号只读查看历史", "bold" if mode == "view_only" else ""), id="mode:view_only"),
            Option(Text.assemble(("● " if mode == "view_post" else "○ ") + "同账号查看并发言", "bold" if mode == "view_post" else ""), id="mode:view_post"),
            Option(Text.assemble(("允许跨设备发言唤起 AI", "bold"), f"    {'✓ 开启' if allow_ai else '✗ 关闭'}"), id="toggle:allow_ai"),
            Option(Text.assemble(("允许跨设备新建会话", "bold"), f"      {'✓ 开启' if allow_create else '✗ 关闭'}"), id="toggle:allow_create"),
            Option(Text(f"✕ 立即断开所有跨设备访问（{active_n}）", style="bold red"), id="revoke"),
        ]
        slist.set_options(opts)
        slist.display = True
        idx = next((i for i, o in enumerate(opts) if o.id == preserve_id), 0)
        slist.highlighted = idx
        slist.focus()

    @on(OptionList.OptionSelected, "#account-sharing-list")
    def sharing_selected(self, event):
        oid = str(event.option_id or "")
        if not oid or self.busy:
            return
        if oid.startswith("mode:"):
            self._update_sharing({"sharing_mode": oid[5:]}, oid)
        elif oid == "toggle:allow_ai":
            self._update_sharing({"allow_ai": not bool(self.ws_policy.get("allow_ai"))}, oid)
        elif oid == "toggle:allow_create":
            self._update_sharing({"allow_create": not bool(self.ws_policy.get("allow_create"))}, oid)
        elif oid == "revoke":
            self._revoke_sharing()

    @work(group="account-sharing-op")
    async def _update_sharing(self, patch: dict[str, object], preserve_id: str):
        self.busy = True
        try:
            await asyncio.to_thread(self.client.call, "/api/workspace/policy", patch)
            self.feedback("已更新跨设备共享策略。")
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.busy = False
            if not self.cancelled and self.group == "sharing":
                self.show_sharing(preserve_id=preserve_id)

    @work(group="account-sharing-op")
    async def _revoke_sharing(self):
        self.busy = True
        try:
            res = await asyncio.to_thread(self.client.call, "/api/workspace/sessions/revoke", {})
            self.feedback(f"已断开所有活跃跨设备会话（共 {res.get('revoked', 0)} 个）。")
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.busy = False
            if not self.cancelled and self.group == "sharing":
                self.show_sharing()

    @on(OptionList.OptionSelected, "#account-revoke-list")
    def confirm_revoke(self, event):
        from .terminal import ConfirmModal
        if self.busy or event.option_index >= len(self.targets):
            return
        kind, device_id, name, allowed = self.targets[event.option_index]
        if kind == "pending":
            from .terminal_device_center import DeviceCenterModal
            def _after_pending(_res=None) -> None:
                self.show_devices()
            self.app.push_screen(DeviceCenterModal(self.client, initial_tab="pending"), _after_pending)
            return
        if not allowed:
            self.app.push_screen(ConfirmModal("设备详情", name + "\n\n此设备仅可查看。", confirm_label="知道了"))
            return
        title, effect = (("撤销主机访问", "该设备将断开与本主机的连接，云登录仍有效。")
                         if kind == "host" else ("下线云账号", "该设备需重新登录。主机访问权限另行管理。首次操作将发送邮箱验证码，10 分钟内可免重复验证。"))
        def confirmed(ok):
            if ok:
                self.revoke(kind, device_id)
        dialog = ConfirmModal(title, f"{target_label(self.client)}\n\n{name}\n\n{effect}",
                              confirm_label=title,
                              danger=True, default_cancel=True)
        self.app.push_screen(dialog, confirmed)

    @work(group="account-revoke")
    async def revoke(self, kind, device_id):
        if self.busy:
            return
        self.busy = True
        self.update_controls()
        try:
            if kind == "host":
                await asyncio.to_thread(self.client.call, "/api/devices/revoke", {"id": device_id})
                self.feedback("主机访问已撤销。")
            else:
                sent = await account_request(self.client, "revoke_prepare", id=device_id)
                if not sent.get("ok"):
                    raise CliError(ERRORS.get(sent.get("error"), "暂时无法发送验证邮件。"))
                if self.cancelled:
                    return
                code = ""
                if not sent.get("verified"):
                    code = await self.app.push_screen_wait(DeviceVerificationScreen())
                    if not code or self.cancelled:
                        return
                result = await account_request(self.client, "revoke", id=device_id, code=code)
                if result.get("error"):
                    raise CliError(ERRORS["signed_out"])
                # Also disconnect any active same-account cross-device workspace sessions on this host.
                with suppress(CliError):
                    await asyncio.to_thread(self.client.call, "/api/workspace/sessions/revoke", {"device_id": device_id})
                self.feedback("此设备的云账号已下线，同时已断开其在本机的跨设备会话（本机历史手工配对授权另行在 /device 管理）。")
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.finish_action()
            if not self.cancelled:
                self.show_devices()

    @on(OptionList.OptionSelected, "#account-provider")
    def provider_selected(self, event):
        if self.busy or self.pending_email:
            return
        self.provider = event.option.id
        self.update_controls()
        if self.provider == "email":
            self.query_one("#account-email", Input).focus()
        else:
            self.submit_login()

    @work
    async def load_account(self):
        try:
            self.account_status, self.caps = await account_state(self.client)
            providers = available_providers(self.caps)
            choices = self.query_one("#account-provider", OptionList)
            for key, label in providers.items():
                title = label if key == "email" else label + "  ·  在其他设备授权"
                choices.add_option(Option(title, id=key))
            self.update_controls()
            if self.account_status == "remote":
                self.select_group("host")
                self.feedback("远程主机 · 在本机运行 any --host local account status 管理云账号。")
            elif self.logout_requested and self.account_status == "signed_in":
                self.feedback("退出后，共用这个后台的桌面端和 CLI 都将退出账号。主机授权仍然有效。")
                self.query_one("#account-logout", Button).focus()
            elif self.account_status == "signed_in":
                actions = self.query_one("#account-overview-actions", OptionList)
                actions.highlighted = 0
                actions.focus()
            elif providers and self.account_status == "signed_out":
                choices.highlighted = 0
                choices.focus()
            elif self.account_status == "signed_out":
                self.feedback(ERRORS["channel_unavailable"])
        except CliError as error:
            self.account_status = "unavailable"
            self.feedback(str(error))
        self.update_controls()

    @on(Button.Pressed, "#account-close")
    def action_close(self):
        if self.busy:
            self.cancelled = True
            self.feedback("正在结束账号操作…")
        else:
            self.dismiss()

    @on(Button.Pressed, "#account-login")
    @on(Input.Submitted, "#account-code")
    @on(Input.Submitted, "#account-email")
    def submit_login(self):
        provider = self.provider
        if self.busy or not provider:
            return
        self.busy = True
        self.update_controls()
        self.login(provider)

    @on(Button.Pressed, "#account-logout")
    def submit_logout(self):
        if not self.busy:
            self.busy = True
            self.update_controls()
            self.logout()

    @work
    async def logout(self):
        try:
            await account_request(self.client, "logout")
            self.account_status = "signed_out"
            self.feedback("已退出 AnY 账号。")
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.finish_action()

    @work
    async def login(self, provider):
        try:
            consent = self.caps.get("consent_version")
            if provider == "email":
                result = await self.email_login(consent)
            else:
                result = await self.browser_login(provider, consent)
            if result is not None:
                if not result.get("signed_in"):
                    raise CliError("账号登录未完成，请重试。")
                self.account_status = "signed_in"
                with suppress(CliError):
                    self.account_status, self.caps = await account_state(self.client)
                self.pending_email = ""
                self.provider = ""
                self.query_one("#account-email", Input).clear()
                self.query_one("#account-code", Input).clear()
                self.feedback("已登录 AnY 账号。")
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.finish_action()

    def finish_action(self):
        self.busy = False
        if self.group == "overview" and self.account_status != "signed_in":
            self.query_one("#account-device-list", Static).update("")
            self.query_one("#account-revoke-list").display = False
        if self.cancelled:
            self.dismiss()
        else:
            self.update_controls()
            if self.pending_email:
                self.query_one("#account-code", Input).focus()
            self.on_account_changed()

    async def email_login(self, consent):
        if self.pending_email:
            code = self.query_one("#account-code", Input)
            value = code.value.strip()
            if not value:
                raise CliError("请输入邮箱验证码。")
            code.clear()
            return await account_request(
                self.client, "email_verify", client="cli", consent=consent, email=self.pending_email, code=value,
            )
        email = self.query_one("#account-email", Input).value.strip()
        if not email:
            raise CliError("请输入邮箱。")
        await account_request(self.client, "email_send", consent=consent, email=email)
        self.pending_email = email
        self.feedback("验证码已发送，请检查邮箱。")
        return None

    async def browser_login(self, provider, consent):
        start = await account_request(
            self.client, "oauth_start",
            provider="azure" if provider == "microsoft" else provider,
            consent=consent, client="cli", device_flow=True,
        )
        attempt = start.get("attempt")
        if not attempt:
            raise CliError("无法发起浏览器授权。")
        if not self.cancelled:
            self.feedback(device_instructions(start) + "  Esc 取消")
        clock = asyncio.get_running_loop().time
        deadline = clock() + 300
        try:
            while not self.cancelled and clock() < deadline:
                result = await account_request(self.client, "oauth_poll", attempt=attempt)
                if result.get("status") != "pending":
                    return result
                await asyncio.sleep(3)
            if not self.cancelled:
                raise CliError(ERRORS["oauth_expired"])
        finally:
            with suppress(CliError):
                await account_request(self.client, "oauth_cancel", attempt=attempt)
        return None
