"""Cloud account controls for the interactive terminal."""

import asyncio
from contextlib import suppress

from datetime import datetime

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, OptionList, Select, Static
from textual.widgets.option_list import Option

from .cli import CliError, target_label
from .cli_account import ERRORS, account_display_label, available_providers, cloud


async def account_request(client, action, **data):
    return await asyncio.to_thread(cloud, client, action, **data)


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


class AccountScreen(ModalScreen):
    BINDINGS = [("escape", "close", "关闭")]
    DEFAULT_CSS = """
    AccountScreen { align: center middle; }
    #account-dialog { width: 76; max-width: 96%; height: auto; max-height: 96%;
                      border: round #9f7523; background: $surface; padding: 0 1; }
    #account-actions { height: auto; }
    #account-feedback { height: auto; }
    #account-revoke-list { height: auto; max-height: 7; }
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

    def compose(self):
        base = f"http://127.0.0.1:{self.client.port}/static"
        terms = Text("用户协议", style=f"underline link {base}/cloud-terms.html")
        terms.append(" · ")
        terms.append("隐私政策", style=f"underline link {base}/cloud-privacy.html")
        with VerticalScroll(id="account-dialog"):
            yield Static(target_label(self.client), markup=False)
            yield Static(ACCOUNT_LABELS["loading"], id="account-heading", markup=False)
            yield Select([], prompt="选择登录方式", id="account-provider")
            yield Static(terms, id="account-terms")
            yield Checkbox("我已阅读并同意用户协议和隐私政策", id="account-consent")
            yield Input(placeholder="邮箱", id="account-email")
            yield Input(placeholder="邮箱验证码（明文输入）", password=False, id="account-code")
            yield Static("", id="account-feedback", markup=False)
            with Horizontal(id="account-actions"):
                yield Button("登录", id="account-login", variant="primary")
                yield Button("退出账号", id="account-logout")
                yield Button("设备列表", id="account-devices")
                yield Button("关闭", id="account-close")
            yield Static("", id="account-device-list", markup=False)
            yield OptionList(id="account-revoke-list")

    def on_mount(self):
        self.targets = []
        self.query_one("#account-revoke-list").display = False
        self.update_controls()
        self.load_account()

    def feedback(self, message):
        self.query_one("#account-feedback", Static).update(message)

    def update_controls(self):
        provider = self.query_one(Select)
        email = provider.value == "email"
        show_login = self.account_status == "signed_out" and bool(available_providers(self.caps))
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
        logout.display = self.account_status == "signed_in"
        logout.disabled = self.busy
        self.query_one("#account-devices").disabled = self.busy

    @on(Button.Pressed, "#account-devices")
    @work(exclusive=True, group="account-devices")
    async def show_devices(self):
        panel = self.query_one("#account-device-list", Static)
        if self.busy:
            return
        choices = self.query_one("#account-revoke-list", OptionList)
        choices.display = False
        choices.clear_options()
        self.targets = []
        lines = []
        targets = []
        try:
            result = await asyncio.to_thread(self.client.call, "/api/devices")
            lines.append(f"主机授权 · 待审批 {len(result.get('pending_requests', []))}（/device pending）")
            for row in result.get("devices", []):
                state = "已过期" if row.get("expired") else "在线" if row.get("online") else "离线"
                expiry = row.get("expires_at")
                try:
                    until = datetime.fromtimestamp(expiry).strftime("%Y-%m-%d %H:%M") if expiry else "永久"
                except (ValueError, TypeError, OSError, OverflowError):
                    until = "期限未知"
                name = f"{row['label']} · {row['id']}"
                lines.append(f"{name} · {state} · {until}" + ("（当前设备）" if row.get("current") else ""))
                if result.get("can_manage") and not row.get("current"):
                    targets.append(("host", row["id"], name))
            if not result.get("devices"):
                lines.append("暂无接入设备")
        except CliError as error:
            lines.append(str(error))
        if self.account_status == "signed_in":
            try:
                cloud_devices = await account_request(self.client, "devices")
                lines.append("云账号登录 · 下线不撤销主机授权")
                if cloud_devices.get("error"):
                    lines.append(ERRORS["signed_out"])
                for row in cloud_devices.get("devices", []):
                    name = f"{row['name']} · {row['id']}"
                    lines.append(name + ("（本机）" if row.get("current") else ""))
                    if not row.get("current"):
                        targets.append(("cloud", row["id"], name))
            except CliError as error:
                lines.append(str(error))
        if targets:
            lines.append("选择操作后按 Enter 确认范围")
        panel.update("\n".join(lines))
        self.targets = targets
        for kind, _, name in targets:
            choices.add_option(Option(Text(("撤销主机访问 · " if kind == "host" else "下线云账号 · ") + name)))
        choices.display = bool(targets)
        if targets:
            choices.highlighted = 0
            choices.focus()

    @on(OptionList.OptionSelected, "#account-revoke-list")
    def confirm_revoke(self, event):
        from .terminal import ConfirmModal
        if self.busy or event.option_index >= len(self.targets):
            return
        kind, device_id, name = self.targets[event.option_index]
        title, effect = (("撤销主机访问", "该设备将断开与本主机的连接，云登录仍有效。")
                         if kind == "host" else ("下线云账号", "该设备需要重新登录云账号，已有主机授权仍有效。"))
        def confirmed(ok):
            if ok:
                self.revoke(kind, device_id)
        self.app.push_screen(ConfirmModal(title, f"{target_label(self.client)}\n{name}\n{effect}",
                                          confirm_label=title, danger=True),
                             confirmed)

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
                result = await account_request(self.client, "revoke", id=device_id)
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
                self.feedback("当前使用主机授权。管理本机云账号请运行 any --host local account status。")
                self.show_devices()
            elif self.logout_requested and self.account_status == "signed_in":
                self.feedback("退出后，共用这个后台的桌面端和 CLI 都将退出账号。主机授权仍然有效。")
                self.query_one("#account-logout", Button).focus()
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
        if self.account_status != "signed_in":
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
            self.client, "oauth_start", provider="azure" if provider == "microsoft" else provider, consent=consent,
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
