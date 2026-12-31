"""Validation tests for AnY's portable Agent Plugins v1.1.0 package and host mods."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge import desktop_plugins


class AgentPluginBundleTests(unittest.TestCase):
    def test_universal_agent_plugin_conforms_to_v1_1_closed_schema(self):
        root = desktop_plugins.repo_root()
        plugin_dir = root / "plugins" / "any-desktop"
        errors = desktop_plugins.validate_agent_plugin(plugin_dir)
        self.assertEqual(errors, [], f"validation errors: {errors}")

        # Must NOT ship a hanging Stop hook in hooks.json
        self.assertFalse((plugin_dir / "hooks.json").exists())

        # Must NOT hardcode any Bearer credential in mcp.json
        mcp_raw = (plugin_dir / "mcp.json").read_text(encoding="utf-8")
        self.assertNotIn("Authorization", mcp_raw)
        self.assertNotIn("Bearer", mcp_raw)

    def test_validator_rejects_invalid_name_extra_keys_and_command_vars(self):
        with tempfile.TemporaryDirectory(prefix="bad_plugin_") as tmp:
            p = Path(tmp)
            (p / "plugin.json").write_text(json.dumps({
                "$schema": desktop_plugins.PLUGIN_SCHEMA_V1_1,
                "name": "Bad--Name.",
                "extraField": True,
            }), encoding="utf-8")
            (p / "mcp.json").write_text(json.dumps({
                "$schema": desktop_plugins.MCP_SCHEMA_V1_1,
                "mcpServers": {
                    "bad": {"type": "stdio", "command": "${PLUGIN_ROOT}/run.sh"}
                },
            }), encoding="utf-8")
            errors = desktop_plugins.validate_agent_plugin(p)
            self.assertTrue(any("disallowed keys" in e for e in errors), errors)
            self.assertTrue(any("name is invalid" in e for e in errors), errors)
            self.assertTrue(any("literal executable token" in e for e in errors), errors)

    def test_all_shipped_bundles_present_and_well_formed(self):
        bundles = desktop_plugins.bundle_paths()
        for key in ("agent_plugin", "claude_mod", "opencode_plugin"):
            self.assertTrue(bundles[key]["exists"], f"bundle {key} missing at {bundles[key]['path']}")

        # Claude mod manifest & hooks.json
        mod_root = Path(bundles["claude_mod"]["path"])
        mod_manifest = json.loads((mod_root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(mod_manifest["name"], "any-bridge")
        mod_hooks = json.loads((mod_root / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        self.assertIn("./register.js", mod_hooks.get("modules") or [])

        # OpenCode plugin module syntax & helper check (if node is available)
        if shutil.which("node"):
            oc_index = (Path(bundles["opencode_plugin"]["path"]) / "index.js").resolve().as_uri()
            script = (
                f"import('{oc_index}').then(async m => {{"
                "const p = await m.default({ directory: '/tmp/proj' });"
                "const out = JSON.parse(await p.tool.any_bind_info.execute({ room: 'r1', challenge: 'c1' }, { sessionID: 's-42' }));"
                "if (out.sessionID !== 's-42' || !out.command.includes('--session s-42')) process.exit(2);"
                "}).catch(e => { console.error(e); process.exit(1); });"
            )
            res = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=10)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_cli_desktop_plugins_and_status_commands(self):
        from bridge import cli
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["desktop", "plugins", "--validate", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["valid"])
        self.assertEqual(data["errors"], [])
        self.assertTrue(data["bundles"]["agent_plugin"]["exists"])
        self.assertTrue(data["bundles"]["claude_mod"]["exists"])
        self.assertTrue(data["bundles"]["opencode_plugin"]["exists"])

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = cli.main(["desktop", "status", "--opencode-url", "http://127.0.0.1:1", "--json"])
        self.assertEqual(rc2, 0)
        st = json.loads(buf2.getvalue())
        self.assertIn("opencode_shared_server", st)
        self.assertFalse(st["opencode_shared_server"]["reachable"])


if __name__ == "__main__":
    unittest.main()
