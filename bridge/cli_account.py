"""Use the backend shared with the desktop to manage a cloud account."""

from argparse import Namespace
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from getpass import getpass
import json
from secrets import token_urlsafe
import sys
from threading import Event, Thread
from time import monotonic, sleep

from .cli import CliError, LocalClient
from .cli_autostart import ensure_backend
from .i18n import tr


class _LocalizedMap(Mapping[str, str]):
    def __init__(self, entries: dict[str, tuple[str, str]]) -> None:
        self._entries = entries

    def __getitem__(self, key: str) -> str:
        zh, en = self._entries[key]
        return tr(zh, en)

    def __iter__(self) -> Iterator[str]:
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)


PROVIDERS: Mapping[str, str] = _LocalizedMap({
    "google": ("Google", "Google"),
    "microsoft": ("Microsoft", "Microsoft"),
    "github": ("GitHub", "GitHub"),
    "email": ("邮箱验证码", "Email verification code"),
})
ERRORS: Mapping[str, str] = _LocalizedMap({
    "already_signed_in": ("已经登录。切换账号前请运行 any logout。", "Already signed in. Run `any logout` before switching accounts."),
    "auth_wait": ("请求过于频繁，请稍后再试。", "Too many requests. Please wait a moment and try again."),
    "browser_unavailable": ("无法打开系统浏览器，可以改用 any login --provider email。", "Unable to open the system browser. Try `any login --provider email` instead."),
    "cloud_unavailable": ("暂时无法连接云账号服务。", "Unable to reach the cloud account service right now."),
    "device_limit": ("已达到账号的设备上限，请先将其他设备下线。", "Device limit reached for this account. Sign out another device first."),
    "email_failed": ("验证码发送失败，请核对邮箱后重试。", "Failed to send verification code. Check the email address and try again."),
    "invalid_callback": ("授权结果无效，请重新登录。", "Invalid authorization response. Please sign in again."),
    "invalid_code": ("验证码错误或已过期，请重新登录。", "Invalid or expired verification code. Please sign in again."),
    "invalid_request": ("账号请求无效，请检查输入。", "Invalid account request. Please check your input."),
    "oauth_cancelled": ("已取消浏览器授权。", "Browser authorization was cancelled."),
    "oauth_expired": ("浏览器授权已超时，请重新登录。", "Browser authorization timed out. Please sign in again."),
    "oauth_failed": ("浏览器授权失败，请重新登录。", "Browser authorization failed. Please sign in again."),
    "pair_account_unsupported": ("请先使用 Google、Microsoft、GitHub 或邮箱登录，再添加设备。", "Sign in with Google, Microsoft, GitHub, or email before adding a device."),
    "reauth_required": ("下线设备前，请先获取账号邮箱验证码。", "Request an account email verification code before signing out a device."),
    "reauth_unavailable": ("此账号暂时无法通过邮箱验证，未下线设备。", "Email verification is currently unavailable for this account; device was not signed out."),
    "device_unavailable": ("目标设备已下线，或已不在设备列表中。", "That device is already signed out or no longer in the device list."),
    "signed_out": ("当前未登录，请运行 any login。", "Not signed in. Run `any login` first."),
    "channel_unavailable": ("当前后台未开放这个账号功能。", "This account feature is not enabled on the current backend."),
})


def cloud(local_client: LocalClient, action: str, /, **data):
    try:
        result = local_client.call("/api/cloud/account", {"action": action, **data})
    except CliError as error:
        if str(error) == "signed_out":
            return {"error": "signed_out"}
        if str(error) in ERRORS:
            raise CliError(ERRORS[str(error)], error.status) from None
        if error.status == 404:
            raise CliError(tr(
                "当前本机后台没有账号功能，请启动新版 AnY 后台。",
                "This local backend does not support accounts. Start a newer version of the AnY backend.",
            ), 404) from None
        raise
    code = result.get("error")
    if code and code != "signed_out":
        raise CliError(ERRORS.get(code, tr("账号操作失败。", "Account operation failed.")))
    return result


@contextmanager
def login_lease(client: LocalClient):
    tab = token_urlsafe(18)
    stopped = Event()

    def update(action):
        client.call("/api/ui/session", {"tab": tab, "action": action})

    def keep_alive():
        while not stopped.wait(20):
            try:
                update("ping")
            except CliError:
                return

    update("open")
    heartbeat = Thread(target=keep_alive, daemon=True)
    heartbeat.start()
    try:
        yield
    finally:
        stopped.set()
        try:
            update("close")
        except CliError:
            # Expected: 会话收尾时后台连接可能已断开，关闭心跳属于尽力而为
            pass


def device_instructions(start):
    code = start.get("user_code", "")
    if not start.get("url") or len(code) != 12:
        raise CliError(tr(
            "当前后台尚不支持跨设备登录，请升级后台或使用邮箱验证码。",
            "This backend does not support cross-device sign-in yet. Upgrade the backend or use email verification.",
        ))
    return tr(
        f"在手机或电脑上打开\n{start['url']}\n"
        f"输入设备码  {code[:4]}-{code[4:8]}-{code[8:]}  · 5 分钟有效\n等待授权…",
        f"Open on your phone or computer:\n{start['url']}\n"
        f"Enter device code  {code[:4]}-{code[4:8]}-{code[8:]}  · valid for 5 minutes\nWaiting for authorization…",
    )


def oauth_login(client: LocalClient, provider: str, consent: str):
    while True:
        start = cloud(client, "oauth_start", provider=provider, consent=consent, client="cli", device_flow=True)
        attempt = start.get("attempt")
        if not attempt:
            raise CliError(tr("无法发起浏览器授权。", "Unable to start browser authorization."))
        print(device_instructions(start) + tr("  Ctrl+C 取消", "  Press Ctrl+C to cancel"), flush=True)
        deadline = monotonic() + 300
        expired = False
        try:
            while monotonic() < deadline:
                result = cloud(client, "oauth_poll", attempt=attempt)
                status = result.get("status")
                if status == "expired":
                    expired = True
                    break
                if status != "pending":
                    return result
                sleep(3)
            else:
                expired = True
        except KeyboardInterrupt:
            raise CliError(tr("已取消登录。", "Sign-in cancelled.")) from None
        finally:
            try:
                cloud(client, "oauth_cancel", attempt=attempt)
            except CliError:
                # Expected: 授权尝试可能已结束或过期，取消失败无需阻断返回
                pass
        if expired:
            if sys.stdin.isatty():
                again = input(tr("登录链接已过期，是否重新生成？[Y/n] ", "Sign-in link expired. Regenerate? [Y/n] ")).strip().lower()
                if again in ("", "y", "yes"):
                    continue
                raise CliError(tr("已取消登录。", "Sign-in cancelled."))
            raise CliError(ERRORS["oauth_expired"])


def account_display_label(session) -> str:
    if not isinstance(session, dict):
        return ""
    display = str(session.get("display_name") or session.get("name") or "").strip()
    email = str(session.get("email") or "").strip()
    if display and email and display.lower() != email.lower():
        return f"{display} ({email})"
    for key in ("display_name", "email", "name", "phone", "account_label"):
        val = str(session.get(key) or "").strip()
        if val:
            return val
    acct = session.get("account")
    if isinstance(acct, dict):
        for key in ("display_name", "email", "name", "phone", "account_label"):
            val = str(acct.get(key) or "").strip()
            if val:
                return val
    return ""


def available_providers(caps):
    return {key: label for key, label in PROVIDERS.items() if (
        caps.get("email") if key == "email"
        else ("azure" if key == "microsoft" else key) in (caps.get("oauth") or [])
    )}


def login(client: LocalClient, provider: str | None) -> int:
    caps = cloud(client, "capabilities")
    if not caps.get("enabled"):
        raise CliError(ERRORS["channel_unavailable"])
    if caps.get("signed_in"):
        session = cloud(client, "session")
        if session.get("account"):
            label = account_display_label(session)
            print(
                tr(f"当前后台已登录 AnY 云账号（{label}）。", f"Already signed in to AnY Cloud ({label}).")
                if label
                else tr("当前后台已登录 AnY 云账号。", "Already signed in to AnY Cloud.")
            )
            return 0
    available = available_providers(caps)
    if not available or (provider and provider not in available):
        raise CliError(ERRORS["channel_unavailable"])
    if not provider:
        for number, label in enumerate(available.values(), 1):
            print(f"{number}. {label}")
        choice = input(tr("选择登录方式：", "Sign-in method: ")).strip()
        choices = {str(number): key for number, key in enumerate(available, 1)}
        provider = choices.get(choice)
        if not provider:
            raise CliError(tr("请选择列表中的登录方式。", "Please choose one of the listed sign-in methods."))
    consent = caps.get("consent_version")
    if provider == "email":
        if not sys.stdin.isatty():
            raise CliError(tr(
                "请在交互终端中输入邮箱和验证码。",
                "Please enter your email and verification code in an interactive terminal.",
            ))
        email = input(tr("邮箱：", "Email: ")).strip()
        if not email:
            raise CliError(tr("请输入有效邮箱。", "Please enter a valid email address."))
        cloud(client, "email_send", consent=consent, email=email)
        while True:
            code = getpass(tr("邮箱验证码（输入 r 重发，留空取消）：", "Verification code ('r' to resend, blank to cancel): ")).strip()
            if not code:
                raise CliError(tr("已取消登录。", "Sign-in cancelled."))
            if code.lower() == "r":
                cloud(client, "email_send", consent=consent, email=email)
                print(tr("已重新发送验证码，请查收邮箱。", "Verification code resent. Please check your email."), flush=True)
                continue
            result = cloud(client, "email_verify", client="cli", consent=consent, email=email, code=code)
            break
    else:
        result = oauth_login(client, "azure" if provider == "microsoft" else provider, consent)
    if not result.get("signed_in"):
        raise CliError(tr("账号登录未完成，请重试。", "Sign-in did not complete. Please try again."))
    print(tr("已登录 AnY 云账号。", "Signed in to AnY Cloud."))
    return 0


def run_account(client: LocalClient, args: Namespace) -> int:
    try:
        resolved = ensure_backend(client.port)
        if isinstance(resolved, int):
            client.port = resolved
        if args.command == "login":
            with login_lease(client):
                return login(client, args.provider)
        action = "logout" if args.command == "logout" else args.account_action or "status"
        if action == "status":
            caps = cloud(client, "capabilities")
            if getattr(args, "json", False):
                session = cloud(client, "session") if caps.get("enabled") and caps.get("signed_in") else {}
                print(json.dumps({"enabled": bool(caps.get("enabled")), "signed_in": bool(session.get("account")),
                                  "label": account_display_label(session) if session.get("account") else ""},
                                 ensure_ascii=False))
                return 0
            if not caps.get("enabled"):
                print(tr("当前后台未开放云账号。", "Cloud accounts are not enabled on this backend."))
            elif caps.get("signed_in"):
                session = cloud(client, "session")
                if session.get("account"):
                    label = account_display_label(session)
                    print(
                        tr(f"已登录 AnY 云账号（{label}）。", f"Signed in to AnY Cloud ({label}).")
                        if label
                        else tr("已登录 AnY 云账号。", "Signed in to AnY Cloud.")
                    )
                else:
                    print(tr("当前未登录 AnY 云账号。", "Not signed in to AnY Cloud."))
            else:
                print(tr("当前未登录 AnY 云账号。", "Not signed in to AnY Cloud."))
            return 0
        if action == "rename":
            result = cloud(client, action, name=args.name)
        elif action == "revoke":
            if not sys.stdin.isatty():
                raise CliError(tr(
                    "下线设备需要在交互终端完成邮箱验证。",
                    "Signing out a device requires email verification in an interactive terminal.",
                ))
            if input(tr(
                f"退出设备 {args.id}？[y/N] ",
                f"Sign out device {args.id}? [y/N] ",
            )).strip().lower() != "y":
                print(tr("已取消下线。", "Device sign-out cancelled."))
                return 0
            sent = cloud(client, "revoke_prepare", id=args.id)
            if not sent.get("ok"):
                raise CliError(ERRORS.get(sent.get("error"), tr("暂时无法发送验证邮件。", "Unable to send the verification email right now.")))
            code = ""
            if not sent.get("verified"):
                code = getpass(tr("邮箱验证码（回车取消）：", "Verification code (Enter to cancel): ")).strip()
                if not code:
                    print(tr("已取消下线。", "Device sign-out cancelled."))
                    return 0
            result = cloud(client, action, id=args.id, code=code)
        else:
            result = cloud(client, "pair_create" if action == "pair" else action)
        if result.get("error") == "signed_out" and action != "logout":
            raise CliError(ERRORS["signed_out"])
        if action in ("devices", "pair"):
            if getattr(args, "json", False):
                safe_result = {
                    k: v for k, v in result.items()
                    if k not in ("token", "access_token", "refresh_token", "session_token", "secret")
                }
                print(json.dumps(safe_result, ensure_ascii=False))
            elif action == "devices":
                rows = result.get("devices") or []
                limit = result.get("limit")
                count_str = f"{len(rows)}/{limit}" if limit else str(len(rows))
                header = tr(f"当前账号已登录设备（{count_str} 台）：", f"Signed-in devices ({count_str}):")
                print(header)
                if not rows:
                    print(tr("  （暂无设备记录）", "  (No devices found)"))
                for row in rows:
                    mark = tr(" [本机]", " [this device]") if row.get("current") else ""
                    dev_name = row.get("name") or tr("未命名设备", "Unnamed device")
                    print(f"  - {dev_name}{mark}  ID: {row.get('id', '')}")
            else:
                url = result.get("url") or ""
                code_val = result.get("code") or ""
                if url:
                    print(tr(f"配对链接：{url}", f"Pairing link: {url}"))
                if code_val:
                    print(tr(f"配对码：{code_val}", f"Pairing code: {code_val}"))
                if not url and not code_val:
                    print(json.dumps(result, ensure_ascii=False))
        else:
            print({
                "logout": tr("已退出云账号。", "Signed out of AnY Cloud."),
                "rename": tr("设备名称已保存。", "Device name saved."),
                "revoke": tr("设备已下线。", "Device signed out."),
            }[action])
        return 0
    except EOFError:
        raise CliError(tr("输入结束，操作已取消。", "Input ended; operation cancelled.")) from None
