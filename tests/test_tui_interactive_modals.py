"""End-to-end keyboard navigation tests for all interactive TUI modals (Batches 1-3)."""
from __future__ import annotations

import asyncio
import importlib.util
import os
os.environ.setdefault("ANY_LANG", "zh-CN")
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FakeInteractiveBackend:
    port = 8765

    def __init__(self):
        self.calls: list[tuple[str, object]] = []
        self.app_settings: dict[str, object] = {
            "response_language": "auto",
            "default_room_mode": "discuss",
            "non_git_work_policy": "warn",
            "invite_default_post": True,
            "invite_default_trigger": False,
            "approval_timeout_seconds": 90,
            "file_guard_auto_idle_minutes": 30,
            "file_claim_default_minutes": 30,
            "file_claim_max_minutes": 240,
            "invite_expiry_days": 7,
            "trash_retention_days": 0,
            "default_workdir": "",
            "global_instructions": "",
        }
        self.network: dict[str, object] = {
            "mode": "direct",
            "preferred_public_base": "https://demo.example.test",
            "lan_url": "http://192.168.1.5:8765",
        }
        self.ws_policy: dict[str, object] = {
            "sharing_mode": "local_only",
            "allow_ai": False,
            "allow_create": False,
            "active_sessions": [{"id": "wsid_1", "source_label": "Linux 设备"}],
        }
        self.board: list[dict[str, object]] = [
            {"id": 1, "kind": "todo", "text": "补齐交互菜单", "done": False},
            {"id": 2, "kind": "note", "text": "本周发布", "done": False},
        ]
        self.permissions: dict[str, dict[str, bool]] = {
            "codex": {"read": True, "post": True, "trigger": True, "board": True, "files": True, "work": False},
            "claude": {"read": True, "post": True, "trigger": True, "board": False, "files": True, "work": True},
        }
        self.trash: list[dict[str, object]] = [{"id": "old-room", "title": "回收站旧会话"}]
        self.branches: dict[str, object] = {
            "active": "",
            "revision": 1,
            "items": [{"id": "br1", "name": "登录优化"}],
        }
        self.semantic: dict[str, object] = {
            "mode": "off",
            "topics": {"ui": "界面与交互", "backend": "后端接口"},
            "owners": {},
            "stats": {"evaluated": 0, "suggested": 0, "agreed": 0, "manual": 0},
        }
        self.checks: list[dict[str, object]] = [
            {"name": "CLI 回归", "status": "passed", "files": ["bridge/cli.py"]},
        ]

    def call(self, path, data=None):
        self.calls.append((path, data))
        if path == "/api/rooms":
            return {
                "rooms": [{"id": "r1", "title": "交互测试房", "project": "p1"}],
                "projects": [{"id": "p1", "name": "AnY"}],
                "trash": list(self.trash),
            }
        if path == "/api/trash/restore":
            tid = (data or {}).get("id")
            self.trash = [t for t in self.trash if t["id"] != tid]
            return {"ok": True}
        if path == "/api/settings/app":
            if isinstance(data, dict):
                if data.get("reset"):
                    self.app_settings["response_language"] = "auto"
                else:
                    self.app_settings.update(data)
            return {"settings": dict(self.app_settings)}
        if path == "/api/settings/network":
            if isinstance(data, dict) and data.get("mode"):
                self.network["mode"] = data["mode"]
            return dict(self.network)
        if path == "/api/workspace/policy":
            if isinstance(data, dict):
                self.ws_policy.update(data)
            return {"policy": dict(self.ws_policy)}
        if path == "/api/workspace/sessions/revoke":
            self.ws_policy["active_sessions"] = []
            return {"ok": True, "revoked": 1}
        if path == "/api/workspace/directory":
            return {"hosts": []}
        if path == "/api/devices":
            return {
                "can_manage": True,
                "devices": [{"id": "dev1", "label": "MacBook", "online": True}],
                "pending_requests": [{"id": "req1", "label": "iPhone", "code_hint": "123"}],
                "workers": [],
            }
        if path == "/api/cloud/account":
            action = (data or {}).get("action")
            if action == "capabilities":
                return {"enabled": True, "signed_in": True, "email": True, "oauth": ["github"], "consent_version": "v1"}
            if action == "session":
                return {"account": "acc1", "display_name": "Tester"}
            if action == "devices":
                return {"devices": [{"id": "c1", "name": "Laptop"}]}
            return {"ok": True}
        if path == "/api/social/friends":
            return {
                "friends": [{"account_id": "u2", "handle": "bob", "display_name": "Bob"}],
                "incoming_requests": [{"id": "fr-99", "from_account": "u3", "handle": "carol", "display_name": "Carol", "message": "加个好友"}],
                "outgoing_requests": [],
            }
        if path == "/api/social/friends/accept":
            return {"ok": True}
        if path == "/api/agents":
            return {
                "agents": [
                    {"id": "codex", "label": "Codex", "enabled": True, "kind": "agent"},
                    {"id": "claude", "label": "Claude", "enabled": True, "kind": "agent"},
                    {"id": "gemini", "label": "Gemini", "enabled": True, "kind": "agent"},
                ]
            }
        if path == "/api/discovery/scan":
            return {"detected": [{"id": "codex", "label": "Codex", "options": ["codex"]}]}
        if path == "/api/discovery/connect":
            return {"id": (data or {}).get("id", "codex"), "msg": "接入成功"}
        if path.endswith("/state"):
            return {
                "title": "交互测试房",
                "project": "p1",
                "workdir": "/tmp/any",
                "mode": "discuss",
                "participants": ["codex", "claude"],
                "agents": [
                    {"id": "codex", "label": "Codex", "enabled": True, "kind": "agent"},
                    {"id": "claude", "label": "Claude", "enabled": True, "kind": "agent"},
                    {"id": "gemini", "label": "Gemini", "enabled": True, "kind": "agent"},
                ],
                "permissions": {k: dict(v) for k, v in self.permissions.items()},
                "board": [dict(r) for r in self.board],
                "claims": [
                    {"key": "k1", "shown": "a.py", "who": "你"},
                    {"key": "k2", "shown": "b.py", "who": "你"},
                ],
                "ais": {
                    "codex": {"execution": {"endpoint": "cli"}, "failure": 10},
                    "claude": {"execution": {"endpoint": "desktop"}, "failure": 11},
                },
                "execution": {"codex": {"endpoint": "cli", "version": 1}, "claude": {"endpoint": "desktop", "version": 2}},
                "dispatch": {"mode": "free", "lead": "", "backups": []},
                "task_branches": dict(self.branches),
                "relay_requests": [{"source": 5, "caller": "codex", "target": "claude"}],
                "takeovers": [{"failure_id": 9, "source": 8, "lead": "codex", "target": "claude"}],
                "debate": {"can_resume": True, "resume_id": "deb1", "candidates": [{"id": 15, "agent": "claude"}]},
                "steps": [
                    {"seq": 1, "ai": "codex", "files": [{"path": "a.py"}]},
                    {"seq": 2, "ai": "claude", "files": [{"path": "b.py"}]},
                ],
                "steps_undone": [],
            }
        if "/messages?" in path:
            return {"messages": [], "next": 0}
        if path.endswith("/members") and isinstance(data, dict):
            self.permissions = {k: dict(v) for k, v in (data.get("permissions") or {}).items()}
            return {"ok": True}
        if path.endswith("/board") and isinstance(data, dict):
            if data.get("op") == "done":
                for r in self.board:
                    if r["id"] == data.get("id"):
                        r["done"] = True
            return {"ok": True}
        if path.endswith("/dispatch/semantic"):
            if isinstance(data, dict) and data.get("mode"):
                self.semantic["mode"] = data["mode"]
                if "owners" in data:
                    self.semantic["owners"] = dict(data["owners"])
            return dict(self.semantic)
        if path.endswith("/dispatch/branch"):
            if isinstance(data, dict):
                op = data.get("op")
                if op == "switch":
                    self.branches["active"] = data.get("target", "")
                    self.branches["revision"] = int(self.branches["revision"]) + 1
                elif op == "create":
                    self.branches["items"] = [*self.branches["items"], {"id": "br2", "name": data.get("name", "")}]
                    self.branches["active"] = "br2"
            return dict(self.branches)
        if path.endswith("/dispatch/check"):
            return {"items": list(self.checks), "message": "基准一致"}
        return {"ok": True}


@unittest.skipUnless(importlib.util.find_spec("textual"), "requires CLI")
class InteractiveTuiModalsTests(unittest.TestCase):
    async def wait_for(self, pilot, predicate, msg="state not reached"):
        for _ in range(50):
            if predicate():
                return
            await pilot.pause(0.05)
        self.fail(msg)

    def test_command_discovery_aliases_and_room_search(self):
        from bridge.terminal_input import HOME_TOOLS, command_matches, resolve_command_name

        # Bare `/` in room still excludes HOME_TOOLS (clean room menu),
        # while typing a prefix reaches global tools too!
        self.assertFalse(set(HOME_TOOLS) & set(command_matches("", home=False)))
        self.assertIn("account", command_matches("acc", home=False))
        self.assertIn("settings", command_matches("setting", home=False))
        self.assertIn("device", command_matches("dev", home=False))
        self.assertIn("friends", command_matches("friend", home=False))
        self.assertEqual(resolve_command_name("setting"), "settings")
        self.assertEqual(resolve_command_name("设置"), "settings")
        self.assertEqual(resolve_command_name("friend"), "friends")
        self.assertEqual(resolve_command_name("agent"), "agents")
        self.assertEqual(resolve_command_name("host"), "hosts")

    def test_narrow_slash_commands_return_to_same_room(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_account import AccountScreen
        from bridge.terminal_device_center import DeviceCenterModal, ExternalAgentWizardModal
        from bridge.terminal_modals import HostPicker
        from bridge.terminal_pickers import PermissionsModal
        from bridge.terminal_settings import SettingsCenterModal

        async def run():
            backend = FakeInteractiveBackend()
            app = AnYTerminal(backend, room="r1")
            app.animation_level = "none"
            async with app.run_test(size=(60, 22)) as pilot:
                await self.wait_for(pilot, lambda: app.state.get("title") == "交互测试房")
                home = app.screen
                for value, modal in (
                    ("/login", AccountScreen), ("/device", DeviceCenterModal),
                    ("/contact", ExternalAgentWizardModal), ("/join", HostPicker),
                    ("/connect https://example.invalid/enroll", HostPicker),
                    ("/network", SettingsCenterModal), ("/settings", SettingsCenterModal),
                    ("/perm", PermissionsModal),
                ):
                    app.composer.focus()
                    app.composer.set_text(value)
                    await pilot.press("enter")
                    await self.wait_for(pilot, lambda expected=modal: isinstance(app.screen, expected), value)
                    await pilot.press("tab", "shift+tab", "escape")
                    await self.wait_for(pilot, lambda: app.screen is home, value)
                    self.assertEqual(app.room, "r1")
                self.assertFalse(any(path.endswith("/send") for path, _ in backend.calls))

        asyncio.run(run())

    def test_batch1_settings_account_device_update_keyboard_flows(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_account import AccountScreen
        from bridge.terminal_device_center import DeviceCenterModal
        from bridge.terminal_settings import SettingsCenterModal, UpdateModal

        async def run():
            backend = FakeInteractiveBackend()
            app = AnYTerminal(backend, room="r1")
            app.animation_level = "none"
            async with app.run_test(size=(110, 34)) as pilot:
                await self.wait_for(pilot, lambda: app.state.get("title") == "交互测试房")

                # 1) /setting (alias!) inside a room opens SettingsCenterModal WITHOUT kicking user out of room
                app.composer.set_text("/setting")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, SettingsCenterModal))
                self.assertEqual(app.room, "r1")
                # Wait for app tab load, then press Enter to cycle response_language (auto -> zh-CN)
                await self.wait_for(pilot, lambda: "app" in app.screen._tab_loaded)
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: backend.app_settings["response_language"] == "zh-CN")

                # Switch right to network tab -> exposes "网络模式"
                await pilot.press("right")
                await self.wait_for(pilot, lambda: app.screen.tab == "network" and "网络模式" in app.screen.text)

                # Switch right to workspace tab -> move down to view_post & press Enter to save
                await pilot.press("right")
                await self.wait_for(pilot, lambda: app.screen.tab == "workspace" and "workspace" in app.screen._tab_loaded)
                await pilot.press("down", "down", "enter")
                await self.wait_for(pilot, lambda: backend.ws_policy["sharing_mode"] == "view_post")

                # Switch right to theme tab -> pick light theme
                await pilot.press("right")
                await self.wait_for(pilot, lambda: app.screen.tab == "theme")
                await pilot.press("down", "enter")
                await self.wait_for(pilot, lambda: app.theme == "any-light")
                await pilot.press("escape")
                await self.wait_for(pilot, lambda: app.screen is app.default_screen)

                # 2) /account overview has interactive OptionList (`↑↓ + Enter`) and sharing tab
                app.composer.set_text("/account")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, AccountScreen) and app.screen.account_status == "signed_in")
                self.assertEqual(app.focused.id, "account-overview-actions")
                # Down twice -> "跨设备共享" -> Enter switches to sharing tab
                await pilot.press("down", "down", "enter")
                await self.wait_for(pilot, lambda: app.screen.group == "sharing" and app.screen.query_one("#account-sharing-list").display)
                await pilot.press("escape")

                # 3) /device pending opens DeviceCenterModal directly on pending tab
                app.composer.set_text("/device pending")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, DeviceCenterModal) and app.screen.tab == "pending")
                await pilot.press("escape")

                # 4) /update opens interactive UpdateModal when available and Enter installs
                with patch("bridge.cli_updater.check", return_value={
                    "state": "available", "current": "2.8.86", "latest": "2.8.87",
                    "notes": "交互体验升级", "can_install": True, "release": {"version": "2.8.87", "commit": "a" * 40},
                }), patch("bridge.cli_updater.install_update", return_value={
                    "state": "installed", "installed": "2.8.87", "commit": "a" * 40,
                }) as mock_install:
                    app.composer.set_text("/update")
                    await pilot.press("enter")
                    await self.wait_for(pilot, lambda: isinstance(app.screen, UpdateModal))
                    await pilot.press("enter")
                    await self.wait_for(pilot, lambda: mock_install.called)

        with patch.dict(os.environ, ANY_NO_SPLASH="1"):
            import tempfile
        with tempfile.TemporaryDirectory() as tmp_home:
            with patch.dict(os.environ, {"ANY_CLI_HOME": tmp_home}, clear=False):
                os.environ.pop("ANY_CLI_THEME", None)
                asyncio.run(run())

    def test_batch2_and_batch3_interactive_modals(self):
        from bridge.terminal import AnYTerminal
        from bridge.terminal_pickers import (
            AgentsModal,
            BoardTodoModal,
            BranchModal,
            CheckModal,
            ChoicePickerModal,
            FriendsModal,
            PermissionsModal,
            RoutingModal,
            SemanticModal,
            TrashModal,
        )
        from bridge.terminal_settings import TextPromptModal

        async def run():
            backend = FakeInteractiveBackend()
            app = AnYTerminal(backend, room="r1")
            app.animation_level = "none"
            async with app.run_test(size=(110, 34)) as pilot:
                await self.wait_for(pilot, lambda: app.state.get("title") == "交互测试房")

                # /perm: arrow keys switch member, Space toggles permission
                app.composer.set_text("/perm")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, PermissionsModal))
                self.assertEqual(app.screen.member, "codex")
                # Move to "work" (index 5) and press space
                await pilot.press("down", "down", "down", "down", "down", "space")
                await self.wait_for(pilot, lambda: backend.permissions["codex"]["work"] is True)
                await pilot.press("right")
                self.assertEqual(app.screen.member, "claude")
                await pilot.press("escape")

                # /done: opens BoardTodoModal, Space marks #1 done
                app.composer.set_text("/done")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, BoardTodoModal))
                await pilot.press("space")
                await self.wait_for(pilot, lambda: backend.board[0]["done"] is True)
                await pilot.press("escape")

                # /friends: right to pending requests, Enter -> accept
                app.composer.set_text("/friends")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, FriendsModal) and bool(app.screen.incoming))
                await pilot.press("right")
                await self.wait_for(pilot, lambda: app.screen.tab == "requests")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, ChoicePickerModal))
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: any(p == "/api/social/friends/accept" for p, _ in backend.calls))
                await pilot.press("escape")

                # /trash: Enter restores old-room
                app.composer.set_text("/trash")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, TrashModal) and bool(app.screen.rows))
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: any(p == "/api/trash/restore" for p, _ in backend.calls))
                await pilot.press("escape")

                # /agents: opens AgentsModal
                app.composer.set_text("/agents")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, AgentsModal))
                await pilot.press("escape")

                # /invite (no arg): opens ChoicePickerModal showing gemini
                app.composer.set_text("/invite")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, ChoicePickerModal))
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: any(p.endswith("/invite") and (d or {}).get("contact") == "gemini" for p, d in backend.calls))

                # /rename (no arg): opens TextPromptModal prefilled
                app.composer.set_text("/rename")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, TextPromptModal))
                await pilot.press("escape")

                # /unclaim (multiple locks): opens ChoicePickerModal
                app.composer.set_text("/unclaim")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, ChoicePickerModal))
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: any(p == "/api/claims/release" for p, _ in backend.calls))

                # /relay, /takeover, /adopt (no arg): open ChoicePickerModal
                for cmd, endpoint in (("/relay", "/dispatch/approve"), ("/takeover", "/dispatch/takeover"), ("/adopt", "/debate/resume")):
                    app.composer.set_text(cmd)
                    await pilot.press("enter")
                    await self.wait_for(pilot, lambda: isinstance(app.screen, ChoicePickerModal), f"{cmd} did not open picker")
                    await pilot.press("enter")
                    await self.wait_for(pilot, lambda ep=endpoint: any(p.endswith(ep) for p, _ in backend.calls), f"{cmd} did not call {endpoint}")

                # /routing: opens RoutingModal, down -> named -> Enter
                app.composer.set_text("/routing")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, RoutingModal))
                await pilot.press("down", "enter")
                await self.wait_for(pilot, lambda: any(p.endswith("/dispatch/settings") and (d or {}).get("mode") == "named" for p, d in backend.calls))

                # /semantic: opens SemanticModal
                app.composer.set_text("/semantic")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, SemanticModal) and bool(app.screen.topics))
                await pilot.press("escape")

                # /branch: opens BranchModal, down -> br1 -> Enter switches branch
                app.composer.set_text("/branch")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, BranchModal) and bool(app.screen.branch_state.get("items")))
                await pilot.press("down", "enter")
                await self.wait_for(pilot, lambda: backend.branches["active"] == "br1")
                await pilot.press("escape")

                # /check: opens CheckModal
                app.composer.set_text("/check")
                await pilot.press("enter")
                await self.wait_for(pilot, lambda: isinstance(app.screen, CheckModal) and bool(app.screen.items))
                await pilot.press("escape")

        with patch.dict(os.environ, ANY_NO_SPLASH="1"):
            import tempfile
        with tempfile.TemporaryDirectory() as tmp_home:
            with patch.dict(os.environ, {"ANY_CLI_HOME": tmp_home}, clear=False):
                os.environ.pop("ANY_CLI_THEME", None)
                asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
