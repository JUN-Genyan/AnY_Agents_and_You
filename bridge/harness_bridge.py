"""Client and validation helpers for the ``any-harness-bridge/1`` protocol.

The protocol is intentionally small: a trusted local Harness exposes one HTTP
JSON-RPC endpoint; AnY pairs a channel token, opens/resumes a native session,
starts turns asynchronously, polls their status and cancels them when needed.
"""
from __future__ import annotations

import glob
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Mapping

from . import common
from .common import read_json, write_json

PROTOCOL = "any-harness-bridge/1"
TRANSPORT_LOCAL_HTTP = "local-http"
AUTH_PAIRING_TOKEN = "pairing-token"

CAPABILITY_KEYS = (
    "submit_prompt",
    "observe_turn",
    "stream_progress",
    "cancel_turn",
    "resume_session",
    "native_session",
    "native_session_verify",
    "launch_app",
    "open_session",
    "set_model",
    "set_effort",
    "file_tools",
    "background_when_closed",
    "requires_user_open_session",
    "list_sessions",
    "read_session",
    "fork_session",
    "delete_session",
    "bind_existing_session",
)
EVENT_TYPES = {
    "bridge/heartbeat",
    "session/changed",
    "turn/started",
    "turn/progress",
    "turn/completed",
    "turn/failed",
    "turn/cancelled",
}
TURN_STATES = {"queued", "running", "completed", "failed", "cancelled"}
TERMINAL_TURN_STATES = {"completed", "failed", "cancelled"}
METHOD_RE = re.compile(r"^(bridge|session|turn)/[a-z][a-z_]{0,40}$")
MANIFEST_ID_RE = re.compile(r"^[a-z][a-z0-9_\-]{0,23}$")

MAX_MANIFEST_BYTES = 64 * 1024
MAX_RPC_BYTES = 1024 * 1024
MAX_TEXT_BYTES = 256 * 1024
MAX_EVENTS = 200


class BridgeError(ValueError):
    """Protocol, transport or trust failure safe to show in the owner UI."""

    def __init__(self, message: str, code: str | int = "protocol") -> None:
        super().__init__(message)
        self.code = code


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def _object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BridgeError(name + "必须是 JSON 对象")
    return value


def _text(value: Any, name: str, *, minimum: int = 0, maximum: int = 2000) -> str:
    if not isinstance(value, str) or len(value) < minimum or len(value) > maximum or "\x00" in value:
        raise BridgeError(name + "格式不正确")
    return value


def validate_endpoint(url: str) -> str:
    """Return a canonical local HTTP endpoint or reject it.

    v1 is deliberately loopback-only. A remote harness must use the member
    connector or another authenticated transport; a manifest must not turn an
    unauthenticated scan into traffic toward arbitrary network addresses.
    """
    value = _text(url.strip(), "transport.url", minimum=1, maximum=2000)
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError as error:
        raise BridgeError("transport.url 不是有效地址") from error
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise BridgeError("transport.url 必须是 HTTP / HTTPS 地址")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise BridgeError("transport.url 不能包含用户名、密码、查询串或片段")
    host = parsed.hostname.strip("[]").lower()
    loopback = host == "localhost"
    if not loopback:
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
    if not loopback:
        raise BridgeError("any-harness-bridge/1 的 local-http 只允许本机回环地址")
    return value.rstrip("/")


def validate_capabilities(value: Any, name: str = "capabilities") -> dict[str, bool]:
    raw = _object(value, name)
    unknown = sorted(set(raw) - set(CAPABILITY_KEYS))
    if unknown:
        raise BridgeError(name + "包含未知能力：" + "、".join(unknown[:5]))
    if any(not isinstance(v, bool) for v in raw.values()):
        raise BridgeError(name + "的每一项必须是布尔值")
    return {key: bool(raw.get(key, False)) for key in CAPABILITY_KEYS}


def validate_manifest(data: Any) -> dict[str, Any]:
    raw = _object(data, "manifest")
    if raw.get("protocol") != PROTOCOL:
        raise BridgeError("manifest.protocol 必须是 " + PROTOCOL)
    name = _text(raw.get("name"), "name", minimum=1, maximum=80).strip()
    version = _text(raw.get("version"), "version", minimum=1, maximum=80).strip()
    transport = _object(raw.get("transport"), "transport")
    if transport.get("type") != TRANSPORT_LOCAL_HTTP:
        raise BridgeError("transport.type 必须是 local-http")
    endpoint = validate_endpoint(str(transport.get("url") or ""))
    auth = _object(raw.get("auth"), "auth")
    if auth.get("type") != AUTH_PAIRING_TOKEN:
        raise BridgeError("auth.type 必须是 pairing-token")
    capabilities = validate_capabilities(raw.get("capabilities") or {})
    result: dict[str, Any] = {
        "protocol": PROTOCOL,
        "name": name,
        "version": version,
        "transport": {"type": TRANSPORT_LOCAL_HTTP, "url": endpoint},
        "auth": {"type": AUTH_PAIRING_TOKEN},
        "capabilities": capabilities,
    }
    if raw.get("id") is not None:
        contact_id = str(raw.get("id") or "").strip().lower()
        if not MANIFEST_ID_RE.fullmatch(contact_id):
            raise BridgeError("id 只能是 a-z 开头、小写字母数字和 - _，最长 24 个字")
        result["id"] = contact_id
    for key in ("label", "color", "letter"):
        if isinstance(raw.get(key), str) and raw[key].strip():
            result[key] = raw[key].strip()[:80]
    return result


def manifest_fingerprint(data: Mapping[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def manifest_dirs() -> list[str]:
    override = os.environ.get("ANY_HARNESS_MANIFEST_DIR", "").strip()
    if override:
        return [os.path.abspath(os.path.expandvars(os.path.expanduser(part)))
                for part in override.split(os.pathsep) if part.strip()]
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        return [os.path.join(base, "AnY", "harnesses")]
    if sys.platform == "darwin":
        return [os.path.join(os.path.expanduser("~"), "Library", "Application Support", "AnY", "harnesses")]
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return [os.path.join(base, "any", "harnesses")]


def load_manifest_file(path: str) -> dict[str, Any]:
    try:
        size = os.path.getsize(path)
        if size > MAX_MANIFEST_BYTES:
            raise BridgeError("manifest 文件过大")
        with open(path, "rb") as stream:
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
    except BridgeError:
        raise
    except OSError as error:
        raise BridgeError("无法读取 manifest：" + os.path.basename(path)) from error
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise BridgeError("manifest 不是有效 JSON：" + os.path.basename(path)) from error
    return validate_manifest(data)


def scan_manifests(dirs: list[str] | None = None) -> list[dict[str, Any]]:
    """Read candidate manifests without executing anything referenced by them."""
    rows: list[dict[str, Any]] = []
    for directory in dirs or manifest_dirs():
        for path in sorted(glob.glob(os.path.join(directory, "*.json"))):
            row: dict[str, Any] = {"path": os.path.abspath(path), "valid": False}
            try:
                with open(path, "rb") as stream:
                    original = stream.read(MAX_MANIFEST_BYTES + 1)
                raw_data = json.loads(original.decode("utf-8"))
                manifest = validate_manifest(raw_data)
                row.update(valid=True, manifest=manifest, raw=raw_data,
                           fingerprint=manifest_fingerprint(raw_data))
            except (OSError, UnicodeDecodeError, ValueError, BridgeError) as error:
                row["error"] = str(error)
            rows.append(row)
    return rows


def _trust_path() -> str:
    return os.path.join(common.LOG_DIR, "harness_bridge_trust.json")


def trusted_rows() -> dict[str, Any]:
    data = read_json(_trust_path()) or {}
    return data if isinstance(data, dict) else {}


def is_trusted(fingerprint: str) -> bool:
    row = trusted_rows().get(fingerprint)
    return isinstance(row, dict) and row.get("trusted") is True


def trust_manifest(path: str) -> dict[str, Any]:
    real = os.path.realpath(os.path.abspath(path))
    roots = [os.path.realpath(os.path.abspath(d)) for d in manifest_dirs()]
    if not any(real == root or real.startswith(root + os.sep) for root in roots):
        raise BridgeError("只能信任 Harness 清单目录内的 manifest 文件")
    path = real
    with open(path, "rb") as stream:
        raw_bytes = stream.read(MAX_MANIFEST_BYTES + 1)
    try:
        raw_data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise BridgeError("manifest 不是有效 JSON，不能信任") from error
    manifest = validate_manifest(raw_data)
    fingerprint = manifest_fingerprint(raw_data)
    rows = trusted_rows()
    rows[fingerprint] = {
        "trusted": True,
        "trusted_at": time.time(),
        "name": manifest["name"],
        "version": manifest["version"],
        "endpoint": manifest["transport"]["url"],
        "path": os.path.abspath(path),
    }
    os.makedirs(common.LOG_DIR, exist_ok=True)
    write_json(_trust_path(), rows)
    return {"fingerprint": fingerprint, "manifest": manifest}


def load_trusted_manifest(path: str) -> tuple[dict[str, Any], str]:
    """Re-read a manifest and require its fingerprint to be trusted.

    Pairing must never rely on a stale scan snapshot: the file is re-read at
    connect time, and a silently edited manifest fails closed.
    """
    with open(path, "rb") as stream:
        raw_bytes = stream.read(MAX_MANIFEST_BYTES + 1)
    try:
        raw_data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise BridgeError("manifest 不是有效 JSON") from error
    manifest = validate_manifest(raw_data)
    fingerprint = manifest_fingerprint(raw_data)
    if not is_trusted(fingerprint):
        raise BridgeError("此 Harness 清单尚未信任或内容已被修改，请重新确认信任")
    return manifest, fingerprint


def validate_hello(data: Any) -> dict[str, Any]:
    raw = _object(data, "bridge/hello result")
    if raw.get("protocol") != PROTOCOL:
        raise BridgeError("Harness 返回的协议版本不是 " + PROTOCOL)
    result = {
        "protocol": PROTOCOL,
        "name": _text(raw.get("name"), "hello.name", minimum=1, maximum=80).strip(),
        "version": _text(raw.get("version"), "hello.version", minimum=1, maximum=80).strip(),
        "adapter_api": int(raw.get("adapter_api") or 1),
        "capabilities": validate_capabilities(raw.get("capabilities") or {}),
    }
    if result["adapter_api"] != 1:
        raise BridgeError("Harness adapter_api 版本不受支持")
    return result


def validate_event(data: Any) -> dict[str, Any]:
    raw = _object(data, "event")
    event_type = _text(raw.get("type"), "event.type", minimum=1, maximum=80)
    if event_type not in EVENT_TYPES:
        raise BridgeError("Harness 返回了未知事件类型 " + event_type)
    seq = raw.get("seq")
    if not isinstance(seq, int) or seq < 0:
        raise BridgeError("event.seq 必须是非负整数")
    event = dict(raw)
    event["type"] = event_type
    event["seq"] = seq
    if event.get("text") is not None:
        event["text"] = _text(event.get("text"), "event.text", maximum=16000)
    return event


def validate_turn_status(data: Any) -> dict[str, Any]:
    raw = _object(data, "turn/status result")
    state = str(raw.get("state") or "")
    if state not in TURN_STATES:
        raise BridgeError("turn/status 返回了未知状态")
    result = dict(raw)
    result["state"] = state
    result["task_id"] = _text(raw.get("task_id"), "task_id", minimum=1, maximum=200)
    result["lease"] = _text(raw.get("lease"), "lease", minimum=1, maximum=300)
    result["turn_id"] = _text(raw.get("turn_id"), "turn_id", minimum=1, maximum=200)
    result["session"] = str(raw.get("session") or "")[:300]
    result["text"] = str(raw.get("text") or "")
    if len(result["text"].encode("utf-8")) > MAX_TEXT_BYTES:
        raise BridgeError("turn/status 返回的文本过长")
    result["ok"] = bool(raw.get("ok"))
    if state == "completed" and (not result["ok"] or not result["text"].strip()):
        raise BridgeError("turn/completed 缺少 ok=true 或非空 text")
    events = raw.get("events") or []
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise BridgeError("turn/status events 格式不正确")
    result["events"] = [validate_event(event) for event in events]
    cursor = raw.get("cursor", 0)
    if not isinstance(cursor, int) or cursor < 0:
        raise BridgeError("turn/status cursor 必须是非负整数")
    result["cursor"] = cursor
    return result


class BridgeClient:
    """Small JSON-RPC 2.0 client for one loopback Harness endpoint."""

    def __init__(self, endpoint: str, token: str = "", *, timeout: float = 10.0) -> None:
        self.endpoint = validate_endpoint(endpoint)
        self.token = token
        self.timeout = timeout

    def _redact(self, message: str) -> str:
        return message.replace(self.token, "[redacted]") if self.token else message

    def call(self, method: str, params: Mapping[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        if not METHOD_RE.fullmatch(method):
            raise BridgeError("协议方法名不正确")
        request_id = uuid.uuid4().hex
        body = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params or {})},
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(body) > MAX_RPC_BYTES:
            raise BridgeError("协议请求过大")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout or self.timeout) as response:
                raw = response.read(MAX_RPC_BYTES + 1)
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = error.read(4096).decode("utf-8", "replace")
            except (OSError, UnicodeError):   # Expected: best-effort cleanup/probe; failure safely falls back.
                pass
            if error.code in (401, 403):
                raise BridgeError("Harness 拒绝了通道密钥，请重新配对", error.code) from error
            if 300 <= error.code < 400:
                raise BridgeError("Harness 地址发生重定向；local-http 不允许重定向", error.code) from error
            raise BridgeError(self._redact("Harness 返回 HTTP %d：%s" % (error.code, detail[:200])), error.code) from error
        except urllib.error.URLError as error:
            reason = error.reason
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise BridgeError("Harness HTTPS 证书验证失败") from error
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise BridgeError("等待 Harness 回复超时") from error
            raise BridgeError("无法连接 Harness 服务，请确认它仍在本机运行") from error
        except (TimeoutError, OSError, ValueError) as error:
            raise BridgeError("无法连接 Harness 服务或读取回复失败") from error
        if len(raw) > MAX_RPC_BYTES:
            raise BridgeError("Harness 回复过大")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise BridgeError("Harness 回复不是有效 JSON-RPC") from error
        response = _object(data, "JSON-RPC response")
        if response.get("jsonrpc") != "2.0" or response.get("id") != request_id:
            raise BridgeError("Harness 回复的 JSON-RPC id 不匹配")
        if "error" in response:
            rpc_err = _object(response.get("error"), "JSON-RPC error")
            message = _text(rpc_err.get("message"), "error.message", minimum=1, maximum=1000)
            raise BridgeError(self._redact(message), rpc_err.get("code", "harness"))
        result = _object(response.get("result"), "JSON-RPC result")
        return result


def client_from_spec(spec: Mapping[str, Any], *, timeout: float = 10.0) -> BridgeClient:
    return BridgeClient(str(spec.get("endpoint") or ""), str(spec.get("token") or ""), timeout=timeout)


def hello(client: BridgeClient) -> dict[str, Any]:
    return validate_hello(client.call("bridge/hello", {}))


def capabilities(client: BridgeClient) -> dict[str, bool]:
    result = client.call("bridge/capabilities", {})
    return validate_capabilities(result.get("capabilities") or result)


def list_sessions(client: BridgeClient, *, workdir: str = "", limit: int = 50) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"limit": max(1, min(200, int(limit or 50)))}
    if workdir:
        params["workdir"] = str(workdir)
    result = client.call("session/list", params)
    rows = result.get("sessions")
    if not isinstance(rows, list):
        raise BridgeError("session/list 返回格式不正确")
    return [dict(item) for item in rows if isinstance(item, dict)]


def read_session(client: BridgeClient, *, session_id: str) -> dict[str, Any]:
    sid = _text(session_id, "session_id", minimum=1, maximum=300)
    return client.call("session/read", {"session_id": sid})


def fork_session(client: BridgeClient, *, session_id: str) -> str:
    sid = _text(session_id, "session_id", minimum=1, maximum=300)
    result = client.call("session/fork", {"session_id": sid})
    new_sid = _text(result.get("session_id") or result.get("session") or "", "session_id", minimum=1, maximum=300)
    if new_sid == sid:
        raise BridgeError("session/fork 未返回独立的新会话 ID")
    return new_sid


def delete_session(client: BridgeClient, *, session_id: str) -> dict[str, Any]:
    sid = _text(session_id, "session_id", minimum=1, maximum=300)
    return client.call("session/delete", {"session_id": sid})


def pair(client: BridgeClient, *, token: str, contact_id: str, label: str) -> dict[str, Any]:
    result = client.call("bridge/pair", {
        "token": token,
        "contact": {"id": contact_id, "label": label},
        "channel": {"type": "owner-local", "protocol": PROTOCOL},
    })
    if result.get("accepted") is not True:
        raise BridgeError("Harness 没有接受配对")
    return dict(result)


def open_session(client: BridgeClient, params: Mapping[str, Any]) -> dict[str, Any]:
    result = client.call("session/open", params)
    session = _text(result.get("session"), "session", minimum=1, maximum=300)
    return dict(result, session=session, resumed=bool(result.get("resumed")))


def start_turn(client: BridgeClient, params: Mapping[str, Any]) -> dict[str, Any]:
    result = client.call("turn/start", params)
    if result.get("accepted") is not True:
        raise BridgeError("Harness 没有接受任务")
    turn_id = _text(result.get("turn_id"), "turn_id", minimum=1, maximum=200)
    return dict(result, turn_id=turn_id)


def turn_status(client: BridgeClient, *, task_id: str, lease: str, turn_id: str, cursor: int = 0) -> dict[str, Any]:
    return validate_turn_status(client.call("turn/status", {
        "task_id": task_id, "lease": lease, "turn_id": turn_id, "cursor": cursor,
    }))


def cancel_turn(client: BridgeClient, *, task_id: str, lease: str, turn_id: str) -> dict[str, Any]:
    result = client.call("turn/cancel", {"task_id": task_id, "lease": lease, "turn_id": turn_id})
    return dict(result)


def close_session(client: BridgeClient, session: str) -> None:
    if session:
        client.call("session/close", {"session": session})


def room_payload(room: Any) -> dict[str, Any]:
    return {
        "id": str(getattr(room, "id", "") or ""),
        "title": str(room.title() if hasattr(room, "title") else ""),
        "goal": str(room.goal() if hasattr(room, "goal") else ""),
        "workdir": str(room.workdir() if hasattr(room, "workdir") else os.getcwd()),
    }


def member_payload(pid: str, spec: Mapping[str, Any]) -> dict[str, Any]:
    return {"id": pid, "label": str(spec.get("label") or pid)}


def turn_params(pid: str, spec: Mapping[str, Any], prompt: str, session: str, mode: str, room: Any,
                *, task_id: str, lease: str, timeout_sec: int, images: tuple = ()) -> dict[str, Any]:
    permissions: dict[str, Any] = {}
    if room is not None:
        from . import access
        permissions = dict(access.permissions(room, pid))
    model, effort = room.effective_models(pid) if room is not None else tuple(spec.get("default") or ("", ""))
    return {
        "task_id": task_id,
        "lease": lease,
        "room": room_payload(room) if room is not None else {"id": "", "title": "连接验证", "goal": "验证连接", "workdir": ""},
        "member": member_payload(pid, spec),
        "prompt": prompt,
        "mode": mode,
        "model": model or "",
        "effort": effort or "",
        "permissions": permissions,
        "timeout_sec": int(timeout_sec),
        "allow_work": bool(mode == "work" and permissions.get("work")),
        "session": {"id": session or "", "binding_version": None},
        "images": [str(p) for p in images or ()],
    }


def verify_roundtrip(spec: Mapping[str, Any], *, timeout: float = 20.0, poll_interval: float = 0.1) -> str:
    """Run the evidence-based connection check required before marking ready."""
    pid = str(spec.get("id") or "harness")
    client = client_from_spec(spec, timeout=5)
    hello_result = hello(client)
    caps = hello_result["capabilities"]
    if not caps.get("submit_prompt"):
        raise BridgeError("Harness 未声明 submit_prompt，不能自动回复")
    session = ""
    turn_id = ""
    task_id = "probe-" + secrets.token_urlsafe(12)
    lease = secrets.token_urlsafe(24)
    try:
        opened = open_session(client, {
            "session": "",
            "room": {"id": "", "title": "连接验证", "goal": "验证连接", "workdir": ""},
            "member": member_payload(pid, spec),
            "mode": "discuss",
            "permissions": {"read": True, "post": True, "trigger": False, "board": False, "files": False, "work": False},
        })
        session = opened["session"]
        accepted = start_turn(client, turn_params(
            pid, spec,
            "这是 AnY 的 any-harness-bridge/1 连接验证。请仅回复：连接成功。不要执行工具或修改文件。",
            session, "discuss", None, task_id=task_id, lease=lease, timeout_sec=int(timeout),
        ))
        turn_id = accepted["turn_id"]
        deadline = time.monotonic() + timeout
        cursor = 0
        while time.monotonic() < deadline:
            status = turn_status(client, task_id=task_id, lease=lease, turn_id=turn_id, cursor=cursor)
            cursor = status["cursor"]
            if status["state"] == "completed":
                return "协议握手、配对、会话打开和真实任务回环均已通过。"
            if status["state"] in ("failed", "cancelled"):
                raise BridgeError("验证任务未成功完成：" + str(status.get("error") or status["state"]))
            time.sleep(poll_interval)
        try:
            cancel_turn(client, task_id=task_id, lease=lease, turn_id=turn_id)
        except BridgeError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass
        raise BridgeError("验证任务超时，未收到完成结果")
    finally:
        if session:
            try:
                close_session(client, session)
            except BridgeError:   # Expected: best-effort cleanup/probe; failure safely falls back.
                pass


def call_turn(pid: str, spec: Mapping[str, Any], prompt: str, session_id: str | None,
              mode: str, room: Any, images: tuple = ()) -> tuple[bool, str, str | None, list[Any]]:
    """Execute one room turn through a bridge Harness.

    The room scheduler already serializes turns per contact. This function keeps
    polling so cancellation remains responsive even though the Harness owns the
    actual model process.
    """
    from .common import timeout_for

    client = client_from_spec(spec, timeout=10)
    hello(client)
    idle, total = timeout_for(mode, pid)
    task_id = "turn-" + secrets.token_urlsafe(18)
    lease = secrets.token_urlsafe(24)
    opened = open_session(client, {
        "session": session_id or "",
        "room": room_payload(room),
        "member": member_payload(pid, spec),
        "mode": mode,
    })
    session = opened["session"]
    if session_id and session != session_id:
        try:
            close_session(client, session)
        except BridgeError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass
        return False, "%s 无法接续原会话，已保留原绑定。要新开请先重置会话接续。" % pid, session_id, []
    params = turn_params(pid, spec, prompt, session, mode, room, task_id=task_id, lease=lease, timeout_sec=total, images=images)
    accepted = start_turn(client, params)
    turn_id = accepted["turn_id"]
    deadline = time.monotonic() + total
    idle_deadline = time.monotonic() + idle
    from .drivers import extract_ctx_usage
    ctx_res: dict[str, Any] = {}
    cursor = 0
    cancelled = False
    while time.monotonic() < deadline:
        if room is not None and (
            pid in getattr(room, "state", {}).get("stopped", set())
            or (hasattr(room, "turn_recalled") and room.turn_recalled(pid))
            or (hasattr(room, "turn_revoked") and room.turn_revoked(pid))
        ):
            cancelled = True
            break
        try:
            status = turn_status(client, task_id=task_id, lease=lease, turn_id=turn_id, cursor=cursor)
        except BridgeError as error:
            return False, "%s 的桥接服务连接失败：%s" % (pid, error), session, []
        cursor = status["cursor"]
        extract_ctx_usage(status, ctx_res)
        for event in status["events"]:
            extract_ctx_usage(event, ctx_res)
            if room is not None and event.get("type") in {"turn/progress", "bridge/heartbeat"} and event.get("text"):
                room.push_live(pid, {"live": str(event.get("text") or "")})
        if status["events"]:
            idle_deadline = time.monotonic() + idle
        state = status["state"]
        if state == "completed":
            if room is not None and (ctx_res.get("ctx_used") or ctx_res.get("ctx_ratio")) and hasattr(room, "note_ctx"):
                room.note_ctx(pid, ctx_res)
            return True, status["text"], status.get("session") or session, []
        if state == "failed":
            return False, str(status.get("error") or "%s 的 Harness 任务失败" % pid), status.get("session") or session, []
        if state == "cancelled":
            return False, "%s 被你打断了" % pid, status.get("session") or session, []
        if time.monotonic() >= idle_deadline:
            cancelled = True
            break
        time.sleep(0.5)
    if cancelled or time.monotonic() >= deadline:
        try:
            cancel_turn(client, task_id=task_id, lease=lease, turn_id=turn_id)
        except BridgeError:   # Expected: best-effort cleanup/probe; failure safely falls back.
            pass
    if cancelled:
        return False, "%s 被你打断了" % pid, session, []
    return False, "%s 的 Harness 任务超时" % pid, session, []
