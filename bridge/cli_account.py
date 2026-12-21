"""Use the backend shared with the desktop to manage a cloud account."""

from argparse import Namespace
from contextlib import contextmanager
from getpass import getpass
import json
from secrets import token_urlsafe
import sys
from threading import Event, Thread
from time import monotonic, sleep

from .cli import CliError, LocalClient
from .cli_autostart import ensure_backend


PROVIDERS = {"google": "Google", "microsoft": "Microsoft", "github": "GitHub", "email": "邮箱验证码"}
ERRORS = {
    "already_signed_in": "已经登录。切换账号前请运行 any logout。",
    "auth_wait": "请求过于频繁，请稍后再试。",
    "browser_unavailable": "无法打开系统浏览器，可以改用 any login --provider email。",
    "cloud_unavailable": "暂时无法连接云账号服务。",
    "device_limit": "已达到账号的设备上限，请先将其他设备下线。",
    "email_failed": "验证码发送失败，请核对邮箱后重试。",
    "invalid_callback": "授权结果无效，请重新登录。",
    "invalid_code": "验证码错误或已过期，请重新登录。",
    "invalid_request": "账号请求无效，请检查输入。",
    "oauth_cancelled": "已取消浏览器授权。",
    "oauth_expired": "浏览器授权已超时，请重新登录。",
    "oauth_failed": "浏览器授权失败，请重新登录。",
    "pair_account_unsupported": "请先使用 Google、Microsoft、GitHub 或邮箱登录，再添加设备。",
    "reauth_required": "下线设备前，请先获取账号邮箱验证码。",
    "reauth_unavailable": "此账号暂时无法通过邮箱验证，未下线设备。",
    "device_unavailable": "目标设备已下线，或已不在设备列表中。",
    "signed_out": "当前未登录，请运行 any login。",
    "channel_unavailable": "当前后台未开放这个账号功能。",
}


def cloud(local_client: LocalClient, action: str, /, **data):
    try:
        result = local_client.call("/api/cloud/account", {"action": action, **data})
    except CliError as error:
        if str(error) == "signed_out":
            return {"error": "signed_out"}
        if str(error) in ERRORS:
            raise CliError(ERRORS[str(error)], error.status) from None
        if error.status == 404:
            raise CliError("当前本机后台没有账号功能，请启动新版 AnY 后台。", 404) from None
        raise
    code = result.get("error")
    if code and code != "signed_out":
        raise CliError(ERRORS.get(code, "账号操作失败。"))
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
        raise CliError("当前后台尚不支持跨设备登录，请升级后台或使用邮箱验证码。")
    return (f"在手机或电脑上打开\n{start['url']}\n"
            f"输入设备码  {code[:4]}-{code[4:8]}-{code[8:]}  · 5 分钟有效\n等待授权…")


def oauth_login(client: LocalClient, provider: str, consent: str):
    start = cloud(client, "oauth_start", provider=provider, consent=consent, client="cli", device_flow=True)
    attempt = start.get("attempt")
    if not attempt:
        raise CliError("无法发起浏览器授权。")
    print(device_instructions(start) + "  Ctrl+C 取消", flush=True)
    deadline = monotonic() + 300
    try:
        while monotonic() < deadline:
            result = cloud(client, "oauth_poll", attempt=attempt)
            if result.get("status") != "pending":
                return result
            sleep(3)
        raise CliError(ERRORS["oauth_expired"])
    finally:
        try:
            cloud(client, "oauth_cancel", attempt=attempt)
        except CliError:
            # Expected: 授权尝试可能已结束或过期，取消失败无需阻断返回
            pass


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
            print(f"当前后台已登录 AnY 云账号（{label}）。" if label else "当前后台已登录 AnY 云账号。")
            return 0
    available = available_providers(caps)
    if not available or (provider and provider not in available):
        raise CliError(ERRORS["channel_unavailable"])
    if not provider:
        for number, label in enumerate(available.values(), 1):
            print(f"{number}. {label}")
        choice = input("选择登录方式（输入编号）：").strip()
        choices = {str(number): key for number, key in enumerate(available, 1)}
        provider = choices.get(choice)
        if not provider:
            raise CliError("请选择列表中的登录方式。")
    consent = caps.get("consent_version")
    if provider == "email":
        if not sys.stdin.isatty():
            raise CliError("请在交互终端中输入邮箱和验证码。")
        email = input("邮箱：").strip()
        cloud(client, "email_send", consent=consent, email=email)
        code = getpass("邮箱验证码：").strip()
        result = cloud(client, "email_verify", client="cli", consent=consent, email=email, code=code)
    else:
        result = oauth_login(client, "azure" if provider == "microsoft" else provider, consent)
    if not result.get("signed_in"):
        raise CliError("账号登录未完成，请重试。")
    print("已登录 AnY 云账号。")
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
                print("当前后台未开放云账号。")
            elif caps.get("signed_in"):
                session = cloud(client, "session")
                if session.get("account"):
                    label = account_display_label(session)
                    print(f"已登录 AnY 云账号（{label}）。" if label else "已登录 AnY 云账号。")
                else:
                    print("当前未登录 AnY 云账号。")
            else:
                print("当前未登录 AnY 云账号。")
            return 0
        if action == "rename":
            result = cloud(client, action, name=args.name)
        elif action == "revoke":
            if not sys.stdin.isatty():
                raise CliError("下线设备需要在交互终端完成邮箱验证。")
            if input(f"退出设备 {args.id} 的账号登录？主机访问权限另行管理。[y/N] ").strip().lower() != "y":
                print("已取消下线。")
                return 0
            sent = cloud(client, "revoke_prepare", id=args.id)
            if not sent.get("ok"):
                raise CliError(ERRORS.get(sent.get("error"), "暂时无法发送验证邮件。"))
            code = ""
            if not sent.get("verified"):
                code = getpass("输入邮箱验证码，10 分钟内免重复验证。回车取消：").strip()
                if not code:
                    print("已取消下线。")
                    return 0
            result = cloud(client, action, id=args.id, code=code)
        else:
            result = cloud(client, "pair_create" if action == "pair" else action)
        if result.get("error") == "signed_out" and action != "logout":
            raise CliError(ERRORS["signed_out"])
        if action in ("devices", "pair"):
            if getattr(args, "json", False):
                print(json.dumps(result, ensure_ascii=False))
            elif action == "devices":
                rows = result.get("devices") or []
                limit = result.get("limit")
                header = f"当前账号已登录设备（{len(rows)}" + (f"/{limit}" if limit else "") + " 台）："
                print(header)
                if not rows:
                    print("  （暂无设备记录）")
                for row in rows:
                    mark = " [本机]" if row.get("current") else ""
                    print(f"  - {row.get('name') or '未命名设备'}{mark}  ID: {row.get('id', '')}")
            else:
                url = result.get("url") or ""
                code_val = result.get("code") or ""
                if url:
                    print(f"配对链接：{url}")
                if code_val:
                    print(f"配对码：{code_val}")
                if not url and not code_val:
                    print(json.dumps(result, ensure_ascii=False))
        else:
            print({"logout": "已退出云账号。", "rename": "设备名称已保存。", "revoke": "设备已下线。"}[action])
        return 0
    except EOFError:
        raise CliError("输入结束，操作已取消。") from None
