"""Cross-OS discovery and offline schema validation for AnY's desktop plugins & mods."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

PLUGIN_SCHEMA_V1_1 = "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json"
MCP_SCHEMA_V1_1 = "https://agent-plugins.org/schemas/1.1.0/mcp.schema.json"
HOOKS_SCHEMA_V1_1 = "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json"

PLUGIN_NAME_RE = re.compile(r"^(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")
ALLOWED_PLUGIN_KEYS = frozenset({
    "$schema", "name", "displayName", "version", "description", "author",
    "homepage", "repository", "license", "privacyPolicyUrl", "termsOfServiceUrl",
    "keywords", "extensions",
})
ALLOWED_AUTHOR_KEYS = frozenset({"name", "email", "url"})
ALLOWED_MCP_ROOT_KEYS = frozenset({"$schema", "mcpServers"})
ALLOWED_MCP_TYPES = frozenset({"stdio", "streamable-http", "sse"})


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def bundle_paths(root: Path | None = None) -> dict[str, dict[str, Any]]:
    base = Path(root) if root is not None else repo_root()
    entries = {
        "agent_plugin": {
            "id": "any-desktop",
            "format": "agent-plugins/1.1.0",
            "hosts": ["antigravity", "cursor", "codex", "kiro", "vscode", "github-copilot", "devin"],
            "path": str(base / "plugins" / "any-desktop"),
            "exists": (base / "plugins" / "any-desktop" / "plugin.json").is_file(),
        },
        "claude_mod": {
            "id": "any-bridge",
            "format": "claude-code-mod",
            "hosts": ["claude-cli", "claude-desktop-code-tab", "claude-vscode"],
            "path": str(base / "harness-mods" / "any-bridge"),
            "exists": (base / "harness-mods" / "any-bridge" / ".claude-plugin" / "plugin.json").is_file(),
        },
        "opencode_plugin": {
            "id": "opencode-any-bridge",
            "format": "opencode-plugin",
            "hosts": ["opencode-desktop", "opencode-tui"],
            "path": str(base / "harness-mods" / "opencode-any-bridge"),
            "exists": (base / "harness-mods" / "opencode-any-bridge" / "index.js").is_file(),
        },
    }
    return entries


def validate_agent_plugin(plugin_dir: str | Path) -> list[str]:
    """Validate an Agent Plugins v1.1.0 directory against the closed specification schemas."""
    root = Path(plugin_dir)
    errors: list[str] = []
    manifest_path = root / "plugin.json"
    if not manifest_path.is_file():
        return [f"missing plugin.json in {root}"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as err:
        return [f"invalid plugin.json: {err}"]

    if not isinstance(manifest, dict):
        return ["plugin.json root must be a JSON object"]

    unknown_keys = set(manifest) - ALLOWED_PLUGIN_KEYS
    if unknown_keys:
        errors.append(f"plugin.json contains disallowed keys: {sorted(unknown_keys)}")

    schema = manifest.get("$schema")
    if schema != PLUGIN_SCHEMA_V1_1:
        errors.append(f"plugin.json $schema must be {PLUGIN_SCHEMA_V1_1!r}, got {schema!r}")

    name = manifest.get("name")
    if not isinstance(name, str) or not (1 <= len(name) <= 64) or not PLUGIN_NAME_RE.match(name):
        errors.append(f"plugin.json name is invalid: {name!r}")

    author = manifest.get("author")
    if author is not None:
        if not isinstance(author, dict):
            errors.append("plugin.json author must be an object")
        else:
            bad_author = set(author) - ALLOWED_AUTHOR_KEYS
            if bad_author:
                errors.append(f"plugin.json author contains disallowed keys: {sorted(bad_author)}")
            if not isinstance(author.get("name"), str) or not author["name"].strip():
                errors.append("plugin.json author.name must be a non-empty string")

    mcp_path = root / "mcp.json"
    if mcp_path.is_file():
        try:
            mcp_doc = json.loads(mcp_path.read_text(encoding="utf-8"))
        except Exception as err:
            errors.append(f"invalid mcp.json: {err}")
            mcp_doc = None
        if isinstance(mcp_doc, dict):
            bad_mcp = set(mcp_doc) - ALLOWED_MCP_ROOT_KEYS
            if bad_mcp:
                errors.append(f"mcp.json contains disallowed root keys: {sorted(bad_mcp)}")
            if mcp_doc.get("$schema") != MCP_SCHEMA_V1_1:
                errors.append(f"mcp.json $schema must be {MCP_SCHEMA_V1_1!r}")
            servers = mcp_doc.get("mcpServers")
            if not isinstance(servers, dict) or not servers:
                errors.append("mcp.json mcpServers must be a non-empty object")
            else:
                for srv_name, cfg in servers.items():
                    if not isinstance(cfg, dict):
                        errors.append(f"mcpServers.{srv_name} must be an object")
                        continue
                    kind = cfg.get("type")
                    if kind not in ALLOWED_MCP_TYPES:
                        errors.append(f"mcpServers.{srv_name}.type invalid: {kind!r}")
                    elif kind == "stdio":
                        cmd = cfg.get("command")
                        if not isinstance(cmd, str) or not cmd.strip() or " " in cmd.strip() or "${" in cmd:
                            errors.append(f"mcpServers.{srv_name}.command must be a single literal executable token")
                    else:
                        url = cfg.get("url")
                        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                            errors.append(f"mcpServers.{srv_name}.url must be http(s)")

    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            text = skill_md.read_text(encoding="utf-8")
            if not text.startswith("---\n"):
                errors.append(f"{skill_md.name} missing YAML frontmatter")
                continue
            end_idx = text.find("\n---\n", 4)
            if end_idx < 0:
                errors.append(f"{skill_md.name} unclosed YAML frontmatter")
                continue
            front = text[4:end_idx]
            if f"name: {skill_md.parent.name}" not in front:
                errors.append(f"{skill_md} frontmatter name must match folder {skill_md.parent.name!r}")
            if "description:" not in front:
                errors.append(f"{skill_md} frontmatter missing description")

    return errors
