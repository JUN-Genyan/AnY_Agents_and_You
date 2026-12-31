"""Verify the supported CLI entry points and their shared account API."""
import os
os.environ.setdefault("ANY_LANG", "zh-CN")
from contextlib import redirect_stderr, redirect_stdout
import asyncio
import importlib.util
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bridge.cli import CliError, main  # noqa: E402


class CliAccountTests(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(patch("bridge.cli.LocalClient")).return_value
        self.client.port = 8765
        self.ensure = self.enterContext(patch("bridge.cli_account.ensure_backend"))

    def run_any(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main(list(args))
        return result, out.getvalue(), err.getvalue()

    def test_account_status_json_omits_private_session_fields(self):
        self.client.call.side_effect = [{"enabled": True, "signed_in": True},
                                        {"account": "fixture", "token": "private-session"}]
        code, output, errors = self.run_any("account", "status", "--json")
        self.assertEqual((code, errors), (0, ""))
        self.assertTrue(json.loads(output)["signed_in"])
        self.assertNotIn("private-session", output)

    def test_oauth_uses_existing_backend_and_reports_verified_result(self):
        self.client.call.side_effect = [
            {"ok": True}, {"enabled": True, "oauth": ["azure"], "consent_version": "fixture"},
            {"attempt": "local-attempt", "url": "https://example.test/#cli", "user_code": "0123456789AB"}, {"status": "pending"}, {"signed_in": True},
            {"error": "oauth_expired"}, {"ok": True},
        ]
        with patch("builtins.input", return_value="y"), patch("bridge.cli_account.sleep"):
            code, output, errors = self.run_any("login", "--provider", "microsoft")
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("已登录 AnY 云账号", output)
        self.assertNotIn("local-attempt", output)
        self.assertIn("0123-4567-89AB", output)
        self.ensure.assert_called_once_with(8765)
        self.client.call.assert_any_call("/api/cloud/account", {
            "action": "oauth_start", "provider": "azure", "consent": "fixture", "client": "cli", "device_flow": True,
        })
        lease = self.client.call.call_args_list[0].args[1]
        self.assertEqual(lease["action"], "open")
        self.assertEqual(self.client.call.call_args_list[-1], call("/api/ui/session", {**lease, "action": "close"}))

    def test_email_verification_hides_code(self):
        self.client.call.side_effect = [
            {"ok": True}, {"enabled": True, "email": True, "consent_version": "fixture"},
            {"ok": True}, {"signed_in": True}, {"ok": True},
        ]
        with (patch("builtins.input", side_effect=["a@example.test"]),
              patch("bridge.cli_account.getpass", return_value="12345678"),
              patch("bridge.cli_account.sys.stdin.isatty", return_value=True)):
            code, output, errors = self.run_any("login", "--provider", "email")
        self.assertEqual((code, errors), (0, ""))
        self.assertNotIn("12345678", output)
        self.client.call.assert_any_call("/api/cloud/account", {
            "action": "email_verify", "client": "cli", "consent": "fixture", "email": "a@example.test", "code": "12345678",
        })

    def test_devices_and_idempotent_logout(self):
        devices = {"devices": [{"id": "fixture", "name": "开发电脑"}], "limit": 3}
        self.client.call.side_effect = [devices, devices, CliError("signed_out", 401), CliError("signed_out", 401)]
        code, output, errors = self.run_any("account", "devices")
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("开发电脑", output)
        self.assertIn("fixture", output)
        code, json_out, errors = self.run_any("account", "devices", "--json")
        self.assertEqual((code, json.loads(json_out), errors), (0, devices, ""))
        code, _, errors = self.run_any("account", "devices")
        self.assertEqual(code, 1)
        self.assertIn("当前未登录", errors)
        self.assertEqual(self.run_any("logout")[0], 0)

    def test_account_status_displays_real_email_and_display_name(self):
        self.client.call.side_effect = [
            {"enabled": True, "signed_in": True},
            {"account": "acc-1", "display_name": "Alice", "email": "alice@example.test"},
            {"enabled": True, "signed_in": True},
            {"account": "acc-1", "email": "alice@example.test"},
        ]
        code, output, errors = self.run_any("account", "status")
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("Alice (alice@example.test)", output)
        code, output, errors = self.run_any("account", "status")
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("alice@example.test", output)


@unittest.skipUnless(importlib.util.find_spec("textual"), "install the CLI extra")
class TerminalAccountTests(unittest.TestCase):
    def test_home_status_and_meeting_slash_commands_share_the_backend(self):
        from textual.widgets import Button, Input, OptionList

        from bridge.terminal import AnYTerminal
        from bridge.terminal_account import AccountScreen

        class Backend:
            port = 8765
            signed_in = False
            verified = None

            def call(self, path, data=None):
                if path == "/api/rooms":
                    return {"rooms": [], "projects": []}
                if "/messages?" in path:
                    return {"messages": [], "next": 0}
                if path != "/api/cloud/account":
                    return {}
                action = data["action"]
                if action == "capabilities":
                    return {"enabled": True, "email": True, "oauth": ["github"], "signed_in": self.signed_in,
                            "consent_version": "fixture"}
                if action == "session":
                    return {"account": "fixture"} if self.signed_in else {"error": "signed_out"}
                if action == "email_verify":
                    self.verified = (data["email"], data["code"], data["consent"])
                    self.signed_in = True
                    return {"signed_in": True}
                if action == "logout":
                    self.signed_in = False
                return {"ok": True}

        async def run():
            backend = Backend()
            app = AnYTerminal(backend)
            app.animation_level = "none"
            async with app.run_test(size=(90, 28)) as pilot:
                async def wait_for(condition):
                    for _ in range(40):
                        if condition():
                            return
                        await pilot.pause(.05)
                    self.fail("account UI did not reach the expected state")

                entry = app.screen.query_one("#terminal-account", Button)
                await wait_for(lambda: "未登录" in str(entry.label))
                await pilot.press("f4")
                self.assertIsInstance(app.screen, AccountScreen)
                await pilot.press("escape")
                self.assertTrue(await pilot.click("#terminal-account"))
                self.assertIsInstance(app.screen, AccountScreen)
                await pilot.press("escape")
                app.select_room("fixture")
                await pilot.pause()
                for command in ("login", "logout", "account"):
                    app.composer.set_text("/" + command)
                    app.composer.prompt.focus()
                    await pilot.press("enter")
                    await wait_for(lambda: isinstance(app.screen, AccountScreen))
                    screen = app.screen
                    if command == "login":
                        provider = screen.query_one("#account-provider", OptionList)
                        await wait_for(lambda provider=provider: provider.display)
                        provider.focus()
                        await pilot.press("end", "enter")
                        screen.query_one("#account-email", Input).value = "self@example.test"
                        await wait_for(lambda screen=screen: not screen.query_one("#account-login").disabled)
                        screen.query_one("#account-email", Input).focus()
                        await pilot.press("enter")
                        code = screen.query_one("#account-code", Input)
                        await wait_for(lambda code=code: code.display)
                        self.assertFalse(code.password)
                        code.value = "12345678"
                        await pilot.press("enter")
                        await wait_for(lambda: "已登录" in str(entry.label))
                        self.assertEqual(backend.verified, ("self@example.test", "12345678", "fixture"))
                    elif command == "logout":
                        await wait_for(lambda screen=screen: screen.query_one("#account-logout").display)
                        screen.query_one("#account-logout", Button).focus()
                        await pilot.press("enter")
                        await wait_for(lambda: "未登录" in str(entry.label))
                        self.assertFalse(backend.signed_in)
                    else:
                        await wait_for(lambda screen=screen: screen.account_status == "signed_out")
                    await pilot.press("escape")

        asyncio.run(run())

    def test_cli_network_status_hides_official_relay_infra_and_keeps_self_hosted(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from bridge import cli

        class FakeClient:
            def __init__(self, net):
                self.calls = []
                self._net = net

            def call(self, path, data=None):
                self.calls.append((path, data))
                return {"network": self._net} if data is not None else self._net

        fake = FakeClient({
            "mode": "cloud_relay",
            "is_official_relay": True,
            "entry_source": "official_relay",
            "preferred_public_base": "",
            "cloud_relay": {
                "enabled": True,
                "state": "connected",
                "connected": True,
                "can_reconnect": True,
                "public_url": "https://a7k9m2p4x8q1.35-236-170-212.sslip.io",
                "slug": "a7k9m2p4x8q1",
                "region": "tw-asia-east1",
            },
        })
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli._run_network(fake, SimpleNamespace(network_action="mode", mode="cloud_relay", url="", json=False))
        out = buf.getvalue()
        self.assertEqual(fake.calls, [("/api/settings/network", {"mode": "cloud_relay"})])
        self.assertIn("官方云中继", out)
        self.assertIn("已连接", out)
        self.assertNotIn("tw-asia-east1", out)
        self.assertNotIn("sslip.io", out)
        self.assertNotIn("a7k9m2p4x8q1", out)

        # Self-hosted custom domain must still show user's own URL
        fake_self = FakeClient({
            "mode": "custom_domain",
            "is_official_relay": False,
            "entry_source": "custom_domain",
            "preferred_public_base": "https://my-any.example.com",
            "custom_base_url": "https://my-any.example.com",
            "cloud_relay": {"enabled": False, "state": "disabled"},
        })
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            cli._run_network(fake_self, SimpleNamespace(network_action="status", mode="", url="", json=False))
        out2 = buf2.getvalue()
        self.assertIn("https://my-any.example.com", out2)


if __name__ == "__main__":
    unittest.main()
