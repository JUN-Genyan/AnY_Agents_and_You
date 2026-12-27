"""Own-device account, one-time codes, revocable credentials and routing."""
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

DATA = tempfile.mkdtemp(prefix="cojam_devices_")
os.environ["ROUNDTABLE_LOG_DIR"] = DATA
os.environ["ROUNDTABLE_NO_PRESETS"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import common, devices, registry, web

registry.load()

srv = web.ExclusiveServer(("127.0.0.1", 0), web.Handler)
srv.lan_url = None
srv.tailscale_url = None
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%s" % srv.server_address[1]


def call(path, obj=None, token=None, cookie=None, headers=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["X-RT-Token"] = token
    if cookie:
        h["Cookie"] = cookie
    h.update(headers or {})
    req = urllib.request.Request(BASE + path, data=json.dumps(obj).encode() if obj is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def body_json(body):
    return json.loads(body.decode("utf-8"))


def page(headers=None):
    request = urllib.request.Request(BASE + "/", headers=headers or {})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.read().decode("utf-8")


def injected_token(html):
    match = re.search(r'name="rt-token" content="([^"]+)"', html)
    return match.group(1) if match else ""


class DeviceCredentials(unittest.TestCase):
    def test_health_is_authenticated_local_and_independent_of_discovery(self):
        endpoint = "/api/server/health"
        self.assertEqual(call(endpoint)[0], 403)
        self.assertEqual(call(endpoint, token=web.RT_TOKEN, headers={"X-Forwarded-For": "192.0.2.1"})[0], 403)
        with registry._locker():
            status, payload, _ = call(endpoint, token=web.RT_TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(set(body_json(payload)), {"app", "api_revision", "version"})
        self.assertIn("rt-owner-context", page())
        enrolled = devices.enroll(devices.create_code("测试工作台")["token"], "测试工作台")
        self.assertEqual(call(endpoint, token=enrolled["token"])[0], 200)
        self.assertNotIn("rt-owner-context", page({"Cookie": "any_device=" + enrolled["token"]}))
        devices.revoke(enrolled["device"]["id"])
        self.assertEqual(call(endpoint, token=enrolled["token"])[0], 403)

    def test_owner_lease_during_agent_discovery(self):
        request = urllib.request.Request(BASE + "/api/ui/session",
                                         data=b'{"tab":"desktop-lease-1234","action":"open"}',
                                         headers={"X-RT-Token": web.RT_TOKEN, "Content-Type": "application/json"})
        with registry._locker(), urllib.request.urlopen(request, timeout=2) as response:
            self.assertTrue(json.load(response)["ok"])

    def test_agent_handover_preserves_identity_and_requires_target_host(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
            with patch.object(devices, "LOG_DIR", target):
                host = devices.host_identity()["device_id"]
            with patch.object(devices, "LOG_DIR", source):
                original = devices.logical_agent("agent-a")
                transfer = devices.transfer_agent("agent-a", host)
                self.assertTrue(devices.logical_agent("agent-a")["retired"])
                with self.assertRaises(devices.DeviceError):
                    devices.accept_agent("agent-b", transfer)
            with patch.object(devices, "LOG_DIR", target):
                installed = devices.accept_agent("agent-b", transfer)
                self.assertEqual(installed["agent_id"], original["agent_id"])
                self.assertEqual(installed["owner_id"], original["owner_id"])
                self.assertNotEqual(installed["device_id"], original["device_id"])
                self.assertFalse(devices.remote_workspace_allowed(target))
                with self.assertRaises(devices.DeviceError):
                    devices.accept_agent("agent-c", transfer)

    def test_cloud_recovery_epoch_revokes_host_credentials_and_freezes_dispatch(self):
        with tempfile.TemporaryDirectory() as host, patch.object(devices, "LOG_DIR", host):
            link = devices.create_link()
            worker = devices.create_worker_device("executor", ["agent-a"])
            url = "https://cloud.example"
            devices.stage_cloud_host(url, "poll-key", "setup-approval", "setup-recovery")
            devices.update_cloud_epoch(url, "test-account", 3)
            self.assertIsNotNone(devices.verify(link["token"]))
            self.assertIsNotNone(devices.verify_worker(worker["token"], "agent-a"))
            self.assertEqual(devices.update_cloud_epoch(url, "test-account", 4),
                             ([link["device"]["id"]], {"agent-a"}))
            self.assertIsNone(devices.verify(link["token"]))
            self.assertIsNone(devices.verify_worker(worker["token"], "agent-a"))
            self.assertTrue(devices.dispatch_frozen())
            self.assertEqual(devices.update_cloud_epoch(url, "test-account", 4), ([], set()))
            with self.assertRaises(devices.DeviceError):
                devices.update_cloud_epoch(url, "other-account", 5)

    def setUp(self):
        for name in ("account.json", "devices.json", "device_codes.json"):
            try:
                os.remove(os.path.join(DATA, name))
            except FileNotFoundError:
                pass

    def test_account_is_created_once(self):
        first = devices.account()
        second = devices.account()
        self.assertTrue(first["id"].startswith("acct_"))
        self.assertEqual(first, second)
        saved = json.loads(Path(DATA, "account.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["id"], first["id"])

    def test_reusable_device_link_survives_time_and_is_revocable(self):
        with patch.object(devices.time, 'time', return_value=100000):
            link = devices.create_link('iPhone')
        token, device = link['token'], link['device']
        self.assertNotIn(token, Path(DATA, 'devices.json').read_text(encoding='utf-8'))
        with patch.object(devices.time, 'time', return_value=100000 + 86400 * 29):
            self.assertEqual(devices.verify(token)['id'], device['id'])
        devices.revoke(device['id'])
        self.assertIsNone(devices.verify(token))

    def test_legacy_credentials_expire_and_reenrollment_resets_deadline(self):
        with patch.object(devices.time, "time", return_value=100000):
            code = devices.create_code(default_dispatch=True)
            enrolled = devices.enroll(code["token"], client_id="old-phone")
        path = Path(DATA, "devices.json")
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["devices"][0]["expires_at"]
        path.write_text(json.dumps(saved), encoding="utf-8")
        device_id = enrolled["device"]["id"]
        deadline = 100000 + 30 * 86400
        with patch.object(devices.time, "time", return_value=deadline - 1):
            self.assertEqual(devices.verify(enrolled["token"])["expires_at"], deadline)
            self.assertTrue(devices.active(device_id))
            self.assertEqual(devices.default_dispatch_ids(), [device_id])
        with patch.object(devices.time, "time", return_value=deadline):
            self.assertIsNone(devices.verify(enrolled["token"]))
            self.assertFalse(devices.active(device_id))
            self.assertEqual(devices.default_dispatch_ids(), [])
            self.assertTrue(devices.listing()[0]["expired"])
            code = devices.create_code()
            renewed = devices.enroll(code["token"], client_id="old-phone")
            self.assertNotEqual(renewed["device"]["id"], device_id)
            self.assertFalse(renewed["device"]["default_dispatch"])
            self.assertEqual(renewed["device"]["expires_at"], deadline + 30 * 86400)
            self.assertIsNotNone(devices.verify(renewed["token"]))

    def test_code_is_one_time_and_creates_a_device(self):
        code = devices.create_code("我的手机")
        self.assertRegex(code["token"], r"^code_[0-9a-f]{24}\.")
        enrolled = devices.enroll(code["token"], "我的手机")
        self.assertTrue(enrolled["token"].startswith("dev_"))
        self.assertEqual(enrolled["device"]["label"], "我的手机")
        self.assertIsNotNone(devices.verify(enrolled["token"]))
        with self.assertRaises(devices.DeviceError) as caught:
            devices.enroll(code["token"], "再来一次")
        self.assertEqual(caught.exception.code, 410)
        saved = json.loads(Path(DATA, "devices.json").read_text(encoding="utf-8"))
        self.assertNotIn(enrolled["token"], json.dumps(saved))
        self.assertEqual(len(saved["devices"]), 1)

    def test_unknown_and_expired_codes(self):
        with self.assertRaises(devices.DeviceError) as caught:
            devices.enroll("code_ffffffffffffffffffffffff.nope", "x")
        self.assertEqual(caught.exception.code, 401)
        code = devices.create_code("旧手机")
        path = Path(DATA, "device_codes.json")
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["codes"][0]["expires"] = int(time.time()) - 1
        path.write_text(json.dumps(saved), encoding="utf-8")
        with self.assertRaises(devices.DeviceError) as caught:
            devices.enroll(code["token"], "旧手机")
        self.assertEqual(caught.exception.code, 410)

    def test_revoke_invalidates_the_token(self):
        code = devices.create_code("平板")
        enrolled = devices.enroll(code["token"], "平板")
        devices.revoke(enrolled["device"]["id"])
        self.assertIsNone(devices.verify(enrolled["token"]))
        self.assertEqual(devices.listing(), [])

    def test_reenroll_same_client_replaces_record(self):
        first = devices.enroll(devices.create_code("iPhone")["token"], "iPhone", "dc_same")
        second = devices.enroll(devices.create_code("iPhone 新")["token"], "iPhone 新", "dc_same", first["token"])
        self.assertEqual(first["device"]["id"], second["device"]["id"])
        self.assertIsNone(devices.verify(first["token"]))            # 旧凭证立即换新
        self.assertIsNotNone(devices.verify(second["token"]))
        saved = json.loads(Path(DATA, "devices.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["devices"]), 1)                    # 同一台设备只有一条记录
        self.assertEqual(saved["devices"][0]["label"], "iPhone 新")
        self.assertEqual(devices.listing()[0]["label"], "iPhone 新")

    def test_reenroll_same_client_does_not_revive_revoked_record(self):
        first = devices.enroll(devices.create_code("iPad")["token"], "iPad", "dc_pad")
        devices.revoke(first["device"]["id"])
        second = devices.enroll(devices.create_code("iPad")["token"], "iPad", "dc_pad", first["token"])
        self.assertNotEqual(first["device"]["id"], second["device"]["id"])
        self.assertEqual([d["id"] for d in devices.listing()], [second["device"]["id"]])

    def test_different_clients_are_separate_devices(self):
        devices.enroll(devices.create_code("iPhone")["token"], "iPhone", "dc_a")
        devices.enroll(devices.create_code("Windows")["token"], "Windows", "dc_b")
        self.assertEqual(len(devices.listing()), 2)

    def test_enroll_without_client_id_appends(self):
        devices.enroll(devices.create_code("a")["token"], "a")
        devices.enroll(devices.create_code("b")["token"], "b")
        self.assertEqual(len(devices.listing()), 2)


class DeviceHTTP(unittest.TestCase):
    def test_reusable_link_across_two_browsers_and_revocation(self):
        from urllib.parse import urlsplit, parse_qs
        self.assertEqual(call('/api/devices/link', {'label':'iPhone', 'base':'http://192.168.1.9:8766'})[0], 403)
        status, body, _ = call('/api/devices/link', {'label':'iPhone', 'base':'http://192.168.1.9:8766'}, token=web.RT_TOKEN)
        self.assertEqual(status, 200)
        link = body_json(body)
        token = parse_qs(urlsplit(link['url']).fragment)['device'][0]
        for _ in range(2):
            status, _, headers = call('/api/devices/restore', {'token':token})
            self.assertEqual(status, 200)
            self.assertIn('any_device=', headers['Set-Cookie'])
            self.assertEqual(call('/api/rooms', token=token)[0], 200)
        self.assertEqual(call('/api/devices/revoke', {'id':link['id']}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call('/api/devices/restore', {'token':token})[0], 401)
        self.assertEqual(call('/api/rooms', token=token)[0], 403)

    def make_device(self, label="我的手机"):
        status, body, _ = call("/api/devices/code", {"label": label, "base": "http://192.168.1.9:8766"}, token=web.RT_TOKEN)
        self.assertEqual(status, 200)
        code = body_json(body)["code"]
        status, body, headers = call("/api/devices/enroll", {"code": code, "label": label})
        self.assertEqual(status, 200)
        return body_json(body)["token"], body_json(body)["device"], headers

    def test_reusable_link_and_cookie_expire_at_the_original_deadline(self):
        issued_at = 400000
        deadline = issued_at + 30 * 86400
        remote = {"Host": "192.168.1.9"}
        with patch.object(devices.time, "time", return_value=issued_at):
            status, body, _ = call("/api/devices/link", {
                "label": "限时设备", "base": "http://192.168.1.9:8766", "default_dispatch": True,
            }, token=web.RT_TOKEN)
            self.assertEqual(status, 200)
        link = body_json(body)
        token = link["url"].split("#device=", 1)[1]
        self.assertEqual(link["expires_at"], deadline)
        cookie = {"Cookie": "any_device=" + token, **remote}
        with patch.object(devices.time, "time", return_value=deadline - 10):
            status, _, headers = call("/api/devices/restore", {"token": token})
            self.assertEqual(status, 200)
            self.assertIn("Max-Age=10", headers["Set-Cookie"])
            self.assertEqual(injected_token(page(cookie)), token)
            self.assertEqual(call("/api/rooms", token=token)[0], 200)
        with patch.object(devices.time, "time", return_value=deadline):
            self.assertEqual(call("/api/devices/restore", {"token": token})[0], 401)
            self.assertEqual(injected_token(page(cookie)), "")
            self.assertEqual(call("/api/rooms", token=token)[0], 403)
            self.assertNotIn(link["id"], devices.default_dispatch_ids())

    def test_link_accepts_presets_and_permanent_credentials_are_revocable(self):
        issued_at = 500000
        base = {"base": "http://192.168.1.9:8766", "default_dispatch": True}
        with patch.object(devices.time, "time", return_value=issued_at):
            for ttl in (300, 60 * 86400):
                status, body, _ = call("/api/devices/link", {**base, "ttl_seconds": ttl}, token=web.RT_TOKEN)
                self.assertEqual(status, 200)
                self.assertEqual(body_json(body)["expires_at"], issued_at + ttl)
                if ttl == 300:
                    short_token = body_json(body)["url"].split("#device=", 1)[1]
            for invalid in (0, -1, 301, "300", True, [], 300.0):
                status, _, _ = call("/api/devices/link", {**base, "ttl_seconds": invalid}, token=web.RT_TOKEN)
                self.assertEqual(status, 400)
            status, body, _ = call("/api/devices/link", {**base, "ttl_seconds": None}, token=web.RT_TOKEN)
            self.assertEqual(status, 200)
        link = body_json(body)
        self.assertIsNone(link["expires_at"])
        token = link["url"].split("#device=", 1)[1]
        with patch.object(devices.time, "time", return_value=issued_at + 299):
            status, _, headers = call("/api/devices/restore", {"token": short_token})
            self.assertEqual(status, 200)
            self.assertIn("Max-Age=1", headers["Set-Cookie"])
        with patch.object(devices.time, "time", return_value=issued_at + 300):
            self.assertEqual(call("/api/devices/restore", {"token": short_token})[0], 401)
        with patch.object(devices.time, "time", return_value=issued_at + 3 * 365 * 86400):
            status, _, headers = call("/api/devices/restore", {"token": token})
            self.assertEqual(status, 200)
            self.assertIn("Max-Age=31536000", headers["Set-Cookie"])
            self.assertEqual(call("/api/rooms", token=token)[0], 200)
            self.assertIn(link["id"], devices.default_dispatch_ids())
            status, body, _ = call("/api/devices", token=token)
            self.assertEqual(status, 200)
            device = next(row for row in body_json(body)["devices"] if row["id"] == link["id"])
            self.assertIsNone(device["expires_at"])
            self.assertFalse(device["expired"])
            self.assertEqual(call("/api/devices/revoke", {"id": link["id"]}, token=web.RT_TOKEN)[0], 200)
            self.assertEqual(call("/api/devices/restore", {"token": token})[0], 401)
            self.assertNotIn(link["id"], devices.default_dispatch_ids())

    def test_enroll_route_requires_current_credential_to_reuse_device_identity(self):
        ids = []
        cookie = ""
        for _ in range(2):
            status, body, _ = call("/api/devices/code", {"label": "iPhone", "base": "http://192.168.1.9:8766"}, token=web.RT_TOKEN)
            self.assertEqual(status, 200)
            code = body_json(body)["code"]
            status, body, _ = call("/api/devices/enroll", {"code": code, "label": "iPhone", "client_id": "dc_http"}, cookie=cookie)
            self.assertEqual(status, 200)
            ids.append(body_json(body)["device"]["id"])
            cookie = "any_device=" + body_json(body)["token"]
        self.assertEqual(ids[0], ids[1])

    def test_code_and_device_routes(self):
        token, device, headers = self.make_device()
        self.assertIn("any_device=" + token, headers.get("Set-Cookie", ""))
        status, body, _ = call("/api/devices", token=token)
        self.assertEqual(status, 200)
        data = body_json(body)
        self.assertTrue(data["account"]["id"].startswith("acct_"))
        self.assertEqual([row["id"] for row in data["devices"]], [device["id"]])
        self.assertTrue(data["devices"][0]["current"])
        self.assertEqual(call("/api/rooms", token=token)[0], 200)
        status, catalog_body, _ = call("/api/agents", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(body_json(catalog_body)["owner_devices"][0]["id"], device["id"])
        self.assertNotIn(token, catalog_body.decode('utf-8'))
        self.assertEqual(call("/api/agents")[0], 403)

    def test_code_status_and_restore_respect_revocation(self):
        status, body, _ = call("/api/devices/code", {"label": "手机"}, token=web.RT_TOKEN)
        issued = body_json(body)
        status, body, _ = call('/api/devices/code/status?id=' + issued['id'], token=web.RT_TOKEN)
        self.assertFalse(body_json(body)['used'])
        _, body, _ = call('/api/devices/enroll', {'code': issued['code']})
        enrolled = body_json(body)
        _, body, _ = call('/api/devices/code/status?id=' + issued['id'], token=web.RT_TOKEN)
        self.assertTrue(body_json(body)['used'])
        status, _, headers = call('/api/devices/restore', {'token': enrolled['token']})
        self.assertEqual(status, 200)
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        call('/api/devices/revoke', {'id': enrolled['device']['id']}, token=web.RT_TOKEN)
        self.assertEqual(call('/api/devices/restore', {'token': enrolled['token']})[0], 401)

    def test_revoked_device_cannot_call_admin_api(self):
        token, device, _ = self.make_device("旧手机")
        self.assertEqual(call("/api/devices/revoke", {"id": device["id"]}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call("/api/rooms", token=token)[0], 403)
        self.assertIsNone(devices.verify(token))

    def test_paired_device_needs_room_dispatch_grant_and_cannot_grant_itself(self):
        token, device, _ = self.make_device("派活手机")
        room = web.R.rooms.create("配对设备派活", participants=[])
        prefix = "/api/r/" + quote(room.id) + "/"
        settings = {"participants": [], "permissions": {}, "dispatch_devices": [device["id"]]}
        self.assertEqual(call(prefix + "mode", {"mode": "work"}, token=token)[0], 403)
        self.assertEqual(call(prefix + "members", settings, token=token)[0], 403)
        self.assertEqual(call(prefix + "members", settings, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call(prefix + "mode", {"mode": "work"}, token=token)[0], 200)
        self.assertEqual(call("/api/server/exit", {}, token=token)[0], 403)
        self.assertEqual(call("/api/devices/revoke", {"id": device["id"]}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call(prefix + "mode", {"mode": "discuss"}, token=token)[0], 403)

    def test_root_routing_uses_credentials(self):
        owner = page()
        self.assertEqual(injected_token(owner), web.RT_TOKEN)
        self.assertIn('type="module" src="/static/app/main.js"', owner)
        self.assertNotIn('workspace-bootstrap.js', owner)
        remote = page({"Host": "192.168.1.9"})
        self.assertIn("接入密钥", remote)
        self.assertEqual(injected_token(remote), "")
        token, device, _ = self.make_device("手机")
        with_cookie = page({"Host": "192.168.1.9", "Cookie": "any_device=" + token})
        self.assertEqual(injected_token(with_cookie), token)
        forwarded = page({"Host": "192.168.1.9", "X-Forwarded-For": "1.2.3.4",
                          "Cookie": "any_device=" + token})
        self.assertEqual(injected_token(forwarded), token)
        self.assertIn('src="/static/workspace-bootstrap.js" defer', forwarded)
        self.assertIn('type="application/x-any-workspace" data-src="/static/app/main.js"', forwarded)
        self.assertNotIn('type="module" src=', forwarded)
        revoked = call("/api/devices/revoke", {"id": device["id"]}, token=web.RT_TOKEN)
        self.assertEqual(revoked[0], 200)
        after = page({"Host": "192.168.1.9", "Cookie": "any_device=" + token})
        self.assertIn("接入密钥", after)

    def test_cookie_is_only_for_pages_and_files(self):
        token, _, _ = self.make_device("手机")
        self.assertEqual(call("/api/devices/code", {"label": "x"}, cookie="any_device=" + token)[0], 403)
        files = Path(DATA, "meetings", "room-1", "files")
        files.mkdir(parents=True, exist_ok=True)
        (files / "note.txt").write_text("hello", encoding="utf-8")
        status, body, _ = call("/files/room-1/files/note.txt", cookie="any_device=" + token)
        self.assertEqual((status, body), (200, b"hello"))

    def test_remote_device_cannot_set_host_project_path(self):
        token, _, _ = self.make_device("手机")
        status, body, _ = call('/api/projects/new', {'name': 'remote', 'workdir': DATA}, token=token)
        self.assertEqual(status, 403)
        self.assertIn('不能从其他设备', body_json(body)['error'])
        status, _, _ = call('/api/rooms/new', {'title': 'remote', 'workdir': DATA}, token=token)
        self.assertEqual(status, 403)

    def test_device_session_does_not_drive_owner_lifecycle(self):
        token, _, _ = self.make_device("手机")
        status, body, _ = call("/api/ui/session", {"tab": "t", "action": "open"}, token=token)
        self.assertEqual(status, 200)
        self.assertEqual(body_json(body), {"ok": True, "tracked": False})

    def test_info_reports_device_support(self):
        status, body, _ = call("/api/server/info")
        data = body_json(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["owner_devices_supported"])
        self.assertIn("tailscale_url", data)

    def test_enroll_page_is_public_and_remembers_own_device(self):
        request = urllib.request.Request(BASE + "/enroll", headers={"Host": "192.168.1.9"})
        with urllib.request.urlopen(request, timeout=5) as response:
            html = response.read().decode("utf-8")
        self.assertIn("设备用户登录", html)
        self.assertIn("主机", html)
        self.assertIn("/api/devices/enroll", html)
        self.assertIn("location.replace('/')", html)
        self.assertIn("any_owner_device_token", html)

    def test_enroll_page_redirects_already_enrolled_devices(self):
        request = urllib.request.Request(BASE + "/enroll", headers={"Host": "192.168.1.9"})
        with urllib.request.urlopen(request, timeout=5) as response:
            html = response.read().decode("utf-8")
        # 重开旧接入链接的设备：先认已有凭证（cookie 或本地备份），不再逼着要新码
        self.assertIn("alreadyEnrolled", html)
        self.assertIn("/api/devices/restore", html)
        self.assertIn('name="rt-token"', html)
        self.assertIn('id="enter"', html)
        self.assertIn("不需要新的接入码", html)

    def test_remote_device_agent_restrictions(self):
        from bridge import registry
        token, _, _ = self.make_device("手机")
        # 远程设备禁止添加 cli / acp / http 等本地命令或服务端请求驱动
        for spec in (
            {"id": "remote-cli", "driver": "cli", "bin": ["cmd"], "args": {"new": ["cmd"]}},
            {"id": "remote-acp", "driver": "acp", "bin": ["cmd"]},
            {"id": "remote-http", "driver": "http", "url": "http://127.0.0.1:9"},
            {"id": "remote-default"},
        ):
            status, body, _ = call("/api/agents/add", {"spec": spec}, token=token)
            self.assertEqual(status, 403, f"driver {spec.get('driver')} must be blocked remotely: {body}")
            self.assertIsNone(registry.get(spec["id"]))
        # 远程设备禁止恢复本机预设或安装本机宿主配置
        self.assertEqual(call("/api/agents/restore", {"id": "claude"}, token=token)[0], 403)
        self.assertEqual(call("/api/agents/install", {"host": "claude"}, token=token)[0], 403)
        self.assertEqual(call("/api/agents/add", {"spec": {"id": "remote-ext", "driver": "external"}}, token=token)[0], 403)
        token, _ = self.make_personal_device()
        # 已确认的个人设备可以管理外部联系人。
        status, body, _ = call(
            "/api/agents/add",
            {"spec": {"id": "remote-ext", "label": "外部帮手", "driver": "external"}},
            token=token,
        )
        self.assertEqual(status, 200, body_json(body))
        self.assertIsNotNone(registry.get("remote-ext"))
        # 本地非 external 代理不允许远程删除或覆盖
        status_cli, _, _ = call(
            "/api/agents/add",
            {"spec": {"id": "local-cli-1", "driver": "cli", "bin": [sys.executable], "args": {"new": [sys.executable]}}},
            token=web.RT_TOKEN,
        )
        self.assertEqual(status_cli, 200)
        self.addCleanup(lambda: registry.remove_agent("local-cli-1"))
        self.assertEqual(call("/api/agents/remove", {"id": "local-cli-1"}, token=token)[0], 403)
        self.assertEqual(
            call("/api/agents/add", {"spec": {"id": "local-cli-1", "driver": "external"}}, token=token)[0],
            403,
        )
        self.assertEqual(call("/api/agents/remove", {"id": "remote-ext"}, token=token)[0], 200)

    def make_personal_device(self):
        _, body, _ = call("/api/devices/code", {"personal": True}, token=web.RT_TOKEN)
        issued = body_json(body)
        status, body, headers = call("/api/devices/enroll", {"code": issued["code"]})
        self.assertEqual(status, 202)
        self.assertFalse(headers.get("Set-Cookie"))
        pending = body_json(body)
        self.assertEqual(call("/api/rooms", token=pending["token"])[0], 403)
        self.assertEqual(call("/api/devices/restore", {"token": pending["token"]})[0], 409)
        request = {"id": issued["id"], "check": pending["check"]}
        self.assertEqual(call("/api/devices/approve", request, token=pending["token"])[0], 403)
        status, body, _ = call("/api/devices/approve", request, token=web.RT_TOKEN)
        self.assertEqual(status, 200, body)
        self.assertEqual(call("/api/devices/approve", request, token=web.RT_TOKEN)[0], 409)
        return pending["token"], body_json(body)["device"]

    def test_scope_survives_readonly_and_listing_reads_are_bounded(self):
        _, phone = self.make_personal_device()
        a, b = (web.R.rooms.create(title) for title in ("scope A", "scope B"))
        def configure(**changes):
            status, body, _ = call("/api/devices/config", {"id": phone["id"], **changes}, token=web.RT_TOKEN)
            self.assertEqual(status, 200, body)
            return body_json(body)["device"]
        configure(default_dispatch=False, dispatch_rooms=[a.id])
        configure(read_only=True)
        with patch.object(devices, "read_json", wraps=devices.read_json) as reads:
            status, body, _ = call("/api/devices", token=web.RT_TOKEN)
        self.assertEqual(status, 200, body)
        row = next(item for item in body_json(body)["devices"] if item["id"] == phone["id"])
        self.assertEqual(row["dispatch_rooms"], [])
        self.assertEqual(row["configured_dispatch_rooms"], [a.id])
        self.assertLess(sum(str(c.args[0]).endswith("devices.json") for c in reads.call_args_list), 20)
        self.assertEqual(configure(read_only=False)["dispatch_rooms"], [a.id])
        self.assertFalse(b.device_can_dispatch(phone["id"]))
        self.assertIn(b.id, configure(default_dispatch=True)["dispatch_rooms"])

    def test_workspace_revoke_after_downgrade_only_stops_remote_work(self):
        from bridge import access
        _, phone = self.make_personal_device()
        room = web.R.rooms.create("scoped work", "", DATA)
        grant = f"/api/r/{quote(room.id)}/remote/workspace"
        self.assertEqual(call(grant, {"allow": True}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call("/api/devices/config", {"id": phone["id"], "restrict": True,
                         "dispatch_rooms": [room.id]}, token=web.RT_TOKEN)[0], 200)
        work = access.DispatchContext.from_speaker("你", phone["id"], "work")
        discuss = work.limited("discuss")
        room.turn_dispatch.update(worker=work, reader=discuss, local=access.DispatchContext.from_speaker("你", "", "work"))
        room.pending.extend([("worker", 0, None, work), ("reader", 0, None, discuss)])
        with patch.object(room, "_interrupt_turns") as stop, patch.object(web.R.detached_jobs, "cancel_jobs") as cancel:
            self.assertEqual(call(grant, {"allow": False}, token=web.RT_TOKEN)[0], 200)
            stop.assert_called_once_with(["worker"], ["worker"], revoked=True)
            cancel.assert_called_once_with(room, ["worker"])
        self.assertEqual(room.pending, [("reader", 0, None, discuss)])
        self.assertEqual(room.state["stopped"], {"worker"})
        web.R.rooms.unload(room.id)

    def test_concurrent_retry_enqueues_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from bridge.members import broker
        self.assertTrue(registry.save_agent({"id": "retry-fixture", "driver": "external", "enabled": True})[0])
        self.addCleanup(registry.remove_agent, "retry-fixture")
        room = web.R.rooms.create("concurrent retry", participants=["retry-fixture"])
        path = f"/api/r/{quote(room.id)}/send"
        def send(_):
            status, body, _ = call(path, {"request_id": "same", "text": "hello", "targets": ["retry-fixture"]}, token=web.RT_TOKEN)
            self.assertEqual(status, 200, body)
            return body_json(body)["id"]
        with (patch.object(broker, "status", return_value={"automatic": True}),
              patch.object(room, "enqueue") as enqueue, ThreadPoolExecutor(max_workers=4) as pool):
            self.assertEqual(list(pool.map(send, range(4))), [0] * 4)
            enqueue.assert_called_once()

    def test_send_retry_deduplicates_per_device_even_after_reloading(self):
        room = web.R.rooms.create("retry", participants=[])
        path = f"/api/r/{quote(room.id)}/send"
        data = {"request_id": "attempt-1", "text": "hello"}
        first = call(path, data, token=web.RT_TOKEN)
        self.assertEqual(first[0], 200)
        original = body_json(first[1])
        self.assertEqual(original, body_json(call(path, data, token=web.RT_TOKEN)[1]))
        self.assertEqual(len(room.messages), 1)
        web.R.rooms.unload(room.id)
        self.assertEqual(original, body_json(call(path, data, token=web.RT_TOKEN)[1]))
        self.assertEqual(call(path, dict(data, text="changed"), token=web.RT_TOKEN)[0], 409)
        self.assertEqual(call(path, dict(data, request_id="attempt-2"), token=web.RT_TOKEN)[0], 200)
        token, _, _ = self.make_device("retry phone")
        self.assertEqual(call(path, data, token=token)[0], 200)
        self.assertEqual(len(web.R.rooms.get(room.id).messages), 3)

    def test_personal_device_dispatch_governance_and_recovery(self):
        legacy_token, legacy, _ = self.make_device()
        room = web.R.rooms.create("Existing room")
        mode = f"/api/r/{quote(room.id)}/mode"
        token, phone = self.make_personal_device()
        self.assertTrue(phone["personal"])
        self.assertEqual(call(mode, {"mode": "work"}, token=legacy_token)[0], 403)
        self.assertEqual(call(mode, {"mode": "work"}, token=token)[0], 200)
        for path in ("/api/invites", "/api/invites/revoke", "/api/guests/remove", "/api/claims/release"):
            self.assertEqual(call(path, {}, token=legacy_token)[0], 403)
        self.assertEqual(call("/api/invites", {"room": room.id}, token=token)[0], 200)
        self.assertEqual(call("/api/projects/new", {"name": "remote", "workdir": DATA}, token=token)[0], 403)
        workspace = f"/api/r/{quote(room.id)}/remote/workspace"
        self.assertFalse(devices.dispatch_work_allowed((phone["id"],), room.workdir()))
        self.assertEqual(call(workspace, {"allow": True}, token=token)[0], 403)
        self.assertEqual(call(workspace, {"allow": True}, token=web.RT_TOKEN)[0], 200)
        self.assertTrue(devices.dispatch_work_allowed((phone["id"],), room.workdir()))
        self.assertEqual(call(workspace, {"allow": False}, token=web.RT_TOKEN)[0], 200)
        self.assertFalse(devices.dispatch_work_allowed((phone["id"],), room.workdir()))
        self.assertEqual(call("/api/devices/config", {"id": phone["id"], "read_only": True}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call("/api/rooms", token=token)[0], 200)
        self.assertEqual(call(f"/api/r/{quote(room.id)}/send", {"text": "read-only"}, token=token)[0], 403)
        self.assertEqual(call("/api/devices/config", {"id": phone["id"], "read_only": False}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call("/api/devices/revoke", {"id": legacy["id"]}, token=token)[0], 200)
        _, body, _ = call("/api/devices/management-keys", {}, token=web.RT_TOKEN)
        keys = body_json(body)
        _, body, _ = call("/api/devices/code", {"personal": True}, token=web.RT_TOKEN)
        old_code = body_json(body)["code"]
        status, body, _ = call("/api/devices/recover", {"key": keys["recovery"]})
        self.assertEqual(status, 200)
        recovered = body_json(body)["token"]
        self.assertEqual(call("/api/rooms", token=token)[0], 403)
        self.assertEqual(call("/api/devices/enroll", {"code": old_code})[0], 401)
        self.assertEqual(call("/api/devices/recover", {"key": keys["recovery"]})[0], 401)
        self.assertEqual(call(mode, {"mode": "work"}, token=recovered)[0], 403)
        self.assertEqual(call("/api/devices/resume", {}, token=recovered)[0], 403)
        self.assertEqual(call("/api/devices/resume", {}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call(mode, {"mode": "work"}, token=recovered)[0], 200)

    def test_execution_device_credential_mounts_only_its_assigned_agents(self):
        for pid in ("mount-a", "mount-b", "mount-other"):
            self.assertTrue(registry.save_agent({"id": pid, "driver": "external", "enabled": True})[0])
            self.addCleanup(registry.remove_agent, pid)
        from bridge import access
        old_key = access.credential("mount-a")
        payload = {"label": "Laptop", "agents": ["mount-a", "mount-b"]}
        status, body, _ = call("/api/devices/workers/create", payload, token=web.RT_TOKEN)
        self.assertEqual(status, 200, body)
        device = body_json(body)
        self.assertIsNone(access.identify(old_key))
        self.assertEqual(call("/api/rooms", token=device["token"])[0], 403)
        prefix = "/api/external/member/"
        headers = {"Authorization": "Bearer " + device["token"]}
        instances = []
        for pid in ("mount-a", "mount-b"):
            status, body, _ = call(prefix + "connect", {"member": pid, "worker": pid, "allow_work": False}, headers=headers)
            self.assertEqual(status, 200, body)
            instance = body_json(body)["execution_instance"]
            self.assertTrue(instance.startswith(device["id"] + "_"))
            instances.append(instance)
        self.assertNotEqual(*instances)
        self.assertEqual(call(prefix + "connect", {"member": "mount-other", "worker": "other"}, headers=headers)[0], 401)
        self.assertEqual(call("/api/devices/workers/revoke", {"id": device["id"]}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call(prefix + "receive", {"member": "mount-a", "worker": "mount-a", "timeout": 0}, headers=headers)[0], 401)
        self.assertIsNone(access.identify(old_key))
        replacement = access.credential("mount-a")
        self.assertEqual(access.identify(replacement), "mount-a")
        self.assertIsNone(access.identify(old_key))

    def test_trusted_phone_can_confirm_over_secure_channel_with_separate_key(self):
        phone, _ = self.make_personal_device()
        _, body, _ = call("/api/devices/management-keys", {}, token=web.RT_TOKEN)
        keys = body_json(body)
        _, body, _ = call("/api/devices/code", {"personal": True}, token=phone)
        issued = body_json(body)
        _, body, _ = call("/api/devices/enroll", {"code": issued["code"]})
        pending = body_json(body)
        approve = {"id": issued["id"], "check": pending["check"]}
        https_proxy = {"X-Forwarded-For": "192.0.2.17", "X-Forwarded-Proto": "https"}
        self.assertEqual(call("/api/devices/approve", approve, token=phone, headers=https_proxy)[0], 403)
        approve["approval_key"] = keys["approval"]
        self.assertEqual(call("/api/devices/approve", approve, token=phone)[0], 403)
        self.assertEqual(call("/api/devices/approve", approve, token=phone, headers=https_proxy)[0], 200)
        self.assertEqual(call("/api/rooms", token=pending["token"])[0], 200)

    def test_configure_device_label_default_dispatch_and_rooms(self):
        token, device, _ = self.make_device("旧手机")
        room_a = web.R.rooms.create("配置甲", participants=[])
        room_b = web.R.rooms.create("配置乙", participants=[])
        status, body, _ = call(
            "/api/devices/config",
            {
                "id": device["id"],
                "label": "主力平板",
                "default_dispatch": True,
                "dispatch_rooms": [room_a.id],
            },
            token=web.RT_TOKEN,
        )
        self.assertEqual(status, 200, body)
        updated = body_json(body)["device"]
        self.assertEqual(updated["label"], "主力平板")
        self.assertTrue(updated["default_dispatch"])
        self.assertEqual(updated["dispatch_rooms"], [room_a.id])

        # 已有会话：甲放行，乙仍拦截，且新创建的会话默认放行
        self.assertEqual(call(f"/api/r/{quote(room_a.id)}/mode", {"mode": "work"}, token=token)[0], 200)
        self.assertEqual(call(f"/api/r/{quote(room_b.id)}/mode", {"mode": "work"}, token=token)[0], 403)
        room_c = web.R.rooms.create("配置丙", participants=[])
        self.assertEqual(call(f"/api/r/{quote(room_c.id)}/mode", {"mode": "work"}, token=token)[0], 200)

        # GET /api/devices 返回更新后的配置与会话清单
        status, list_body, _ = call("/api/devices", token=token)
        self.assertEqual(status, 200)
        listed = body_json(list_body)
        entry = next(row for row in listed["devices"] if row["id"] == device["id"])
        self.assertEqual(entry["label"], "主力平板")
        self.assertTrue(entry["default_dispatch"])
        self.assertCountEqual(entry["dispatch_rooms"], [room_a.id, room_c.id])
        self.assertTrue({r["id"] for r in listed["rooms"]} >= {room_a.id, room_b.id, room_c.id})

        # 远端设备不能自行修改设备配置；主机撤销后清除现有授权，也不再默认注入新会话
        remote_status, remote_body, _ = call(
            "/api/devices/config",
            {"id": device["id"], "default_dispatch": False},
            token=token,
        )
        self.assertEqual(remote_status, 403)
        self.assertIn("运行 AnY 的电脑", body_json(remote_body)["error"])
        bad_status, _, _ = call("/api/devices/config", {"id": device["id"], "label": "   "}, token=web.RT_TOKEN)
        self.assertEqual(bad_status, 400)
        self.assertEqual(call("/api/devices/revoke", {"id": device["id"]}, token=web.RT_TOKEN)[0], 200)
        room_d = web.R.rooms.create("配置丁", participants=[])
        self.assertNotIn(device["id"], room_d.meta.get("dispatch_devices", []))
        self.assertEqual(
            call("/api/devices/config", {"id": device["id"], "label": "已撤销"}, token=web.RT_TOKEN)[0],
            404,
        )

    def test_configure_device_connection_ttl(self):
        _, device, _ = self.make_device("有效期手机")
        # 1) Switch to never expire
        st, body, _ = call("/api/devices/config", {"id": device["id"], "ttl_seconds": None}, token=web.RT_TOKEN)
        self.assertEqual(st, 200, body)
        self.assertIsNone(body_json(body)["device"]["expires_at"])

        # 2) Switch to 7 days
        before = int(time.time())
        st, body, _ = call("/api/devices/config", {"id": device["id"], "ttl_seconds": 604800}, token=web.RT_TOKEN)
        self.assertEqual(st, 200, body)
        exp = body_json(body)["device"]["expires_at"]
        self.assertIsInstance(exp, int)
        self.assertGreaterEqual(exp, before + 604800 - 2)
        self.assertLessEqual(exp, before + 604800 + 10)

        # 3) Updating only label preserves existing expires_at
        st, body, _ = call("/api/devices/config", {"id": device["id"], "label": "有效期手机2"}, token=web.RT_TOKEN)
        self.assertEqual(st, 200, body)
        self.assertEqual(body_json(body)["device"]["expires_at"], exp)

        # 4) Reject invalid TTL values (including bool / arbitrary int)
        for bad in (True, 123, "86400", -1):
            st_bad, _, _ = call("/api/devices/config", {"id": device["id"], "ttl_seconds": bad}, token=web.RT_TOKEN)
            self.assertEqual(st_bad, 400)

    def test_client_initiated_device_login_replace_and_reject(self):
        created_ids = []
        try:
            # 1) Create an existing device named "iPhone"
            old_token, old_dev, _ = self.make_device("iPhone")
            created_ids.append(old_dev["id"])
            self.assertEqual(call("/api/rooms", token=old_token)[0], 200)

            # 2) Client initiates device login request with duplicate name "iPhone"
            st, body, _ = call("/api/devices/request-login", {"label": "iPhone"})
            self.assertEqual(st, 202, body)
            req = body_json(body)
            self.assertEqual(len(req["check"]), 6)
            self.assertTrue(req["token"].startswith("dev_"))

            # Pending restore poll returns 409 waiting
            st, body, _ = call("/api/devices/restore", {"token": req["token"]})
            self.assertEqual(st, 409)
            self.assertEqual(body_json(body).get("status"), "pending")

            # Host lists pending requests: never exposes check code or secret_hash, includes duplicate_device hint
            st, body, _ = call("/api/devices/pending", token=web.RT_TOKEN)
            self.assertEqual(st, 200)
            pending = body_json(body)["requests"]
            row = next(r for r in pending if r["id"] == req["id"])
            self.assertNotIn("check", row)
            self.assertNotIn("secret_hash", row)
            self.assertEqual(row["duplicate_device"]["id"], old_dev["id"])
            self.assertEqual(row["suggested_label"], "iPhone (2)")

            # Wrong 6-digit code fails
            self.assertEqual(
                call("/api/devices/pending/approve", {"id": req["id"], "check": "000000" if req["check"] != "000000" else "999999"}, token=web.RT_TOKEN)[0],
                400,
            )

            # Approve with replace_device_id -> keeps same device ID, rotates token, invalidates old token
            st, body, _ = call(
                "/api/devices/pending/approve",
                {"id": req["id"], "check": req["check"], "replace_device_id": old_dev["id"]},
                token=web.RT_TOKEN,
            )
            self.assertEqual(st, 200, body)
            approved = body_json(body)
            self.assertTrue(approved["replaced"])
            self.assertEqual(approved["device"]["id"], old_dev["id"])

            # Restore now succeeds with Set-Cookie and new token works, while old token is dead
            st, body, headers = call("/api/devices/restore", {"token": req["token"]})
            self.assertEqual(st, 200, body)
            self.assertIn("any_device=" + req["token"], headers.get("Set-Cookie", ""))
            self.assertEqual(call("/api/rooms", token=req["token"])[0], 200)
            self.assertEqual(call("/api/rooms", token=old_token)[0], 403)

            # 3) Second client request with same name approved as new -> auto-numbered "iPhone (2)"
            st, body, _ = call("/api/devices/request-login", {"label": "iPhone"})
            req2 = body_json(body)
            st, body, _ = call("/api/devices/pending/approve", {"check": req2["check"]}, token=web.RT_TOKEN)
            self.assertEqual(st, 200, body)
            dev2 = body_json(body)["device"]
            created_ids.append(dev2["id"])
            self.assertEqual(dev2["label"], "iPhone (2)")

            # 4) Reject flow immediately returns 401 rejected to polling client
            st, body, _ = call("/api/devices/request-login", {"label": "Stranger"})
            req3 = body_json(body)
            self.assertEqual(call("/api/devices/pending/reject", {"id": req3["id"]}, token=web.RT_TOKEN)[0], 200)
            st, body, _ = call("/api/devices/restore", {"token": req3["token"]})
            self.assertEqual(st, 401)
            self.assertEqual(body_json(body).get("status"), "rejected")
        finally:
            for dev_id in created_ids:
                call("/api/devices/revoke", {"id": dev_id}, token=web.RT_TOKEN)

    def test_network_modes_and_unauthenticated_server_info_privacy(self):
        from bridge import network_settings

        # 1) Unauthenticated remote /api/server/info hides LAN/Tailscale URLs and version
        st, body, _ = call("/api/server/info", headers={"Host": "100.64.0.5:8767"})
        self.assertEqual(st, 200)
        remote_info = body_json(body)
        self.assertEqual(remote_info["brand"], "AnY")
        self.assertEqual(remote_info["login_modes"], ["device", "guest"])
        for sensitive in ("lan_url", "tailscale_url", "tailscale_serve_url", "version"):
            self.assertNotIn(sensitive, remote_info)

        # Local owner still sees full info
        st, body, _ = call("/api/server/info")
        self.assertEqual(st, 200)
        local_info = body_json(body)
        self.assertIn("version", local_info)
        self.assertIn("network_mode", local_info)

        # Generic network mode cards avoid vendor-specific Tailscale copy
        st, body, _ = call("/api/settings/network", token=web.RT_TOKEN)
        self.assertEqual(st, 200, body)
        modes_blob = " ".join(
            f"{m.get('label', '')} {m.get('desc', '')}"
            for m in (body_json(body).get("modes") or [])
        )
        self.assertNotIn("Tailscale", modes_blob)
        self.assertIn("私有网络 / 自建部署", modes_blob)

        # 2) Custom domain mode sets preferred_public_base
        st, body, _ = call(
            "/api/settings/network",
            {"mode": "custom_domain", "custom_base_url": "https://any.example.com/"},
            token=web.RT_TOKEN,
        )
        self.assertEqual(st, 200, body)
        self.assertEqual(body_json(body)["network"]["preferred_public_base"], "https://any.example.com")

        # Hostname privacy hint detects default laptop/desktop Tailscale hostnames
        self.assertIsNotNone(network_settings.hostname_privacy_hint("https://laptop-hkj2jigd.tail9cd5c3.ts.net"))
        self.assertIsNone(network_settings.hostname_privacy_hint("https://node-a.tail9cd5c3.ts.net"))
        self.assertIsNone(network_settings.hostname_privacy_hint("https://any.example.com"))

        # 3) Local-only mode blocks remote requests while allowing local host owner
        try:
            st, body, _ = call("/api/settings/network", {"mode": "local_only"}, token=web.RT_TOKEN)
            self.assertEqual(st, 200, body)
            self.assertEqual(call("/", headers={"Host": "100.64.0.5:8767"})[0], 403)
            self.assertEqual(call("/api/devices/request-login", {"label": "Phone"}, headers={"Host": "100.64.0.5:8767"})[0], 403)
            self.assertEqual(call("/api/settings/network", token=web.RT_TOKEN)[0], 200)
        finally:
            call("/api/settings/network", {"mode": "direct"}, token=web.RT_TOKEN)

    def test_quick_rotation_and_cancel_do_not_revoke_other_devices(self):
        def issue():
            status, body, _ = call("/api/devices/code", {"base": "https://host.example", "quick": True},
                                   token=web.RT_TOKEN)
            self.assertEqual(status, 200)
            return body_json(body)

        first = issue()
        self.assertEqual(first["ttl_seconds"], devices.DEVICE_TTL)
        status, body, _ = call("/api/devices/enroll", {"code": first["code"]})
        self.assertEqual(status, 200)
        approved = body_json(body)
        self.assertEqual(approved["device"]["expires_at"] - approved["device"]["created"], devices.DEVICE_TTL)
        second, third = issue(), issue()
        self.assertEqual(call("/api/devices/enroll", {"code": second["code"]})[0], 401)
        self.assertEqual(call("/api/devices/code/cancel", {"id": third["id"]}, token=approved["token"])[0], 403)
        self.assertEqual(call("/api/devices/code/cancel", {"id": third["id"]}, token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call("/api/devices/enroll", {"code": third["code"]})[0], 401)
        self.assertEqual(call("/api/rooms", token=approved["token"])[0], 200)

    def test_pending_pairs_are_scoped_to_id_and_redacted(self):
        def pair(name):
            code = body_json(call("/api/devices/code", {"personal": True, "label": name}, token=web.RT_TOKEN)[1])
            pending = body_json(call("/api/devices/enroll", {"code": code["code"]})[1])
            return code["id"], pending

        a, first = pair("tablet-A")
        b, second = pair("tablet-B")
        rows = body_json(call("/api/devices/pending", token=web.RT_TOKEN)[1])["requests"]
        self.assertEqual({r["id"] for r in rows if r["kind"] == "pair" and r["id"] in (a, b)}, {a, b})
        for row in rows:
            self.assertFalse({"check", "secret_hash", "token"} & row.keys())
        self.assertEqual(call("/api/devices/pending/reject", {"id": a}, token=web.RT_TOKEN)[0], 200)
        self.assertNotEqual(call("/api/devices/restore", {"token": first["token"]})[0], 200)
        self.assertEqual(call("/api/devices/pending/approve", {"id": b, "check": second["check"]},
                              token=web.RT_TOKEN)[0], 200)
        self.assertEqual(call("/api/devices/restore", {"token": second["token"]})[0], 200)

    def test_local_only_cold_start_can_activate_and_close_a_listener(self):
        from bridge import network_settings
        listeners = web.RemoteListeners(srv)
        original = network_settings.load()
        self.addCleanup(network_settings.save, mode=original["mode"], custom_base_url=original["custom_base_url"])
        self.addCleanup(listeners.close)
        with patch.object(srv, "remote_listeners", listeners, create=True), \
                patch.object(common, "lan_ipv4", return_value="127.0.0.1"), \
                patch.dict(os.environ, {"ROUNDTABLE_LAN_PORT": "0"}), \
                patch.object(web.tls, "explicit_cert_pair", return_value=None), \
                patch.object(web, "start_tailscale_listener", return_value=(None, None)), \
                patch.object(web.tls, "tailscale_https_status", return_value={}):
            network_settings.save(mode="local_only")
            listeners.refresh()
            self.assertIsNone(srv.lan_url)
            self.assertEqual(call("/api/devices/code", {"quick": True, "base": "https://host.example"},
                                  token=web.RT_TOKEN)[0], 409)
            response = call("/api/settings/network", {"mode": "direct"}, token=web.RT_TOKEN)
            url = body_json(response[1])["network"]["lan_url"]
            with urllib.request.urlopen(url + "/api/server/info", timeout=3) as result:
                self.assertEqual(result.status, 200)
            call("/api/settings/network", {"mode": "local_only"}, token=web.RT_TOKEN)
            self.assertIsNone(srv.lan_url)
            self.assertFalse(listeners.extras)

    def test_quick_qr_direct_enroll_deduplicates_client_id_and_persists_cookie(self):
        # Local host issues a quick Antigravity-style QR code (no 6-digit round trip)
        st, body, _ = call(
            "/api/devices/code",
            {"label": "手机设备", "base": "https://host.example.ts.net", "personal": True, "quick": True, "ttl_seconds": 7776000},
            token=web.RT_TOKEN,
        )
        self.assertEqual(st, 200, body)
        issued = body_json(body)
        self.assertTrue(issued["quick"])
        self.assertIn("/enroll#code=", issued["url"])
        self.assertIn("&quick=1", issued["url"])

        # Scanning enrolls immediately as a personal device with Max-Age + Expires cookie
        st, body, hdrs = call(
            "/api/devices/enroll",
            {"code": issued["code"], "label": "iPhone · Safari", "client_id": "dc_same_iphone_1"},
            headers={"Host": "100.64.0.5:8767"},
        )
        self.assertEqual(st, 200, body)
        first = body_json(body)
        self.assertTrue(first["device"]["personal"])
        self.assertTrue(first["device"]["default_dispatch"])
        cookie_hdr = hdrs.get("Set-Cookie") or ""
        self.assertIn("any_device=" + first["token"], cookie_hdr)
        self.assertIn("Max-Age=", cookie_hdr)
        self.assertIn("Expires=", cookie_hdr)

        # GET / refreshes Set-Cookie so mobile WebKit keeps the device signed in
        st, page, hdrs = call(
            "/",
            headers={"Host": "100.64.0.5:8767", "Cookie": "any_device=" + first["token"]},
        )
        self.assertEqual(st, 200)
        self.assertIn(first["token"].encode(), page)
        self.assertIn("any_device=" + first["token"], hdrs.get("Set-Cookie") or "")

        # Re-scanning a fresh quick QR from the same browser (same client_id) updates in place instead of creating a duplicate
        st, body, _ = call(
            "/api/devices/code",
            {"label": "手机设备", "base": "https://host.example.ts.net", "personal": True, "quick": True},
            token=web.RT_TOKEN,
        )
        self.assertEqual(st, 200, body)
        issued2 = body_json(body)
        st, body, _ = call(
            "/api/devices/enroll",
            {"code": issued2["code"], "label": "iPhone · Safari", "client_id": "dc_same_iphone_1"},
            headers={"Host": "100.64.0.5:8767"},
        )
        self.assertEqual(st, 200, body)
        second = body_json(body)
        self.assertEqual(second["device"]["id"], first["device"]["id"])

        # Top-level POST /auth/restore sets cookie and redirects safely (rejecting open redirect)
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        req = urllib.request.Request(
            BASE + "/auth/restore",
            data=("token=" + second["token"] + "&next=//evil.example").encode("utf-8"),
            headers={"Host": "100.64.0.5:8767", "Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/")
        self.assertIn("any_device=" + second["token"], ctx.exception.headers.get("Set-Cookie") or "")

    def test_restore_returns_503_not_401_when_cloud_sync_is_temporarily_offline(self):
        from bridge import cloud_host

        token, _, _ = self.make_device("iPhone")
        with patch.object(devices, "cloud_host_current", return_value=False), \
             patch.object(cloud_host, "ensure_current", return_value=False):
            st, body, _ = call(
                "/api/devices/restore",
                {"token": token},
                headers={"Host": "100.64.0.5:8767"},
            )
            self.assertEqual(st, 503, body)
            self.assertEqual(body_json(body).get("status"), "cloud_sync_pending")

            # Truly invalid tokens still return 401
            st_bad, body_bad, _ = call(
                "/api/devices/restore",
                {"token": "dev_does_not_exist"},
                headers={"Host": "100.64.0.5:8767"},
            )
            self.assertEqual(st_bad, 401, body_bad)
            self.assertEqual(body_json(body_bad).get("status"), "invalid")

    def test_https_host_cookie_hardening_and_sslip_tossing_defense(self):
        # Issue enrollment code as local owner
        st, body, _ = call("/api/devices/code", {"label": "Relay Phone"}, token=web.RT_TOKEN)
        self.assertEqual(st, 200, body)
        code = body_json(body)["code"]

        # Enroll over HTTPS relay host (.sslip.io) -> must emit __Host-any_device with Secure & Path=/ & no Domain
        relay_host = "a7k9m2p4x8q1.35-236-170-212.sslip.io"
        https_headers = {
            "Host": relay_host,
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": relay_host,
            "X-Forwarded-For": "203.0.113.5",
        }
        st, body, hdrs = call("/api/devices/enroll", {"code": code, "label": "Relay Phone"}, headers=https_headers)
        self.assertEqual(st, 200, body)
        token = body_json(body)["token"]
        set_cookie = hdrs.get("Set-Cookie") or hdrs.get("set-cookie") or ""
        self.assertTrue(set_cookie.startswith("__Host-any_device=" + token), set_cookie)
        self.assertIn("Secure", set_cookie)
        self.assertIn("Path=/", set_cookie)
        self.assertNotIn("Domain=", set_cookie)

        # On .sslip.io HTTPS host, plain any_device cookie alone MUST be rejected (cookie-tossing defense)
        html_tossed = page(headers={**https_headers, "Cookie": f"any_device={token}"})
        self.assertEqual(injected_token(html_tossed), "")

        # Trailing-dot shared suffix or Host/X-Forwarded-Host mismatch must also reject bare any_device
        html_dot = page(headers={
            "Host": relay_host + ".",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "custom.example.com",
            "X-Forwarded-For": "203.0.113.5",
            "Cookie": f"any_device={token}",
        })
        self.assertEqual(injected_token(html_dot), "")

        # Tossed attacker any_device alongside valid __Host-any_device MUST authenticate with __Host-any_device
        html_ok = page(headers={**https_headers, "Cookie": f"any_device=attacker; __Host-any_device={token}"})
        self.assertEqual(injected_token(html_ok), token)

        # Duplicate cookie names MUST keep first occurrence (RFC 6265 host-specific precedence)
        html_dup = page(headers={**https_headers, "Cookie": f"__Host-any_device={token}; __Host-any_device=attacker"})
        self.assertEqual(injected_token(html_dup), token)

        # On non-shared HTTPS host (e.g. Tailscale Serve / custom domain), legacy any_device still works
        ts_headers = {
            "Host": "mybox.tail123.ts.net",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "mybox.tail123.ts.net",
            "X-Forwarded-For": "100.64.0.9",
        }
        html_ts = page(headers={**ts_headers, "Cookie": f"any_device={token}"})
        self.assertEqual(injected_token(html_ts), token)

        # Plain HTTP LAN preserves any_device without __Host- or Secure
        st_c2, body_c2, _ = call("/api/devices/code", {"label": "LAN Phone"}, token=web.RT_TOKEN)
        self.assertEqual(st_c2, 200, body_c2)
        st_lan, body_lan, hdrs_lan = call(
            "/api/devices/enroll",
            {"code": body_json(body_c2)["code"], "label": "LAN Phone"},
            headers={"Host": "192.168.1.10:8766"},
        )
        self.assertEqual(st_lan, 200, body_lan)
        lan_cookie = hdrs_lan.get("Set-Cookie") or hdrs_lan.get("set-cookie") or ""
        self.assertTrue(lan_cookie.startswith("any_device="), lan_cookie)
        self.assertNotIn("__Host-", lan_cookie)
        self.assertNotIn("Secure", lan_cookie)


if __name__ == "__main__":
    unittest.main()
