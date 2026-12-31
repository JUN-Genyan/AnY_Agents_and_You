"""Remote AnY CLI client: connect to remote hosts as owner device or invited guest."""
from __future__ import annotations

import http.client
import json
import os
import platform
import re
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .cli import CliError, room_path
from .i18n import tr


def cli_home() -> Path:
    custom = (os.environ.get("ANY_CLI_HOME") or "").strip()
    if custom:
        return Path(custom).expanduser()
    return Path.home() / ".any"


def _hosts_path() -> Path:
    return cli_home() / "hosts.json"


def _guests_path() -> Path:
    return cli_home() / "guests.json"


def _read_store(path: Path, default: dict) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else dict(default)
    except (OSError, ValueError):
        return dict(default)


def _write_store(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        # Expected: Windows ACLs do not support POSIX chmod bits cleanly.
        pass
    tmp.replace(path)


def default_cli_device_label() -> str:
    host = platform.node().strip()
    sys_name = {"Darwin": "Mac", "Windows": "Windows", "Linux": "Linux"}.get(platform.system(), "CLI")
    base = f"{host} CLI" if host else f"{sys_name} CLI"
    return base[:40]


def normalize_base_url(raw: str) -> str:
    text = str(raw or "").strip()
    try:
        parsed = urlsplit(text)
    except ValueError as error:
        raise CliError(tr(
            "请输入有效的 AnY 主机地址（例如 https://any.example.com）",
            "Enter a valid AnY host URL (for example, https://any.example.com)",
        )) from error
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise CliError(tr(
            "请输入以 http:// 或 https:// 开头的 AnY 主机地址",
            "Enter an AnY host URL starting with http:// or https://",
        ))
    return f"{parsed.scheme}://{parsed.netloc}"


def parse_connect_target(raw: str) -> dict:
    """Parse a plain host URL, /enroll#code=... link, or /enroll#device=... link."""
    text = str(raw or "").strip()
    try:
        parsed = urlsplit(text)
    except ValueError as error:
        raise CliError(tr(
            "请输入有效的主机地址或配对链接",
            "Enter a valid host URL or pairing link",
        )) from error
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise CliError(tr(
            "请输入以 http:// 或 https:// 开头的主机地址或配对链接",
            "Enter a host URL or pairing link starting with http:// or https://",
        ))
    try:
        _ = parsed.port  # Access triggers validation of the port.
    except ValueError as error:
        raise CliError(tr("主机端口无效", "Invalid host port")) from error
    if parsed.path == "/join":
        raise CliError(tr("会议室邀请请使用 any join <邀请链接>", "For room invites, use `any join <invite-url>`"))
    if (parsed.username is not None or parsed.password is not None or parsed.query or
            not ((parsed.path in ("", "/") and not parsed.fragment) or
                 (parsed.path == "/enroll" and re.fullmatch(
                     r"(?:device=[\w.-]+|code=[\w.-]+(?:&quick=1)?)", parsed.fragment, re.ASCII)))):
        raise CliError(tr("请使用主机根地址或完整的设备配对链接", "Use a host root URL or a full device pairing link"))
    base = f"{parsed.scheme}://{parsed.netloc}"
    frag = parse_qs(parsed.fragment)
    code = (frag.get("code") or [""])[0].strip()
    device_token = (frag.get("device") or [""])[0].strip()
    return {
        "base": base,
        "hostname": parsed.hostname,
        "code": code,
        "device_token": device_token,
    }


def parse_guest_target(raw: str) -> dict:
    """Parse an invite URL (/join#invite=...) or contact key URL (/join#key=...)."""
    text = str(raw or "").strip()
    try:
        parsed = urlsplit(text)
    except ValueError as error:
        raise CliError(tr(
            "请输入完整的邀请链接（例如 https://host/join#invite=inv_...）",
            "Enter a full invite link (for example, https://host/join#invite=inv_...)",
        )) from error
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise CliError(tr(
            "请输入包含主机地址的完整邀请链接（例如 https://host/join#invite=inv_...）",
            "Enter a full invite link including the host URL (for example, https://host/join#invite=inv_...)",
        ))
    try:
        _ = parsed.port
    except ValueError as error:
        raise CliError(tr("邀请链接的主机端口无效", "Invalid host port in invite link")) from error
    if (parsed.username is not None or parsed.password is not None or parsed.query or parsed.path != "/join"
            or not re.fullmatch(r"(?:invite|key)=[\w.-]+", parsed.fragment, re.ASCII)):
        raise CliError(tr("请使用完整的 /join 会议邀请链接", "Use a full /join room invite link"))
    base = f"{parsed.scheme}://{parsed.netloc}"
    frag = parse_qs(parsed.fragment)
    invite = (frag.get("invite") or [""])[0].strip()
    key = (frag.get("key") or [""])[0].strip()
    if not invite and not key:
        raise CliError(tr("链接里没有检测到 #invite=... 或 #key=... 邀请凭证", "No #invite=... or #key=... credential found in the link"))
    return {"base": base, "invite": invite, "key": key}


def _display_remote_target(base: str, alias: str = "") -> str:
    from . import sanitize
    if alias:
        return alias
    if sanitize.is_managed_relay_url(base):
        return tr("远程 AnY 主机（官方云中继）", "remote AnY host (Official Cloud Relay)")
    return base


def _http_json(base: str, path: str, data=None, *, headers: dict[str, str] | None = None, timeout: int = 15):
    from . import sanitize
    parsed = urlsplit(base)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(host, port, timeout=timeout)
    req_headers = dict(headers or {})
    body = None
    if data is not None:
        req_headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    try:
        conn.request("GET" if data is None else "POST", path, body, req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        status = resp.status
    except (OSError, http.client.HTTPException) as error:
        target = _display_remote_target(base)
        safe_err = sanitize.sanitize_user_error(error, fallback=tr("连接暂时失败，请检查网络后重试。", "Connection failed. Check your network and try again."))
        raise CliError(tr(
            f"无法连接远程 AnY 主机（{target}）：{safe_err}",
            f"Unable to connect to remote AnY host ({target}): {safe_err}",
        )) from error
    finally:
        conn.close()
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        payload = None
    return status, payload


class RemoteClient:
    """Owner-device client talking to a remote AnY host via X-RT-Token."""

    def __init__(self, base: str, token: str, alias: str = ""):
        self.base = normalize_base_url(base)
        self.token = str(token or "")
        self.alias = alias
        self.port = urlsplit(self.base).port or (443 if self.base.startswith("https://") else 80)

    def _cookie_header(self) -> str:
        name = "__Host-any_device" if self.base.startswith("https://") else "any_device"
        return f"{name}={self.token}"

    def call(self, path: str, data=None):
        timeout = 25 if path.startswith("/api/discovery") or path == "/api/cloud/account" else 12
        status, payload = _http_json(
            self.base,
            path,
            data,
            headers={"X-RT-Token": self.token, "Cookie": self._cookie_header()},
            timeout=timeout,
        )
        if not 200 <= status < 300:
            detail = (payload.get("error") or payload.get("msg")) if isinstance(payload, dict) else None
            if status in (401, 403) and not detail:
                target = _display_remote_target(self.base, self.alias)
                detail = tr(
                    f"远程主机「{target}」的设备凭证已失效，请重新配对或连接该主机。",
                    f"Device credentials for remote host \"{target}\" have expired. Pair or reconnect this host again.",
                )
            raise CliError(detail or tr(f"远程 AnY 请求失败（HTTP {status}）。", f"Remote AnY request failed (HTTP {status})."), status)
        if not isinstance(payload, dict):
            raise CliError(tr("远程 AnY 返回了无法识别的响应。", "Remote AnY returned an unrecognized response."))
        return payload

    def upload(self, room: str, file_path: str):
        p = Path(file_path).expanduser().resolve()
        if not p.is_file():
            raise CliError(tr(f"找不到文件：{p}", f"File not found: {p}"))
        size = p.stat().st_size
        if size <= 0 or size > 25 * 1024 * 1024:
            raise CliError(tr("附件必须大于 0 字节且不超过 25 MB。", "Attachment must be larger than 0 bytes and no larger than 25 MB."))
        parsed = urlsplit(self.base)
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(parsed.hostname or "", self.port, timeout=30)
        try:
            headers = {
                "X-RT-Token": self.token,
                "Cookie": self._cookie_header(),
                "Content-Type": "application/octet-stream",
            }
            path = room_path(room, "upload?name=" + quote(p.name, safe=""))
            conn.request("POST", path, p.read_bytes(), headers)
            resp = conn.getresponse()
            raw = resp.read()
        except (OSError, http.client.HTTPException) as error:
            raise CliError(tr(f"上传失败：{error}", f"Upload failed: {error}")) from error
        finally:
            conn.close()
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            payload = None
        if not 200 <= resp.status < 300 or not isinstance(payload, dict):
            detail = payload.get("error") if isinstance(payload, dict) else None
            raise CliError(detail or tr(f"上传失败（HTTP {resp.status}）。", f"Upload failed (HTTP {resp.status})."), resp.status)
        return payload


class GuestClient:
    """Invited guest client talking to /api/external/* and /api/post via Bearer token."""

    def __init__(self, base: str, token: str):
        self.base = normalize_base_url(base)
        self.token = str(token or "")

    def call(self, path: str, data=None):
        status, payload = _http_json(
            self.base,
            path,
            data,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=15,
        )
        if not 200 <= status < 300:
            detail = (payload.get("error") or payload.get("msg")) if isinstance(payload, dict) else None
            raise CliError(detail or tr(f"游客请求失败（HTTP {status}）。", f"Guest request failed (HTTP {status})."), status)
        if not isinstance(payload, dict):
            raise CliError(tr("主机返回了无法识别的响应。", "Host returned an unrecognized response."))
        return payload


def _make_alias(hostname: str, existing: dict) -> str:
    stem = (hostname or "host").split(".", 1)[0].lower()
    cleaned = "".join(ch if (ch.isalnum() or ch in "-_") else "-" for ch in stem).strip("-_") or "host"
    if cleaned == "local":
        cleaned = "remote"
    if cleaned not in existing:
        return cleaned
    for idx in range(2, 100):
        candidate = f"{cleaned}-{idx}"
        if candidate not in existing:
            return candidate
    return f"{cleaned}-{secrets.token_hex(2)}"


def _hosts_map(store: dict) -> dict[str, dict]:
    raw = store.get("hosts")
    return raw if isinstance(raw, dict) else {}


def list_hosts() -> dict:
    store = _read_store(_hosts_path(), {"default": "", "hosts": {}})
    hosts = _hosts_map(store)
    default_alias = str(store.get("default") or "")
    if default_alias not in hosts:
        default_alias = ""
    items = []
    for alias, entry in hosts.items():
        if not isinstance(entry, dict) or not entry.get("base"):
            continue
        items.append({
            "alias": alias,
            "base": entry.get("base", ""),
            "label": entry.get("label", ""),
            "device_id": entry.get("device_id", ""),
            "default": alias == default_alias,
        })
    return {"default": default_alias or "local", "hosts": items}


def use_host(alias: str) -> dict:
    name = str(alias or "").strip()
    store = _read_store(_hosts_path(), {"default": "", "hosts": {}})
    hosts = _hosts_map(store)
    if name in ("", "local", "本机"):
        store["default"] = ""
        _write_store(_hosts_path(), store)
        return {"ok": True, "default": "local"}
    if name not in hosts:
        raise CliError(tr(
            f"找不到已保存的远程主机「{name}」。请先运行 any connect <主机地址> 或 any hosts 查看列表。",
            f"Saved remote host \"{name}\" not found. Run `any connect <host-url>` or `any hosts` to list saved hosts.",
        ))
    store["default"] = name
    _write_store(_hosts_path(), store)
    return {"ok": True, "default": name, "base": hosts[name].get("base", "")}


def remove_host(alias: str) -> dict:
    name = str(alias or "").strip()
    store = _read_store(_hosts_path(), {"default": "", "hosts": {}})
    hosts = _hosts_map(store)
    if name not in hosts:
        raise CliError(tr(f"找不到远程主机「{name}」。", f"Remote host \"{name}\" not found."))
    hosts.pop(name, None)
    if store.get("default") == name:
        store["default"] = ""
    store["hosts"] = hosts
    _write_store(_hosts_path(), store)
    return {"ok": True, "removed": name, "default": store.get("default") or "local"}


def resolve_remote_client(host_arg: str = "") -> RemoteClient | None:
    """Return a RemoteClient if --host or default remote host is active; None means local host."""
    wanted = str(host_arg or "").strip()
    if wanted in ("local", "本机"):
        return None
    store = _read_store(_hosts_path(), {"default": "", "hosts": {}})
    hosts = _hosts_map(store)
    alias = wanted or str(store.get("default") or "")
    if not alias:
        return None
    entry = hosts.get(alias)
    if not isinstance(entry, dict) or not entry.get("base") or not entry.get("token"):
        if wanted:
            raise CliError(tr(
                f"找不到远程主机「{wanted}」。请先运行 any connect <主机地址> --name {wanted}。",
                f"Remote host \"{wanted}\" not found. Run `any connect <host-url> --name {wanted}` first.",
            ))
        return None
    return RemoteClient(entry["base"], entry["token"], alias=alias)


def connect_host(target: str, *, alias: str = "", label: str = "", poll_interval: float = 1.5,
                 max_wait: int = 300, progress=None, cancelled=None) -> dict:
    def report(message):
        if progress:
            progress(message)
        else:
            print(message, file=sys.stderr, flush=True)

    parsed = parse_connect_target(target)
    base = parsed["base"]
    clean_label = (label or "").strip() or default_cli_device_label()
    token = ""
    device_info: dict = {}

    if parsed["device_token"]:
        token = parsed["device_token"]
        status, body = _http_json(base, "/api/devices/restore", {"token": token})
        if status != 200:
            detail = body.get("error") if isinstance(body, dict) else None
            raise CliError(detail or tr("设备直连链接无效或已过期，请重新生成。", "Direct device link is invalid or expired. Generate a new one."))
        device_info = (body or {}).get("device") or {}
    elif parsed["code"]:
        status, body = _http_json(base, "/api/devices/enroll", {"code": parsed["code"], "label": clean_label})
        if status not in (200, 202) or not isinstance(body, dict):
            detail = body.get("error") if isinstance(body, dict) else None
            raise CliError(detail or tr("配对码无效或已过期。", "Pairing code is invalid or expired."))
        token = str(body.get("token") or "")
        if body.get("pending"):
            check = str(body.get("check") or "")
            pretty = f"{check[:3]} {check[3:]}" if len(check) == 6 else check
            code_id = parsed["code"].partition(".")[0]
            target_disp = _display_remote_target(base)
            report(tr(
                f"验证码 {pretty}，等待 {target_disp} 批准（或运行 any device approve {code_id} {check}）",
                f"Code {pretty}, waiting for {target_disp} (or run: any device approve {code_id} {check})",
            ))
            deadline = min(time.time() + max_wait, float(body.get("expires") or (time.time() + max_wait)))
            device_info = _wait_for_approval(base, token, deadline, poll_interval, cancelled)
        else:
            device_info = body.get("device") or {}
    else:
        status, body = _http_json(base, "/api/devices/request-login", {"label": clean_label})
        if status not in (200, 202) or not isinstance(body, dict):
            detail = body.get("error") if isinstance(body, dict) else None
            raise CliError(detail or tr("发起设备用户登录请求失败。", "Failed to start device login request."))
        token = str(body.get("token") or "")
        check = str(body.get("check") or "")
        pretty = f"{check[:3]} {check[3:]}" if len(check) == 6 else check
        target_disp = _display_remote_target(base)
        report(tr(
            f"验证码 {pretty}，等待 {target_disp} 批准（或运行 any device approve {check}）",
            f"Code {pretty}, waiting for {target_disp} (or run: any device approve {check})",
        ))
        deadline = min(time.time() + max_wait, float(body.get("expires") or (time.time() + max_wait)))
        device_info = _wait_for_approval(base, token, deadline, poll_interval, cancelled)

    if cancelled and cancelled.is_set():
        raise CliError(tr("已取消连接。", "Connection cancelled."))
    if not token:
        raise CliError(tr("主机未返回设备凭证，请检查地址或重新配对。", "Host did not return device credentials. Check the URL or pair again."))
    store = _read_store(_hosts_path(), {"default": "", "hosts": {}})
    hosts = _hosts_map(store)
    chosen_alias = (alias or "").strip() or _make_alias(parsed["hostname"], hosts)
    if chosen_alias in ("local", "本机"):
        raise CliError(tr("主机别名不能使用保留名 local。", "Host alias cannot use the reserved name \"local\"."))
    hosts[chosen_alias] = {
        "base": base,
        "token": token,
        "label": device_info.get("label") or clean_label,
        "device_id": device_info.get("id") or "",
        "updated": int(time.time()),
    }
    store["hosts"] = hosts
    _write_store(_hosts_path(), store)
    return {
        "ok": True,
        "alias": chosen_alias,
        "base": base,
        "device": device_info or {"label": clean_label},
    }


def _wait_for_approval(base: str, token: str, deadline: float, poll_interval: float, cancelled=None) -> dict:
    while time.time() < deadline:
        if cancelled is None:
            time.sleep(poll_interval)
        elif cancelled.wait(poll_interval):
            raise CliError(tr("已取消连接。", "Connection cancelled."))
        status, body = _http_json(base, "/api/devices/restore", {"token": token})
        if status == 200:
            return (body or {}).get("device") or {}
        if status == 401:
            detail = body.get("error") if isinstance(body, dict) else None
            raise CliError(detail or tr("主机已拒绝或登录请求已失效。", "Host rejected the login request or it expired."))
    raise CliError(tr("等待主机批准超时，请重新运行 any connect 发起登录。", "Timed out waiting for host approval. Run `any connect` to try again."))


def join_guest(target: str, *, name: str = "") -> dict:
    parsed = parse_guest_target(target)
    base = parsed["base"]
    store = _read_store(_guests_path(), {"active": None})
    existing = store.get("active") if isinstance(store.get("active"), dict) else None
    same_host = existing if (existing and existing.get("base") == base) else None

    if parsed["invite"]:
        device_key = (same_host or {}).get("device_key") or secrets.token_hex(32)
        guest_name = (name or "").strip() or (same_host or {}).get("name") or tr("CLI 访客", "CLI Guest")
        payload = {
            "invite": parsed["invite"],
            "device_key": device_key,
            "name": guest_name,
            "device": default_cli_device_label(),
        }
        if same_host and same_host.get("token"):
            payload["token"] = same_host["token"]
        status, body = _http_json(base, "/api/guest/redeem", payload)
        if status != 200 or not isinstance(body, dict):
            detail = body.get("error") if isinstance(body, dict) else None
            raise CliError(detail or tr("邀请链接无效、已过期或已撤销。", "Invite link is invalid, expired, or revoked."))
        token = str(body.get("token") or (same_host or {}).get("token") or "")
        contact = body.get("contact") or {}
        record = {
            "base": base,
            "token": token,
            "device_key": device_key,
            "name": contact.get("label") or guest_name,
            "room": body.get("room") or "",
            "updated": int(time.time()),
        }
        _write_store(_guests_path(), {"active": record})
        return {
            "ok": True,
            "base": base,
            "contact": contact,
            "room": body.get("room") or "",
            "rooms": body.get("rooms") or [],
        }

    # Legacy contact key
    token = parsed["key"]
    client = GuestClient(base, token)
    hello = client.call("/api/external/hello", {"client": tr("AnY CLI 游客", "AnY CLI Guest")})
    rooms_res = client.call("/api/external/rooms")
    contact = hello.get("contact") or rooms_res.get("contact") or {}
    record = {
        "base": base,
        "token": token,
        "device_key": "",
        "name": contact.get("label") or name or tr("CLI 访客", "CLI Guest"),
        "room": "",
        "updated": int(time.time()),
    }
    _write_store(_guests_path(), {"active": record})
    return {
        "ok": True,
        "base": base,
        "contact": contact,
        "rooms": rooms_res.get("rooms") or [],
    }


def leave_guest() -> dict:
    _write_store(_guests_path(), {"active": None})
    return {"ok": True}


def active_guest_client() -> tuple[GuestClient, dict]:
    store = _read_store(_guests_path(), {"active": None})
    active = store.get("active") if isinstance(store.get("active"), dict) else None
    if not active or not active.get("base") or not active.get("token"):
        raise CliError(tr(
            '当前未以游客身份加入任何会话。请先运行 any join "<邀请链接>"。',
            'Not currently joined to any room as a guest. Run `any join "<invite-url>"` first.',
        ))
    return GuestClient(active["base"], active["token"]), active
