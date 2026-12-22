# -*- coding: utf-8 -*-
"""Comprehensive A1-R1 regression tests covering all codex review findings (P0-01..P0-05 + R1.6..R1.7)."""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".test-tmp"
SCRATCH.mkdir(exist_ok=True)
DATA = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="arch-r1-", ignore_cleanup_errors=True)
os.environ["ROUNDTABLE_LOG_DIR"] = DATA.name
sys.path.insert(0, str(ROOT))

from bridge import guard as G
from bridge import projects, web
from bridge.arch_scan import scan_workspace
from bridge.arch_service import arch_service
from bridge.arch_store import layer1_arch_path, layer1_modules_dir, read_layer1
from bridge.cli import LocalClient, _run_arch_command


def tearDownModule():
    DATA.cleanup()


class ArchR1HardeningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.port = cls.server.server_address[1]

    def _req(self, method: str, path: str, body=None, token: str | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"X-RT-Token": web.RT_TOKEN if token is None else token}
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        try:
            conn.request(method, path, payload, headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw else {})
        finally:
            conn.close()

    def test_r1_1_lossless_commit_and_atomic_rollback(self):
        """P0-01: commit preserves rules, federated_refs, metadata, unmanaged files, and rolls back on I/O failure."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-l1-", ignore_cleanup_errors=True) as wd:
            os.makedirs(layer1_modules_dir(wd), exist_ok=True)
            initial_arch = {
                "schema_version": 1,
                "name": "LosslessDemo",
                "nodes": [{"id": "dom:a", "title": "DomainA", "kind": "domain"}],
                "edges": [],
                "rules": [{"from": "dom:a", "to": "dom:b", "effect": "forbidden", "reason": "no cycle"}],
                "federated_refs": [{"id": "sub", "path": "packages/sub/.any/arch.json", "label": "Sub"}],
                "metadata": {"owner_team": "platform"},
            }
            with open(layer1_arch_path(wd), "w", encoding="utf-8") as f:
                json.dump(initial_arch, f)
            custom_json = os.path.join(layer1_modules_dir(wd), "custom_notes.json")
            with open(custom_json, "w", encoding="utf-8") as f:
                json.dump({"note": "keep-me"}, f)

            arch_service.rescan(wd, force=True)
            arch_service.edit_draft(wd, "create_node", {"id": "mod:x", "title": "ModX", "kind": "module", "parent_id": "dom:a"})
            res = arch_service.commit_layer1(wd, name="LosslessDemo")
            self.assertEqual(res["rules_count"], 1)
            self.assertEqual(res["federated_refs_count"], 1)

            loaded, exists = read_layer1(wd)
            self.assertTrue(exists)
            self.assertEqual(len(loaded["rules"]), 1)
            self.assertEqual(loaded["rules"][0]["reason"], "no cycle")
            self.assertEqual(len(loaded["federated_refs"]), 1)
            self.assertEqual(loaded["federated_refs"][0]["path"], "packages/sub/.any/arch.json")
            self.assertEqual(loaded["metadata"].get("owner_team"), "platform")
            self.assertTrue(os.path.isfile(custom_json), "Unmanaged JSON in .any/modules must NOT be deleted")

            # Simulate mid-commit I/O error on os.replace -> original arch.json must be rolled back intact
            before_bytes = Path(layer1_arch_path(wd)).read_bytes()
            arch_service.edit_draft(wd, "create_node", {"id": "mod:y", "title": "ModY", "kind": "module", "parent_id": "dom:a"})
            real_replace = os.replace
            calls = {"n": 0}

            def flaky_replace(src, dst):
                calls["n"] += 1
                if calls["n"] >= 2:
                    raise OSError("disk full simulated")
                return real_replace(src, dst)

            with patch("os.replace", side_effect=flaky_replace):
                with self.assertRaises(OSError):
                    arch_service.commit_layer1(wd, name="LosslessDemo")

            self.assertEqual(Path(layer1_arch_path(wd)).read_bytes(), before_bytes)

    def test_r1_2_split_ownership_persists_across_commit_and_rescan(self):
        """P0-02: Splitting room_0.py into a new module survives commit AND full rescan without reverting."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-split-", ignore_cleanup_errors=True) as wd:
            pkg = os.path.join(wd, "pkg")
            os.makedirs(pkg, exist_ok=True)
            for i in range(10):
                with open(os.path.join(pkg, f"room_{i}.py"), "w", encoding="utf-8") as f:
                    f.write(f"def fn_{i}():\n    return {i}\n")

            draft = arch_service.rescan(wd, force=True)
            room0 = next(n for n in draft["nodes"] if n["kind"] == "file" and n["title"] == "room_0.py")
            orig_mod_id = room0["parent_id"]
            self.assertIsNotNone(orig_mod_id)

            split_res = arch_service.edit_draft(
                wd,
                "split",
                {"id": orig_mod_id, "move_ids": [room0["id"]], "new_title": "RoomZeroModule"},
            )
            new_mod_id = split_res["new_container"]["id"]
            self.assertEqual(split_res["preserved_child_ids"], [room0["id"]])
            self.assertNotIn("pkg/room_0.py", split_res["original_container"]["paths"])
            self.assertIn("pkg/room_0.py", split_res["new_container"]["paths"])

            # Commit to Layer 1 and force-rescan
            arch_service.commit_layer1(wd, name="SplitDemo")
            after = arch_service.rescan(wd, force=True)
            nodes_by_id = {n["id"]: n for n in after["nodes"]}
            self.assertIn(room0["id"], nodes_by_id)
            self.assertEqual(nodes_by_id[room0["id"]]["parent_id"], new_mod_id)
            self.assertIn("pkg/room_0.py", nodes_by_id[new_mod_id]["paths"])
            self.assertNotIn("pkg/room_0.py", nodes_by_id[orig_mod_id]["paths"])

            # Single write-owner invariant: pkg/room_0.py appears in at most ONE module's paths
            owners = [n["id"] for n in after["nodes"] if n["kind"] in ("module", "group") and "pkg/room_0.py" in (n.get("paths") or [])]
            self.assertEqual(owners, [new_mod_id])

    def test_r1_3_three_way_merge_preserves_unsaved_edits_and_ungroup_on_rescan(self):
        """P0-03: Unsaved rename & ungroup of committed nodes survive rescan."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-merge-", ignore_cleanup_errors=True) as wd:
            # Create and commit initial structure
            r_a = arch_service.edit_draft(wd, "create_node", {"id": "mod:a", "title": "A", "kind": "module"})
            r_b = arch_service.edit_draft(wd, "create_node", {"id": "mod:b", "title": "B", "kind": "module"})
            r_c = arch_service.edit_draft(wd, "create_node", {"id": "mod:c", "title": "C", "kind": "module"})
            grp = arch_service.edit_draft(wd, "group", {"node_ids": [r_b["node"]["id"], r_c["node"]["id"]], "title": "SavedGroup"})
            grp_id = grp["group"]["id"]
            arch_service.commit_layer1(wd, name="MergeDemo")

            # Scenario 1: rename A -> changed without committing, then rescan
            arch_service.edit_draft(wd, "update_node", {"id": r_a["node"]["id"], "title": "changed"})
            # Scenario 2: ungroup SavedGroup without committing, then rescan
            arch_service.edit_draft(wd, "ungroup", {"id": grp_id})

            after = arch_service.rescan(wd, force=True)
            by_id = {n["id"]: n for n in after["nodes"]}
            self.assertEqual(by_id[r_a["node"]["id"]]["title"], "changed")
            self.assertNotIn(grp_id, by_id, "Ungrouped container must NOT resurrect on rescan")
            self.assertIn(r_b["node"]["id"], by_id)
            self.assertIn(r_c["node"]["id"], by_id)

    def test_r1_4_http_concurrency_409_and_idempotency(self):
        """P0-04: Stale base_revision/epoch returns 409; duplicate request_id replays idempotently."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-http-", ignore_cleanup_errors=True) as wd:
            proj = projects.create("ConcurrencyDemo", workdir=wd)
            pid = proj["id"]

            st, g = self._req("GET", f"/api/arch/graph?project={pid}")
            self.assertEqual(st, 200)
            rev1 = g["revision"]
            epoch1 = g["workspace_epoch"]
            ws_id = g["workspace_id"]

            # Missing base_revision -> 400
            st, _ = self._req("POST", "/api/arch/edit", {"project": pid, "action": "create_node", "title": "MissingRev"})
            self.assertEqual(st, 400)

            # Device A succeeds with rev1 + request_id
            req_a = "req-dev-a-1"
            st, res_a = self._req("POST", "/api/arch/edit", {
                "project": pid,
                "workspace_id": ws_id,
                "workspace_epoch": epoch1,
                "base_revision": rev1,
                "request_id": req_a,
                "action": "create_node",
                "title": "FromA",
            })
            self.assertEqual(st, 200)
            rev2 = res_a["revision"]
            self.assertGreater(rev2, rev1)

            # Duplicate request_id replay returns original result without duplicating node
            st, replay = self._req("POST", "/api/arch/edit", {
                "project": pid,
                "workspace_id": ws_id,
                "workspace_epoch": epoch1,
                "base_revision": rev1,
                "request_id": req_a,
                "action": "create_node",
                "title": "FromA",
            })
            self.assertEqual(st, 200)
            self.assertTrue(replay.get("idempotent_replay"))
            self.assertEqual(replay["node"]["id"], res_a["node"]["id"])

            # Device B with stale base_revision -> 409 Conflict
            st, conflict = self._req("POST", "/api/arch/edit", {
                "project": pid,
                "workspace_id": ws_id,
                "workspace_epoch": epoch1,
                "base_revision": rev1,
                "request_id": "req-dev-b-1",
                "action": "create_node",
                "title": "FromB",
            })
            self.assertEqual(st, 409)
            self.assertTrue(conflict.get("conflict"))
            self.assertEqual(conflict.get("current_revision"), rev2)

            # Stale commit -> 409 Conflict
            st, c_conflict = self._req("POST", "/api/arch/commit", {
                "project": pid,
                "workspace_id": ws_id,
                "workspace_epoch": epoch1,
                "base_revision": rev1,
                "request_id": "req-commit-stale",
            })
            self.assertEqual(st, 409)
            self.assertEqual(c_conflict.get("current_revision"), rev2)

            # Fresh commit succeeds -> 200
            st, ok_commit = self._req("POST", "/api/arch/commit", {
                "project": pid,
                "workspace_id": ws_id,
                "workspace_epoch": epoch1,
                "base_revision": rev2,
                "request_id": "req-commit-fresh",
            })
            self.assertEqual(st, 200)
            self.assertTrue(ok_commit.get("ok"))

    def test_r1_5_proxy_ports_ungroup_edge_preservation_and_undo_redo(self):
        """P0-05: Ungrouping preserves direct declared edges (pending or proxy-rewired) and undo/redo restores all."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-ports-", ignore_cleanup_errors=True) as wd:
            order = arch_service.edit_draft(wd, "create_node", {"id": "mod:order", "title": "订单模块"})["node"]["id"]
            pay = arch_service.edit_draft(wd, "create_node", {"id": "mod:pay", "title": "支付模块"})["node"]["id"]
            bal = arch_service.edit_draft(wd, "create_node", {"id": "mod:bal", "title": "余额支付", "parent_id": pay})["node"]["id"]
            wx = arch_service.edit_draft(wd, "create_node", {"id": "mod:wx", "title": "微信支付", "parent_id": pay})["node"]["id"]
            edge = arch_service.edit_draft(wd, "connect", {"source": order, "target": pay, "kind": "planned", "label": "扣款"})["edge"]

            # Ungroup pay without unique proxy -> edge MUST be preserved in pending_edges, not silently deleted
            ungrp = arch_service.edit_draft(wd, "ungroup", {"id": pay})
            self.assertEqual(len(ungrp["pending_edges"]), 1)
            pe = ungrp["pending_edges"][0]
            self.assertEqual(pe["id"], edge["id"])
            self.assertEqual(set(pe["candidate_node_ids"]), {bal, wx})

            # Undo restores pay container and original direct edge intact
            arch_service.edit_draft(wd, "undo", {})
            g_after_undo = arch_service.get_graph(wd)
            self.assertIn(pay, {n["id"] for n in g_after_undo["nodes"]})
            self.assertTrue(any(e["source"] == order and e["target"] == pay for e in g_after_undo["edges"]))
            self.assertEqual(g_after_undo["pending_edges"], [])

            # Redo reapplies ungroup
            arch_service.edit_draft(wd, "redo", {})
            g_after_redo = arch_service.get_graph(wd)
            self.assertEqual(len(g_after_redo["pending_edges"]), 1)

            # Explicit reconnect to wx restores active declared edge
            reconn = arch_service.edit_draft(wd, "reconnect_edge", {"edge_id": pe["id"], "target": wx})
            self.assertEqual(reconn["edge"]["source"], order)
            self.assertEqual(reconn["edge"]["target"], wx)

            # Group bal + wx into PayGroup -> generates proxy port pointing to wx
            grp = arch_service.edit_draft(wd, "group", {"node_ids": [bal, wx], "title": "PayGroup"})
            self.assertTrue(any((p.get("proxy_of") or {}).get("node_id") == wx for p in grp["proxy_ports"]))

    def test_r1_6_scale_tiered_scan_and_dependency_cache_invalidation(self):
        """R1.6: Large-tier repos defer AST parsing until focused; adding a previously missing module invalidates cache."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-scale-", ignore_cleanup_errors=True) as wd:
            for folder in ("alpha", "beta"):
                os.makedirs(os.path.join(wd, folder), exist_ok=True)
                for i in range(6):
                    with open(os.path.join(wd, folder, f"m{i}.py"), "w", encoding="utf-8") as f:
                        f.write(f"X = {i}\n")

            # 12 source files with small_max=4, medium_max=10 triggers large tier (skeleton-only on root)
            large_res = scan_workspace(wd, small_max=4, medium_max=10)
            self.assertEqual(large_res["scale_tier"], "large")
            self.assertEqual(large_res["summary"]["parsed_files"], 0)
            self.assertEqual(large_res["summary"]["deferred_files"], 12)

            # Focusing on alpha/ analyzes only alpha files (bounded)
            focused = scan_workspace(wd, cached_files=large_res["files"], focus_prefixes=["alpha"], small_max=4, medium_max=10)
            self.assertEqual(focused["summary"]["parsed_files"], 6)
            self.assertEqual(focused["summary"]["deferred_files"], 6)

        # Dependency cache invalidation when a referenced module is added later without editing caller
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-inval-", ignore_cleanup_errors=True) as wd:
            pkg = os.path.join(wd, "app")
            os.makedirs(pkg, exist_ok=True)
            with open(os.path.join(pkg, "a.py"), "w", encoding="utf-8") as f:
                f.write("from . import b\ndef run():\n    return b.val()\n")

            s1 = scan_workspace(wd)
            self.assertEqual(s1["files"]["app/a.py"]["imports"], [])
            self.assertTrue(s1["files"]["app/a.py"]["unresolved_imports"])

            # Now add b.py WITHOUT modifying a.py
            with open(os.path.join(pkg, "b.py"), "w", encoding="utf-8") as f:
                f.write("def val():\n    return 42\n")

            s2 = scan_workspace(wd, cached_files=s1["files"])
            self.assertGreaterEqual(s2["summary"]["invalidated_files"], 1)
            targets = {imp["target_path"] for imp in s2["files"]["app/a.py"]["imports"]}
            self.assertIn("app/b.py", targets)

    def test_r1_7_protected_any_guard_and_full_cli_commands(self):
        """R1.7: FileGuard blocks AI writes to .any/**; all new CLI arch subcommands work end-to-end."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r1-cli-", ignore_cleanup_errors=True) as wd:
            fg = G.FileGuard(path=os.path.join(wd, "claims.json"))
            arch_file = os.path.join(wd, ".any", "arch.json")
            mod_file = os.path.join(wd, ".any", "modules", "m1.json")

            # AI touch/claim on .any/** must be blocked
            ok, hit = fg.touch(("room1", "codex"), arch_file, "TestRoom")
            self.assertFalse(ok)
            self.assertEqual(hit["kind"], "protected_arch")
            self.assertIn(".any/**", G.block_text(arch_file, hit))

            claim_res = fg.claim(("room1", "claude"), [mod_file], reason="edit arch")
            self.assertFalse(claim_res[0][1])
            self.assertEqual(claim_res[0][2]["kind"], "protected_arch")

            # Human user is still allowed
            ok_u, _ = fg.touch(("room1", G.USER), arch_file, "TestRoom")
            self.assertTrue(ok_u)

            # End-to-end CLI subcommands against local HTTP server
            proj = projects.create("CliArchFull", workdir=wd)
            pid = proj["id"]
            client = LocalClient(self.port)
            client._token = web.RT_TOKEN

            c1 = _run_arch_command(client.call, SimpleNamespace(arch_action="create", project=pid, workdir="", title="M1", kind="module", parent=""))
            c2 = _run_arch_command(client.call, SimpleNamespace(arch_action="create", project=pid, workdir="", title="M2", kind="module", parent=""))
            id1, id2 = c1["node"]["id"], c2["node"]["id"]

            conn = _run_arch_command(client.call, SimpleNamespace(arch_action="connect", project=pid, workdir="", source=id1, target=id2, kind="planned", label="calls"))
            edge_id = conn["edge"]["id"]
            grp = _run_arch_command(client.call, SimpleNamespace(arch_action="group", project=pid, workdir="", title="G1", node_ids=[id1, id2]))
            gid = grp["group"]["id"]
            spl = _run_arch_command(client.call, SimpleNamespace(arch_action="split", project=pid, workdir="", id=gid, move_ids=[id2], title="G2"))
            g2_id = spl["new_container"]["id"]
            mv = _run_arch_command(client.call, SimpleNamespace(arch_action="move", project=pid, workdir="", id=id2, parent=gid))
            self.assertTrue(mv["ok"])
            und = _run_arch_command(client.call, SimpleNamespace(arch_action="undo", project=pid, workdir=""))
            self.assertTrue(und["ok"])
            red = _run_arch_command(client.call, SimpleNamespace(arch_action="redo", project=pid, workdir=""))
            self.assertTrue(red["ok"])
            disc = _run_arch_command(client.call, SimpleNamespace(arch_action="disconnect", project=pid, workdir="", edge_id=edge_id))
            self.assertTrue(disc["ok"])
            ung = _run_arch_command(client.call, SimpleNamespace(arch_action="ungroup", project=pid, workdir="", id=gid))
            self.assertTrue(ung["ok"])
            self.assertTrue(g2_id)
            com = _run_arch_command(client.call, SimpleNamespace(arch_action="commit", project=pid, workdir=""))
            self.assertTrue(com["ok"])


if __name__ == "__main__":
    unittest.main()
