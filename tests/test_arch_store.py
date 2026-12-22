# -*- coding: utf-8 -*-
"""Tests for AnY Engineering Space four-layer storage and untrusted input sanitization."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".test-tmp"
SCRATCH.mkdir(exist_ok=True)
DATA = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="arch-store-", ignore_cleanup_errors=True)
os.environ["ROUNDTABLE_LOG_DIR"] = DATA.name
sys.path.insert(0, str(ROOT))

from bridge.arch_model import (
    is_protected_arch_path,
    make_edge,
    make_node,
    normalize_rel_path,
    sanitize_layer1_arch,
)
from bridge.arch_store import (
    ArchIndexStore,
    layer1_arch_path,
    layer1_modules_dir,
    load_view,
    read_layer1,
    save_view,
    workspace_dir,
    write_layer1,
)


def tearDownModule():
    DATA.cleanup()


class ArchStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="repo-", ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.workdir = self.tmp.name

    def test_path_normalization_and_protection(self):
        self.assertEqual(normalize_rel_path("bridge\\arch_model.py"), "bridge/arch_model.py")
        self.assertTrue(is_protected_arch_path(".any/arch.json"))
        self.assertTrue(is_protected_arch_path(".any/modules/mod_1.json"))
        self.assertFalse(is_protected_arch_path("bridge/common.py"))
        with self.assertRaises(ValueError):
            normalize_rel_path("../outside.py")
        with self.assertRaises(ValueError):
            normalize_rel_path("/etc/passwd")
        with self.assertRaises(ValueError):
            normalize_rel_path("C:\\Windows\\system.ini")

    def test_untrusted_layer1_sanitization_and_federated_refs(self):
        raw = {
            "name": "Demo",
            "nodes": [
                {
                    "id": "dom:core",
                    "title": "Core",
                    "kind": "domain",
                    "paths": ["bridge/core.py", "../escape.py", "/abs/bad.py"],
                    "structure_state": "planned",
                    "impl_state": "missing",
                },
                {"id": "bad id with spaces!", "title": "Invalid"},
            ],
            "edges": [
                {"source": "dom:core", "target": "dom:core", "kind": "planned"},
                {"source": "dom:core", "target": "mod:ui", "kind": "http", "rule_status": "allowed"},
            ],
            "federated_refs": [
                {"id": "sub-app", "path": "packages/sub/.any/arch.json", "label": "Sub App"},
                {"id": "evil", "path": "../../secret.json"},
            ],
        }
        clean = sanitize_layer1_arch(raw)
        self.assertEqual(len(clean["nodes"]), 1)
        self.assertEqual(clean["nodes"][0]["paths"], ["bridge/core.py"])
        self.assertEqual(len(clean["edges"]), 1)
        self.assertEqual(clean["edges"][0]["source_kind"], "declared")
        self.assertEqual(len(clean["federated_refs"]), 1)
        self.assertEqual(clean["federated_refs"][0]["path"], "packages/sub/.any/arch.json")

    def test_four_layer_isolation_and_undo_stack(self):
        store = ArchIndexStore(self.workdir)
        # Layer 1 must NOT exist until explicitly committed
        self.assertFalse(os.path.exists(layer1_arch_path(self.workdir)))

        # Layer 3 schemas must be initialized cleanly
        ws_root = workspace_dir(store.workspace_id)
        for db_name, expected_table in (("state.sqlite3", "assignments"), ("traces.sqlite3", "trace_events")):
            db_path = os.path.join(ws_root, db_name)
            self.assertTrue(os.path.isfile(db_path))
            conn = sqlite3.connect(db_path)
            try:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                self.assertIn(expected_table, tables)
            finally:
                conn.close()

        # Layer 2 draft + undo
        n1 = make_node(node_id="dom:a", title="A", kind="domain", structure_state="planned", impl_state="missing")
        n2 = make_node(node_id="mod:b", title="B", kind="module", parent_id="dom:a", paths=["src/b.py"])
        e1 = make_edge(source="dom:a", target="mod:b", kind="planned", source_kind="declared", rule_status="allowed")
        d1 = store.save_draft(nodes=[n1], edges=[], summary={}, scale_tier="small", head_ref="main@1")
        self.assertEqual(d1["revision"], 1)
        d2 = store.save_draft(nodes=[n1, n2], edges=[e1], summary={}, scale_tier="small", head_ref="main@1", push_undo_label="add B")
        self.assertEqual(d2["undo_depth"], 1)

        restored = store.pop_undo()
        self.assertIsNotNone(restored)
        self.assertEqual(len(restored["nodes"]), 1)
        self.assertEqual(restored["restored_label"], "add B")

        # Layer 4 personal view isolation must never write to Layer 1
        save_view("owner", store.workspace_id, {"positions": {"dom:a": {"x": 120, "y": 240}}, "pinned": ["dom:a"]})
        save_view("dev-mobile", store.workspace_id, {"positions": {"dom:a": {"x": 10, "y": 20}}, "viewport": {"x": 5, "y": 6, "scale": 0.8}})
        self.assertEqual(load_view("owner", store.workspace_id)["positions"]["dom:a"], {"x": 120.0, "y": 240.0})
        self.assertEqual(load_view("dev-mobile", store.workspace_id)["positions"]["dom:a"], {"x": 10.0, "y": 20.0})
        self.assertFalse(os.path.exists(layer1_arch_path(self.workdir)))

        # Explicit Layer 1 commit writes .any/arch.json + .any/modules/*.json
        commit_res = write_layer1(self.workdir, name="Demo", nodes=[n1, n2], edges=[e1])
        self.assertEqual(commit_res["module_count"], 2)
        self.assertEqual(commit_res["module_files"], 1)
        self.assertTrue(os.path.isfile(layer1_arch_path(self.workdir)))
        self.assertTrue(os.path.isdir(layer1_modules_dir(self.workdir)))

        loaded, exists = read_layer1(self.workdir)
        self.assertTrue(exists)
        self.assertEqual({n["id"] for n in loaded["nodes"]}, {"dom:a", "mod:b"})
        self.assertEqual(len(loaded["edges"]), 1)


if __name__ == "__main__":
    unittest.main()
