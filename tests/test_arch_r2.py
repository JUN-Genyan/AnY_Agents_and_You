# -*- coding: utf-8 -*-
"""Phase A1-R2 regression suite: Git branch baseline isolation, external manifest drift,
strict scoped idempotency, unmanaged filename collision safety, and real Chrome E2E."""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".test-tmp"
SCRATCH.mkdir(exist_ok=True)
DATA = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="arch-r2-", ignore_cleanup_errors=True)
os.environ["ROUNDTABLE_LOG_DIR"] = DATA.name
sys.path.insert(0, str(ROOT))

from bridge import devices, projects, web
from bridge.arch_service import arch_service
from bridge.arch_store import layer1_arch_path, layer1_modules_dir, read_layer1


def tearDownModule():
    DATA.cleanup()


def _git(cwd: str, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return proc.stdout.strip()


class ArchR2HardeningTest(unittest.TestCase):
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
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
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

    def test_r2_2_git_branch_baseline_and_undo_isolation(self):
        """P0-02: Switching Git branches isolates drafts & undo/redo while preserving uncommitted edits on return."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r2-git-", ignore_cleanup_errors=True) as wd:
            _git(wd, "init", "-b", "main")
            _git(wd, "config", "user.email", "test@any.local")
            _git(wd, "config", "user.name", "AnY Test")

            os.makedirs(os.path.join(wd, ".any"), exist_ok=True)
            with open(layer1_arch_path(wd), "w", encoding="utf-8") as f:
                json.dump({
                    "schema_version": 1,
                    "name": "BranchRepo",
                    "nodes": [{"id": "mod:a", "title": "main original", "kind": "module"}],
                    "edges": [],
                }, f)
            with open(os.path.join(wd, "app.py"), "w", encoding="utf-8") as f:
                f.write("X = 1\n")
            _git(wd, "add", ".")
            _git(wd, "commit", "-m", "main initial")

            _git(wd, "checkout", "-b", "other")
            with open(layer1_arch_path(wd), "w", encoding="utf-8") as f:
                json.dump({
                    "schema_version": 1,
                    "name": "BranchRepo",
                    "nodes": [{"id": "mod:a", "title": "other original", "kind": "module"}],
                    "edges": [],
                }, f)
            _git(wd, "add", ".any/arch.json")
            _git(wd, "commit", "-m", "other arch")

            # 1. Switch back to main and make an uncommitted rename
            _git(wd, "checkout", "main")
            g_main0 = arch_service.get_graph(wd)
            self.assertEqual(g_main0["baseline_id"], "branch:main")
            epoch_main = g_main0["workspace_epoch"]
            arch_service.edit_draft(wd, "update_node", {"id": "mod:a", "title": "local main"})
            g_main1 = arch_service.get_graph(wd)
            self.assertEqual(next(n for n in g_main1["nodes"] if n["id"] == "mod:a")["title"], "local main")
            self.assertEqual(g_main1["undo_depth"], 1)

            # 2. Normal same-branch commit must keep main's baseline_id, uncommitted draft, and undo history
            with open(os.path.join(wd, "app.py"), "w", encoding="utf-8") as f:
                f.write("X = 2\n")
            _git(wd, "add", "app.py")
            _git(wd, "commit", "-m", "same branch edit")
            g_main_after_commit = arch_service.get_graph(wd)
            self.assertEqual(g_main_after_commit["baseline_id"], "branch:main")
            self.assertEqual(next(n for n in g_main_after_commit["nodes"] if n["id"] == "mod:a")["title"], "local main")
            self.assertEqual(g_main_after_commit["undo_depth"], 1)

            # 3. Switch to `other`: must NOT inherit main's draft or undo stack, and must bump workspace_epoch
            _git(wd, "checkout", "other")
            g_other = arch_service.get_graph(wd)
            self.assertEqual(g_other["baseline_id"], "branch:other")
            self.assertGreater(g_other["workspace_epoch"], epoch_main)
            self.assertEqual(next(n for n in g_other["nodes"] if n["id"] == "mod:a")["title"], "other original")
            self.assertEqual(g_other["undo_depth"], 0)
            with self.assertRaises(ValueError):
                arch_service.edit_draft(wd, "undo", {})

            # Commit on `other` writes `other original` — NEVER main's old title
            arch_service.commit_layer1(wd, name="BranchRepo")
            l1_other, _ = read_layer1(wd)
            self.assertEqual(next(n for n in l1_other["nodes"] if n["id"] == "mod:a")["title"], "other original")
            _git(wd, "add", ".any")
            _git(wd, "commit", "-m", "commit other arch")

            # 4. Switch back to `main`: uncommitted `local main` draft & undo stack are still safely preserved!
            _git(wd, "checkout", "main")
            g_main_return = arch_service.get_graph(wd)
            self.assertEqual(g_main_return["baseline_id"], "branch:main")
            self.assertEqual(next(n for n in g_main_return["nodes"] if n["id"] == "mod:a")["title"], "local main")
            self.assertEqual(g_main_return["undo_depth"], 1)

    def test_r2_3_external_manifest_change_blocks_silent_overwrite(self):
        """P0-03: External modification to .any/arch.json causes commit to return 409 ARCH_MANIFEST_CHANGED."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r2-ext-", ignore_cleanup_errors=True) as wd:
            proj = projects.create("ExternalEditDemo", workdir=wd)
            pid = proj["id"]

            st, g = self._req("GET", f"/api/arch/graph?project={pid}")
            self.assertEqual(st, 200)
            # Initial commit creates .any/arch.json
            st, r1 = self._req("POST", "/api/arch/edit", {
                "project": pid,
                "workspace_id": g["workspace_id"],
                "workspace_epoch": g["workspace_epoch"],
                "base_revision": g["revision"],
                "request_id": "ext-init-1",
                "action": "create_node",
                "id": "mod:one",
                "title": "One",
            })
            self.assertEqual(st, 200)
            st, c1 = self._req("POST", "/api/arch/commit", {
                "project": pid,
                "workspace_id": g["workspace_id"],
                "workspace_epoch": r1["workspace_epoch"],
                "base_revision": r1["revision"],
                "request_id": "ext-commit-1",
            })
            self.assertEqual(st, 200)

            # External tool edits .any/arch.json directly on disk adding "other editor"
            with open(layer1_arch_path(wd), "r", encoding="utf-8") as f:
                disk_data = json.load(f)
            disk_data["nodes"].append({"id": "mod:ext", "title": "other editor", "kind": "module"})
            with open(layer1_arch_path(wd), "w", encoding="utf-8") as f:
                json.dump(disk_data, f, ensure_ascii=False, indent=2)

            # AnY holds pre-external-edit draft and attempts commit -> MUST return 409 ARCH_MANIFEST_CHANGED
            st, conflict = self._req("POST", "/api/arch/commit", {
                "project": pid,
                "workspace_id": g["workspace_id"],
                "workspace_epoch": c1["workspace_epoch"],
                "base_revision": c1["revision"],
                "request_id": "ext-commit-2",
            })
            self.assertEqual(st, 409)
            self.assertEqual(conflict.get("code"), "ARCH_MANIFEST_CHANGED")
            self.assertTrue(conflict.get("requires_merge"))

            # External node MUST still exist on disk untouched
            l1, _ = read_layer1(wd)
            self.assertIn("mod:ext", {n["id"] for n in l1["nodes"]})

    def test_r2_4_strict_scoped_idempotency_and_full_version_fields(self):
        """P1-01: Full version fields enforced; reusing request_id across action/params returns 409; actors isolated."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r2-idem-", ignore_cleanup_errors=True) as wd:
            proj = projects.create("IdemDemo", workdir=wd)
            pid = proj["id"]
            st, g = self._req("GET", f"/api/arch/graph?project={pid}")
            self.assertEqual(st, 200)

            # Omitting workspace_id / workspace_epoch / request_id -> 400
            st, _ = self._req("POST", "/api/arch/edit", {
                "project": pid,
                "base_revision": g["revision"],
                "action": "create_node",
                "title": "Incomplete",
            })
            self.assertEqual(st, 400)

            # Create node with request_id='first'
            body = {
                "project": pid,
                "workspace_id": g["workspace_id"],
                "workspace_epoch": g["workspace_epoch"],
                "base_revision": g["revision"],
                "request_id": "first",
                "action": "create_node",
                "title": "Alpha",
            }
            st, res1 = self._req("POST", "/api/arch/edit", body)
            self.assertEqual(st, 200)

            # Exact same action + params + request_id -> idempotent 200 replay
            st, replay = self._req("POST", "/api/arch/edit", body)
            self.assertEqual(st, 200)
            self.assertTrue(replay.get("idempotent_replay"))
            self.assertEqual(replay["node"]["id"], res1["node"]["id"])

            # Reusing request_id='first' for commit (different action) -> 409 IDEMPOTENCY_CONFLICT
            st, bad_commit = self._req("POST", "/api/arch/commit", {
                "project": pid,
                "workspace_id": g["workspace_id"],
                "workspace_epoch": res1["workspace_epoch"],
                "base_revision": res1["revision"],
                "request_id": "first",
            })
            self.assertEqual(st, 409)
            self.assertEqual(bad_commit.get("code"), "IDEMPOTENCY_CONFLICT")
            self.assertFalse(os.path.exists(layer1_arch_path(wd)))

            # Reusing request_id='first' for create_node with different title -> 409
            st, bad_params = self._req("POST", "/api/arch/edit", {
                **body,
                "base_revision": res1["revision"],
                "title": "DifferentTitle",
            })
            self.assertEqual(st, 409)
            self.assertEqual(bad_params.get("code"), "IDEMPOTENCY_CONFLICT")

            # Another personal device (different actor_id) using request_id='first' is isolated and succeeds
            code = devices.create_code("Phone2", personal=True)
            enrolled = devices.enroll(code["token"], label="Phone2")
            devices.approve_code(code["id"], enrolled["check"])
            dev_token = enrolled["token"]
            st, dev_res = self._req("POST", "/api/arch/edit", {
                "project": pid,
                "workspace_id": g["workspace_id"],
                "workspace_epoch": res1["workspace_epoch"],
                "base_revision": res1["revision"],
                "request_id": "first",
                "action": "create_node",
                "title": "FromPhone",
            }, token=dev_token)
            self.assertEqual(st, 200)
            self.assertFalse(dev_res.get("idempotent_replay", False))

    def test_r2_5_unmanaged_same_name_protection_and_id_collision_safety(self):
        """P1-02: Unmanaged .any/modules/mod_a.json is preserved; mod:a and mod_a never collide."""
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r2-fname-", ignore_cleanup_errors=True) as wd:
            os.makedirs(layer1_modules_dir(wd), exist_ok=True)
            unmanaged_path = os.path.join(layer1_modules_dir(wd), "mod_a.json")
            sentinel = {"custom_unmanaged": True, "payload": "keep-exact"}
            with open(unmanaged_path, "w", encoding="utf-8") as f:
                json.dump(sentinel, f)

            arch_service.edit_draft(wd, "create_node", {"id": "dom:root", "title": "Root", "kind": "domain"})
            arch_service.edit_draft(wd, "create_node", {"id": "mod:a", "title": "ColonA", "kind": "module", "parent_id": "dom:root"})
            arch_service.edit_draft(wd, "create_node", {"id": "mod_a", "title": "UnderA", "kind": "module", "parent_id": "dom:root"})

            res = arch_service.commit_layer1(wd, name="CollisionDemo")
            self.assertEqual(res["module_files"], 2)

            # Unmanaged mod_a.json must remain byte-for-byte intact
            with open(unmanaged_path, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f), sentinel)

            # Both distinct nodes survive reload without collision
            l1, _ = read_layer1(wd)
            by_id = {n["id"]: n for n in l1["nodes"]}
            self.assertIn("mod:a", by_id)
            self.assertIn("mod_a", by_id)
            self.assertEqual(by_id["mod:a"]["title"], "ColonA")
            self.assertEqual(by_id["mod_a"]["title"], "UnderA")
            self.assertNotEqual(l1["managed_module_map"]["mod:a"], l1["managed_module_map"]["mod_a"])

    def test_r2_1_real_chrome_browser_interactions(self):
        """P0-01: Real Chrome E2E: entry, dblclick drill, breadcrumb, drag+reload restore, group, split, undo/redo, 390px mobile."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright not installed in this environment")

        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="r2-chrome-", ignore_cleanup_errors=True) as wd:
            pkg = os.path.join(wd, "pkg")
            os.makedirs(pkg, exist_ok=True)
            for name in ("alpha.py", "beta.py", "gamma.py"):
                with open(os.path.join(pkg, name), "w", encoding="utf-8") as f:
                    f.write(f"def {name[:-3]}():\n    return '{name}'\n")
            proj = projects.create("ChromeArchDemo", workdir=wd)
            pid = proj["id"]
            base_url = f"http://127.0.0.1:{self.port}/"

            page_errors: list[str] = []
            console_errors: list[str] = []

            with sync_playwright() as p:
                try:
                    browser = p.chromium.launch(channel="chrome", headless=True)
                except Exception:
                    browser = p.chromium.launch(headless=True)
                try:
                    context = browser.new_context(viewport={"width": 1360, "height": 900})
                    page = context.new_page()
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

                    page.goto(base_url, wait_until="domcontentloaded")
                    arch_btn = page.locator(f'button[data-project-arch="{pid}"]')
                    arch_btn.wait_for(state="visible", timeout=10000)
                    arch_btn.click()

                    # 1. Canvas loads top-level pkg domain
                    pkg_card = page.locator('.arch-node', has_text="pkg").first
                    pkg_card.wait_for(state="visible", timeout=10000)

                    # 2. Double-click node body to drill down into pkg (MUST succeed without InvalidStateError!)
                    pkg_card.dblclick()
                    page.locator('.arch-node', has_text="alpha.py").first.wait_for(state="visible", timeout=8000)
                    self.assertEqual(page.locator('.arch-node').count(), 3)

                    # 3. Breadcrumb back to root. Wait for the actual graph response and use the
                    # domain card locator: file cards also contain "pkg" in their paths, so a text-only
                    # locator can race ahead and drag a child before the root graph has rendered.
                    with page.expect_response(lambda r: "/api/arch/graph" in r.url and r.status == 200, timeout=10000) as root_graph_resp:
                        page.locator('#archBreadcrumbs button', has_text="顶层架构").click()
                    root_graph_json = root_graph_resp.value.json()
                    self.assertEqual(len(root_graph_json.get("nodes") or []), 1, root_graph_json)
                    pkg_card = page.locator('.arch-node[data-node-id^="dom:"]', has_text="pkg").first
                    pkg_card.wait_for(state="visible", timeout=8000)

                    # 4. Drag pkg node by (+120, +80) and verify coordinate persists after full page reload
                    before_left = float(pkg_card.evaluate("el => parseFloat(el.style.left)"))
                    before_top = float(pkg_card.evaluate("el => parseFloat(el.style.top)"))
                    box = pkg_card.bounding_box()
                    self.assertIsNotNone(box)
                    cx, cy = box["x"] + box["width"] / 2, box["y"] + 24
                    with page.expect_response(lambda r: "/api/arch/view" in r.url and r.status == 200, timeout=8000) as view_resp:
                        page.mouse.move(cx, cy)
                        page.mouse.down()
                        page.mouse.move(cx + 120, cy + 80, steps=8)
                        page.mouse.up()
                    saved_view_json = view_resp.value.json()
                    self.assertTrue(saved_view_json.get("ok"), f"view save failed: {saved_view_json}")
                    saved_positions = (saved_view_json.get("view") or {}).get("positions") or {}
                    self.assertTrue(saved_positions, f"view save had empty positions: {view_resp.value.request.post_data} -> {saved_view_json}")

                    moved_left = float(pkg_card.evaluate("el => parseFloat(el.style.left)"))
                    moved_top = float(pkg_card.evaluate("el => parseFloat(el.style.top)"))
                    self.assertGreater(moved_left - before_left, 80)
                    self.assertGreater(moved_top - before_top, 40)

                    page.reload(wait_until="domcontentloaded")
                    page.locator(f'button[data-project-arch="{pid}"]').wait_for(state="visible", timeout=10000)
                    with page.expect_response(lambda r: "/api/arch/graph" in r.url and r.status == 200, timeout=10000) as reload_gr:
                        page.locator(f'button[data-project-arch="{pid}"]').click()
                    reload_graph_json = reload_gr.value.json()
                    pkg_card2 = page.locator('.arch-node[data-node-id^="dom:"]', has_text="pkg").first
                    pkg_card2.wait_for(state="visible", timeout=10000)
                    restored_left = float(pkg_card2.evaluate("el => parseFloat(el.style.left)"))
                    restored_top = float(pkg_card2.evaluate("el => parseFloat(el.style.top)"))
                    diag = f"saved={saved_view_json} reload_nodes={[(n['id'], n['position'], n['pinned']) for n in reload_graph_json.get('nodes', [])]}"
                    self.assertAlmostEqual(restored_left, moved_left, delta=4.0, msg=diag)
                    self.assertAlmostEqual(restored_top, moved_top, delta=4.0, msg=diag)

                    # 5. Drill into pkg, Shift+click multi-select alpha.py & beta.py, group into GroupAB
                    pkg_card2.dblclick()
                    alpha = page.locator('.arch-node', has_text="alpha.py").first
                    beta = page.locator('.arch-node', has_text="beta.py").first
                    alpha.wait_for(state="visible", timeout=8000)
                    alpha.click()
                    beta.click(modifiers=["Shift"])
                    page.locator('#archGroupBtn').wait_for(state="visible")
                    self.assertFalse(page.locator('#archGroupBtn').is_disabled())
                    page.locator('#archGroupBtn').click()
                    # Fill AnY uiPrompt modal
                    prompt_input = page.locator('#anyDialog input').first
                    prompt_input.wait_for(state="visible", timeout=5000)
                    prompt_input.fill("GroupAB")
                    page.locator('#anyDialog button.pri').click()
                    grp_card = page.locator('.arch-node', has_text="GroupAB").first
                    grp_card.wait_for(state="visible", timeout=8000)

                    # 6. Select GroupAB -> subset split -> verify sibling created -> undo & redo
                    grp_card.click()
                    split_btn = page.locator('#archInspector button[data-ins-split]')
                    split_btn.wait_for(state="visible", timeout=8000)
                    split_btn.click()
                    page.locator('#archSplitOk').wait_for(state="visible", timeout=5000)
                    page.locator('#archSplitOk').click()
                    page.locator('.arch-node', has_text="GroupAB · 拆出").first.wait_for(state="visible", timeout=8000)

                    # Undo split. Wait for the edit+refresh cycle rather than a fixed delay.
                    with page.expect_response(lambda r: "/api/arch/graph" in r.url and r.status == 200, timeout=10000):
                        page.locator('#archUndoBtn').click()
                    page.wait_for_function(
                        "() => ![...document.querySelectorAll('.arch-node')].some(el => el.textContent.includes('GroupAB · 拆出'))",
                        timeout=8000,
                    )
                    self.assertEqual(page.locator('.arch-node', has_text="GroupAB · 拆出").count(), 0)

                    # Redo split
                    with page.expect_response(lambda r: "/api/arch/graph" in r.url and r.status == 200, timeout=10000):
                        page.locator('#archRedoBtn').click()
                    page.locator('.arch-node', has_text="GroupAB · 拆出").first.wait_for(state="visible", timeout=8000)

                    # 7. Narrow 390px mobile viewport card drill-down
                    with page.expect_response(lambda r: "/api/arch/graph" in r.url and r.status == 200, timeout=10000):
                        page.locator('#archBreadcrumbs button', has_text="顶层架构").click()
                    page.set_viewport_size({"width": 390, "height": 844})
                    mobile_drill = page.locator('#archMobileList button[data-m-drill]').first
                    mobile_drill.wait_for(state="visible", timeout=8000)
                    with page.expect_response(lambda r: "/api/arch/graph" in r.url and r.status == 200, timeout=10000):
                        mobile_drill.click()
                    page.wait_for_function(
                        "() => document.querySelectorAll('#archMobileList .arch-mobile-card').length >= 2",
                        timeout=8000,
                    )
                    self.assertGreaterEqual(page.locator('#archMobileList .arch-mobile-card').count(), 2)
                finally:
                    browser.close()

            self.assertEqual(page_errors, [], f"Uncaught JS page errors: {page_errors}")
            self.assertEqual(console_errors, [], f"Browser console errors: {console_errors}")


if __name__ == "__main__":
    unittest.main()
