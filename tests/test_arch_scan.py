# -*- coding: utf-8 -*-
"""Tests for offline repository discovery, Python/Web static analysis, and AnY self-dogfooding."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".test-tmp"
SCRATCH.mkdir(exist_ok=True)
DATA = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="arch-scan-", ignore_cleanup_errors=True)
os.environ["ROUNDTABLE_LOG_DIR"] = DATA.name
sys.path.insert(0, str(ROOT))

from bridge.arch_group import build_auto_graph
from bridge.arch_scan import scan_workspace
from bridge.arch_service import arch_service


def tearDownModule():
    DATA.cleanup()


class ArchScanTest(unittest.TestCase):
    def test_non_git_repo_python_and_web_cross_boundary_scan(self):
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="sample-repo-", ignore_cleanup_errors=True) as wd:
            os.makedirs(os.path.join(wd, "api"), exist_ok=True)
            os.makedirs(os.path.join(wd, "web"), exist_ok=True)
            os.makedirs(os.path.join(wd, "docs"), exist_ok=True)
            with open(os.path.join(wd, "api", "common.py"), "w", encoding="utf-8") as f:
                f.write("def helper():\n    return 1\n")
            with open(os.path.join(wd, "api", "routes.py"), "w", encoding="utf-8") as f:
                f.write(
                    "from typing import TYPE_CHECKING\n"
                    "from . import common\n"
                    "if TYPE_CHECKING:\n"
                    "    from . import broken\n"
                    "ROUTES = {'/api/items': 'list_items'}\n"
                    "def list_items():\n"
                    "    return common.helper()\n"
                )
            with open(os.path.join(wd, "api", "broken.py"), "w", encoding="utf-8") as f:
                f.write("def broken(:\n    pass\n")
            with open(os.path.join(wd, "web", "app.js"), "w", encoding="utf-8") as f:
                f.write(
                    "import { render } from './ui.js';\n"
                    "export async function load(){ return fetch('/api/items'); }\n"
                )
            with open(os.path.join(wd, "web", "ui.js"), "w", encoding="utf-8") as f:
                f.write("export function render(){ return true; }\n")
            with open(os.path.join(wd, "docs", "README.md"), "w", encoding="utf-8") as f:
                f.write("# Docs\n")

            res = scan_workspace(wd)
            files = res["files"]
            self.assertIn("api/routes.py", files)
            self.assertEqual(files["docs/README.md"]["role"], "doc")
            # Syntax error degrades gracefully with warning
            self.assertTrue(files["api/broken.py"]["warnings"])
            # Python import resolved
            py_targets = {i["target_path"] for i in files["api/routes.py"]["imports"]}
            self.assertIn("api/common.py", py_targets)
            # Web ESM import resolved
            js_targets = {i["target_path"] for i in files["web/app.js"]["imports"]}
            self.assertIn("web/ui.js", js_targets)
            # Cross-boundary JS -> Python HTTP route edge resolved
            self.assertTrue(
                any(e["source_path"] == "web/app.js" and e["target_path"] == "api/routes.py" and e["route"] == "/api/items"
                    for e in res["http_edges"])
            )

            nodes, edges = build_auto_graph(res)
            self.assertTrue(any(e["kind"] == "http" for e in edges))
            self.assertTrue(any(n["kind"] == "domain" and n["role"] == "doc" for n in nodes))

    def test_any_source_self_dogfood_scan_and_hub_detection(self):
        # Scan real AnY-source repository (Pilot #0)
        draft = arch_service.rescan(str(ROOT), force=True)
        summary = draft["summary"]
        self.assertGreater(summary["total_files"], 200)

        nodes_by_path = {n["paths"][0]: n for n in draft["nodes"] if n["kind"] == "file" and n.get("paths")}
        # Untracked in-progress files in bridge/ must be discovered if present on disk
        for pilot_file in ("bridge/group_semantic.py", "bridge/task_branches.py", "bridge/arch_model.py"):
            if os.path.isfile(ROOT / pilot_file):
                self.assertIn(pilot_file, nodes_by_path)

        # Shared hubs like bridge/common.py and bridge/access.py must be marked as hubs without dropping edges
        common_node = nodes_by_path["bridge/common.py"]
        access_node = nodes_by_path["bridge/access.py"]
        self.assertTrue(common_node["is_shared_hub"])
        self.assertTrue(access_node["is_shared_hub"])
        common_in_edges = [e for e in draft["edges"] if e["target"] == common_node["id"]]
        self.assertGreaterEqual(len(common_in_edges), 30)

        # Default L0 view shows only source domains so docs/design/tests don't crowd the canvas
        graph = arch_service.get_graph(str(ROOT))
        top_roles = {n["role"] for n in graph["nodes"]}
        self.assertEqual(top_roles, {"source"})

        # Incremental rescan should reuse almost all files and run fast
        inc = arch_service.rescan(str(ROOT), force=False)
        self.assertGreater(inc["summary"]["reused_files"], 100)


if __name__ == "__main__":
    unittest.main()
