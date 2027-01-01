"""Unit tests for OAuth client modes, branded callback page, and Core keep-alive."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bridge import cloud_account, common  # noqa: E402
from bridge.routes import system as route_system  # noqa: E402


class _MockHandler:
    def __init__(self, port: int = 8765, *, local_owner: bool = True, host: str | None = None):
        self.server = type("Srv", (), {"server_port": port})()
        self._local = local_owner
        self.headers = {"Host": host if host is not None else f"127.0.0.1:{port}"}
        self.sent: tuple[int, bytes, str, dict[str, str]] | None = None

    def _is_local_owner(self) -> bool:
        return self._local

    def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None):
        self.sent = (code, body, ctype, dict(extra or {}))
        return self.sent


class CloudAccountOAuthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._orig_log_dir = common.LOG_DIR
        common.LOG_DIR = self._tmp.name
        self.addCleanup(setattr, common, "LOG_DIR", self._orig_log_dir)
        self._reset_oauth()
        self.addCleanup(self._reset_oauth)

    def _reset_oauth(self):
        with cloud_account._LOCK:
            cloud_account._oauth = None
            cloud_account._attempt = None

    def test_shared_login_rejects_stale_device_requests_and_late_responses(self):
        state = cloud_account._state()
        state.update(endpoint=cloud_account.endpoint(), token="first-token")
        cloud_account._save(state)
        with patch.object(cloud_account, "_call", return_value=(200, {"account": "first"})):
            _, session = cloud_account.handle({"action": "session"})
        guard = {"session_ref": session["session_ref"]}
        self.assertNotIn(state["token"], str(session))

        def switch_during_request(url, payload, token):
            self.assertEqual(payload, {"action": "devices"})
            self.assertEqual(token, "first-token")
            cloud_account._save({**state, "token": "second-token"})
            return 200, {"devices": [{"name": "first account only"}]}

        with patch.object(cloud_account, "_call", side_effect=switch_during_request) as send:
            for action in ("devices", "rename", "revoke_prepare", "revoke", "logout", "pair_create"):
                with self.subTest(action=action):
                    self.assertEqual(cloud_account.handle({"action": action, "name": "test", **guard}),
                                     (409, {"error": "session_changed"}))
            send.assert_called_once()
        self.assertEqual(cloud_account._state()["token"], "second-token")

    def test_concurrent_expiry_and_cached_identity_are_distinct_from_switching(self):
        state = cloud_account._state()
        state.update(endpoint=cloud_account.endpoint(), token="first-token", name="Windows 设备")
        cloud_account._save(state)
        with patch.object(cloud_account, "_call", return_value=(200, {"account": "first", "display_name": "Alice"})):
            cloud_account.handle({"action": "session"})
        self.assertEqual(cloud_account.local_status()["label"], "Alice")
        self.assertEqual(cloud_account.local_status()["name"], "Windows 设备")

        def concurrent_expiry(*args):
            cloud_account._save({**state, "token": ""})
            return 200, {"account": "first", "display_name": "Alice"}

        with patch.object(cloud_account, "_call", side_effect=concurrent_expiry):
            self.assertEqual(cloud_account.handle({"action": "session"}), (401, {"error": "signed_out"}))
        self.assertFalse(cloud_account.local_status()["label"])
        self.assertFalse(cloud_account.local_status()["account_id"])

        state.update(account_id="first", label="Alice")
        cloud_account._finish_login(state, cloud_account.endpoint(), {"token": "second-token", "account": "second"})
        self.assertEqual(cloud_account.local_status()["account_id"], "second")
        self.assertNotEqual(cloud_account.local_status()["label"], "Alice")

    def _start_oauth(self, *, provider: str = "google", client: str | None = "desktop", port: int = 8765, env: dict | None = None):
        payload = {"action": "oauth_start", "provider": provider, "consent": "2026-11-test"}
        if client is not None:
            payload["client"] = client
        fake_auth = "https://vyqpldzqagrcmcebrlye.supabase.co/auth/v1/authorize?provider=" + provider
        patched_env = {"ANY_TEST_CLOUD_URL": ""} if env is None else env
        with (
            patch.dict(os.environ, patched_env, clear=False),
            patch.object(cloud_account, "_call", return_value=(200, {"authorize": fake_auth})),
            patch.object(cloud_account, "_open_oauth_browser"),
        ):
            if "ANY_TEST_CLOUD_URL" in patched_env and patched_env["ANY_TEST_CLOUD_URL"] == "":
                os.environ.pop("ANY_TEST_CLOUD_URL", None)
            return cloud_account.handle(payload, callback_port=port)

    def test_oauth_start_records_client_and_non_default_port_warning(self):
        code, res = self._start_oauth(provider="google", client="desktop", port=8765)
        self.assertEqual(code, 200)
        self.assertIn("attempt", res)
        self.assertNotIn("port_warning", res)
        self.assertEqual(cloud_account._oauth.client, "desktop")
        self.assertEqual(cloud_account._oauth.provider, "google")

        self._reset_oauth()
        code, res = self._start_oauth(provider="github", client="desktop", port=8766)
        self.assertEqual(code, 200)
        self.assertTrue(res.get("port_warning"))

        self._reset_oauth()
        code, res = self._start_oauth(provider="azure", client="unknown-value", port=8765)
        self.assertEqual(code, 200)
        self.assertEqual(cloud_account._oauth.client, "web")

    def test_accept_oauth_callback_detail_outcomes_and_replay_rejection(self):
        self._start_oauth(provider="google", client="desktop", port=8765)
        attempt = cloud_account._oauth
        self.assertIsNotNone(attempt)
        auth_code = str(uuid4())
        detail = cloud_account.accept_oauth_callback_detail(attempt.nonce, {"code": [auth_code]})
        self.assertEqual(detail, {
            "accepted": True,
            "outcome": "ok",
            "attempt_id": attempt.id,
            "provider": "google",
            "desktop_return": True,
        })
        replay = cloud_account.accept_oauth_callback_detail(attempt.nonce, {"code": [str(uuid4())]})
        self.assertEqual(replay["accepted"], False)
        self.assertEqual(replay["outcome"], "invalid")
        self.assertEqual(replay["desktop_return"], False)
        self.assertEqual(attempt.code, auth_code)

        self._reset_oauth()
        self._start_oauth(provider="azure", client="desktop", port=8765)
        attempt = cloud_account._oauth
        detail = cloud_account.accept_oauth_callback_detail(attempt.nonce, {"error": ["access_denied"]})
        self.assertEqual(detail["accepted"], True)
        self.assertEqual(detail["outcome"], "cancelled")
        self.assertEqual(detail["desktop_return"], True)

        self._reset_oauth()
        self._start_oauth(provider="github", client="cli", port=8765)
        attempt = cloud_account._oauth
        detail = cloud_account.accept_oauth_callback_detail(attempt.nonce, {"error": ["server_error"]})
        self.assertEqual(detail["accepted"], True)
        self.assertEqual(detail["outcome"], "failed")
        self.assertEqual(detail["desktop_return"], False)

    def test_has_active_oauth_tracks_attempt_lifecycle(self):
        self.assertFalse(cloud_account.has_active_oauth())
        code, res = self._start_oauth(provider="google", client="desktop", port=8765)
        self.assertEqual(code, 200)
        self.assertTrue(cloud_account.has_active_oauth())

        attempt = cloud_account._oauth
        cloud_account.accept_oauth_callback_detail(attempt.nonce, {"code": [str(uuid4())]})
        self.assertTrue(cloud_account.has_active_oauth())

        with patch.object(cloud_account, "_call", return_value=(200, {"account": "acc-1", "token": "tok-1"})):
            poll_code, poll_res = cloud_account.handle({"action": "oauth_poll", "attempt": res["attempt"]}, callback_port=8765)
        self.assertEqual(poll_code, 200)
        self.assertTrue(poll_res.get("signed_in"))
        self.assertFalse(cloud_account.has_active_oauth())

    def test_oauth_route_renders_branded_desktop_redirect_without_leaking_code(self):
        self._start_oauth(provider="google", client="desktop", port=8765)
        attempt = cloud_account._oauth
        secret_code = str(uuid4())
        handler = _MockHandler(port=8765)
        route_system.oauth(handler, cloud_account.OAUTH_CALLBACK + attempt.nonce, f"code={secret_code}")
        self.assertIsNotNone(handler.sent)
        status, body, ctype, headers = handler.sent
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "text/html; charset=utf-8")
        self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        expected_return = f"any://auth/return?attempt={quote(attempt.id, safe='')}&status=ok"
        self.assertIn(expected_return, html)
        self.assertNotIn(secret_code, html)
        csp = headers.get("Content-Security-Policy", "")
        nonce_match = re.search(r"script-src 'nonce-([\w-]+)'", csp)
        self.assertIsNotNone(nonce_match, f"Expected nonce-based script-src in CSP, got: {csp}")
        self.assertIn(f'<script nonce="{nonce_match.group(1)}">', html)

    def test_oauth_route_web_and_cli_omit_script_and_scheme_redirect(self):
        for client_kind in ("web", "cli"):
            self._reset_oauth()
            self._start_oauth(provider="github", client=client_kind, port=8765)
            attempt = cloud_account._oauth
            handler = _MockHandler(port=8765)
            route_system.oauth(handler, cloud_account.OAUTH_CALLBACK + attempt.nonce, f"code={uuid4()}")
            status, body, _, headers = handler.sent
            html = body.decode("utf-8")
            self.assertEqual(status, 200)
            self.assertNotIn("<script", html)
            self.assertNotIn("any://auth/return", html)
            self.assertNotIn("script-src", headers.get("Content-Security-Policy", ""))

    def test_oauth_route_invalid_returns_400_without_redirect(self):
        handler = _MockHandler(port=8765)
        route_system.oauth(handler, cloud_account.OAUTH_CALLBACK + "a" * 43, f"code={uuid4()}")
        status, body, _, headers = handler.sent
        html = body.decode("utf-8")
        self.assertEqual(status, 400)
        self.assertNotIn("<script", html)
        self.assertNotIn("any://auth/return", html)
        self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_oauth_callback_page_respects_accept_language(self):
        detail = {
            "accepted": True,
            "outcome": "ok",
            "attempt_id": "att-en",
            "provider": "google",
            "desktop_return": True,
        }
        st_en, html_en, _ = route_system._render_oauth_callback_page(detail, accept_language="en-US,en;q=0.9")
        self.assertEqual(st_en, 200)
        self.assertIn('<html lang="en">', html_en)
        self.assertIn("Authorization Complete", html_en)
        self.assertIn("Return to AnY", html_en)
        self.assertNotIn("授权已完成", html_en)

        st_zh, html_zh, _ = route_system._render_oauth_callback_page(detail, accept_language="zh-CN,zh;q=0.9")
        self.assertEqual(st_zh, 200)
        self.assertIn('<html lang="zh-CN">', html_zh)
        self.assertIn("授权已完成", html_zh)
        self.assertIn("立即返回 AnY", html_zh)


if __name__ == "__main__":
    unittest.main()
