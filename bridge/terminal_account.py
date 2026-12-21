"""Cloud account controls for the interactive terminal."""

import asyncio
from contextlib import suppress

from datetime import datetime

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, OptionList, Select, Static
from textual.widgets.option_list import Option

from .terminal_input import plain
from .cli import CliError, target_label
from .cli_account import ERRORS, account_display_label, available_providers, cloud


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
        background: $surface; border: solid $panel;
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
                      border: solid $panel; background: $surface; padding: 1 2; }
    #account-heading { text-style: bold; color: $text; }
    #account-host, #account-help, #account-device-list { color: $text-muted; height: auto; }
    #account-tabs, #account-actions { height: auto; margin-top: 1; }
    #account-dialog Button { min-width: 0; width: auto; padding: 0 1; margin-right: 1; }
    #account-tabs Button { background: $surface; color: $text-muted; }
    #account-tabs Button.active, #account-tabs Button:focus { background: $primary 22%; color: $text; }
    #account-feedback { height: auto; color: $warning; }
    #account-device-list { margin: 1 0; }
    #account-revoke-list, #account-revoke-list:focus { border: none; background: $surface;
                      height: auto; max-height: 10; padding: 0; scrollbar-size-vertical: 1; }
    #account-revoke-list > .option-list--option-highlighted { color: $text; background: $primary 18%; }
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
        self.group = "overview"
        self.targets: list[tuple[str, str, str, bool]] = []

    def compose(self):
        base = f"http://127.0.0.1:{self.client.port}/static"
        terms = Text("用户协议", style=f"underline link {base}/cloud-terms.html")
        terms.append(" · ")
        terms.append("隐私政策", style=f"underline link {base}/cloud-privacy.html")
        with VerticalScroll(id="account-dialog"):
            yield Static(ACCOUNT_LABELS["loading"], id="account-heading", markup=False)
            yield Static(target_label(self.client), id="account-host", markup=False)
            with Horizontal(id="account-tabs"):
                yield Button("账号", id="account-overview", compact=True)
                yield Button("主机授权", id="account-devices", compact=True)
                yield Button("云登录", id="account-cloud", compact=True)
            yield Select([], prompt="选择登录方式", id="account-provider")
            yield Static(terms, id="account-terms")
            yield Checkbox("我已阅读并同意用户协议和隐私政策", id="account-consent")
            yield Input(placeholder="邮箱", id="account-email")
            yield Input(placeholder="邮箱验证码（明文输入）", password=False, id="account-code")
            yield Static("", id="account-feedback", markup=False)
            yield Static("", id="account-device-list", markup=False)
            yield OptionList(id="account-revoke-list", compact=True)
            with Horizontal(id="account-actions"):
                yield Button("登录", id="account-login", variant="primary", compact=True)
                yield Button("退出账号", id="account-logout", compact=True)
                yield Button("关闭", id="account-close", compact=True)
            yield Static("", id="account-help", markup=False)

    def on_mount(self):
        self.query_one("#account-revoke-list").display = False
        self.update_controls()
        self.load_account()

    def action_previous_group(self):
        self.change_group(-1)

    def action_next_group(self):
        self.change_group(1)

    def change_group(self, direction):
        if isinstance(self.focused, (Input, Select)) or self.pending_email:
            return
        groups = ["overview", "host"] + (["cloud"] if self.account_status == "signed_in" else [])
        self.select_group(groups[(groups.index(self.group) + direction) % len(groups)])

    @on(Button.Pressed, "#account-overview, #account-devices, #account-cloud")
    def choose_group(self, event):
        self.select_group({"account-overview": "overview", "account-devices": "host",
                           "account-cloud": "cloud"}[event.button.id])

    def select_group(self, group):
        if self.busy or self.pending_email or self.account_status == "loading":
            return
        self.group = group
        self.feedback("")
        self.query_one("#account-revoke-list").display = False
        self.query_one("#account-device-list", Static).update("正在读取设备…" if group != "overview" else "")
        self.update_controls()
        self.query_one("#account-tabs .active").focus()
        if group != "overview":
            self.show_devices()

    def feedback(self, message):
        self.query_one("#account-feedback", Static).update(message)

    def update_controls(self):
        provider = self.query_one(Select)
        email = provider.value == "email"
        overview = self.group == "overview"
        for tab, key in (("overview", "overview"), ("devices", "host"), ("cloud", "cloud")):
            button = self.query_one("#account-" + tab, Button)
            button.display = key != "cloud" or self.account_status == "signed_in"
            button.disabled = self.busy or bool(self.pending_email) or self.account_status == "loading"
            button.set_class(self.group == key, "active")
        self.query_one("#account-device-list").display = not overview
        self.query_one("#account-help", Static).update(
            "Tab 切换控件    Enter 确认    Esc 关闭" if overview and self.account_status != "signed_in"
            else "← → 切换    Tab 选择操作    Esc 关闭" if overview
            else "← → 切换    ↑↓ 选设备    Enter 详情    Esc 关闭")
        show_login = overview and self.account_status == "signed_out" and bool(available_providers(self.caps))
        self.query_one("#account-heading", Static).update(account_label(self.account_status, self.caps))
        for widget in self.query("#account-provider, #account-terms, #account-consent, #account-login"):
            widget.display = show_login
            widget.disabled = self.busy or bool(self.pending_email)
        self.query_one("#account-email", Input).display = show_login and email
        self.query_one("#account-code", Input).display = show_login and email and bool(self.pending_email)
        self.query_one("#account-email", Input).disabled = self.busy or bool(self.pending_email)
        self.query_one("#account-code", Input).disabled = self.busy
        login = self.query_one("#account-login", Button)
        login.disabled = self.busy or provider.value is Select.BLANK
        login.label = "验证并登录" if self.pending_email else "发送验证码" if email else "登录"
        logout = self.query_one("#account-logout", Button)
        logout.display = overview and self.account_status == "signed_in"
        logout.disabled = self.busy
        if overview and self.account_status == "signed_in" and not self.logout_requested:
            self.query_one("#account-device-list").display = True
            self.query_one("#account-device-list", Static).update(
                "主机授权    哪些设备可以访问这台主机\n\n云登录      哪些设备登录了你的 AnY 账号")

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
                summary += f"\n待审批 {pending} 项 · 首页输入 /device pending"
            panel.update(summary if rows else summary + "\n\n暂无设备")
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
            choices.display = bool(rows)
            if rows:
                choices.highlighted = 0
                choices.focus()
        except CliError as error:
            if group == self.group:
                panel.update(str(error))

    @on(OptionList.OptionSelected, "#account-revoke-list")
    def confirm_revoke(self, event):
        from .terminal import ConfirmModal
        if self.busy or event.option_index >= len(self.targets):
            return
        kind, device_id, name, allowed = self.targets[event.option_index]
        if not allowed:
            self.app.push_screen(ConfirmModal("设备详情", name + "\n\n此设备仅可查看。", confirm_label="知道了"))
            return
        title, effect = (("撤销主机访问", "该设备将断开与本主机的连接，云登录仍有效。")
                         if kind == "host" else ("下线云账号", "验证账号邮箱后，该设备需要重新登录云账号，已有主机授权仍有效。"))
        def confirmed(ok):
            if ok:
                self.revoke(kind, device_id)
        dialog = ConfirmModal(title, f"{target_label(self.client)}\n\n{name}\n\n{effect}",
                              confirm_label=title if kind == "host" else "发送验证码",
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
                sent = await account_request(self.client, "revoke_send", id=device_id)
                if not sent.get("ok"):
                    raise CliError(ERRORS.get(sent.get("error"), "暂时无法发送验证邮件。"))
                if self.cancelled:
                    return
                code = await self.app.push_screen_wait(DeviceVerificationScreen())
                if not code or self.cancelled:
                    return
                result = await account_request(self.client, "revoke", id=device_id, code=code)
                if result.get("error"):
                    raise CliError(ERRORS["signed_out"])
                self.feedback("此设备的云账号已下线。")
        except CliError as error:
            self.feedback(str(error))
        finally:
            self.finish_action()
            if not self.cancelled:
                self.show_devices()

    @on(Select.Changed, "#account-provider")
    def provider_changed(self):
        self.update_controls()

    @work
    async def load_account(self):
        try:
            self.account_status, self.caps = await account_state(self.client)
            providers = available_providers(self.caps)
            self.query_one(Select).set_options([(label, key) for key, label in providers.items()])
            self.update_controls()
            if self.account_status == "remote":
                self.select_group("host")
                self.feedback("远程主机 · 在本机运行 any --host local account status 管理云账号。")
            elif self.logout_requested and self.account_status == "signed_in":
                self.feedback("退出后，共用这个后台的桌面端和 CLI 都将退出账号。主机授权仍然有效。")
                self.query_one("#account-logout", Button).focus()
            elif self.account_status == "signed_in":
                self.query_one("#account-overview").focus()
            elif providers and self.account_status == "signed_out":
                self.query_one(Select).focus()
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
        provider = self.query_one(Select).value
        if self.busy or not isinstance(provider, str):
            return
        if not self.query_one(Checkbox).value:
            self.feedback("请先阅读并同意用户协议和隐私政策。")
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
                self.query_one(Checkbox).value = False
                self.query_one(Select).clear()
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
                self.client, "email_verify", consent=consent, email=self.pending_email, code=value,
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
            consent=consent, client="cli",
        )
        attempt = start.get("attempt")
        if not attempt:
            raise CliError("无法发起浏览器授权。")
        if not self.cancelled:
            self.feedback("请在系统浏览器中完成授权。关闭窗口可取消等待。")
        clock = asyncio.get_running_loop().time
        deadline = clock() + 300
        try:
            while not self.cancelled and clock() < deadline:
                result = await account_request(self.client, "oauth_poll", attempt=attempt)
                if result.get("status") != "pending":
                    return result
                await asyncio.sleep(1)
            if not self.cancelled:
                raise CliError(ERRORS["oauth_expired"])
        finally:
            with suppress(CliError):
                await account_request(self.client, "oauth_cancel", attempt=attempt)
        return None
