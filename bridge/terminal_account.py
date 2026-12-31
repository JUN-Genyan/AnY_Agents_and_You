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
from .i18n import tr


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

_ACCOUNT_LABELS_EN = {
    "remote": "Remote host · Devices",
    "loading": "AnY Account · Checking",
    "unavailable": "AnY Account · Unavailable",
    "signed_in": "AnY Account · Signed in",
    "signed_out": "AnY Account · Signed out",
}


def account_label(state: str, caps=None) -> str:
    if state == "signed_in" and isinstance(caps, dict):
        label = str(caps.get("_account_label") or "").strip()
        if label:
            return tr(f"AnY 账号 · {label}", f"AnY Account · {label}")
    zh = ACCOUNT_LABELS.get(state, ACCOUNT_LABELS["unavailable"])
    en = _ACCOUNT_LABELS_EN.get(state, _ACCOUNT_LABELS_EN["unavailable"])
    return tr(zh, en)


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
            yield Static(tr("验证码已发送到账号邮箱。", "Verification code sent to your account email."))
            yield Input(placeholder=tr("邮箱验证码", "Email verification code"), password=True, max_length=10, id="revoke-code")
            with Horizontal():
                yield Button(tr("验证并下线", "Verify & sign out"), id="revoke-confirm", variant="error")
                yield Button(tr("取消", "Cancel"), id="revoke-cancel")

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
    #account-tabs, #account-actions { height: auto; margin-top: 1; overflow-x: auto; }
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
        self.login_cancelled = False
        self.oauth_expired_provider = ""
        self.pending_email = ""
        self.provider = ""
        self.group = "overview"
        self.targets: list[tuple[str, str, str, bool]] = []
        self.ws_policy: dict[str, object] = {}

    def compose(self):
        pal = getattr(self.app, "palette", None)
        danger_style = f"bold {pal.red}" if pal is not None else "bold red"
        with VerticalScroll(id="account-dialog"):
            yield Static(account_label("loading"), id="account-heading", markup=False)
            yield Static(target_label(self.client), id="account-host", markup=False)
            with Horizontal(id="account-tabs"):
                yield Button(tr("账号", "Account"), id="account-overview", compact=True)
                yield Button(tr("本机访问", "Host access"), id="account-devices", compact=True)
                yield Button(tr("账号登录设备", "Signed-in devices"), id="account-cloud", compact=True)
                yield Button(tr("跨设备共享", "Cross-device sharing"), id="account-sharing", compact=True)
            yield OptionList(id="account-provider", compact=True)
            yield OptionList(
                Option(Text(tr("  本机访问设备", "  Host access devices"), style="bold"), id="go:host"),
                Option(Text(tr("  账号登录设备", "  Signed-in devices"), style="bold"), id="go:cloud"),
                Option(Text(tr("  跨设备共享", "  Cross-device sharing"), style="bold"), id="go:sharing"),
                Option(Text(tr("  完整设备中心", "  Device Center"), style="bold"), id="open:device"),
                Option(Text(tr("  退出 AnY 账号", "  Sign out of AnY"), style=danger_style), id="action:logout"),
                id="account-overview-actions",
                compact=True,
            )
            yield Input(placeholder=tr("邮箱", "Email"), id="account-email")
            yield Input(placeholder=tr("邮箱验证码", "Email verification code"), password=False, id="account-code")
            yield Static("", id="account-feedback", markup=False)
            yield Static("", id="account-device-list", markup=False)
            yield OptionList(id="account-revoke-list", compact=True)
            yield OptionList(id="account-sharing-list", compact=True)
            with Horizontal(id="account-actions"):
                yield Button(tr("登录", "Sign in"), id="account-login", variant="primary", compact=True)
                yield Button(tr("重发验证码", "Resend code"), id="account-resend", compact=True)
                yield Button(tr("修改邮箱", "Edit email"), id="account-edit-email", compact=True)
                yield Button(tr("重新生成链接", "Regenerate link"), id="account-retry-oauth", variant="primary", compact=True)
                yield Button(tr("退出账号", "Sign out"), id="account-logout", compact=True)
                yield Button(tr("关闭", "Close"), id="account-close", compact=True)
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
            tr("正在读取跨设备共享策略…", "Loading cross-device sharing policy…") if group == "sharing"
            else tr("正在读取设备…", "Loading devices…") if group != "overview" else ""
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
            "" if overview and self.account_status != "signed_in" else tr("← → 切分页", "← → Tabs")
        )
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
        login.label = (
            tr("验证并登录", "Verify & sign in") if self.pending_email
            else tr("发送验证码", "Send code") if email
            else tr("登录", "Sign in")
        )
        resend = self.query_one("#account-resend", Button)
        resend.display = show_login and email and bool(self.pending_email)
        resend.disabled = self.busy
        edit_email = self.query_one("#account-edit-email", Button)
        edit_email.display = show_login and email and bool(self.pending_email)
        edit_email.disabled = self.busy
        retry_oauth = self.query_one("#account-retry-oauth", Button)
        retry_oauth.display = show_login and bool(self.oauth_expired_provider) and not self.busy
        retry_oauth.disabled = self.busy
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
            summary = (tr(f"访问此主机 · {len(rows)} 台设备", f"Host access · {len(rows)} device(s)") if host else
                       tr(f"已登录 · {len(rows)} 台设备", f"Signed in · {len(rows)} device(s)"))
            if host and pending:
                summary += tr(f" · 待审批 {pending}", f" · {pending} pending")
            panel.update(summary if rows or (host and pending) else summary + tr("\n\n暂无设备", "\n\nNo devices"))
            for row in rows:
                current = bool(row.get("current"))
                name = plain(row.get("label" if host else "name") or tr("未命名设备", "Unnamed device"))
                device_id = row["id"]
                state = tr("当前设备", "This device") if current else tr("已登录", "Signed in")
                detail = name + "\n" + plain(device_id)
                if host:
                    state = (
                        tr("已过期", "Expired") if row.get("expired")
                        else tr("在线", "Online") if row.get("online")
                        else tr("离线", "Offline")
                    )
                    if current:
                        state += tr(" · 当前设备", " · This device")
                    expiry = row.get("expires_at")
                    try:
                        until = datetime.fromtimestamp(expiry).strftime("%Y-%m-%d %H:%M") if expiry else tr("永久", "Never")
                    except (ValueError, TypeError, OSError, OverflowError):
                        until = tr("期限未知", "Unknown")
                    detail += tr(f"\n有效期 · {until}", f"\nExpires · {until}")
                    state += " · " + until.split()[0]
                allowed = not current and (not host or bool(result.get("can_manage")))
                self.targets.append((group, device_id, detail, allowed))
                choices.add_option(Option(Text.assemble(("  " + name, "bold"), "    " + state)))
            if host and pending:
                self.targets.append(("pending", "", tr(f"待审批设备登录请求（{pending} 项）", f"Pending device requests ({pending})"), True))
                choices.add_option(Option(Text(
                    tr(f"  待审批设备请求（{pending}）", f"  Pending requests ({pending})"), style="bold yellow",
                )))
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
        panel.update(tr(f"跨设备共享策略 · 活跃会话 {active_n} 个", f"Cross-device sharing policy · {active_n} active session(s)"))
        on_label = tr("✓ 开启", "✓ On")
        off_label = tr("✗ 关闭", "✗ Off")
        opts = [
            Option(Text.assemble(("● " if mode == "local_only" else "○ ") + tr("仅本机（不共享）", "Local only (no sharing)"), "bold" if mode == "local_only" else ""), id="mode:local_only"),
            Option(Text.assemble(("● " if mode == "view_only" else "○ ") + tr("同账号只读查看历史", "Same-account read-only history"), "bold" if mode == "view_only" else ""), id="mode:view_only"),
            Option(Text.assemble(("● " if mode == "view_post" else "○ ") + tr("同账号查看并发言", "Same-account view & post"), "bold" if mode == "view_post" else ""), id="mode:view_post"),
            Option(Text.assemble((tr("允许跨设备发言唤起 AI", "Allow cross-device posts to wake AI"), "bold"), f"    {on_label if allow_ai else off_label}"), id="toggle:allow_ai"),
            Option(Text.assemble((tr("允许跨设备新建会话", "Allow cross-device room creation"), "bold"), f"      {on_label if allow_create else off_label}"), id="toggle:allow_create"),
            Option(Text(tr(f"✕ 立即断开所有跨设备访问（{active_n}）", f"✕ Disconnect all cross-device sessions ({active_n})"), style="bold red"), id="revoke"),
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
            self.feedback(tr("已更新跨设备共享策略。", "Cross-device sharing policy updated."))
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
            self.feedback(tr(
                f"已断开所有活跃跨设备会话（共 {res.get('revoked', 0)} 个）。",
                f"Disconnected all active cross-device sessions ({res.get('revoked', 0)}).",
            ))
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
            self.app.push_screen(ConfirmModal(
                tr("设备详情", "Device details"),
                name + tr("\n\n此设备仅可查看。", "\n\nThis device is read-only."),
                confirm_label=tr("知道了", "OK"),
            ))
            return
        title, effect = (
            (tr("撤销主机访问", "Revoke host access"), tr("该设备将断开与本主机的连接，云登录仍有效。", "This device will lose access to this host; its cloud sign-in remains active."))
            if kind == "host" else
            (tr("下线云账号", "Sign out cloud device"), tr("下线后需重新登录，首次操作需邮箱验证。", "Requires sign-in again; first revoke requires email verification."))
        )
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
                self.feedback(tr("主机访问已撤销。", "Host access revoked."))
            else:
                sent = await account_request(self.client, "revoke_prepare", id=device_id)
                if not sent.get("ok"):
                    raise CliError(ERRORS.get(sent.get("error"), tr("暂时无法发送验证邮件。", "Unable to send verification email right now.")))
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
                self.feedback(tr("已下线并断开跨设备会话。", "Signed out and disconnected cross-device sessions."))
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
        self.oauth_expired_provider = ""
        self.login_cancelled = False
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
                choices.add_option(Option(label, id=key))
            self.update_controls()
            if self.account_status == "remote":
                self.select_group("host")
                self.feedback(tr("远程主机 · 请在本机管理云账号。", "Remote host · Manage cloud account locally."))
            elif self.logout_requested and self.account_status == "signed_in":
                self.feedback(tr("共用此后台的桌面端与 CLI 将一并退出。", "Desktop and CLI sharing this backend will also sign out."))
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
    def close_button_pressed(self):
        if self.busy:
            self.cancelled = True
            self.login_cancelled = True
            self.feedback(tr("正在结束账号操作…", "Cancelling account operation…"))
        else:
            self.dismiss()

    def action_close(self):
        # Esc cancels only the active login attempt or pending email step, never closing the whole modal abruptly.
        if self.busy and self.provider:
            self.login_cancelled = True
            self.feedback(tr("正在取消本次登录尝试…", "Cancelling active sign-in attempt…"))
            return
        if self.pending_email and not self.busy:
            self.edit_email_pressed()
            return
        if self.busy:
            self.cancelled = True
            self.feedback(tr("正在结束账号操作…", "Cancelling account operation…"))
        else:
            self.dismiss()

    @on(Button.Pressed, "#account-edit-email")
    def edit_email_pressed(self):
        if self.busy:
            return
        self.pending_email = ""
        self.query_one("#account-code", Input).clear()
        self.feedback(tr("已返回修改邮箱。", "Returned to edit email address."))
        self.update_controls()
        self.query_one("#account-email", Input).focus()

    @on(Button.Pressed, "#account-resend")
    def resend_email_pressed(self):
        if self.busy or not self.pending_email:
            return
        self.busy = True
        self.update_controls()
        self._resend_code()

    @work
    async def _resend_code(self):
        try:
            consent = self.caps.get("consent_version")
            await account_request(self.client, "email_send", consent=consent, email=self.pending_email)
            self.feedback(tr("已重新发送验证码，请检查邮箱。", "Verification code resent. Please check your email."))
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.finish_action()

    @on(Button.Pressed, "#account-retry-oauth")
    def retry_oauth_pressed(self):
        if self.busy or not self.oauth_expired_provider:
            return
        self.provider = self.oauth_expired_provider
        self.oauth_expired_provider = ""
        self.login_cancelled = False
        self.submit_login()

    @on(Button.Pressed, "#account-login")
    @on(Input.Submitted, "#account-code")
    @on(Input.Submitted, "#account-email")
    def submit_login(self):
        provider = self.provider
        if self.busy or not provider:
            return
        self.login_cancelled = False
        self.oauth_expired_provider = ""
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
            self.feedback(tr("已退出 AnY 账号。", "Signed out of AnY account."))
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
                    raise CliError(tr("账号登录未完成，请重试。", "Sign-in did not complete. Please try again."))
                self.account_status = "signed_in"
                with suppress(CliError):
                    self.account_status, self.caps = await account_state(self.client)
                self.pending_email = ""
                self.oauth_expired_provider = ""
                self.provider = ""
                self.query_one("#account-email", Input).clear()
                self.query_one("#account-code", Input).clear()
                self.feedback(tr("已登录 AnY 账号。", "Signed in to AnY account."))
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.finish_action()

    def finish_action(self):
        self.busy = False
        was_login_cancelled = self.login_cancelled
        self.login_cancelled = False
        if self.group == "overview" and self.account_status != "signed_in":
            self.query_one("#account-device-list", Static).update("")
            self.query_one("#account-revoke-list").display = False
        if self.cancelled:
            self.dismiss()
        else:
            if was_login_cancelled and self.account_status != "signed_in":
                self.provider = ""
                self.feedback(tr("已取消本次登录，可重新选择登录方式。", "Sign-in attempt cancelled. Choose a sign-in method to retry."))
            self.update_controls()
            if self.pending_email:
                self.query_one("#account-code", Input).focus()
            elif was_login_cancelled:
                with suppress(Exception):
                    self.query_one("#account-provider", OptionList).focus()
            self.on_account_changed()

    async def email_login(self, consent):
        if self.pending_email:
            code = self.query_one("#account-code", Input)
            value = code.value.strip()
            if not value:
                raise CliError(tr("请输入邮箱验证码。", "Please enter the email verification code."))
            code.clear()
            return await account_request(
                self.client, "email_verify", client="cli", consent=consent, email=self.pending_email, code=value,
            )
        email = self.query_one("#account-email", Input).value.strip()
        if not email:
            raise CliError(tr("请输入邮箱。", "Please enter your email address."))
        await account_request(self.client, "email_send", consent=consent, email=email)
        self.pending_email = email
        self.feedback(tr("验证码已发送，请检查邮箱。未收到可点「重发验证码」。", "Verification code sent. Use 'Resend code' if not received."))
        return None

    async def browser_login(self, provider, consent):
        start = await account_request(
            self.client, "oauth_start",
            provider="azure" if provider == "microsoft" else provider,
            consent=consent, client="cli", device_flow=True,
        )
        attempt = start.get("attempt")
        if not attempt:
            raise CliError(tr("无法发起浏览器授权。", "Unable to start browser authorization."))
        if not self.cancelled and not self.login_cancelled:
            self.feedback(device_instructions(start) + tr("  Esc 取消本次尝试", "  Esc Cancel attempt"))
        clock = asyncio.get_running_loop().time
        deadline = clock() + 300
        try:
            while not self.cancelled and not self.login_cancelled and clock() < deadline:
                result = await account_request(self.client, "oauth_poll", attempt=attempt)
                status = result.get("status")
                if status == "expired":
                    self.oauth_expired_provider = provider
                    raise CliError(tr("登录链接已过期，可点击「重新生成链接」重试。", "Sign-in link expired. Click 'Regenerate link' to retry."))
                if status != "pending":
                    return result
                await asyncio.sleep(3)
            if not self.cancelled and not self.login_cancelled:
                self.oauth_expired_provider = provider
                raise CliError(tr("登录链接已过期，可点击「重新生成链接」重试。", "Sign-in link expired. Click 'Regenerate link' to retry."))
        finally:
            with suppress(CliError):
                await account_request(self.client, "oauth_cancel", attempt=attempt)
        return None
