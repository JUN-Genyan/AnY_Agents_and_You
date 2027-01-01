# -*- coding: utf-8 -*-
r"""参与者注册表：会议室里能有哪些 AI、每一个怎么叫。

内置两套专门的驱动（写在 agents.py 里）：
    claude  driver=claude   每轮起一个 claude -p --resume <会话>，读 stream-json
    codex   driver=codex    每轮通过独立的 codex app-server 以 JSON-RPC 接续原生会话
别的厂商不用改代码，写一段配置就行，驱动两种：
    cli     起一个命令行程序，读它的输出（大多数 CLI 都能这么接）
    http    把这一轮 POST 给你的服务，你回一句（自己的 harness 最省事，见 docs/PROVIDERS.md）

配置从这几个地方读，按顺序，同 id 的后面的覆盖前面的：
    1. bridge\presets\*.json      仓库自带的内置预置
    2. <数据目录>\agents.d\*.json  用户加的，一个 agent 一个文件
    3. <数据目录>\agents.json      {"agents": [...]} 一个文件写几个
    4. 环境变量 ROUNDTABLE_AGENTS 指的目录或文件（放在最后，方便测试和覆盖）

加载后 common.AIS 会被原地改成当前启用的 id 列表（别的模块 import 到的是同一个 list 对象，所以不用改 import）。
"""
import copy, glob, json, os, re, shutil, threading, time
from typing import Any
from urllib.parse import urlsplit

from . import common, pal
from .common import find_executable, get_logger, read_json, resolve_cmd, write_json

_DEFAULT_FIND_EXECUTABLE = find_executable

logger = get_logger(__name__)

HERE = os.path.dirname(os.path.abspath(__file__))
PRESET_DIR = os.path.join(HERE, "presets")
SHORTCUT_CACHE_MAX = 128

# 参与者 id：@ 得打出来，别用空格和符号；不能跟会议室自己的身份撞
ID_RE = re.compile(r"^[a-z][a-z0-9_\-]{0,23}$")
RESERVED = {"user", "system", "me", "room", "bridge"}
CANT_MENTION = ("用户", "user")          # @用户 是叫人，不给 agent 用
LEGACY_DIRECT_ERROR = "API Key 直连模型功能已取消；旧联系人已跳过，配置未被修改"

COLORS = ["#d97757", "#10a37f", "#4285f4", "#a855f7", "#f59e0b", "#06b6d4", "#ec4899", "#84cc16"]

# 每个 driver 支持的能力；配置里没写的按这个来
DRIVER_CAPS = {
    "claude": {"images": True, "native_compact": True, "handoff": True, "tools": True, "edits": True},
    "codex": {"images": True, "native_compact": True, "handoff": True, "tools": True, "edits": True},
    "acp": {"images": True, "native_compact": False, "handoff": False, "tools": False, "edits": True},
    "cli": {"images": False, "native_compact": False, "handoff": False, "tools": False, "edits": False},
    "http": {"images": False, "native_compact": False, "handoff": False, "tools": False, "edits": False},
    "bridge": {"images": True, "native_compact": False, "handoff": False, "tools": False, "edits": False},
    # 会外参与者：会议室不叫它，它自己经 /api/post 或 MCP 进来发言（IDE 里的 agent 都是这种）
    "external": {"images": True, "native_compact": False, "handoff": False, "tools": False, "edits": False},
}

class _Catalog:
    def __init__(self):
        self.specs: dict[str, dict[str, Any]] = {}
        self.errors: list[str] = []
        self.loaded = False


def _catalog() -> _Catalog:
    return common.app_context().service("registry", _Catalog)


_lock = threading.RLock()


def _locker():
    return _lock


def builtin():
    """内置的两个：跟原来一样，只是现在也走注册表。"""
    return [
        {"id": "claude", "label": "Claude", "letter": "C", "color": COLORS[0], "driver": "claude",
         "bin": ["claude"], "models": [], "default": ["claude-opus-5-5", "medium"],
         "efforts": ["low", "medium", "high", "xhigh", "max"], "builtin": True},
        {"id": "codex", "label": "Codex", "letter": "X", "color": COLORS[1], "driver": "codex",
         "bin": ["codex"], "models": [], "default": ["gpt-6.1-sol", "medium"],
         "efforts": ["low", "medium", "high"], "builtin": True},
    ]


def _start_menu_dirs():
    """开始菜单的「程序」目录（当前用户 + 所有用户），检测桌面端装没装用。"""
    return pal.start_menu_dirs()


def _shortcut_target(path, modified_ns, size):
    """Resolve a Windows shortcut without launching its target; cache only its path."""
    return pal.resolve_shortcut_target(path, modified_ns, size)


def _shortcut_target_path(path):
    try:
        stat = os.stat(path)
        target = _shortcut_target(path, stat.st_mtime_ns, stat.st_size)
        expanded = os.path.expandvars(target) if target else ""
        return expanded if (expanded and os.path.isfile(expanded)) else None
    except OSError:
        return None


def _shortcut_target_exists(path):
    return bool(_shortcut_target_path(path))


_SHORTCUT_INDEX_LOCK = threading.Lock()
_SHORTCUT_INDEX: tuple[tuple[str, ...], float, dict[str, list[str]]] = ((), 0.0, {})
_SHORTCUT_INDEX_TTL = 15.0


def _start_menu_shortcut_index() -> dict[str, list[str]]:
    global _SHORTCUT_INDEX
    dirs = tuple(_start_menu_dirs())
    now = time.monotonic()
    with _SHORTCUT_INDEX_LOCK:
        if _SHORTCUT_INDEX[0] == dirs and now - _SHORTCUT_INDEX[1] < _SHORTCUT_INDEX_TTL:
            return _SHORTCUT_INDEX[2]
    index: dict[str, list[str]] = {}
    for base in dirs:
        for root, _, files in os.walk(base):
            for filename in files:
                low = filename.lower()
                if low.endswith(".lnk"):
                    index.setdefault(low, []).append(os.path.join(root, filename))
    with _SHORTCUT_INDEX_LOCK:
        _SHORTCUT_INDEX = (dirs, now, index)
    return index


def _shortcut_present_path(name):
    """Return existing target executable path for a Start Menu shortcut, if valid."""
    wanted = (str(name).strip() + ".lnk").lower()
    for lnk in _start_menu_shortcut_index().get(wanted, ()):
        if _shortcut_target_exists(lnk):
            return _shortcut_target_path(lnk) or lnk
    return None


def _shortcut_present(name):
    """A shortcut counts only while its target exists, including custom install drives."""
    return bool(_shortcut_present_path(name))


def _detected(spec):
    """检测实际程序文件或指向现存程序的快捷方式。"""
    desktop_path = (spec.get("desktop") or {}).get("path")
    for p in ([desktop_path] if desktop_path else []) + list(spec.get("detect") or []):
        try:
            path = os.path.expandvars(os.path.expanduser(p))
            if os.path.isfile(path):
                return True
            if pal.is_macos() and path.lower().endswith(".app") and os.path.isfile(
                os.path.join(path, "Contents", "Info.plist")
            ):
                return True
        except Exception as error:
            logger.debug("Registry path check failed for %s: %s", p, error)
    for name in spec.get("shortcuts") or []:
        try:
            if _shortcut_present(name):
                return True
        except Exception as error:
            logger.debug("Registry shortcut check failed for %s: %s", name, error)
    return False


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [str(x) for x in v if isinstance(x, (str, int, float)) and str(x) != ""]
    return []


def _upgrade_legacy_antigravity(raw: dict[str, Any]) -> dict[str, Any]:
    """将早期自动发现生成的 antigravity `-p {prompt}` 配置升级为 stream-json stdin 预置，避免 Windows WinError 206。"""
    if str(raw.get("id") or "").strip().lower() != "antigravity":
        return raw
    if str(raw.get("driver") or "cli").strip().lower() != "cli":
        return raw
    raw_args = raw.get("args")
    args_obj = raw_args if isinstance(raw_args, dict) else {}
    new_args = _as_list(args_obj.get("new"))
    if new_args and not any("{prompt}" in x or x in ("-p", "--print") for x in new_args):
        return raw
    preset = read_json(os.path.join(HERE, "presets", "antigravity.json"))
    if not isinstance(preset, dict):
        return raw
    merged = dict(preset)
    bins = list(dict.fromkeys(_as_list(raw.get("bin")) + _as_list(preset.get("bin"))))
    if bins:
        merged["bin"] = bins
    for k in ("label", "color", "default", "default_join", "default_permissions",
              "desktop", "enabled", "source", "settings_fields"):
        if raw.get(k) is not None and raw.get(k) != [] and raw.get(k) != {}:
            merged[k] = raw[k]
    return merged


def http_origin(url: str) -> tuple[str, str, int]:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("driver=http 的 endpoint 必须是有效的 http/https 地址")
    port = parsed.port
    return parsed.scheme, parsed.hostname, port if port is not None else (443 if parsed.scheme == "https" else 80)


def _norm(raw, idx=0):
    """把一段配置规整成能用的一版。字段不对就抛 ValueError（调用方决定是跳过还是报错）。"""
    if not isinstance(raw, dict):
        raise ValueError("配置得是一个对象")
    raw = _upgrade_legacy_antigravity(raw)
    pid = str(raw.get("id") or "").strip().lower()
    if not ID_RE.match(pid):
        raise ValueError("id 只能是 a-z 开头、小写字母数字和 - _，最长 24 个字：%r" % (raw.get("id"),))
    if pid in RESERVED:
        raise ValueError("id %r 是会议室自己用的名字" % pid)
    driver = str(raw.get("driver") or "cli").strip().lower()
    if driver == "direct":
        raise ValueError(LEGACY_DIRECT_ERROR)
    if driver not in DRIVER_CAPS:
        raise ValueError("driver 只能是 claude / codex / acp / cli / http / bridge / external，给的是 %r" % driver)
    if raw.get("kind") == "user" and driver != "external":
        raise ValueError("用户联系人应使用 external 接入方式")

    caps = dict(DRIVER_CAPS[driver])
    rc = raw.get("caps")
    if isinstance(rc, dict):
        for k in caps:
            if isinstance(rc.get(k), bool):
                caps[k] = rc[k]
    caps["tools"] = caps["tools"] and driver in ("claude", "codex")
    if caps["handoff"] and driver not in ("claude", "codex") and not str(raw.get("handoff") or ""):
        caps["handoff"] = False      # 非内置的要说清"在终端里怎么接着聊"，说不清就不给这个按钮

    raw_args = raw.get("args")
    args = raw_args if isinstance(raw_args, dict) else {}
    arg = {}
    for k in ("base", "read", "work", "new", "resume", "model", "effort", "title", "acp"):
        arg[k] = _as_list(args.get(k))

    raw_parse = raw.get("parse")
    parse = raw_parse if isinstance(raw_parse, dict) else {}
    ptype = str(parse.get("type") or "text").strip().lower()
    if ptype not in ("text", "json", "ndjson"):
        raise ValueError("parse.type 只能是 text / json / ndjson")
    flt = parse.get("filter")
    if not isinstance(flt, dict):
        flt = {}

    spec = {
        "id": pid,
        "label": str(raw.get("label") or pid).strip()[:40] or pid,
        "letter": (str(raw.get("letter") or pid[:1]).strip() or "?")[:2].upper(),
        "color": str(raw.get("color") or COLORS[idx % len(COLORS)]),
        "driver": driver,
        "kind": "user" if raw.get("kind") == "user" else "agent",
        "bin": _as_list(raw.get("bin")),
        "detect": _as_list(raw.get("detect")),
        "shortcuts": _as_list(raw.get("shortcuts")),
        "args": arg,
        "prompt": str(raw.get("prompt") or ("stdin" if driver == "claude" else "arg")).strip().lower(),
        "images": _as_list(raw.get("images")),
        "env": {str(k): str(v) for k, v in (raw.get("env") or {}).items()} if isinstance(raw.get("env"), dict) else {},
        "parse": {"type": ptype,
                  "text": str(parse.get("text") or ""),
                  "session": str(parse.get("session") or ""),
                  "session_regex": str(parse.get("session_regex") or ""),
                  "filter": {str(k): v for k, v in flt.items()},
                  "join": str(parse.get("join") if parse.get("join") is not None else "\n")},
        "context": str(raw.get("context") or "delta").strip().lower(),
        "desktop": dict(raw.get("desktop") or {}) if isinstance(raw.get("desktop"), dict) else {},
        "default_join": raw.get("default_join") if isinstance(raw.get("default_join"), bool) else None,
        "default_permissions": dict(raw.get("default_permissions") or {}) if isinstance(raw.get("default_permissions"), dict) else {},
        "models": _as_list(raw.get("models")),
        "efforts": _as_list(raw.get("efforts")),
        "model_efforts": {str(k): _as_list(v) for k, v in (raw.get("model_efforts") or {}).items()}
                         if isinstance(raw.get("model_efforts"), dict) else {},
        "context_window": int(raw["context_window"])
                          if isinstance(raw.get("context_window"), int) and not isinstance(raw.get("context_window"), bool) and raw["context_window"] > 0
                          else None,
        "model_context_windows": {str(k): int(v) for k, v in (raw.get("model_context_windows") or {}).items()
                                  if str(k).strip() and isinstance(v, int) and not isinstance(v, bool) and v > 0}
                                 if isinstance(raw.get("model_context_windows"), dict) else {},
        "default": _as_list(raw.get("default"))[:2] or ["", ""],
        "caps": caps,
        "handoff": str(raw.get("handoff") or ""),
        "endpoint": str(raw.get("endpoint") or "").strip(),
        "token": str(raw.get("token") or ""),
        "headers": {str(k): str(v) for k, v in (raw.get("headers") or {}).items()} if isinstance(raw.get("headers"), dict) else {},
        "bridge": copy.deepcopy(raw.get("bridge") or {}) if isinstance(raw.get("bridge"), dict) else {},
        "builtin": bool(raw.get("builtin")),
        "verified": bool(raw.get("verified", driver in ("claude", "codex"))),
        "user": False,                      # 是不是用户自己在界面上加的（load 里按来源标）
        "note": str(raw.get("note") or ""),
        "enabled": None,      # 下面按 bin 能不能找到决定，配置里写了就听配置的
        "cli_available": False,
        "source": str(raw.get("source") or ""),
        "settings_fields": list(raw.get("settings_fields") or []),
        "identity_kind": str(raw.get("identity_kind") or ""),
        "account_id": str(raw.get("account_id") or ""),
        "account_handle": str(raw.get("account_handle") or ""),
    }
    while len(spec["default"]) < 2:
        spec["default"].append("")
    if spec["prompt"] not in ("stdin", "arg"):
        spec["prompt"] = "arg"
    if spec["context"] not in ("delta", "full"):
        spec["context"] = "delta"
    if driver == "http":
        http_origin(spec["endpoint"])
    if driver == "bridge":
        if not spec["endpoint"]:
            raise ValueError("driver=bridge 得写 endpoint")
        from . import harness_bridge
        try:
            spec["endpoint"] = harness_bridge.validate_endpoint(spec["endpoint"])
        except ValueError as error:
            raise ValueError(str(error)) from error
        if spec["bridge"].get("protocol") not in (None, "", harness_bridge.PROTOCOL):
            raise ValueError("bridge.protocol 必须是 " + harness_bridge.PROTOCOL)
    if str(raw.get("http_protocol") or "").strip():
        raise ValueError(LEGACY_DIRECT_ERROR)
    if driver in ("cli", "acp") and not spec["bin"]:
        raise ValueError("driver=%s 得写 bin" % driver)
    for k in ("id", "label"):
        if spec[k].lower() in ("用户", "user", "系统", "system"):
            raise ValueError("%s 不能叫 %r" % (k, spec[k]))

    # 有没有装：配置里写死了 enabled 就听配置的，没写就看命令在不在 PATH 里
    ra = raw.get("enabled")
    if driver in ("cli", "acp", "claude", "codex"):
        # A saved contact or pairing is not evidence that its executable is
        # still installed. Keep its configuration, but recheck availability.
        spec["cli_available"] = any(find_executable(b) for b in spec["bin"])
        desktop_present = bool((spec.get("desktop") or {}).get("path") and _detected(spec))
        spec["enabled"] = ra is not False and (spec["cli_available"] or desktop_present)
    elif isinstance(ra, bool):
        spec["enabled"] = ra
    elif driver in ("http", "bridge"):
        spec["enabled"] = True
    elif driver == "external":
        spec["enabled"] = _detected(spec)     # 只有装了这个软件才出现
    else:
        spec["enabled"] = any(shutil.which(b) for b in spec["bin"]) if spec["bin"] else bool(spec["builtin"])
    return spec


def _read_file(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and isinstance(data.get("agents"), list):
        out = data["agents"]
    elif isinstance(data, list):
        out = data
    elif isinstance(data, dict) and data.get("id"):
        out = [data]
    else:
        raise ValueError("看不懂这个文件的结构（要 {\"agents\": [...]} 或 [ ... ] 或单个对象）")
    for x in out:
        if isinstance(x, dict) and not x.get("source"):
            x["source"] = os.path.basename(path)
    return out


def _sources():
    """(说明, 路径列表)，按优先级从低到高。"""
    out = [("presets", [] if os.environ.get("ROUNDTABLE_NO_PRESETS") else
            sorted(glob.glob(os.path.join(PRESET_DIR, "*.json"))))]
    d = os.path.join(common.LOG_DIR, "agents.d")
    out.append(("agents.d", sorted(glob.glob(os.path.join(d, "*.json")))))
    one = os.path.join(common.LOG_DIR, "agents.json")
    out.append(("agents.json", [one] if os.path.isfile(one) else []))
    env = os.environ.get("ROUNDTABLE_AGENTS")
    if env:
        if os.path.isdir(env):
            out.append(("ROUNDTABLE_AGENTS", sorted(glob.glob(os.path.join(env, "*.json")))))
        elif os.path.isfile(env):
            out.append(("ROUNDTABLE_AGENTS", [env]))
    return out


def _hidden_path():
    """用户在界面上删掉的预置联系人名单（想恢复：删掉名单里的 id 或重新接入同名联系人）。"""
    return os.path.join(common.LOG_DIR, "hidden_presets.json")


def _hidden_ids():
    try:
        data = read_json(_hidden_path())
    except Exception:
        return []
    return sorted(str(x) for x in data if isinstance(x, str)) if isinstance(data, list) else []


def _set_hidden(ids):
    write_json(_hidden_path(), sorted(set(ids)))




def load():
    """重新读一遍所有配置，返回 id -> spec。读坏的跳过并记进 _catalog().errors，不影响别的。"""
    with _locker():
        from . import agent_settings
        saved = agent_settings.patches()
        _catalog().errors[:] = []
        specs = {}
        hidden = _hidden_ids()
        for i, s in enumerate(builtin()):
            if s["id"] in hidden:      # 用户在界面上删掉的内置联系人，也不再出现
                continue
            specs[s["id"]] = _norm(agent_settings.overlay(s, saved), i)
        for where, files in _sources():
            for path in files:
                try:
                    for raw in _read_file(path):
                        spec = _norm(agent_settings.overlay(raw, saved), len(specs))
                        spec["source"] = raw.get("source") or os.path.basename(path)
                        spec["user"] = (where == "agents.d")
                        if where == "presets" and spec["id"] in hidden:
                            continue    # 用户在界面上删掉的预置联系人，不再出现
                        specs[spec["id"]] = spec
                except Exception as e:
                    _catalog().errors.append("%s：%s" % (os.path.basename(path), e))
        _catalog().specs.clear()
        _catalog().specs.update(specs)
        _catalog().loaded = True
        _sync_common()
        return dict(_catalog().specs)


def _sync_common():
    """把启用列表原地写进 common.AIS（其它模块早就 import 了同一个 list 对象）。"""
    from . import common
    ids = [pid for pid, s in _catalog().specs.items() if s["enabled"]]
    common.AIS[:] = ids   # 一个都没装就空着：空会话有接入引导，不再塞一个用不了的幻影联系人


def ensure():
    with _locker():
        if not _catalog().loaded:
            load()


def get(pid):
    ensure()
    return _catalog().specs.get(pid)


def all_specs():
    ensure()
    return [dict(v) for v in _catalog().specs.values()]


def enabled_ids():
    ensure()
    return [pid for pid, s in _catalog().specs.items() if s["enabled"]]


def default_participants():
    """新会议默认让谁参加：有 claude / codex 就这两个（跟以前一样），都没有就把启用的全放进去。
    别的 agent 装好了也不自动进每场会议：在页面上给某场会议勾上就进。"""
    ids = enabled_ids()
    core = [a for a in ("claude", "codex") if a in ids]
    original = core or list(ids)
    return [pid for pid in ids if _catalog().specs[pid].get("default_join") is True or
            (_catalog().specs[pid].get("default_join") is None and pid in original)]


def public(spec):
    """给界面看的（去掉 token 之类）。"""
    if not spec:
        return None
    return {"id": spec["id"], "label": spec["label"], "letter": spec["letter"], "color": spec["color"], "driver": spec["driver"],
            "kind": spec["kind"],
            "enabled": spec["enabled"], "caps": dict(spec["caps"]), "models": list(spec["models"]),
            "configured": bool(spec.get("settings_fields")),
            "cli_available": spec.get("cli_available", False),
            "efforts": list(spec["efforts"]), "default": list(spec["default"]),
            "source": spec["source"], "builtin": spec["builtin"],
            "verified": spec["verified"], "note": spec["note"], "user": spec["user"],
            "context": spec["context"], "default_join": spec.get("default_join"),
            "identity_kind": spec.get("identity_kind") or "",
            "account_id": spec.get("account_id") or "",
            "account_handle": spec.get("account_handle") or "",
            "share_id": spec.get("share_id") or "",
            "owner_label": spec.get("owner_label") or "",
            "desktop_host": (spec.get("desktop") or {}).get("host") or "",
            "http_protocol": spec.get("http_protocol") or "",
            "default_permissions": dict(spec.get("default_permissions") or {}),
            "bridge": {k: copy.deepcopy(v) for k, v in (spec.get("bridge") or {}).items() if k != "manifest_path"}}


def catalog():
    ensure()
    return {"agents": [public(v) for v in _catalog().specs.values()], "errors": list(_catalog().errors),
            "default_participants": default_participants(),
            "active": [pid for pid, s in _catalog().specs.items() if s["enabled"]]}


def discover_hidden_presets():
    """Find installed presets hidden from contacts without changing pairings."""
    hidden = set(_hidden_ids()).difference(_catalog().specs)
    if not hidden:
        return []
    found = []
    for raw in builtin():
        if raw["id"] in hidden:
            spec = _norm(dict(raw))
            if spec["enabled"]:
                found.append(public(spec))
    for where, paths in _sources():
        if where != "presets":
            continue
        for path in paths:
            try:
                for raw in _read_file(path):
                    if not isinstance(raw, dict) or str(raw.get("id") or "").strip().lower() not in hidden:
                        continue
                    spec = _norm(raw)
                    if spec["enabled"] and spec["driver"] in ("cli", "acp", "claude", "codex", "external"):
                        found.append(public(spec))
            except (OSError, ValueError, TypeError):
                continue
    return found


def restore_preset(pid):
    if pid not in {row["id"] for row in discover_hidden_presets()}:
        return False
    _set_hidden([item for item in _hidden_ids() if item != pid])
    load()
    return True


def save_agent(raw):
    """把界面上填的一份配置存成 data/agents.d/<id>.json 并立刻生效。返回 (ok, 错误)。"""
    with _locker():
        try:
            spec = _norm(raw, len(_catalog().specs))
            cur = _catalog().specs.get(spec["id"])
            if cur and cur["builtin"]:
                return False, "%s 是内置的，不能改" % spec["id"]
            d = os.path.join(common.LOG_DIR, "agents.d")
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, spec["id"] + ".json")
            write_json(path, raw)
        except Exception as e:
            return False, str(e)
        hidden = _hidden_ids()
        if spec["id"] in hidden:      # 重新接入被删掉的预置联系人 = 解除隐藏
            _set_hidden([x for x in hidden if x != spec["id"]])
        load()
        if spec["id"] not in _catalog().specs:
            return False, "存是存了，但没读出来"
        return True, ""


def remove_agent(pid):
    """删除联系人：自己加的删掉配置文件；预置的记进隐藏名单（恢复=重新接入或清空名单）；内置的不让删。"""
    with _locker():
        return _remove_agent(pid)


def _remove_agent(pid):
    cur = _catalog().specs.get(pid)
    if not cur:
        return False, "没有这个 AI"
    if cur["builtin"]:
        hidden = _hidden_ids()
        if pid not in hidden:
            _set_hidden(hidden + [pid])
        load()
        return True, ""
    path = os.path.join(common.LOG_DIR, "agents.d", pid + ".json")
    if os.path.isfile(path):
        # Removing a user override must not reveal the same bundled contact again.
        hidden = _hidden_ids()
        bundled = os.path.isfile(os.path.join(PRESET_DIR, pid + ".json"))
        if bundled and pid not in hidden:
            _set_hidden(hidden + [pid])
        try:
            os.remove(path)
        except OSError:
            if bundled and pid not in hidden:
                _set_hidden(hidden)
            raise
        load()
        return True, ""
    source = str(cur.get("source") or "")
    if source and os.path.isfile(os.path.join(PRESET_DIR, source)):
        hidden = _hidden_ids()
        if pid not in hidden:
            _set_hidden(hidden + [pid])
        load()
        return True, ""
    return False, "这个不是在这里加的（来自 %s），要改得去改那个文件" % (source or "预置")


def exe_of(spec):
    """这个 agent 的命令行真身（参数列表开头）；找不到返回 None。"""
    # Respect patches on either common.find_executable (driver tests) or registry.find_executable (catalog tests).
    use_local_finder = (
        resolve_cmd is common.resolve_cmd
        and common.find_executable is _DEFAULT_FIND_EXECUTABLE
        and find_executable is not _DEFAULT_FIND_EXECUTABLE
    )
    for b in spec.get("bin") or []:
        got = pal.resolve_command(b, find_fn=find_executable) if use_local_finder else resolve_cmd(b)
        if got:
            return got
    return None


# Compatibility for callers importing paths from this module.
def __getattr__(name: str) -> Any:
    if name == "SPECS":
        return _catalog().specs
    if name == "ERRORS":
        return _catalog().errors
    return common.__getattr__(name)
