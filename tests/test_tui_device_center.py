"""Batch 2 tests: fullscreen TUI Device Center, /device list fix, F6 open-once vs default, paste/fast typing."""
from __future__ import annotations

import os
os.environ.setdefault("ANY_LANG", "zh-CN")
import shutil
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import common, devices, registry, web
from bridge.cli import LocalClient
from bridge.terminal import AnYTerminal
from bridge.terminal_device_center import DeviceCenterModal
from bridge.terminal_modals import HomeResult, HomeSearch, HostPicker


class TuiDeviceCenterBatch2Tests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.data_dir = tempfile.mkdtemp(prefix="any_b2_tui_")
        cls._old_paths = (common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT)
        common.LOG_DIR = cls.data_dir
        common.MEET_DIR = os.path.join(cls.data_dir, "meetings")
        common.ATT_BASE = os.path.join(cls.data_dir, "attachments")
        common.PROJECT = cls.data_dir
        os.makedirs(common.MEET_DIR, exist_ok=True)
        os.makedirs(common.ATT_BASE, exist_ok=True)
        os.environ["ROUNDTABLE_NO_PRESETS"] = "1"
        os.environ["ANY_CLI_SPLASH"] = "0"
        registry.load()
        cls.srv = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
        cls.srv.lan_url = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        cls.srv.tailscale_url = None
        cls.srv.tailscale_serve_url = None
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        common.LOG_DIR, common.MEET_DIR, common.ATT_BASE, common.PROJECT = cls._old_paths
        shutil.rmtree(cls.data_dir, ignore_errors=True)

    async def test_device_list_shows_authorized_devices_and_device_opens_modal(self):
        client = LocalClient(self.port)
        created = devices.create_link(label="Office-Phone")
        self.assertTrue(created and created.get("device"), created)
        dev_id = created["device"]["id"]

        app = AnYTerminal(client)
        app.animation_level = "none"
        async with app.run_test() as pilot:
            await pilot.pause(0.4)
            # 1. Fast typing & paste on home screen should preserve full text
            rooms_widget = app.query_one("#rooms")
            rooms_widget.focus()
            await pilot.pause(0.05)
            app.on_paste(SimpleNamespace(text="/device list\n", stop=lambda: None, prevent_default=lambda: None))
            await pilot.pause(0.05)
            self.assertEqual(app.query_one(HomeSearch).value, "/device list")
            # Appending more while visible must NOT clobber
            app.start_home_search(" extra", append=True)
            self.assertEqual(app.query_one(HomeSearch).value, "/device list extra")
            app.close_home_search()

            # 2. /device list opens interactive DeviceCenterModal on host tab showing Office-Phone
            app._run_device_command("list")
            for _ in range(40):
                if isinstance(app.screen, DeviceCenterModal) and app.screen.host_devices:
                    break
                await pilot.pause(0.1)
            self.assertIsInstance(app.screen, DeviceCenterModal)
            self.assertEqual(app.screen.tab, "host")
            self.assertIn("Office-Phone", app.screen.text)
            self.assertIn(dev_id, app.screen.text)
            app.screen.dismiss()
            await pilot.pause(0.1)

            # 3. /device (no args) opens fullscreen DeviceCenterModal with all 5 tabs
            app._run_device_command("")
            for _ in range(40):
                if isinstance(app.screen, DeviceCenterModal) and app.screen.host_devices:
                    break
                await pilot.pause(0.1)
            self.assertIsInstance(app.screen, DeviceCenterModal)
            dc = app.screen
            self.assertTrue(any(d.get("id") == dev_id for d in dc.host_devices), (dc.host_devices, dc.query_one("#dc-status").render()))
            dc.action_next_tab()
            self.assertEqual(dc.tab, "add")
            dc.action_next_tab()
            self.assertEqual(dc.tab, "pending")
            dc.action_next_tab()
            self.assertEqual(dc.tab, "workers")
            dc.action_next_tab()
            self.assertEqual(dc.tab, "sharing")
            dc.dismiss()
            await pilot.pause(0.1)

            # 4. /device rename and /device revoke work end-to-end
            app._run_device_command(f"rename {dev_id} Renamed-Phone")
            await pilot.pause(0.4)
            self.assertIsInstance(app.screen, HomeResult)
            self.assertIn("Renamed-Phone", app.screen.text)
            app.screen.dismiss()
            await pilot.pause(0.1)

            app._run_device_command(f"revoke {dev_id}")
            await pilot.pause(0.4)
            self.assertIsInstance(app.screen, HomeResult)
            self.assertIn("已撤销", app.screen.text)
            app.screen.dismiss()

    async def test_f6_host_picker_open_once_does_not_mutate_default(self):
        client = LocalClient(self.port)
        fake_hosts = {"default": "local", "hosts": [{"alias": "office", "base": "https://office.example", "label": "Office", "default": False}]}
        picker = HostPicker("本机", fake_hosts, client=None)
        results = []

        app = AnYTerminal(client)
        app.animation_level = "none"
        async with app.run_test(size=(100, 32)) as pilot:
            await pilot.pause(0.2)
            app.push_screen(picker, lambda val: results.append(val))
            await pilot.pause(0.2)
            # Highlight "office" (index 1) and click "本次打开"
            opts = picker.query_one("#host-options")
            opts.highlighted = 1
            picker.open_once()
            await pilot.pause(0.1)
            self.assertEqual(results[-1], {"alias": "office", "set_default": False})

            # Now test "设为默认并打开"
            picker2 = HostPicker("本机", fake_hosts, client=None)
            app.push_screen(picker2, lambda val: results.append(val))
            await pilot.pause(0.2)
            picker2.query_one("#host-options").highlighted = 1
            picker2.open_default()
            await pilot.pause(0.1)
            self.assertEqual(results[-1], "office")


if __name__ == "__main__":
    unittest.main()
