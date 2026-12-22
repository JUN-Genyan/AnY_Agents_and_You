# -*- coding: utf-8 -*-
"""End-to-end tests for Engineering Space service edits, reverse perspective, HTTP routes, permissions, and CLI."""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".test-tmp"
SCRATCH.mkdir(exist_ok=True)
DATA = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="arch-api-", ignore_cleanup_errors=True)
os.environ["ROUNDTABLE_LOG_DIR"] = DATA.name
sys.path.insert(0, str(ROOT))

from bridge import devices, projects, web
from bridge.arch_service import arch_service
from bridge.arch_store import layer1_arch_path
from bridge.cli import LocalClient, _run_arch_command


def tearDownModule():
    DATA.cleanup()


class ArchServiceAndApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo_tmp = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="arch-proj-", ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.repo_tmp.cleanup)
        cls.repo_dir = cls.repo_tmp.name
        os.makedirs(os.path.join(cls.repo_dir, "pkg"), exist_ok=True)
        with open(os.path.join(cls.repo_dir, "pkg", "core.py"), "w", encoding="utf-8") as f:
            f.write("def calc(x):\n    return x + 1\n")
        with open(os.path.join(cls.repo_dir, "pkg", "service.py"), "w", encoding="utf-8") as f:
            f.write("from . import core\ndef run():\n    return core.calc(1)\n")
        with open(os.path.join(cls.repo_dir, "pkg", "worker.py"), "w", encoding="utf-8") as f:
            f.write("from . import core\ndef work():\n    return core.calc(2)\n")

        cls.project = projects.create("ArchDemo", workdir=cls.repo_dir)
        cls.server = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.port = cls.server.server_address[1]

    def _req(self, method: str, path: str, body=None, token: str | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {}
        tok = web.RT_TOKEN if token is None else token
        if tok:
            headers["X-RT-Token"] = tok
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        try:
            conn.request(method, path, payload, headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                parsed = {"raw": raw}
            return resp.status, parsed
        finally:
            conn.close()

    def test_blank_canvas_group_split_preserve_node_ids_and_undo(self):
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="blank-proj-", ignore_cleanup_errors=True) as blank_dir:
            # Blank project starts empty
            g0 = arch_service.get_graph(blank_dir)
            self.assertEqual(g0["nodes"], [])

            # Create three planned/missing nodes
            r1 = arch_service.edit_draft(blank_dir, "create_node", {"title": "Auth", "kind": "module"})
            r2 = arch_service.edit_draft(blank_dir, "create_node", {"title": "Billing", "kind": "module"})
            r3 = arch_service.edit_draft(blank_dir, "create_node", {"title": "Notify", "kind": "module"})
            id1, id2, id3 = r1["node"]["id"], r2["node"]["id"], r3["node"]["id"]
            self.assertEqual(r1["node"]["structure_state"], "planned")
            self.assertEqual(r1["node"]["impl_state"], "missing")

            # Connect declared edge
            conn_res = arch_service.edit_draft(blank_dir, "connect", {"source": id2, "target": id1, "kind": "planned"})
            self.assertEqual(conn_res["edge"]["source_kind"], "declared")

            # Group 3 nodes into container: MUST preserve every child's exact original node_id
            grp = arch_service.edit_draft(blank_dir, "group", {"node_ids": [id1, id2, id3], "title": "Core Services"})
            group_id = grp["group"]["id"]
            self.assertEqual(set(grp["preserved_child_ids"]), {id1, id2, id3})

            drilled = arch_service.get_graph(blank_dir, parent_id=group_id)
            self.assertEqual({n["id"] for n in drilled["nodes"]}, {id1, id2, id3})

            # Split subset out into sibling container: MUST preserve original node_ids
            split_res = arch_service.edit_draft(blank_dir, "split", {"id": group_id, "move_ids": [id3], "new_title": "Async"})
            self.assertEqual(split_res["preserved_child_ids"], [id3])
            sib_id = split_res["new_container"]["id"]
            self.assertEqual({n["id"] for n in arch_service.get_graph(blank_dir, parent_id=sib_id)["nodes"]}, {id3})
            self.assertEqual({n["id"] for n in arch_service.get_graph(blank_dir, parent_id=group_id)["nodes"]}, {id1, id2})

            # Undo split restores id3 back under group_id with same id
            undo_res = arch_service.edit_draft(blank_dir, "undo", {})
            self.assertTrue(undo_res["ok"])
            self.assertEqual({n["id"] for n in arch_service.get_graph(blank_dir, parent_id=group_id)["nodes"]}, {id1, id2, id3})

            # Pure ungroup removes container while keeping all child node_ids at root
            ungrp = arch_service.edit_draft(blank_dir, "ungroup", {"id": group_id})
            self.assertEqual(set(ungrp["preserved_child_ids"]), {id1, id2, id3})
            root_ids = {n["id"] for n in arch_service.get_graph(blank_dir)["nodes"]}
            self.assertEqual(root_ids, {id1, id2, id3})

            # Commit to Layer 1 and rescan: planned nodes & declared edges survive
            arch_service.commit_layer1(blank_dir, name="BlankDemo")
            self.assertTrue(os.path.isfile(layer1_arch_path(blank_dir)))
            after_scan = arch_service.rescan(blank_dir, force=True)
            self.assertTrue({id1, id2, id3}.issubset({n["id"] for n in after_scan["nodes"]}))

    def test_http_api_reverse_perspective_permissions_and_cli(self):
        pid = self.project["id"]

        # 1. List workspaces
        status, ws = self._req("GET", "/api/arch/workspaces")
        self.assertEqual(status, 200)
        self.assertTrue(any(p["project_id"] == pid for p in ws["projects"]))

        # 2. Fetch root graph & drill down into pkg
        status, g = self._req("GET", f"/api/arch/graph?project={pid}")
        self.assertEqual(status, 200)
        pkg_dom = next(n for n in g["nodes"] if n["title"] == "pkg")
        status, sub = self._req("GET", f"/api/arch/graph?project={pid}&parent={pkg_dom['id']}")
        self.assertEqual(status, 200)
        core_node = next(n for n in sub["nodes"] if n["title"] == "core.py")

        # 3. Reverse perspective on core.py must find both service.py and worker.py
        status, rev = self._req("GET", f"/api/arch/reverse?project={pid}&id={core_node['id']}")
        self.assertEqual(status, 200)
        callers = {item["title"] for item in rev["incoming"]}
        self.assertEqual(callers, {"service.py", "worker.py"})

        # 4. Zero-leakage: unauthorized arbitrary directory must be rejected
        status, denied = self._req("GET", f"/api/arch/graph?project={pid}&workdir={os.path.dirname(self.repo_dir)}")
        self.assertEqual(status, 403)
        self.assertIn("授权范围", denied.get("error", ""))

        # 5. Read-only device can read graph but cannot edit or commit
        ro_link = devices.create_link("RO Tablet")
        devices.configure(ro_link["device"]["id"], read_only=True)
        ro_token = ro_link["token"]
        status, ro_g = self._req("GET", f"/api/arch/graph?project={pid}", token=ro_token)
        self.assertEqual(status, 200)
        status, _ = self._req("POST", "/api/arch/edit", {"project": pid, "action": "create_node", "title": "Nope"}, token=ro_token)
        self.assertEqual(status, 403)
        status, _ = self._req("POST", "/api/arch/commit", {"project": pid}, token=ro_token)
        self.assertEqual(status, 403)

        # 6. Personal non-host device cannot commit Layer 1 (.any/arch.json) directly
        dev_link = devices.create_link("Phone")
        dev_token = dev_link["token"]
        status, _ = self._req("POST", "/api/arch/commit", {"project": pid}, token=dev_token)
        self.assertEqual(status, 403)

        # 7. CLI arch helper commands work end-to-end against HTTP server
        client = LocalClient(self.port)
        client._token = web.RT_TOKEN
        from types import SimpleNamespace
        tree_out = _run_arch_command(client.call, SimpleNamespace(arch_action="tree", project=pid, workdir="", parent="", roles=""))
        self.assertEqual(tree_out["project"]["id"], pid)
        rev_out = _run_arch_command(client.call, SimpleNamespace(arch_action="reverse", project=pid, workdir="", id=core_node["id"]))
        self.assertEqual(rev_out["incoming_count"], 2)


if __name__ == "__main__":
    unittest.main()
