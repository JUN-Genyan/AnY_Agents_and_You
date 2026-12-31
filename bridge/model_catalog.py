"""Model indexes and requested/accepted/observed settings for the selected endpoint."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
from typing import Any

from . import agents, execution, registry
from .common import read_json, write_json

LOCK = threading.RLock()
CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
TTL = 300
MAX_CATALOG_ENTRIES = 128
_PROBING: set[tuple[str, str, str]] = set()
_PROBE_ATTEMPTED: dict[tuple[str, str, str], float] = {}
_AUTO_PROBE_COOLDOWN = 60.0
_VALID_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"})
_CTX_SIZE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*([kKmM])\b")


def _parse_ctx_size(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        n = int(value)
        return n if n >= 1000 else 0
    text = str(value).strip()
    if not text:
        return 0
    if text.isdigit():
        n = int(text)
        return n if n >= 1000 else 0
    m = _CTX_SIZE_RE.search(text)
    if not m:
        return 0
    num = float(m.group(1))
    unit = m.group(2).lower()
    return int(round(num * (1_000_000 if unit == "m" else 1_000)))


def _norm_effort_word(raw: Any) -> str:
    text = str(raw or "").strip().lower().replace("_", "-").replace(" ", "-")
    if text == "extra-high":
        text = "xhigh"
    return text if text in _VALID_EFFORTS else ""


def _opencode_state_model():
    """Read OpenCode's last-used model and per-model effort variant from local state."""
    state_dir = os.environ.get("XDG_STATE_HOME") or os.path.join(agents.HOME, ".local", "state")
    data = read_json(os.path.join(state_dir, "opencode", "model.json"), {})
    if not isinstance(data, dict):
        return "", ""
    model = ""
    recent = data.get("recent")
    if isinstance(recent, list) and recent and isinstance(recent[0], dict):
        prov = str(recent[0].get("providerID") or "").strip()
        mid = str(recent[0].get("modelID") or "").strip()
        if prov and mid:
            model = f"{prov}/{mid}"
        elif mid:
            model = mid
    raw_variants = data.get("variant")
    variants: dict[str, Any] = raw_variants if isinstance(raw_variants, dict) else {}
    effort = _norm_effort_word(variants.get(model)) if model else ""
    return model, effort


def _opencode_config_default(workdir=None):
    dirs = [agents.OPENCODE_CONFIG_DIR]
    default_dir = os.path.join(agents.HOME, ".config", "opencode")
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if agents.OPENCODE_CONFIG_DIR == default_dir and xdg:
        xdg_dir = os.path.join(xdg, "opencode")
        if xdg_dir not in dirs:
            dirs.append(xdg_dir)
    paths = []
    for d in dirs:
        paths.extend([os.path.join(d, "opencode.json"), os.path.join(d, "opencode.jsonc")])
    env_cfg = os.environ.get("OPENCODE_CONFIG")
    if env_cfg:
        paths.append(env_cfg)
    if workdir:
        paths.extend([
            os.path.join(workdir, "opencode.json"),
            os.path.join(workdir, "opencode.jsonc"),
            os.path.join(workdir, ".opencode", "opencode.json"),
            os.path.join(workdir, ".opencode", "opencode.jsonc"),
        ])
    model = ""
    context_map: dict[str, int] = {}
    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        data = agents._read_jsonc(path)
        if not data:
            continue
        val = data.get("model")
        if isinstance(val, str) and val.strip():
            model = val.strip()
        prov_map = data.get("provider")
        if isinstance(prov_map, dict):
            for prov_id, prov_cfg in prov_map.items():
                if not isinstance(prov_id, str) or not isinstance(prov_cfg, dict):
                    continue
                pid = prov_id.strip()
                models = prov_cfg.get("models")
                if isinstance(models, dict):
                    for mid, mcfg in models.items():
                        if not isinstance(mid, str) or not isinstance(mcfg, dict):
                            continue
                        full = mid.strip() if "/" in mid else f"{pid}/{mid.strip()}"
                        raw_limit = mcfg.get("limit")
                        limit: dict[str, Any] = raw_limit if isinstance(raw_limit, dict) else {}
                        ctx = _parse_ctx_size(limit.get("context") or mcfg.get("context_window") or mcfg.get("contextWindow"))
                        if ctx:
                            context_map[full] = ctx
    return model, context_map


def cli_settings(pid, workdir=None):
    """Read the model and effort that a local CLI exposes in its own settings files."""
    name = str(pid or "").strip().lower()
    if name in ("antigravity", "agy"):
        settings = read_json(os.path.expanduser("~/.gemini/antigravity-cli/settings.json"), {})
        if not isinstance(settings, dict):
            return "", ""
        model, effort = settings.get("model"), settings.get("effort")
        model = model.strip() if isinstance(model, str) else ""
        effort = _norm_effort_word(effort)
        suffix = r"(?:-|\s+\()(low|medium|high|xhigh|max)\)?$"
        match = re.search(suffix, model, re.I)
        if not effort and not match and model.lower().startswith(("orchestrator", "gemini-pro-orchestrator-")):
            orchestrator = settings.get("orchestrator")
            planner = orchestrator.get("planner") if isinstance(orchestrator, dict) else ""
            if isinstance(planner, str):
                match = re.search(suffix, planner.strip(), re.I)
        if not effort and match:
            effort = _norm_effort_word(match[1])
        return model, effort if effort in {"low", "medium", "high", "xhigh", "max"} else ""
    if name == "claude":
        return agents.global_claude()
    if name == "codex":
        return agents.global_codex()
    if name in ("cursor", "cursor-agent", "agent"):
        cfg = read_json(os.path.join(agents.CURSOR_HOME, "cli-config.json"), {}) or {}
        if not isinstance(cfg, dict):
            return "", ""
        model = ""
        display = ""
        for section in ("selectedModel", "model"):
            blk = cfg.get(section)
            if isinstance(blk, dict) and isinstance(blk.get("modelId"), str) and blk["modelId"].strip():
                model = blk["modelId"].strip()
                display = str(blk.get("displayName") or blk.get("displayNameShort") or "").strip()
                break
        if model == "default":
            model = ""
        effort = ""
        params = (cfg.get("modelParameters") or {}).get(model) if isinstance(cfg.get("modelParameters"), dict) and model else None
        if isinstance(params, list):
            for item in params:
                if isinstance(item, dict) and item.get("id") in ("reasoning", "reasoning_effort", "effort"):
                    effort = _norm_effort_word(item.get("value"))
                    if effort:
                        break
        if not effort and display:
            m = re.search(r"\b(none|minimal|low|medium|high|extra\s+high|xhigh|max)\b", display, re.I)
            if m:
                effort = _norm_effort_word(m.group(1))
        return model, effort
    if name == "opencode":
        cfg_model, _ = _opencode_config_default(workdir)
        state_model, state_effort = _opencode_state_model()
        model = cfg_model or state_model
        effort = ""
        if model:
            state_dir = os.environ.get("XDG_STATE_HOME") or os.path.join(agents.HOME, ".local", "state")
            sdata = read_json(os.path.join(state_dir, "opencode", "model.json"), {})
            raw_variants = sdata.get("variant") if isinstance(sdata, dict) else None
            variants: dict[str, Any] = raw_variants if isinstance(raw_variants, dict) else {}
            effort = _norm_effort_word(variants.get(model))
            if not effort and "/" in model:
                tail = model.split("/", 1)[1]
                for k, v in variants.items():
                    if isinstance(k, str) and k.endswith("/" + tail):
                        effort = _norm_effort_word(v)
                        if effort:
                            break
        return model, effort or state_effort
    if name in ("qodercli", "qoderclicn", "qodercn", "qoder"):
        model = ""
        effort = ""
        for root in (os.path.join(agents.HOME, ".qoder-cn"), os.path.join(agents.HOME, ".qoder")):
            dfile = read_json(os.path.join(root, ".models", "default"), {})
            if isinstance(dfile, dict) and isinstance(dfile.get("key"), str) and dfile["key"].strip():
                model = dfile["key"].strip()
                break
            cfg = read_json(os.path.join(root, "settings.json"), {})
            if isinstance(cfg, dict):
                mobj = cfg.get("model")
                mval = mobj.get("name") if isinstance(mobj, dict) else mobj
                if isinstance(mval, str) and mval.strip():
                    model = mval.strip()
                    effort = _norm_effort_word(cfg.get("reasoningEffort") or cfg.get("reasoning_effort") or cfg.get("effort"))
                    break
        return model, effort
    if name == "grok":
        for fname in ("settings.json", "config.json"):
            cfg = read_json(os.path.join(agents.GROK_HOME, fname), {})
            if isinstance(cfg, dict):
                model = str(cfg.get("model") or "").strip()
                effort = _norm_effort_word(cfg.get("reasoning_effort") or cfg.get("reasoningEffort") or cfg.get("effort"))
                if model or effort:
                    return model, effort
        return "", ""
    if name in ("gemini", "qwen"):
        folder = ".gemini" if name == "gemini" else ".qwen"
        cfg = read_json(os.path.expanduser(f"~/{folder}/settings.json"), {})
        if isinstance(cfg, dict):
            mobj = cfg.get("model")
            model = (mobj.get("name") if isinstance(mobj, dict) else mobj) or ""
            return str(model).strip(), ""
        return "", ""
    if name in ("codebuddy", "cbc"):
        cfg = read_json(os.path.join(agents.CODEBUDDY_HOME, "settings.json"), {})
        if isinstance(cfg, dict):
            mobj = cfg.get("model")
            model = ((mobj.get("name") or mobj.get("id")) if isinstance(mobj, dict) else mobj) or ""
            return str(model).strip(), ""
        return "", ""
    if name == "aider":
        conf = os.path.expanduser("~/.aider.conf.yml")
        if os.path.isfile(conf):
            try:
                with open(conf, encoding="utf-8", errors="replace") as f:
                    for raw in f:
                        m = re.match(r"^\s*model\s*:\s*['\"]?([^'\"#\s]+)", raw)
                        if m:
                            return m.group(1).strip(), ""
            except OSError:
                # Expected: ~/.aider.conf.yml may be absent or unreadable.
                pass
        return "", ""
    return "", ""


def reference_context_window_for(model: str = "") -> int:
    """Return a conservative reference context window (tokens) for well-known model families; 0 if unknown.

    Only used as a clearly labelled fallback when neither CLI runtime reporting,
    local metadata, nor user-configured context windows are available.
    """
    raw = str(model or "").strip().lower()
    if not raw:
        return 0
    tail = raw.split("/")[-1]
    base = _DISPLAY_EFFORT_SUFFIX_RE.sub("", tail).strip()
    if re.search(r"(?:^|[\s\-_\[/(])1m(?:[\s\-_\])]|$)", tail):
        return 1_000_000
    if re.search(r"(?:^|[\s\-_\[/(])2m(?:[\s\-_\])]|$)", tail):
        return 2_000_000
    if base.startswith((
        "gemini-4", "gemini-3", "gemini-2.5", "gemini-2.0", "gemini-1.5",
        "gemini-pro-orchestrator",
    )):
        return 1_000_000
    if base.startswith((
        "claude-opus-5", "claude-sonnet-5", "claude-haiku-5",
        "claude-opus-4", "claude-sonnet-4", "claude-haiku-4",
        "claude-3-7-", "claude-3.7-", "claude-3-5-", "claude-3.5-",
        "claude-3-", "claude-sonnet", "claude-opus", "claude-haiku",
    )):
        return 200_000
    if base.startswith(("gpt-4.1", "gpt-4-1")):
        return 1_000_000
    if base.startswith(("gpt-6", "gpt-5")):
        return 272_000
    if base.startswith(("o3", "o4", "o1")):
        return 200_000
    if base.startswith("gpt-4o"):
        return 128_000
    if base.startswith(("qwen3", "qwen-3", "qwen2.5", "qwen-2.5", "qwen-coder", "qwen-max", "qwen-plus")):
        return 131_072
    if base.startswith(("deepseek-", "kimi-k2", "glm-5", "glm-4")):
        return 128_000
    if base.startswith(("grok-4", "grok-3")):
        return 131_072
    return 0


def _user_context_window_for(pid: str, model: str = "") -> int:
    spec = registry.get(pid) or {}
    target = str(model or "").strip()
    mcw = spec.get("model_context_windows") or {}
    if target and isinstance(mcw, dict):
        base = _DISPLAY_EFFORT_SUFFIX_RE.sub("", target)
        for key in (target, base):
            val = mcw.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                return val
    default_cw = spec.get("context_window")
    if isinstance(default_cw, int) and not isinstance(default_cw, bool) and default_cw > 0:
        return default_cw
    return 0


def resolve_context_window(
    pid: str,
    model: str = "",
    workdir: str | None = None,
    capabilities: dict[str, Any] | None = None,
    *,
    allow_reference: bool = True,
) -> tuple[int, str]:
    """Resolve context window tokens and its provenance: 'custom' | 'metadata' | 'reference' | ''."""
    custom_win = _user_context_window_for(pid, model)
    if custom_win:
        return custom_win, "custom"
    meta_win = context_window_for(pid, model, workdir, capabilities)
    if meta_win:
        return meta_win, "metadata"
    if allow_reference:
        ref_win = reference_context_window_for(model)
        if ref_win:
            return ref_win, "reference"
    return 0, ""


def context_window_for(pid: str, model: str = "", workdir: str | None = None, capabilities: dict[str, Any] | None = None) -> int:
    """Return real declared context window (tokens) for pid/model from local metadata; 0 if unknown."""
    target = str(model or "").strip()
    caps = capabilities or {}
    cwin_map = caps.get("context_windows_by_model") or {}
    if target and isinstance(cwin_map, dict):
        hit = _parse_ctx_size(cwin_map.get(target))
        if hit:
            return hit
    name = str(pid or "").strip().lower()
    if name == "codex":
        data = read_json(os.path.join(os.path.dirname(agents.CODEX_CONFIG), "models_cache.json"), {}) or {}
        ms = data.get("models", []) if isinstance(data, dict) else (data or [])
        for row in ms if isinstance(ms, list) else []:
            if isinstance(row, dict) and row.get("slug") == target:
                win = _parse_ctx_size(row.get("context_window") or row.get("contextWindow") or row.get("max_context_tokens"))
                if win:
                    return win
    elif name == "grok":
        data = read_json(os.path.join(agents.GROK_HOME, "models_cache.json"), {}) or {}
        models = data.get("models") if isinstance(data, dict) else None
        items = models.items() if isinstance(models, dict) else ((None, x) for x in (models or []))
        for key, entry in items:
            if not isinstance(entry, dict):
                continue
            raw_info = entry.get("info")
            info: dict[str, Any] = raw_info if isinstance(raw_info, dict) else entry
            slug = str(info.get("id") or info.get("model") or key or "").strip()
            if slug and slug == target:
                win = _parse_ctx_size(info.get("context_window") or info.get("contextWindow") or info.get("max_context_length"))
                if win:
                    return win
    elif name == "opencode":
        _, cmap = _opencode_config_default(workdir)
        if target and target in cmap:
            return cmap[target]
        if target and "/" in target:
            tail = target.split("/", 1)[1]
            for k, v in cmap.items():
                if k.endswith("/" + tail):
                    return v
    elif name in ("cursor", "cursor-agent", "agent"):
        cfg = read_json(os.path.join(agents.CURSOR_HOME, "cli-config.json"), {}) or {}
        if isinstance(cfg, dict):
            params_map = cfg.get("modelParameters")
            if isinstance(params_map, dict) and target:
                base = _DISPLAY_EFFORT_SUFFIX_RE.sub("", target)
                for key in (target, base):
                    plist = params_map.get(key)
                    if isinstance(plist, list):
                        for item in plist:
                            if isinstance(item, dict) and item.get("id") == "context":
                                win = _parse_ctx_size(item.get("value"))
                                if win:
                                    return win
                    elif isinstance(plist, dict):
                        win = _parse_ctx_size(plist.get("context") or plist.get("contextWindow") or plist.get("context_window"))
                        if win:
                            return win
            for section in ("selectedModel", "model"):
                blk = cfg.get(section)
                if isinstance(blk, dict) and blk.get("modelId") == target:
                    win = _parse_ctx_size(blk.get("displayName") or blk.get("displayNameShort"))
                    if win:
                        return win
        labels = caps.get("model_labels") or {}
        if target and isinstance(labels, dict):
            lbl = labels.get(target) or labels.get(_DISPLAY_EFFORT_SUFFIX_RE.sub("", target)) or ""
            win = _parse_ctx_size(lbl)
            if win:
                return win
    return 0


def _key(pid, room=None):
    spec = registry.get(pid) or {}
    fields: dict[str, Any] = {"v": 2}
    for key in ("driver", "bin", "env"):
        fields[key] = spec.get(key)
    if spec.get("driver") == "acp" and room is not None:
        fields["workdir"] = room.workdir()
    return registry.LOG_DIR, pid, hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def _cached(key):
    with LOCK:
        if key not in CACHE:
            saved=read_json(os.path.join(key[0],"model_catalog.json"),{}) or {}
            row=saved.get(key[1]+":"+key[2],{}) if isinstance(saved,dict) else {}
            CACHE[key]=row if isinstance(row,dict) else {}
        return copy.deepcopy(CACHE[key])


def _store(key, result):
    with LOCK:
        CACHE[key]=result
        path=os.path.join(key[0],"model_catalog.json")
        saved=read_json(path,{}) or {}
        if not isinstance(saved,dict):saved={}
        saved[key[1]+":"+key[2]]=result
        if len(saved) > MAX_CATALOG_ENTRIES:
            saved = dict(list(saved.items())[-MAX_CATALOG_ENTRIES:])
        try:
            write_json(path,saved)
        except OSError:
            CACHE[key]=dict(result,error="索引已获取，但缓存无法保存，请检查应用数据目录",stale=True)


def _flatten_pairs(options):
    result = []
    for option in options or []:
        if not isinstance(option, dict):
            continue
        val = option.get("value")
        if isinstance(val, str):
            name = option.get("name")
            result.append((val, name.strip() if isinstance(name, str) else ""))
        result.extend(_flatten_pairs(option.get("options")))
    return result


def _flatten(options):
    return [val for val, _ in _flatten_pairs(options)]


def _acp_options_to_result(config_options, pid=None, workdir=None):
    model_pairs, levels = [], []
    default_model = ""
    default_effort = ""
    for option in config_options or ():
        if not isinstance(option, dict):
            continue
        category = option.get("category") or option.get("id")
        if category == "model":
            model_pairs = _flatten_pairs(option.get("options"))
            cur = option.get("currentValue") or option.get("defaultValue") or option.get("value")
            if isinstance(cur, str) and cur.strip():
                default_model = cur.strip()
        if category in ("thought_level", "effort"):
            levels = _flatten(option.get("options"))
            cur = option.get("currentValue") or option.get("defaultValue") or option.get("value")
            if isinstance(cur, str) and cur.strip():
                default_effort = _norm_effort_word(cur) or cur.strip()
    if pid == "opencode":
        oc_items, configured_providers = agents.opencode_catalog(workdir)
        if configured_providers and "opencode" not in configured_providers:
            filtered = [(m, lbl) for m, lbl in model_pairs if "/" in m and m.split("/", 1)[0] in configured_providers]
            if filtered:
                model_pairs = filtered
            elif oc_items:
                model_pairs = [(m, "") for m, _ in oc_items]
    models = [val for val, _ in model_pairs]
    model_labels = {val: lbl for val, lbl in model_pairs if lbl and lbl != val}
    return {
        "models": models,
        "efforts_by_model": {model: levels for model in models},
        "model_labels": model_labels,
        "effort_supported": bool(levels),
        "default_model": default_model,
        "default_effort": default_effort,
        "source": "ACP 会话声明",
    }


def record_acp_options(room, pid, config_options):
    wd = room.workdir() if room is not None else None
    result = _acp_options_to_result(config_options, pid=pid, workdir=wd)
    if not result["models"] and not result["effort_supported"]:
        return
    result.update(checked_at=time.time(), error="")
    _store(_key(pid, room), result)


_ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_SPINNER_PREFIX_RE = re.compile(r"^[\u2800-\u28ff\s]+")
_ZW_RE = re.compile(r"[\u200b-\u200d\ufeff]")
_TRAILING_TAG_RE = re.compile(r"(?:\s*\((?:default|current)\))+\s*$", re.I)
_DISPLAY_EFFORT_SUFFIX_RE = re.compile(r"-(extra-high|xhigh|high|medium|low|max|minimal|none)$", re.I)
_MODEL_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{1,120}$")


def display_model_name(model: str, model_labels: dict[str, str] | None) -> str:
    text = str(model or "").strip()
    if not text:
        return ""
    labels = model_labels or {}
    if text in labels and labels[text]:
        return labels[text]
    base = _DISPLAY_EFFORT_SUFFIX_RE.sub("", text)
    if base and base != text and base in labels and labels[base]:
        return labels[base]
    return text
_KNOWN_PLAIN_MODELS = frozenset({"auto", "fast", "opus", "sonnet", "haiku", "fable"})
_NOISE_PREFIXES = (
    "available ", "model:", "models:", "usage:", "tip:", "note:",
    "error:", "warning:", "loading", "fetching", "default model:",
    "you are not", "please ", "run ", "press ", "select ", "current ",
)
_VARIANT_RE = re.compile(r"^(.*?)-(none|minimal|low|medium|high|xhigh|extra-high|max)(-fast)?$", re.I)
_PAREN_EFFORT_RE = re.compile(r"\s*\((?:None|Minimal|Low|Medium|High|XHigh|Extra High|Max)\)\s*$", re.I)
_TRAILING_EFFORT_RE = re.compile(
    r"\s+(?:None|Minimal|Low|Medium|High|XHigh|Extra High|Max)"
    r"((?:\s+Fast)?(?:\s+(?:No\s+)?Thinking)?(?:\s+\(NO ZDR\))?)\s*$",
    re.I,
)


def _clean_model_label(label, fast=False):
    text = _ZW_RE.sub("", str(label or ""))
    text = _TRAILING_TAG_RE.sub("", text).strip()
    if not text:
        return ""
    text = _PAREN_EFFORT_RE.sub("", text).strip()
    text = _TRAILING_EFFORT_RE.sub(lambda m: m.group(1) or "", text).strip()
    return re.sub(r"\s{2,}", " ", text)


def _parse_cli_model_rows_with_default(stdout):
    rows, seen = [], set()
    in_table = False
    default_token = ""
    for raw in (stdout or "").splitlines():
        line = _ZW_RE.sub("", _ANSI_RE.sub("", raw)).strip()
        line = _SPINNER_PREFIX_RE.sub("", line).strip()
        if not line or line.startswith(("-", "=", "#", ">")):
            continue
        low = line.lower()
        if low in ("model", "models", "available models", "available models:") or low.startswith("available models"):
            in_table = True
            continue
        if any(low.startswith(p) for p in _NOISE_PREFIXES):
            continue
        is_default = bool(re.search(r"\((?:default|current)\)", line, re.I))
        bulleted = line.startswith(("* ", "• "))
        if bulleted:
            line = line[2:].strip()
            if not line:
                continue
        elif line.startswith(("*", "•")):
            continue
        label = ""
        rest = ""
        if "\t" in line:
            parts = line.split("\t", 1)
            token = parts[0].strip().strip(",:;")
            label = _TRAILING_TAG_RE.sub("", parts[1].strip()).strip()
        elif " - " in line:
            parts = line.split(" - ", 1)
            token = parts[0].strip().strip(",:;")
            cand = _TRAILING_TAG_RE.sub("", parts[1].strip()).strip()
            if cand.lower() not in ("default", "current"):
                label = cand
        else:
            parts = line.split(None, 1)
            token = parts[0].strip().strip(",:;")
            rest = parts[1].strip() if len(parts) > 1 else ""
            if rest and not re.fullmatch(r"(?:\((?:default|current)\)\s*)+|\[.*\]", rest, re.I):
                continue
        if token.startswith("http"):
            continue
        has_sep_or_digit = any(ch in token for ch in "/.-:") or any(ch.isdigit() for ch in token)
        if not has_sep_or_digit:
            if not (in_table or bulleted or token.lower() in _KNOWN_PLAIN_MODELS):
                continue
        if _MODEL_TOKEN_RE.match(token) and token not in seen:
            seen.add(token)
            rows.append((token, label))
            if is_default and not default_token:
                default_token = token
    return rows, default_token


def _parse_cli_model_rows(stdout):
    return _parse_cli_model_rows_with_default(stdout)[0]


def _parse_cli_models(stdout):
    return [token for token, _ in _parse_cli_model_rows(stdout)]


_AGY_NO_EFFORT_MODELS = frozenset({"gemini-pro-orchestrator-g1-pro"})


def _apply_agy_default_efforts(models, efforts_by_model, fallback_efforts, explicit_model_efforts=None):
    """Fill preset efforts for Antigravity models that have no collapsed effort-suffix variants."""
    changed = False
    if not fallback_efforts:
        return False
    explicit = explicit_model_efforts or {}
    for model in models or ():
        if (
            not efforts_by_model.get(model)
            and not _VARIANT_RE.match(model)
            and model not in _AGY_NO_EFFORT_MODELS
            and model not in explicit
        ):
            efforts_by_model[model] = list(fallback_efforts)
            changed = True
    return changed


def _collapse_effort_variants(rows, default_token=""):
    """Collapse <model>-<effort>[-fast] variants into base model + per-model efforts."""
    base_counts: dict[str, int] = {}
    for token, _ in rows:
        m = _VARIANT_RE.match(token)
        if m:
            key = m.group(1) + (m.group(3) or "")
            base_counts[key] = base_counts.get(key, 0) + 1
    models: list[str] = []
    efforts_by_model: dict[str, list[str]] = {}
    model_labels: dict[str, str] = {}
    default_model = ""
    default_effort = ""
    for token, label in rows:
        m = _VARIANT_RE.match(token)
        if m:
            fast = bool(m.group(3))
            base_key = m.group(1) + (m.group(3) or "")
            eff = m.group(2).lower()
            if eff == "extra-high":
                eff = "xhigh"
            if base_counts.get(base_key, 0) > 1:
                if base_key not in efforts_by_model:
                    models.append(base_key)
                    efforts_by_model[base_key] = []
                if eff not in efforts_by_model[base_key]:
                    efforts_by_model[base_key].append(eff)
                clean = _clean_model_label(label, fast=fast)
                if clean and base_key not in model_labels:
                    model_labels[base_key] = clean
                if default_token and token == default_token:
                    default_model, default_effort = base_key, eff
                continue
        if token not in efforts_by_model:
            models.append(token)
            efforts_by_model[token] = []
        clean = _TRAILING_TAG_RE.sub("", label).strip() if label else ""
        if clean:
            model_labels[token] = clean
        if default_token and token == default_token:
            default_model = token
    for key, levels in list(efforts_by_model.items()):
        efforts_by_model[key] = agents._sort_efforts(levels)
    return {
        "models": models,
        "efforts_by_model": efforts_by_model,
        "model_labels": model_labels,
        "effort_supported": any(bool(v) for v in efforts_by_model.values()),
        "default_model": default_model,
        "default_effort": default_effort,
        "source": "CLI 模型查询",
    }


def _run_probe(exe, subargs, spec, room, timeout=10):
    env = dict(os.environ)
    for k, v in (spec.get("env") or {}).items():
        env[str(k)] = str(v)
    return subprocess.run(
        list(exe) + list(subargs),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=room.workdir() if room is not None else None,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )


def _probe_failure_hint(pid, proc=None, exc=None):
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"{pid} 查询模型列表超时，请先在终端确认已登录且网络可用后重试"
    if exc is not None:
        return f"{pid} 启动失败：{exc}"
    if proc is None:
        return ""
    combined = "\n".join(filter(None, [getattr(proc, "stderr", "") or "", getattr(proc, "stdout", "") or ""]))
    clean = _ZW_RE.sub("", _ANSI_RE.sub("", combined)).strip()
    low = clean.lower()
    if any(tok in low for tok in ("not logged in", "not authenticated", "authentication", "unauthorized", "login required", "api key", "run `agent login`", "cursor-agent login")):
        return "Cursor CLI 尚未登录或凭证已失效，请先在终端执行 `cursor-agent login`（或 `agent login`）后点击「刷新模型索引」"
    lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
    tail = lines[-1][:180] if lines else ""
    if getattr(proc, "returncode", 0):
        return f"执行端查询模型失败（退出码 {proc.returncode}）" + (f"：{tail}" if tail else "")
    return f"执行端未返回可识别的模型列表{('：' + tail) if tail else ''}"


def _probe_cli_catalog(pid, spec, room):
    names = {str(pid or "").strip().lower()}
    exe = registry.exe_of(spec)
    for part in list(exe or []) + list(spec.get("bin") or []):
        stem = os.path.splitext(os.path.basename(str(part)))[0].lower()
        if stem and stem not in ("node", "cmd", "powershell", "pwsh"):
            names.add(stem)
    cwd = room.workdir() if room is not None else None
    if "grok" in names:
        cached_grok = agents.grok_catalog()
        efforts_by_model = dict(cached_grok)
        models = [slug for slug, _ in cached_grok]
        cli_rows = []
        default_token = ""
        if exe:
            try:
                proc = _run_probe(exe, ["models"], spec, room, timeout=12)
                if proc.returncode == 0:
                    cli_rows, default_token = _parse_cli_model_rows_with_default(proc.stdout)
            except Exception:
                cli_rows = []
        for token, _ in cli_rows:
            if token not in efforts_by_model:
                models.append(token)
                efforts_by_model[token] = agents.effort_options(pid, token)
        if not models:
            return None
        source = "Grok 模型缓存" if cached_grok else "CLI 模型查询"
        return {
            "models": models,
            "efforts_by_model": efforts_by_model,
            "model_labels": {},
            "default_model": default_token,
            "default_effort": "",
            "source": source,
        }
    if "opencode" in names:
        oc_items, configured_providers = agents.opencode_catalog(cwd)
        oc_map = dict(oc_items)
        cfg_default, ctx_map = _opencode_config_default(cwd)
        cli_rows = []
        if exe:
            try:
                proc = _run_probe(exe, ["models"], spec, room, timeout=15)
                if proc.returncode == 0:
                    cli_rows = _parse_cli_model_rows(proc.stdout)
            except Exception:
                cli_rows = []
        models = []
        for m in oc_map:
            if m not in models:
                models.append(m)
        filter_by_provider = bool(configured_providers) and "opencode" not in configured_providers
        for token, _ in cli_rows:
            prov = token.split("/", 1)[0] if "/" in token else ""
            if filter_by_provider and prov not in configured_providers:
                continue
            if token not in models:
                models.append(token)
        if not models:
            return None
        source = "OpenCode 配置与 CLI" if (cli_rows and oc_items) else ("CLI 模型查询" if cli_rows else "本机 OpenCode 配置")
        return {
            "models": models,
            "efforts_by_model": {m: oc_map.get(m, agents.effort_options(pid, m)) for m in models},
            "model_labels": {},
            "default_model": cfg_default,
            "default_effort": "",
            "context_windows_by_model": ctx_map,
            "source": source,
        }
    if not exe:
        return None
    if names & {"antigravity", "agy"}:
        try:
            proc = _run_probe(exe, ["models"], spec, room, timeout=15)
        except Exception:
            return None
        if proc.returncode != 0:
            return None
        rows, default_token = _parse_cli_model_rows_with_default(proc.stdout)
        if not rows:
            return None
        res = _collapse_effort_variants(rows, default_token=default_token)
        fallback_efforts = agents._sort_efforts(spec.get("efforts") or [])
        if _apply_agy_default_efforts(res["models"], res["efforts_by_model"], fallback_efforts):
            res["effort_supported"] = True
        return res
    if names & {"cursor", "cursor-agent", "agent"}:
        last_err = ""
        for subargs in (["--list-models"], ["models"]):
            try:
                proc = _run_probe(exe, subargs, spec, room, timeout=25)
            except Exception as exc:
                last_err = _probe_failure_hint(pid, exc=exc)
                continue
            combined_out = proc.stdout or ""
            rows, default_token = _parse_cli_model_rows_with_default(combined_out)
            proc_err = getattr(proc, "stderr", None) or ""
            if not rows and proc_err:
                rows, default_token = _parse_cli_model_rows_with_default(proc_err)
            if rows:
                return _collapse_effort_variants(rows, default_token=default_token)
            last_err = _probe_failure_hint(pid, proc=proc)
            if "尚未登录" in last_err:
                break
        if last_err:
            raise ValueError(last_err)
        return None
    if names & {"qoder", "qodercli", "qoderclicn", "qodercn"}:
        try:
            proc = _run_probe(exe, ["--list-models"], spec, room, timeout=25)
        except Exception:
            return None
        has_header = any(ln.strip().lower() in ("model", "models") for ln in (proc.stdout or "").splitlines())
        if proc.returncode != 0 and not has_header:
            return None
        rows, default_token = _parse_cli_model_rows_with_default(proc.stdout)
        if not rows:
            return None
        models = [token for token, _ in rows]
        return {
            "models": models,
            "efforts_by_model": {m: agents.effort_options(pid, m) for m in models},
            "model_labels": {},
            "default_model": default_token,
            "default_effort": "",
            "source": "CLI 模型查询",
        }
    if "aider" in names:
        try:
            proc = _run_probe(exe, ["--list-models", ""], spec, room, timeout=12)
        except Exception:
            return None
        if proc.returncode == 0:
            rows, default_token = _parse_cli_model_rows_with_default(proc.stdout)
            if rows:
                models = [token for token, _ in rows[:120]]
                return {"models": models, "efforts_by_model": {}, "model_labels": {},
                        "default_model": default_token, "default_effort": "", "source": "CLI 模型查询"}
    if names & {"gemini", "qwen"}:
        local_m, local_e = cli_settings(pid, cwd)
        if local_m:
            return {"models": [local_m], "efforts_by_model": {}, "model_labels": {},
                    "default_model": local_m, "default_effort": local_e, "source": "本机 CLI 配置"}
    if names & {"codebuddy", "cbc"}:
        cb_models = agents.codebuddy_local_models()
        local_m, local_e = cli_settings(pid, cwd)
        if local_m and local_m not in cb_models:
            cb_models.insert(0, local_m)
        if cb_models:
            return {"models": cb_models, "efforts_by_model": {}, "model_labels": {},
                    "default_model": local_m or cb_models[0], "default_effort": local_e, "source": "本机 CodeBuddy 配置"}
    return None


def _probe_cli_models(pid, spec, room):
    res = _probe_cli_catalog(pid, spec, room)
    return list(res["models"]) if res and res.get("models") else []


def _do_refresh(room, pid, spec):
    key = _key(pid, room)
    try:
        explicit = agents.user_explicit_models(spec)
        if spec.get("driver") == "codex":
            cmd, env = agents.codex_launch(None, "discuss")
            process = agents.CodexServer(cmd, env)
            try:
                process.start()
                rows: list[dict[str, Any]] = []
                cursor = None
                for _ in range(20):
                    response = process.request("model/list", {"limit": 100, "cursor": cursor}, timeout=20)
                    rows.extend(response.get("data") or [])
                    cursor = response.get("nextCursor")
                    if not cursor:
                        break
            finally:
                process.stop()
            models, efforts, cwins = [], {}, {}
            for row in rows:
                if row.get("hidden") is True:
                    continue
                slug = row.get("model") or row.get("id")
                if not isinstance(slug, str):
                    continue
                models.append(slug)
                efforts[slug] = [item.get("reasoningEffort") or item.get("effort") for item in row.get("supportedReasoningEfforts", []) if isinstance(item, dict)]
                efforts[slug] = [value for value in efforts[slug] if isinstance(value, str)]
                cw = _parse_ctx_size(row.get("contextWindow") or row.get("context_window") or row.get("modelContextWindow"))
                if cw:
                    cwins[slug] = cw
            result: dict[str, Any] = {
                "models": models,
                "efforts_by_model": efforts,
                "model_labels": {},
                "context_windows_by_model": cwins,
                "source": "Codex model/list",
            }
        elif spec.get("driver") == "claude":
            models = agents.model_options("claude")
            result = {
                "models": models,
                "efforts_by_model": {m: agents.effort_options("claude", m) for m in models},
                "model_labels": {},
                "effort_supported": True,
                "source": "本机 Claude 配置",
            }
        elif spec.get("driver") == "acp":
            from . import acp
            acp_proc: acp.AcpProcess | None = None
            wd = room.workdir() if room is not None else os.getcwd()
            try:
                command = acp._cmd_for(spec)
                if not command:
                    raise ValueError("找不到 ACP 程序")
                acp_proc = acp.AcpProcess(pid, command, wd, env=spec.get("env"), init_timeout=12)
                acp_proc.ensure_session(None, [], timeout=15)
                result = _acp_options_to_result(acp_proc.config_options, pid=pid, workdir=wd)
            finally:
                if acp_proc is not None:
                    acp_proc.close()
        else:
            probed = _probe_cli_catalog(pid, spec, room) if spec.get("driver") == "cli" else None
            if probed and probed.get("models"):
                models = list(dict.fromkeys(list(probed["models"]) + explicit))
                base_cap = agents.model_capabilities(pid)
                efforts_map = dict(probed.get("efforts_by_model") or {})
                if base_cap["effort_supported"] or probed.get("effort_supported"):
                    for m in explicit:
                        efforts_map.setdefault(m, agents.effort_options(pid, m))
                else:
                    efforts_map = {}
                result = {
                    "models": models,
                    "efforts_by_model": efforts_map,
                    "model_labels": dict(probed.get("model_labels") or {}),
                    "default_model": str(probed.get("default_model") or ""),
                    "default_effort": str(probed.get("default_effort") or ""),
                    "context_windows_by_model": dict(probed.get("context_windows_by_model") or {}),
                    "source": probed.get("source") or "CLI 模型查询",
                }
                if "effort_supported" in probed:
                    result["effort_supported"] = bool(probed["effort_supported"])
            else:
                previous = _cached(key)
                if previous.get("models") and pid in ("antigravity", "agy", "cursor", "cursor-agent", "agent",
                                                      "qoder", "qodercli", "qoderclicn", "qodercn", "grok", "opencode"):
                    raise ValueError("执行端未返回模型列表，保留上次索引；也可在 Agent 设置中补充")
                models = list(dict.fromkeys(agents.model_options(pid) + explicit))
                base_cap = agents.model_capabilities(pid)
                result = {
                    "models": models,
                    "efforts_by_model": {model: agents.effort_options(pid, model) for model in models} if base_cap["effort_supported"] else {},
                    "model_labels": {},
                    "source": "本机配置" if (models and not explicit) else "应用内 Agent 设置",
                }
        if not result["models"]:
            raise ValueError("执行端未返回模型列表，保留上次索引；也可在 Agent 设置中补充")
        result.update(checked_at=time.time(), error="")
        _store(key, result)
    except Exception as error:
        previous = _cached(key)
        previous.update(error=str(error)[:500], stale=True)
        _store(key, previous)
    return capabilities(room, pid)


def refresh(room, pid):
    spec = registry.get(pid) or {}
    if room is None:
        if not spec or spec.get("kind") == "user":
            raise ValueError("Agent 不存在")
        return _do_refresh(None, pid, spec)
    if pid not in room.ais:
        raise ValueError("此 Agent 不在会话中")
    if room.busy_for(pid):
        raise ValueError("此 AI 正在运行或排队，请结束后再刷新模型索引")
    with room.ai_lock(pid):
        if room.busy_for(pid) or execution.binding(room, pid)["phase"] != "ready":
            raise ValueError("此 AI 正在运行或交接，请结束后再刷新模型索引")
        if execution.binding(room, pid)["endpoint"] == "desktop":
            return capabilities(room, pid)
        return _do_refresh(room, pid, spec)


def schedule_refresh(room, pid) -> bool:
    """Trigger a non-blocking background model catalog refresh when an enabled agent has no index yet."""
    spec = registry.get(pid) or {}
    if not spec or not spec.get("enabled") or spec.get("kind") == "user":
        return False
    if spec.get("driver") not in ("cli", "acp", "codex", "claude"):
        return False
    if room is not None:
        if pid not in room.ais or room.busy_for(pid):
            return False
        owner = execution.binding(room, pid)
        if owner["endpoint"] == "desktop" or owner["phase"] != "ready":
            return False
    key = _key(pid, room)
    cached = _cached(key)
    if cached.get("checked_at") and cached.get("models") and not cached.get("stale"):
        return False
    now = time.monotonic()
    with LOCK:
        if key in _PROBING:
            return False
        last_try = _PROBE_ATTEMPTED.get(key, 0.0)
        if now - last_try < _AUTO_PROBE_COOLDOWN:
            return False
        _PROBING.add(key)
        _PROBE_ATTEMPTED[key] = now

    def worker() -> None:
        try:
            refresh(room, pid)
        except Exception as exc:
            logging.getLogger(__name__).debug("background model refresh failed for %s: %s", pid, exc)
        finally:
            with LOCK:
                _PROBING.discard(key)

    threading.Thread(target=worker, daemon=True, name=f"model-index-{pid}").start()
    return True


def capabilities(room, pid):
    base = agents.model_capabilities(pid)
    if room is not None:
        owner = execution.binding(room, pid)
        if owner["endpoint"] == "desktop":
            from . import native_session
            actual = native_session.observed(pid, room.meta.get(pid + "_session") or "")
            return dict(base, model_supported=False, effort_supported=False, models=[actual["model"]] if actual["model"] else [],
                        efforts_by_model={}, model_labels={}, context_windows_by_model={},
                        catalog_default_model="", catalog_default_effort="",
                        observed=actual, source="桌面原生会话", checked_at=None, stale=False, error="",
                        note="桌面 MCP 仅支持读取当前模型，暂不支持远程切换。")
    spec = registry.get(pid) or {}
    cached = _cached(_key(pid, room))
    default_source = (
        "本机 Codex 缓存" if spec.get("driver") == "codex"
        else "本机 Claude 配置" if spec.get("driver") == "claude"
        else "本机 Grok 缓存" if (pid == "grok" and base["models"])
        else "本机 OpenCode 配置" if (pid == "opencode" and base["models"])
        else "本机 Cursor 配置" if (pid == "cursor" and base["models"])
        else "本机 CodeBuddy 配置" if (pid == "codebuddy" and base["models"])
        else "应用内 Agent 设置"
    )
    explicit = agents.user_explicit_models(spec)
    models = list(dict.fromkeys(list(cached["models"]) + explicit)) if cached.get("models") else base["models"]
    effort_map = dict(base["efforts_by_model"], **(cached.get("efforts_by_model") or {}))
    if pid in ("antigravity", "agy"):
        _apply_agy_default_efforts(
            models,
            effort_map,
            agents._sort_efforts(spec.get("efforts") or []),
            spec.get("model_efforts") or {},
        )
    # Explicit per-model preferences remain editable, including an empty effort list.
    effort_map.update(spec.get("model_efforts") or {})
    model_labels = dict(cached.get("model_labels") or {})
    model_supported = base["model_supported"] or (spec.get("driver") == "acp" and bool(cached.get("models")))
    effort_supported = base["effort_supported"] or bool(cached.get("effort_supported"))
    note = "" if cached.get("models") else base["note"]
    return dict(base, note=note, models=models, efforts_by_model=effort_map, model_labels=model_labels,
                context_windows_by_model=dict(cached.get("context_windows_by_model") or {}),
                catalog_default_model=str(cached.get("default_model") or ""),
                catalog_default_effort=str(cached.get("default_effort") or ""),
                source=cached.get("source") or default_source,
                checked_at=cached.get("checked_at"), error=cached.get("error", ""),
                stale=bool(cached.get("error") or (cached.get("checked_at") and time.time() - cached["checked_at"] > TTL)),
                model_supported=model_supported, effort_supported=effort_supported)


def _canonicalize_model_effort(raw_model: str, raw_effort: str, caps: dict[str, Any]) -> tuple[str, str]:
    """Match a raw CLI setting (display name, effort-suffixed ID, or case variant) to catalog IDs."""
    model = str(raw_model or "").strip()
    effort = _norm_effort_word(raw_effort) or str(raw_effort or "").strip()
    if not model:
        return "", effort
    models = list(caps.get("models") or [])
    labels = caps.get("model_labels") or {}
    if model in models:
        return model, effort
    # Strip trailing parenthesized effort like "Gemini 4 Neon (High)"
    paren = re.search(r"\s*\((none|minimal|low|medium|high|xhigh|extra\s+high|max)\)\s*$", model, re.I)
    stripped_paren = model[:paren.start()].strip() if paren else model
    if paren and not effort:
        effort = _norm_effort_word(paren.group(1))
    # Match against display labels (exact or case-insensitive)
    for cand in (model, stripped_paren):
        if not cand:
            continue
        low = cand.lower()
        for mid, lbl in labels.items():
            if isinstance(lbl, str) and lbl.strip().lower() == low:
                return mid, effort
    # Match effort-suffixed variant ID (e.g. "gemini-4-neon-high" -> "gemini-4-neon" + "high")
    vm = _VARIANT_RE.match(model)
    if vm:
        base_key = vm.group(1) + (vm.group(3) or "")
        if base_key in models:
            if not effort:
                effort = _norm_effort_word(vm.group(2))
            return base_key, effort
    # Case-insensitive ID match (e.g. Qoder "auto" -> "Auto")
    low = model.lower()
    for mid in models:
        if mid.lower() == low:
            return mid, effort
    return (stripped_paren or model), effort


def _efforts_for_model(pid: str, model: str, caps: dict[str, Any]) -> list[str]:
    if not caps.get("effort_supported"):
        return []
    emap = caps.get("efforts_by_model") or {}
    if model in emap:
        return list(emap[model] or [])
    return list(agents.effort_options(pid, model) or [])


def resolve_effective(room, pid: str, caps: dict[str, Any] | None = None, st: dict[str, Any] | None = None) -> dict[str, str]:
    """Resolve concrete default and effective (model, effort) for any agent so UI never shows generic placeholders."""
    caps = caps or capabilities(room, pid)
    wd = room.workdir() if room is not None else None
    models = list(caps.get("models") or [])
    is_desktop = room is not None and execution.binding(room, pid)["endpoint"] == "desktop"
    own_m, own_e = room.own_models(pid) if room is not None else ("", "")

    # 1) Determine concrete default_model / default_effort (from saved defaults -> local CLI config -> catalog default -> first catalog model)
    dm, de = agents.ROOM_DEFAULTS[pid]
    if not (dm and de):
        cm, ce = cli_settings(pid, wd)
        if not dm and cm:
            dm = cm
            if not de and ce:
                de = ce
        elif dm and not de and ce:
            cm_norm, _ = _canonicalize_model_effort(cm, ce, caps)
            if cm == dm or cm_norm == dm or (caps.get("model_labels") or {}).get(dm) == cm:
                de = ce
    if not dm and caps.get("catalog_default_model"):
        dm = caps["catalog_default_model"]
    if not de and caps.get("catalog_default_effort"):
        de = caps["catalog_default_effort"]
    dm, de = _canonicalize_model_effort(dm, de, caps)
    if not dm and models:
        dm = models[0]
    default_efforts = _efforts_for_model(pid, dm, caps)
    if not default_efforts:
        de = ""
    elif de not in default_efforts:
        de = "medium" if "medium" in default_efforts else default_efforts[0]

    # 2) Determine concrete effective_model / effective_effort for this room
    actual = (caps.get("observed") or (st.get("observed") if st else None) or {})
    if is_desktop or (st and st.get("apply_status") == "read_only"):
        em = str(actual.get("model") or dm or "")
        ee = str(actual.get("effort") or de or "")
    else:
        em = own_m or str(actual.get("model") or "") or dm
        if own_e:
            ee = own_e
        elif not own_m and actual.get("effort"):
            ee = str(actual.get("effort"))
        else:
            ee = de
    em, ee = _canonicalize_model_effort(em, ee, caps)
    eff_choices = _efforts_for_model(pid, em, caps)
    if not is_desktop:
        if not eff_choices:
            ee = ""
        elif ee not in eff_choices:
            ee = de if de in eff_choices else ("medium" if "medium" in eff_choices else eff_choices[0])

    return {
        "effective_model": em,
        "effective_effort": ee,
        "default_model": dm,
        "default_effort": de,
    }


def request_id(room, pid):
    model, effort = room.effective_models(pid)
    return hashlib.sha256(json.dumps([model, effort, execution.version(room, pid)]).encode()).hexdigest()[:24]


def state(room, pid):
    owner = execution.binding(room, pid)
    selected = room.effective_models(pid)
    requested = {"model": selected[0], "effort": selected[1], "revision": request_id(room, pid)}
    saved = room.meta.get("model_state", {}).get(pid) or {}
    status = saved.get("status", "pending") if saved.get("request_id") == requested["revision"] else "pending"
    if owner["endpoint"] == "desktop":
        status = "read_only"
    return {"requested": requested, "accepted": saved.get("accepted"), "observed": saved.get("observed"),
            "apply_status": status, "apply_error": saved.get("error", "") if status == "failed" else ""}


def accepted(room, pid, revision, source, observed=None):
    if revision != request_id(room, pid):
        return
    model, effort = room.effective_models(pid)
    with room.lock:
        old = copy.deepcopy(room.meta.get("model_state", {}))
        room.meta.setdefault("model_state", {})[pid] = {"request_id": revision, "status": "applied", "error": "",
            "accepted": {"model": model, "effort": effort, "source": source, "at": time.time()}, "observed": observed}
        try:
            room.save_meta()
        except OSError:
            room.meta["model_state"] = old
            raise


def result(room, pid, revision, ok, text, sid):
    if execution.binding(room, pid)["endpoint"] == "desktop" or revision != request_id(room, pid):
        return
    if ok:
        from . import native_session
        actual = native_session.observed(pid, sid) if native_session.provider(pid) else None
        accepted(room, pid, revision, "使用指定设置的调用已完成", actual)
    elif any(marker in text for marker in ("ACP 拒绝", "设置接口", "model_not_found", "unsupported model", "invalid model")):
        with room.lock:
            row = room.meta.setdefault("model_state", {}).setdefault(pid, {})
            row.update(request_id=revision, status="failed", error=text[:500])
            room.save_meta()
