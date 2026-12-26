"""Host switching and device controls in the actual Textual UI."""
import asyncio
import importlib.util
import os
os.environ.setdefault("ANY_LANG", "zh-CN")
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class Backend:
    port = 8765

    def __init__(self):
        self.revoked = []
        self.verifications = []

    def call(self, path, data=None):
        if path == "/api/rooms":
            return {"rooms": [], "projects": []}
        if path.endswith("/state"):
            return {"title": "Host fixture"}
        if "/messages?" in path:
            return {"messages": [], "next": 0}
        if path == "/api/devices":
            return {"can_manage": True, "devices": [{"id": "same", "label": "Phone"},
                                                    {"id": "current", "label": "Here", "current": True}]}
        if path == "/api/devices/revoke":
            self.revoked.append(("host", data["id"]))
        if path == "/api/cloud/account":
            if data["action"] == "capabilities":
                return {"enabled": True, "signed_in": True}
            if data["action"] == "session":
                return {"account": "test"}
            if data["action"] == "devices":
                return {"devices": [{"name": "Phone", "id": "same"}]}
            if data["action"] == "revoke_prepare":
                self.verifications.append(data["id"])
                return {"ok": True}
            if data["action"] == "revoke":
                if data.get("code") != "12345678":
                    return {"error": "invalid_code"}
                self.revoked.append(("cloud", data["id"]))
                return {"ok": True}
        return {}


@unittest.skipUnless(importlib.util.find_spec("textual"), "requires CLI")
class HostSwitchTests(unittest.TestCase):
    async def wait(self, pilot, predicate):
        for _ in range(60):
            if predicate():
                return
            await pilot.pause(.05)
        self.fail("UI did not reach expected state")

    def test_switch_validates_before_leaving(self):
        from bridge.terminal import AnYTerminal, HostPicker, probe_terminal_host
        from bridge import cli_remote
        from bridge.cli import CliError

        async def run():
            app = AnYTerminal(Backend())
            app.animation_level = "none"
            async with app.run_test(size=(100, 32)) as pilot:
                await pilot.press("f6")
                self.assertIsInstance(app.screen, HostPicker)
                await pilot.press("escape")
                with patch.object(cli_remote.RemoteClient, "call", side_effect=CliError("offline")):
                    await app._switch_host("studio").wait()
                    self.assertEqual(cli_remote.list_hosts()["default"], "local")
                    self.assertTrue(app.is_running)
                with patch.object(cli_remote.RemoteClient, "call", return_value={"rooms": []}):
                    # TextArea binds F6 to select-line. Test with chat focused as well as home.
                    app.select_room("fixture")
                    await self.wait(pilot, lambda: app.state.get("title") == "Host fixture")
                    app.composer.prompt.focus()
                    app.composer.set_text("draft on original host")
                    await pilot.press("f6", "down", "enter")
                    await self.wait(pilot, lambda: app.return_value is not None)
            self.assertEqual(app.return_value.alias, "studio")
            self.assertEqual(cli_remote.list_hosts()["default"], "studio")
            self.assertEqual(app.drafts["fixture"], "draft on original host")
            with patch("bridge.cli_autostart.ensure_backend", return_value=9001), patch("bridge.cli.LocalClient.call", return_value={"rooms": []}):
                self.assertEqual(probe_terminal_host("local", 9001).port, 9001)

        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, ANY_CLI_HOME=home):
            cli_remote._write_store(cli_remote._hosts_path(), {"hosts": {"studio": {"base": "https://example.test", "token": "fixture"}}})
            asyncio.run(run())

    def test_f6_connect_and_guest_room(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_modals import GuestRoom
        from bridge import cli_remote

        class Guest:
            base = "https://example.test"

            def call(self, path, data=None):
                if path == "/api/external/rooms":
                    return {"rooms": [{"id": "room1", "title": "受邀测试"}]}
                if path == "/api/post":
                    self.sent = data
                    return {"ok": True}
                return {"messages": [{"text": "hello", "speaker": "host"}], "permissions": {"post": True}}

        async def run():
            guest = Guest()
            app = AnYTerminal(Backend())
            app.animation_level = "none"
            async with app.run_test(size=(90, 28)) as pilot:
                await pilot.press("f6")
                link = app.screen.query_one("#host-link")
                link.value = "https://example.test/join#invite=test"
                link.focus()
                with patch.object(cli_remote, "join_guest", return_value={"room": "room1"}), \
                     patch.object(cli_remote, "active_guest_client", return_value=(guest, {})):
                    await pilot.press("enter")
                    await self.wait(pilot, lambda: isinstance(app.screen, GuestRoom))
                    send = app.screen.query_one("#guest-send")
                    await self.wait(pilot, lambda: not send.disabled)
                    send.focus()
                    send.value = "text"
                    await pilot.press("enter")
                    await self.wait(pilot, lambda: not send.value)
                    self.assertEqual(guest.sent, {"room": "room1", "text": "text"})
                    await pilot.press("escape")
                link.focus()
                link.value = "https://example.test"
                with patch.object(cli_remote, "connect_host", return_value={"alias": "office"}) as connect, \
                     patch.object(app, "_switch_host") as switch:
                    await pilot.press("enter")
                    await self.wait(pilot, lambda: switch.called)
                    self.assertEqual(connect.call_args.args[0], "https://example.test")
                    switch.assert_called_once_with("office")

        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, ANY_CLI_HOME=home):
            asyncio.run(run())

    def test_f4_scopes_and_confirmation(self):
        from bridge.terminal import AnYTerminal, ConfirmModal
        from bridge.terminal_account import DeviceVerificationScreen

        async def run():
            backend = Backend()
            app = AnYTerminal(backend)
            app.animation_level = "none"
            async with app.run_test(size=(100, 36)) as pilot:
                await pilot.press("f4")
                panel = app.screen
                await self.wait(pilot, lambda: panel.account_status == "signed_in")
                await pilot.press("right")
                await self.wait(pilot, lambda: len(panel.targets) == 2)
                await pilot.press("enter")
                self.assertIsInstance(app.screen, ConfirmModal)
                await pilot.press("escape")
                self.assertEqual(backend.revoked, [])
                await pilot.press("enter", "y")
                await self.wait(pilot, lambda: backend.revoked and not panel.busy and len(panel.targets) == 2)
                self.assertEqual(backend.revoked, [("host", "same")])
                await pilot.press("down", "enter", "y")
                self.assertEqual(backend.revoked, [("host", "same")])
                await pilot.press("right")
                await self.wait(pilot, lambda: len(panel.targets) == 1 and panel.targets[0][0] == "cloud")
                await pilot.press("enter", "y")
                await self.wait(pilot, lambda: isinstance(app.screen, DeviceVerificationScreen))
                self.assertEqual(backend.verifications, ["same"])
                self.assertEqual(backend.revoked, [("host", "same")])
                await pilot.press("escape")
                await self.wait(pilot, lambda: not panel.busy and len(panel.targets) == 1)
                await pilot.press("enter", "y")
                await self.wait(pilot, lambda: isinstance(app.screen, DeviceVerificationScreen))
                await pilot.press(*"12345678", "enter")
                await self.wait(pilot, lambda: len(backend.revoked) == 2)
                self.assertEqual(backend.revoked[1], ("cloud", "same"))

        asyncio.run(run())

    def test_host_picker_refresh_and_home_f5_refresh(self):
        from bridge.terminal import AnYTerminal, HostPicker

        class RefreshBackend(Backend):
            def __init__(self):
                super().__init__()
                self.dir_calls = []
                self.win_online = False

            def call(self, path, data=None):
                if path.startswith("/api/workspace/directory"):
                    self.dir_calls.append(path)
                    hosts = [
                        {"host_id": "local", "is_local": True, "label": "本机", "status": "online", "online": True, "rooms": [], "projects": []},
                    ]
                    if self.win_online:
                        hosts.append({
                            "host_id": "host_win",
                            "is_local": False,
                            "label": "Windows 设备",
                            "status": "online",
                            "online": True,
                            "sharing_mode": "view_only",
                            "route_url": "https://win.tail.ts.net",
                            "rooms": [],
                            "projects": [],
                        })
                    else:
                        hosts.append({
                            "host_id": "host_win",
                            "is_local": False,
                            "label": "Windows 设备",
                            "status": "offline",
                            "online": False,
                            "sharing_mode": "view_only",
                            "route_url": "",
                            "rooms": [],
                            "projects": [],
                        })
                    return {"ok": True, "signed_in": True, "account_scope": "acc1", "hosts": hosts}
                if path == "/api/cloud/account" and data and data.get("action") == "hosts":
                    # Stale offline legacy relay entry with the same label
                    return {"hosts": [{"label": "Windows 设备", "public_url": "https://stale.sslip.io", "online": False}]}
                return super().call(path, data)

        async def run():
            backend = RefreshBackend()
            app = AnYTerminal(backend)
            app.animation_level = "none"
            async with app.run_test(size=(100, 32)) as pilot:
                # Home F5 forces /api/workspace/directory?refresh=1
                await pilot.press("f5")
                await self.wait(pilot, lambda: "/api/workspace/directory?refresh=1" in backend.dir_calls)

                # Open F6 HostPicker -> initially Windows is offline, stale relay entry is suppressed
                await pilot.press("f6")
                self.assertIsInstance(app.screen, HostPicker)
                picker = app.screen
                await self.wait(pilot, lambda: len(picker.names) == 2)
                self.assertEqual(picker.names[1]["workspace_host"], "host_win")
                self.assertEqual(picker.names[1]["status"], "offline")

                # Windows comes online via direct HTTPS; pressing F5 in HostPicker refreshes immediately
                backend.win_online = True
                prev_refresh_calls = backend.dir_calls.count("/api/workspace/directory?refresh=1")
                await pilot.press("f5")
                await self.wait(
                    pilot,
                    lambda: backend.dir_calls.count("/api/workspace/directory?refresh=1") > prev_refresh_calls
                    and picker.names[1]["status"] == "online",
                )
                self.assertEqual(picker.names[1]["url"], "https://win.tail.ts.net")
                # Ensure stale offline sslip.io relay duplicate was NOT appended
                self.assertEqual(len(picker.names), 2)
                await pilot.press("escape")

        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, ANY_CLI_HOME=home):
            asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
