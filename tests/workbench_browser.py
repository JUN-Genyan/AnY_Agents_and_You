"""Real workbench in Chromium, isolated backend, no external models.

Run separately with Python Playwright and Chromium installed:
    python tests/workbench_browser.py
Set ANY_CLOUD_TEST_CHROME for a system browser. Optional ANY_UI_EVIDENCE
selects an untracked directory for screenshots made with the fixtures below.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import quote, unquote, urlsplit
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Workbench(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.home / "data"
        self.data.mkdir()
        (self.data / "network_settings.json").write_text('{"mode":"local_only","mode_explicit":true}')
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for name in ("claude", "codex", "gemini"):
            command = self.bin / (name + ".cmd" if os.name == "nt" else name)
            command.write_text("@exit /b 1\n" if os.name == "nt" else "#!/bin/sh\nexit 1\n")
            command.chmod(0o755)
        port = free_port()
        self.base = f"http://127.0.0.1:{port}"
        self.env = dict(
            os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
            ROUNDTABLE_PORT=str(port), ROUNDTABLE_NATIVE_LAUNCH="1", ROUNDTABLE_NO_BROWSER="1",
            ROUNDTABLE_LOG_DIR=str(self.data), ROUNDTABLE_DEFAULT_DIR=str(self.home),
            ROUNDTABLE_LAN_PORT="0", ROUNDTABLE_TAILSCALE_PORT="0", ANY_LANG="zh-CN",
            GIT_CEILING_DIRECTORIES=str(self.home.parent),
            ANY_TEST_CLOUD_URL=f"http://127.0.0.1:{free_port()}",
        )
        self.addCleanup(self.stop_core)
        self.start_core()
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(executable_path=os.environ.get("ANY_CLOUD_TEST_CHROME") or shutil.which("chromium"))
        self.addCleanup(browser.close)
        self.page = p = browser.new_page(locale="zh-CN", viewport={"width": 1366, "height": 768})
        self.errors = []
        p.on("pageerror", lambda e: self.errors.append(str(e)))
        p.set_default_timeout(10000)
        p.goto(self.base, wait_until="domcontentloaded")
        p.wait_for_function("() => window.roomNavigation && window.anyWorkspaceDir && !window.RID")
        p.wait_for_function("() => document.body.classList.contains('no-room')")

    def tearDown(self):
        self.assertFalse(self.errors)

    def start_core(self):
        with (self.home / "core.log").open("ab") as log:
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "bridge"], cwd=ROOT, env=self.env, stdout=log, stderr=log,
                stdin=subprocess.DEVNULL,
            )
        for _ in range(200):
            if self.proc.poll() is not None:
                break
            try:
                with urlopen(self.base, timeout=1) as response:
                    if response.status == 200:
                        return
            except OSError:
                time.sleep(.05)
        self.fail("Isolated core did not start")

    def stop_core(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM if os.name == "nt" else signal.SIGINT)
            try:
                self.proc.wait(8)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(5)

    def post(self, path, **body):
        ok, result = self.page.evaluate("([path,body]) => post(path,body)", [path, body])
        self.assertTrue(ok, result.get("error"))
        return result

    def shot(self, name):
        directory = os.getenv("ANY_UI_EVIDENCE")
        if directory:
            target = Path(directory) / (name + ".png")
            target.parent.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=target, animations="disabled")

    def local(self, rid):
        self.page.wait_for_function("id => RID===id && roomNavigation.localReady(id)", arg=rid)

    def test_creation_recovery(self):
        p = self.page
        p.evaluate("""() => {
          window.createCalls=[];
          window.lookups=[];
          window.strategy='delayed';
          const original=window.fetch;
          window.fetch=async(url, options)=>{
            if(url==='/api/rooms/new/status') {
              lookups.push(JSON.parse(options.body).request_id);
              if(window.checkingOnce){
                window.checkingOnce=false;
                return new Response(JSON.stringify({state:'checking'}),{headers:{'Content-Type':'application/json'}});
              }
            }
            if(url!=='/api/rooms/new') return original(url,options);
            const kind=window.strategy;
            createCalls.push(JSON.parse(options.body));
            if(kind==='offline') throw new TypeError('interrupted');
            const response=await original(url,options);
            if(!response.ok)return response;
            if(kind==='lost')throw new TypeError('response lost');
            if(kind==='delayed'){
              window.persisted=(await response.clone().json()).id;
              await new Promise(resolve=>{window.deliver=resolve;});
            }
            return response;
          };
        }""")
        p.click("#rNew")
        p.fill("#nTitle", "双成员讨论")
        p.fill("#nAnn", "等待主机保存")
        p.select_option("#nMode", "discuss")
        for agent in ("claude", "codex"):
            p.check(f'[data-member="{agent}"] [data-member-check]')
        p.evaluate("() => { const button=document.getElementById('nOk'); button.click(); button.click(); }")
        p.wait_for_function("()=>!!window.persisted")
        self.assertTrue(p.is_disabled("#nOk"))
        self.assertEqual(p.evaluate("createCalls.length"), 1)
        p.wait_for_function("()=>RID===window.persisted && roomNavigation.localReady(RID)", timeout=10000)
        self.assertEqual(p.evaluate("lookups[0]"), p.evaluate("createCalls[0].request_id"))
        self.assertEqual(p.evaluate("S.mode"), "discuss")
        self.assertCountEqual(p.evaluate("S.participants"), ["claude", "codex"])
        self.assertEqual(p.evaluate("S.announcement"), "等待主机保存")
        p.evaluate("() => {deliver();window.persisted=null}")
        p.fill("#ta", "尚未发送的草稿")
        p.click("#rNew")
        p.fill("#nTitle", "停止等待再试")
        p.select_option("#nMode", "work")
        p.click("#nOk")
        p.wait_for_function("()=>!!window.persisted")
        p.click("#nCancel")
        self.assertIn("后台", p.inner_text("#nStatus"))
        self.assertEqual(p.input_value("#nTitle"), "停止等待再试")
        p.evaluate("window.checkingOnce=true")
        p.click("#nOk")
        p.wait_for_function("()=>RID===window.persisted && roomNavigation.localReady(RID)")
        self.assertEqual(p.evaluate("S.mode"), "work")
        self.assertEqual(p.evaluate("createCalls.length"), 2)
        p.evaluate("() => {deliver();window.strategy='lost'}")
        p.click("#rNew")
        p.fill("#nTitle", "已落盘但响应丢失")
        p.click("#nOk")
        p.wait_for_function("()=>S?.title==='已落盘但响应丢失' && roomNavigation.localReady(RID)")
        self.assertEqual(p.evaluate("createCalls.length"), 3)
        p.evaluate("window.strategy='offline'")
        p.click("#rNew")
        p.fill("#nTitle", "网络中断")
        p.fill("#nAnn", "目标与成员未丢失")
        p.check('[data-member="codex"] [data-member-check]')
        p.click("#nOk")
        p.wait_for_selector("#nCheck")
        self.assertEqual(p.input_value("#nTitle"), "网络中断")
        p.click("#nCancel")
        p.click("#rNew")
        self.assertEqual(p.input_value("#nAnn"), "目标与成员未丢失")
        self.assertTrue(p.is_checked('[data-member="codex"] [data-member-check]'))
        p.evaluate("window.strategy='pass'")
        p.click("#nOk")
        p.wait_for_function("()=>S?.title==='网络中断' && roomNavigation.localReady(RID)")
        self.assertEqual(p.evaluate("createCalls[4].request_id"), p.evaluate("createCalls[3].request_id"))
        self.assertEqual(p.evaluate("S.participants"), ["codex"])
        p.click("#rNew")
        p.fill("#nTitle", "配置有误")
        p.fill("#nWorkdir", str(self.home / "missing"))
        p.click("#nOk")
        p.wait_for_function("()=>!document.getElementById('nOk').disabled")
        self.assertEqual(p.input_value("#nTitle"), "配置有误")
        self.assertIn("不存在", p.inner_text("#nStatus"))
        p.click("#nCancel")
        listing = p.evaluate("pollRooms()")
        self.assertCountEqual([row["title"] for row in listing["rooms"]], ["双成员讨论", "停止等待再试", "已落盘但响应丢失", "网络中断"])
        p.fill("#navSearch", "双成员")
        p.locator("#roomList a", has_text="双成员讨论").click()
        p.wait_for_function("()=>S?.title==='双成员讨论' && roomNavigation.localReady(RID)")
        self.assertEqual(p.input_value("#ta"), "尚未发送的草稿")

    def test_english_local_creation(self):
        p = self.page
        p.evaluate("async () => (await import('/static/app/theme-i18n.js')).applyLang('en')")
        p.evaluate("""() => {
          const original=window.fetch;
          window.fetch=async(url, options)=>{
            if(url==='/api/rooms/new/status'){
              const result=await original(url,options);
              await new Promise(resolve=>setTimeout(resolve,1200));
              return result;
            }
            if(url!=='/api/rooms/new' || window.releaseCreation) return original(url,options);
            const response=await original(url,options);
            await new Promise(resolve=>{window.releaseCreation=resolve;});
            return response;
          };
        }""")
        p.click("#rNew")
        p.click("#nOk")
        p.wait_for_function("()=>document.getElementById('nStatus')?.textContent==='Saving session…'")
        p.wait_for_function("()=>S?.title==='Untitled session' && roomNavigation.localReady(RID)", timeout=10000)
        p.evaluate("window.releaseCreation()")
        p.click("#rNew")
        p.fill("#nWorkdir", str(self.home / "missing"))
        p.click("#nOk")
        p.wait_for_function("()=>document.getElementById('nStatus')?.textContent.startsWith('Working folder does not exist:')")


    def test_remote_creation_recovery(self):
        p = self.page
        host = dict(host_id="other", label="测试主机", status="online", sharing_mode="view_post",
                    scope=dict(allow_create=True), projects=[dict(id="p1", name="远程项目")], rooms=[])
        directory = dict(signed_in=True, account_scope="userA", hosts=[host])
        p.route("**/api/workspace/directory*", lambda route: route.fulfill(json=directory))
        calls = []

        def create(route):
            body = route.request.post_data_json
            calls.append(body)
            if body.get("lookup_only"):
                route.fulfill(json=dict(state="created", room_id="new"))
                return
            host["rooms"].append(dict(id="new", project="p1", title=body["title"]))
            route.abort()

        p.route("**/api/workspace/remote/other/rooms/new", create)
        p.route("**/api/workspace/remote/other/rooms/new/messages*", lambda r: r.fulfill(json=dict(
            room_id="new", title="远程新建", host_id="other", account_scope="userA", messages=[], next=0,
            mode="discuss", scope=dict(can_post=True, sharing_mode="view_post"))))
        p.evaluate("() => anyWorkspaceDir.refresh()")
        p.click('[data-host-toggle="other"]')
        p.click('[data-remote-create="other"]')
        p.fill("#nTitle", "远程新建")
        p.select_option("#nProject", "p1")
        p.click("#nOk")
        p.wait_for_function("()=>anyWorkspaceDir.isRemoteActive() && roomNavigation.current.ready")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["request_id"], calls[1]["request_id"])
        self.assertEqual(calls[0]["project_id"], "p1")
        self.assertEqual(calls[0]["account_scope"], "userA")
        self.assertTrue(calls[1]["lookup_only"])
        self.assertEqual(p.inner_text("#title"), "远程新建")
        self.assertEqual(p.evaluate("pollRooms().then(x=>x.rooms.length)"), 0)
        host["scope"]["allow_create"] = False
        p.evaluate("() => anyWorkspaceDir.refresh()")
        self.assertFalse(p.locator('[data-remote-create="other"]').count())

    def test_core_restart(self):
        """Restart a real core, pin a live tab to its data, never replay a send."""
        import json
        import re
        from urllib.request import Request
        p = self.page
        rid = self.post("/api/rooms/new", title="恢复检查", mode="discuss", participants=[])["id"]
        path = "/api/r/" + quote(rid, safe="")
        self.post(path + "/send", text="已有记录\n" + "\n".join(f"历史消息第 {i} 行" for i in range(40)))
        p.evaluate("id => switchRoom(id)", rid)
        self.local(rid)
        p.fill("#ta", "不可自动发送")
        p.evaluate("""() => {
          window.samePage='yes';
          window.beforeKey=document.querySelector('meta[name=rt-token]').content;
          window.sentAfterRestart=0;
          const f=window.fetch;
          window.fetch=(url,options)=>{
            if(String(url).endsWith('/send'))sentAfterRestart++;
            return f(url,options);
          };
          document.querySelector('#feed').scrollTop=75;
        }""")
        pos = p.evaluate("feed.scrollTop")
        self.assertGreater(pos, 0)
        p.route("**/api/workspace/directory*", lambda r: r.fulfill(status=503, json={"error": "cloud busy"}))
        p.route("**/api/settings/network", lambda r: r.fulfill(status=504, json={"error": "test"}))
        p.evaluate("() => anyWorkspaceDir.refresh()")
        p.evaluate("() => openAppSettings('network')")
        p.wait_for_selector("#appSettingsModal")
        p.evaluate("() => Promise.all([poll(), pollRooms()])")
        self.assertFalse(p.is_visible("#connBanner"))
        self.assertTrue(p.is_enabled("#send"))
        p.click("#settingsCloseBtn")
        self.stop_core()
        p.wait_for_selector("#connBanner", timeout=20000)
        self.assertTrue(p.is_disabled("#send"))
        self.assertIn("已有记录", p.inner_text("#feed"))
        self.assertEqual(p.input_value("#ta"), "不可自动发送")
        self.shot("core-interrupted")
        p.click("#connDiag")
        self.assertRegex(p.inner_text("#anyDialog"), r"C50[14]")
        self.assertNotIn(self.base, p.inner_text("#anyDialog"))
        p.keyboard.press("Escape")
        p.focus("#ta")
        p.keyboard.press("Enter")
        self.assertEqual(p.evaluate("sentAfterRestart"), 0)
        # An independent owner action arrives before the old tab can rejoin.
        self.start_core()
        with urlopen(self.base, timeout=2) as response:
            key = re.search(r'name="rt-token" content="([^"]+)"', response.read().decode()).group(1)
        request = Request(self.base + path + "/send", data=json.dumps({"text": "补读离线期间消息"}).encode(),
                          headers={"Content-Type": "application/json", "X-RT-Token": key})
        with urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)
        if p.is_visible("#connRetry"):
            p.click("#connRetry")
        else:
            p.evaluate("()=>window.dispatchEvent(new Event('online'))")
        p.wait_for_selector("#connBanner", state="hidden", timeout=20000)
        self.local(rid)
        p.wait_for_function("()=>feed.innerText.includes('补读离线期间消息')")
        p.evaluate("() => Promise.all([poll(),pollRooms(),loadState()])")
        self.assertTrue(p.evaluate("samePage==='yes' && beforeKey!==document.querySelector('meta[name=rt-token]').content"))
        self.assertEqual(p.evaluate("sentAfterRestart"), 0)
        self.assertEqual(p.inner_text("#feed").count("补读离线期间消息"), 1)
        self.assertEqual(p.input_value("#ta"), "不可自动发送")
        self.assertAlmostEqual(p.evaluate("feed.scrollTop"), pos, delta=4)
        p.click("#send")
        p.wait_for_function("()=>feed.innerText.includes('不可自动发送')")
        self.assertEqual(p.evaluate("sentAfterRestart"), 1)
        self.assertEqual(p.inner_text("#feed").count("不可自动发送"), 1)
        self.shot("core-recovered")
        # The same origin serving a different data directory is not a valid renewal.
        p.fill("#ta", "只属于原工作台")
        self.stop_core()
        other = self.home / "other"
        other.mkdir()
        (other / "network_settings.json").write_text('{"mode":"local_only","mode_explicit":true}')
        self.env["ROUNDTABLE_LOG_DIR"] = str(other)
        self.start_core()
        p.evaluate("() => coreLink.verify(true)")
        p.wait_for_function("()=>coreLink.reason==='changed'", timeout=18000)
        self.assertTrue(p.is_disabled("#send"))
        self.assertEqual(p.input_value("#ta"), "只属于原工作台")
        self.assertEqual(p.evaluate("sentAfterRestart"), 1)

    def test_device_tree(self):
        p = self.page
        directory = dict(signed_in=True, account_scope="test", hosts=[])
        requests = []

        def catalog(route):
            requests.append(urlsplit(route.request.url).query)
            hosts = [dict(h, deferred=False, rooms=[dict(id="same", title="远程笔记")])
                     if "host="+h["host_id"] in requests[-1] else h for h in directory["hosts"]]
            route.fulfill(json=dict(directory, hosts=hosts))

        p.route("**/api/workspace/directory*", catalog)
        p.evaluate("() => anyWorkspaceDir.refresh()")
        self.assertTrue(p.is_hidden("#remoteHostsSection"))
        self.shot("empty")
        for n in [1, 2, 5, 20]:
            offline = n == 2
            directory["hosts"] = [dict(host_id=f"d{i}", label="工作室电脑" if offline else f"工作室电脑 {i+1}",
                                       status="offline" if offline else "online", deferred=not offline,
                                       sharing_mode="view_post") for i in range(n)]
            p.evaluate("() => anyWorkspaceDir.refresh()")
            self.assertEqual(p.locator("[data-host-toggle]").count(), n)
            self.assertNotIn("host=", requests[-1])
            if offline:
                self.assertEqual(len(set(p.locator("[data-host-toggle] strong").all_text_contents())), 2)
                self.assertLess(p.locator("#remoteHostsSection").bounding_box()["height"], 155)
                self.shot("two-offline")
                p.click('[data-host-toggle="d0"]')
                p.wait_for_selector("[data-host-retry]")
                p.click('[data-host-toggle="d0"]')
            elif n == 5:
                self.shot("many-online")
        p.click('[data-host-toggle="d0"]')
        p.wait_for_selector('[data-remote-room="same"]')
        self.assertIn("host=d0", requests[-1])
        p.click('[data-host-menu="d0"]')
        p.fill("#remoteAlias", "专用电脑")
        p.click("#aliasSave")
        p.fill("#navSearch", "专用电脑")
        self.assertEqual(p.locator("[data-host-toggle]").count(), 1)
        p.click("#navContactsButton")
        self.assertIn("联系人", p.get_attribute("#navSearch", "placeholder"))
        self.assertEqual(p.input_value("#navSearch"), "")
        self.shot("contacts")
        p.click("#contactsAdd")
        p.click("#addLocal")
        p.wait_for_selector("#addLocal", state="detached")
        p.keyboard.press("Escape")
        p.click("#navSessionsButton")
        self.assertEqual(p.input_value("#navSearch"), "专用电脑")
        p.fill("#navSearch", "")
        p.click('[data-host-menu="d0"]')
        p.click("#remoteManage")
        p.wait_for_selector("#addDevice")
        self.assertTrue(p.is_hidden("#personalQuickQrRefresh"))
        self.shot("device-management")
        p.click("#addDevice")
        p.locator("#personalQuickQrMount", has_text="仅允许本机访问").wait_for()
        self.assertEqual(p.locator("#personalQuickQrRefresh").count(), 0)
        p.route("**/api/settings/network", lambda r: r.fulfill(json=dict(mode="private",lan_url="http://test.invalid")))
        p.keyboard.press("Escape")
        p.click('[data-host-menu="d0"]')
        p.click("#remoteManage")
        p.click("#addDevice")
        p.wait_for_selector("#personalQuickQrRefresh")
        p.keyboard.press("Escape")
        projects = [dict(id=f"p{i}", name=f"设计项目 {i+1}") for i in range(30)]
        rooms = [dict(id=f"r{i}", title=f"方案评审 {i+1}", project=f"p{i%30}", count=1) for i in range(100)]
        p.route("**/api/rooms", lambda r: r.fulfill(json=dict(rooms=rooms, projects=projects)))
        p.evaluate("() => pollRooms()")
        p.fill("#navSearch", "方案评审")
        self.assertEqual(p.locator("#roomList a[data-id]").count(), 100)
        self.assertEqual(p.locator("[data-project-drop]").count(), 30)
        self.assertEqual(p.evaluate("""()=>[...document.querySelectorAll('#rooms *')]
            .filter(e=>e.clientHeight>0 && e.scrollHeight>e.clientHeight+1 && /auto|scroll/.test(getComputedStyle(e).overflowY))
            .map(e=>e.id)"""), ["navSessions"])
        p.locator("#navSessions").evaluate("e=>{e.scrollTop=260}")
        p.evaluate("() => anyWorkspaceDir.refresh()")
        self.assertEqual(p.locator("#navSessions").evaluate("e=>e.scrollTop"), 260)
        self.shot("many-projects")

    def test_two_live_hosts(self):
        from test_workspace_directory import WorkspaceDirectoryBatch1BTests
        dual = WorkspaceDirectoryBatch1BTests()
        dual.setUp()
        self.addCleanup(dual.tearDown)
        a, b = dual.host_a, dual.host_b

        def api(path, **data):
            code, _, result = a.api(path, data)
            self.assertEqual(code, 200, path)
            return result

        project = api("/api/projects/new", name="设计工作室", workdir=str(self.home))
        pid = project.get("project", project)["id"]
        rid = api("/api/rooms/new", title="设计评审", project=pid, participants=[])["id"]
        private = api("/api/rooms/new", title="内部记录", project=pid, participants=[])["id"]
        api(f"/api/workspace/rooms/{quote(private, safe='')}/private", private=True)
        send = "/api/r/"+quote(rid, safe="")+"/send"
        upload = self.page.request.post(
            a.base+send.removesuffix("send")+"upload?name="+quote("笔记 甲.txt"),
            headers={"X-RT-Token": a.owner_token, "Content-Type": "text/plain"}, data=b"host-private")
        self.assertEqual(upload.status, 200)
        api(send, text="来自台式机的记录", attachments=[upload.json()])
        api("/api/workspace/policy", sharing_mode="view_post", allow_ai=False)
        host = dual._register_host_a_in_cloud("view_post")
        p = self.page
        p.goto(b.base, wait_until="domcontentloaded")
        p.click(f'[data-host-toggle="{host}"]')
        p.click("[data-trust-host]")
        with p.expect_response("**/api/workspace/trust/send"):
            p.click("#wsTrustSend")
        p.fill("#wsTrustCode", dual.cloud.otp_codes[dual.inst_b])
        p.click("#wsTrustVerify")
        p.locator("[data-remote-room]", has_text="设计评审").click()
        self.assertNotIn("内部记录", p.inner_text("#remoteRoomList"))
        p.locator("#feed", has_text="来自台式机的记录").wait_for()
        card = p.locator("#feed .remote-attachment",has_text="笔记 甲.txt")
        card.wait_for()
        self.assertIn("该文件位于另一台设备，当前没有访问权限。",card.inner_text())
        self.assertEqual(card.locator("a,button").count(),0)
        self.assertNotIn(upload.json()["url"],p.inner_html("#feed"))
        p.fill("#ta", "笔记本的建议")
        p.click("#send")
        p.locator("#feed", has_text="笔记本的建议").wait_for()
        api(send, text="已收到建议")
        p.locator("#feed", has_text="已收到建议").wait_for()
        self.shot("remote-session")
        p.reload(wait_until="domcontentloaded")
        p.locator("#feed", has_text="已收到建议").wait_for()
        a.proc.terminate()
        a.proc.wait(8)
        a._log_fh.close()
        p.wait_for_selector("#roomRetry", timeout=20000)
        self.assertTrue(p.is_disabled("#send"))
        a.start()
        api(send, text="恢复连接")
        p.click("#roomRetry")
        p.locator("#feed", has_text="恢复连接").wait_for()
        self.assertEqual(p.inner_text("#feed").count("笔记本的建议"), 1)
        api("/api/workspace/policy", sharing_mode="view_only")
        dual._register_host_a_in_cloud("view_only")
        # Narrowing the policy invalidates the old device lease. Re-enter with a fresh one.
        p.wait_for_selector("#roomRetry")
        self.assertTrue(p.is_disabled("#send"))
        self.assertEqual(p.inner_text("#feed"), "")
        p.click("#roomRetry")
        p.locator("#feed", has_text="恢复连接").wait_for()
        p.wait_for_function("()=>document.querySelector('#send').disabled && roomNavigation.current.ready")
        api("/api/workspace/policy", sharing_mode="local_only")
        dual._register_host_a_in_cloud("local_only")
        p.wait_for_selector("#roomRetry")
        self.assertEqual(p.inner_text("#feed"), "")
        remote = f"/api/workspace/remote/{quote(host, safe='')}/rooms/{quote(rid, safe='')}"
        self.assertEqual(b.api(remote+"/messages")[0], 403)
        self.assertEqual(b.api(remote+"/send", dict(text="无权发送", request_id="blocked"))[0], 403)
        self.assertEqual(b.api("/api/rooms")[2]["rooms"], [])


    def test_layout(self):
        p = self.page
        project = self.post("/api/projects/new", name="工作室设计项目", workdir=str(self.home))
        rid = self.post("/api/rooms/new", title="产品讨论与改进计划", project=project.get("project", project)["id"],
                        participants=["claude", "codex"], mode="discuss")["id"]
        p.evaluate("id=>switchRoom(id)", rid)
        self.local(rid)
        p.click("#sideToggleBtn")
        p.wait_for_selector(".side-agent-card")
        self.assertEqual(p.locator(".side-agent-card").count(), 2)
        self.assertEqual(p.locator("[data-open-ai]").count(), 2)
        p.click("#sideMore summary")
        self.shot("member-detail")
        p.click("#sideX")
        self.post("/api/r/" + quote(rid, safe="") + "/send", text="讨论记录\n\n|项目|结论|\n|--|--|\n|布局|确认|\n\n" + chr(96)*3 + "\n" + "example/"*32 + "\n" + chr(96)*3, targets=[])
        p.locator("#feed", has_text="讨论记录").wait_for()
        p.wait_for_function("()=>!document.body.classList.contains('chat-empty')")
        for w,h in [(320,640),(360,800),(390,844),(430,932),(768,1024),(1024,768),(1280,720),(1366,768),
                    (1440,900),(1920,1080),(844,390),(1093,614),(911,512)]:
            p.set_viewport_size(dict(width=w,height=h))
            p.wait_for_timeout(280)
            self.assertEqual(p.input_value("#ta"), "" if w==320 else "仅保存在讨论草稿")
            p.fill("#ta", "")
            p.locator("#ta").blur()
            p.wait_for_timeout(150)
            metrics = p.evaluate("""()=>Object.fromEntries(['#title','#feed','#ta','footer','#send','#clip','#debateBtn','#composerBar','#composerModelBtn','#replyTargets','#hostSwitcher'].map(s=>{
                const el=document.querySelector(s),r=el.getBoundingClientRect();return [s,[r.x,r.width,r.height].map(Math.round)]}))""")
            print(w, list(metrics.values()))
            self.assertTrue(p.locator("#feed").evaluate("e=>e.scrollWidth<=e.clientWidth+1"))
            if w <= 849:
                self.assertGreaterEqual(metrics["#title"][1], 150)
                self.assertEqual(metrics["#send"][1:], [44, 44])
                self.assertEqual(metrics["#clip"][1:], [44, 44])
                self.assertLessEqual(metrics["#composerBar"][2], 46)
                if w == 390:
                    self.assertGreaterEqual(metrics["#feed"][2]/h, .65)
                    self.assertLessEqual(metrics["footer"][2], 140)
            if w in [320,390,1280]: self.shot("session-"+str(w))
            p.fill("#ta", "仅保存在讨论草稿")
            if w==390: self.shot("mobile-composer")
            self.assertEqual(p.evaluate("()=>[RID,S.mode,document.documentElement.scrollWidth<=innerWidth]"), [rid,"discuss",True])


        p.set_viewport_size(dict(width=320,height=640))
        p.click("#pickMention")
        p.click('[data-mention="claude"]')
        self.assertIn("@claude",p.input_value("#ta"))
        p.fill("#ta", "仅保存在讨论草稿")
        p.evaluate("()=>{AnYHarness.applyLang('en');AnYHarness.applyTheme('dark')}")
        p.click("#sideToggleBtn")
        p.click("#sideMore summary")
        self.assertTrue(p.is_visible("#sideReply"))
        self.assertEqual(p.locator("#sideMoreItems button:visible").evaluate_all(
            "els=>els.filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>e.id)"), [])
        p.click("#sideReply")
        p.wait_for_selector("#modal.show")
        p.keyboard.press("Escape")
        p.evaluate("()=>openAppSettings('personal')")
        p.wait_for_selector("#addDevice")
        self.shot("mobile-settings")
        self.assertTrue(p.locator("#mbox").evaluate("e=>e.scrollWidth<=e.clientWidth+1"))
        p.keyboard.press("Escape")
        self.assertEqual(p.input_value("#ta"), "仅保存在讨论草稿")

        session = p.context.new_cdp_session(p)
        for factor in (1.25, 1.5):
            session.send("Emulation.setPageScaleFactor", {"pageScaleFactor": factor})
            p.wait_for_function("f=>Math.abs(visualViewport.scale-f)<.02", arg=factor)
            self.assertEqual(p.input_value("#ta"), "仅保存在讨论草稿")
            self.assertEqual(p.evaluate("()=>[RID,S.mode]"), [rid, "discuss"])

    def test_practice(self):
        p = self.page
        requests = []
        p.on("request", lambda req: requests.append(req.url.split("?")[0]) if req.method=="POST" else None)
        self.shot("empty")
        p.click("#welcomeGuide")
        p.fill("#guideSearchInput", "论坛")
        p.click('[data-guide-mod="debate"]')
        p.click('[data-guide-action="feature-tour"]')
        p.click('[data-spot-action="next"]')
        p.click('[data-spot-action="exit"]')
        p.click("#welcomeGuide")
        p.click('[data-guide-action="feature-tour"]')
        self.assertIn("2/",p.inner_text(".guide-spot-kicker"))
        p.click('[data-spot-action="skip-tour"]')
        p.click("#welcomeGuide")
        self.assertIn("已跳过",p.inner_text('[data-guide-mod="debate"]'))
        self.assertEqual(p.evaluate("anyGuideCenter.loadGuideProgress().completedTours"), [])
        p.keyboard.press("Escape")
        self.install_member("claude")
        p.click("#mobileNew")
        p.check('[data-member="claude"] [data-member-check]')
        p.uncheck('[data-member="codex"] [data-member-check]')
        self.assertEqual(p.input_value("#nMode"),"discuss")
        p.click("#nOk")
        p.wait_for_function("()=>RID && roomNavigation.localReady(RID)")
        p.locator("#firstAction",has_text="试填问题").click()
        self.assertTrue(p.input_value("#ta"))
        self.assertFalse(any(url.endswith("/send") for url in requests))
        self.assertFalse((self.home / "claude.log").exists())
        p.click("#send")
        p.locator("#feed .msg.ai", has_text="测试回复").wait_for(timeout=25000)
        p.locator("#firstSteps",has_text="已收到回复").wait_for()
        p.click("#firstPause")
        p.reload(wait_until="domcontentloaded")
        p.wait_for_function("()=>window.roomNavigation?.localReady(window.RID)")
        p.evaluate("()=>openAppSettings('tutorial')")
        p.click('[data-guide-action="practice"]')
        p.locator("#firstAction",has_text="新建会话").click()
        p.fill("#nTitle","第二次讨论")
        p.click("#nOk")
        p.locator("#firstAction",has_text="完成").click()
        self.assertTrue(p.is_hidden("#firstSteps"))
        self.assertEqual(p.evaluate("JSON.parse(localStorage.getItem('any.practice.v1')).status"),"complete")

    def install_member(self, name):
        script = self.home / (name+".py")
        script.write_text("""import json, pathlib, sys
if '--version' in sys.argv:
    print('fixture 1.0')
    sys.exit()
if 'app-server' in sys.argv:
    for raw in sys.stdin:
        request=json.loads(raw)
        if 'id' not in request: continue
        method=request['method']
        result={}
        if method=='thread/start': result={'thread':{'id':'fixture'}}
        if method=='turn/start':
            with pathlib.Path(__file__).with_suffix('.log').open('a',encoding='utf8') as log:
                print(json.dumps([method, request['params']['input'][0]['text']],ensure_ascii=False),file=log)
            result={'turn':{'id':'fixture-turn'}}
        print(json.dumps(dict(id=request['id'],result=result)),flush=True)
        if method=='turn/start':
            item=dict(type='agentMessage',text='codex 测试回复',phase='final_answer')
            print(json.dumps(dict(method='item/completed',params=dict(item=item))),flush=True)
            turn=dict(id='fixture-turn',status='completed')
            print(json.dumps(dict(method='turn/completed',params=dict(turn=turn))),flush=True)
    sys.exit()
if '--output-format' not in sys.argv and 'exec' not in sys.argv: sys.exit(1)
body=sys.stdin.read()
name=pathlib.Path(__file__).stem
with pathlib.Path(__file__).with_suffix('.log').open('a',encoding='utf8') as log:
    print(json.dumps([sys.argv[1:3],body],ensure_ascii=False),file=log)
reply=name+' 测试回复'
for fixture in (pathlib.Path(__file__).parent/'data').rglob('*1.txt'):
    if fixture.name in body and fixture.read_bytes()==b'fixture-read-ok':
        reply+=' fixture-read-ok [文档](file:///not-shared.txt)'
if name=='claude':
    print(json.dumps(dict(type='assistant',message=dict(content=[dict(type='text',text=reply)]))))
    sid=next((sys.argv[sys.argv.index(k)+1] for k in ('--resume','--session-id') if k in sys.argv),'fixture')
    print(json.dumps(dict(type='result',result=reply,session_id=sid)))
else:
    print(json.dumps(dict(type='thread.started',thread_id='fixture')))
    print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text=reply))))
    print(json.dumps(dict(type='turn.completed',usage={})))
""", encoding="utf8")
        if os.name == "nt":
            (self.bin/(name+".cmd")).write_text(f'@"{sys.executable}" "{script}" %*\n')
        else:
            (self.bin/name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')


    def test_attachments(self):
        p = self.page
        self.install_member("claude")
        rid = self.post("/api/rooms/new", title="文件讨论", mode="discuss", participants=["claude"])["id"]
        p.evaluate("()=>pollRooms()")
        p.locator("#roomList a", has_text="文件讨论").click()
        self.local(rid)
        held = []
        p.route("**/upload?*", lambda r: held.append(r))
        text = dict(name="中文 空格 & #1.txt", mimeType="text/plain", buffer=b"fixture-read-ok")
        other = dict(name="cancel.tmp", mimeType="application/octet-stream", buffer=b"z"*1048576)
        with p.expect_request("**/upload?*"):
            p.set_input_files("#file", [text, other])
        p.locator(".transfer",has_text="cancel.tmp").get_by_role("button", name="取消上传").click()
        held[0].abort()
        p.locator(".transfer",has_text="上传失败").wait_for()
        self.assertEqual(len(held),1)
        p.unroute("**/upload?*")
        p.click(".transfer button:text('重试')")
        p.wait_for_selector(".chip-open")
        self.assertIn("待发送",p.inner_text("#pend"))
        p.set_input_files("#file", other)
        p.locator("#pend .chip-open",has_text="cancel.tmp").click()
        self.assertIn("暂不支持",p.inner_text("#attachmentStatus"))
        p.keyboard.press("Escape")
        p.locator("#pend .chip",has_text="cancel.tmp").locator(".x").click()
        p.click("#pend .chip-open")
        p.locator("#attachmentContent",has_text="fixture-read-ok").wait_for()
        p.keyboard.press("Escape")
        p.fill("#ta","@claude 请核对附件")
        p.route("**/send",lambda r:r.fulfill(status=503,json={"error":"暂时离线"}),times=1)
        p.click("#send")
        p.wait_for_timeout(500)
        p.keyboard.press("Escape")
        self.assertIn("核对附件", p.input_value("#ta"))
        self.assertEqual(p.locator("#pend .chip-open").count(),1)
        p.click("#send")
        p.locator(".msg.ai",has_text="fixture-read-ok").first.wait_for(timeout=25000)
        self.assertIn("未共享",p.inner_text(".msg.ai .inline-file"))
        self.assertEqual(p.locator('a[href^="file:"]').count(),0)
        url = p.locator(".atts a.file").first.get_attribute("href")
        p.route("**/files/**",lambda r:r.fulfill(status=403))
        p.locator(".atts a.file").first.click()
        p.locator("#attachmentStatus",has_text="权限").wait_for()
        p.keyboard.press("Escape")
        p.unroute("**/files/**")
        path = next(self.data.rglob("*#1.txt"), None) or next(self.data.rglob("*1.txt"))
        self.assertTrue(path.resolve().is_relative_to(self.data))
        path.unlink()
        p.locator(".atts a.file").first.click()
        p.locator("#attachmentStatus",has_text="不存在").wait_for()
        self.assertTrue(url.startswith("/files/"))

    def test_practice_folder(self):
        p = self.page
        folders = []
        for _ in range(2):
            p.click("#rNew")
            p.click("#practiceFolder")
            p.wait_for_function("()=>document.querySelector('#nWorkdir').value.includes('AnY-practice-')")
            folder = Path(p.input_value("#nWorkdir"))
            self.assertTrue(folder.name.startswith("AnY-practice-"))
            self.assertEqual(list(folder.iterdir()), [])
            self.addCleanup(folder.rmdir)
            folders.append(folder)
            if len(folders)==1:
                p.click("#nCancel")
        self.assertNotEqual(*folders)
        p.fill("#nTitle","临时练习")
        p.select_option("#nMode","work")
        p.click("#nOk")
        p.locator("#nonGitBanner",has_text="无法自动撤回").wait_for()
        self.assertEqual(Path(p.evaluate("S.workdir")),folders[1])
        p.click("#nonGitHelp")
        p.locator("body",has_text="第一次提交").wait_for()
        p.keyboard.press("Escape")
        p.click("#nonGitDismiss")
        self.assertTrue(p.is_hidden("#nonGitBanner"))
        self.assertFalse((folders[1]/".git").exists())

    def test_debate_cycle(self):
        import json
        p = self.page
        for name in ("claude","codex"):
            self.install_member(name)
        p.click("#rNew")
        p.fill("#nTitle","多成员独立讨论")
        for name in ("claude","codex"):
            p.check(f'[data-member="{name}"] [data-member-check]')
        self.assertFalse(p.input_value("#nWorkdir"))
        p.select_option("#nMode","discuss")
        p.click("#nOk")
        p.wait_for_function("()=>RID && roomNavigation.localReady(RID)")
        rid = p.evaluate("RID")
        p.click("#debateBtn")
        p.fill("#debateForm textarea","比较纸质和电子笔记")
        for field in ("minimum","maximum"):
            p.fill(f"#debateForm [name={field}]","2")
        self.assertTrue(p.is_checked("#debateForm [name=blind_first]"))
        self.assertEqual(p.locator("#debateForm [name=participant]:checked").count(),2)
        p.select_option("#debateForm [name=moderator]","claude")
        p.click("#debateForm [type=submit]")
        try:
            p.wait_for_selector(".debate-summary-topic-btn",timeout=120000)
        except Exception:
            print("debate",p.inner_text("#feed")[-900:],p.inner_text("#mbox")[-150:])
            raise
        self.assertEqual(p.evaluate("S.debate.completed_rounds"),2)
        for name,peer,count in (("claude","codex",3),("codex","claude",2)):
            prompts = [json.loads(line)[1] for line in (self.home/(name+".log")).read_text().splitlines()]
            self.assertEqual(len(prompts),count)
            self.assertNotIn(peer+" 测试回复",prompts[0])
            self.assertIn(peer+" 测试回复",prompts[1])
        p.click(".debate-summary-topic-btn")
        p.locator("#sideDebateCard .side-debate-topic",has_text="电子笔记").wait_for()
        p.click("#sideDebateJumpSummary")
        p.wait_for_selector(".debate-summary-card.flash")
        p.reload(wait_until="domcontentloaded")
        self.local(rid)
        p.wait_for_selector(".debate-summary-card")
        self.assertEqual(p.evaluate("S.debate.completed_rounds"),2)
        self.assertEqual(p.locator(".debate-summary-card").count(),1)

    def test_navigation(self):
        p = self.page
        a = self.post("/api/rooms/new", title="本机讨论", participants=[])["id"]
        b = self.post("/api/rooms/new", title="本机执行", participants=[])["id"]
        apath, bpath = ["/api/r/" + quote(r, safe="") for r in (a, b)]
        self.post(bpath + "/mode", mode="work")
        self.post(apath + "/send", text="A 专属记录\n" + "向上阅读\n" * 65)
        self.post(bpath + "/send", text="B 专属记录")
        directory = dict(signed_in=True, account_scope="isolated", hosts=[
            dict(host_id="remote", label="测试电脑", status="online", sharing_mode="view_post",
                 rooms=[dict(id=a, title="远程讨论")]),
        ])
        p.route("**/api/workspace/directory*", lambda route: route.fulfill(json=directory))
        held = []
        messages = [dict(id=0, speaker="你", text="C 专属记录")]
        remote = {"status": 200, "hold": True}

        def remote_route(route):
            if remote["hold"]:
                held.append(route)
                return
            if remote["status"] != 200:
                route.fulfill(status=remote["status"], json={"error_code": "ACCESS_REVOKED"})
                return
            route.fulfill(json=dict(
                host_id="remote", account_scope="isolated", room_id=a, room=dict(id=a, title="远程讨论"),
                scope=dict(sharing_mode="view_post"), messages=messages, next=len(messages),
            ))

        def release():
            remote["hold"] = False
            for route in held:
                remote_route(route)
            held.clear()

        p.route("**/api/workspace/remote/**", remote_route)
        sent = []
        p.on("request", lambda req: sent.append(unquote(req.url))
             if urlsplit(req.url).path.endswith(("/upload", "/send")) else None)
        p.evaluate("pollRooms()")
        p.evaluate("anyWorkspaceDir.refresh()")
        p.locator("#roomList a", has_text="本机讨论").click()
        self.local(a)
        p.fill("#ta", "草稿甲")
        p.set_input_files("#file", dict(name="甲 专用.txt", mimeType="text/plain", buffer=b"example"))
        p.wait_for_selector("#pend .chip-open")
        p.evaluate("feed.scrollTop=38")
        self.assertEqual(p.evaluate("feed.scrollTop"), 38)
        self.assertEqual(len(sent), 1)
        p.locator("#roomList a", has_text="本机执行").click()
        self.local(b)
        self.assertEqual(p.evaluate("S.mode"), "work")
        self.assertEqual(p.input_value("#ta"), "")
        self.assertEqual(p.locator("#pend .chip").count(), 0)
        p.fill("#ta", "草稿乙")
        if not p.locator("[data-remote-room]").count():
            p.click('[data-host-toggle="remote"]')
        p.locator("[data-remote-room]").click()
        self.assertTrue(p.is_disabled("#send"))
        self.assertTrue(p.is_disabled("#file"))
        self.assertIsNone(p.evaluate("RID"))
        self.assertIsNone(p.evaluate("S"))
        self.assertEqual(p.inner_text("#feed"), "")
        p.evaluate("""() => {
            ta.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter', bubbles:true}));
            const transfer=new DataTransfer();
            transfer.items.add(new File(['x'],'pending.txt'));
            document.dispatchEvent(new DragEvent('drop',{dataTransfer:transfer,bubbles:true}));
            return send();
        }""")
        p.wait_for_timeout(150)
        self.assertEqual(len(sent), 1)
        self.shot("switch-pending")
        release()
        p.wait_for_function("()=>roomNavigation.current.ready")
        self.assertIn("C 专属记录", p.inner_text("#feed"))
        p.fill("#ta", "草稿丙")
        p.click("#remoteBackLocalBtn")
        self.local(b)
        self.assertEqual(p.input_value("#ta"), "草稿乙")

        # Hold a fully delivered response after JSON decoding, beyond the
        # point where aborting the underlying network request could help.
        p.evaluate("""b => {
          const original=window.fetch;
          window.releaseResponses=[];
          window.blockState=true;
          window.fetch=async (url,options)=>{
            const response=await original(url,options);
            if (window.blockState && decodeURIComponent(String(url)).endsWith('/'+b+'/state')) {
              const json=response.json.bind(response);
              response.json=async ()=>{
                const value=await json();
                await new Promise(resolve=>window.releaseResponses.push(resolve));
                return {...value,title:'已过时的标题'};
              };
            }
            return response;
          };
        }""", b)
        p.evaluate("() => {void loadState()}")
        p.wait_for_function("() => releaseResponses.length > 0")
        p.evaluate("""([a,b]) => {
            for(let i=0;i<12;i++){
              void switchRoom(a);
              void switchRoom(b);
              if(i%2===0) anyWorkspaceDir.openRemoteRoom('remote',a);
              void switchRoom(a);
            }
            window.blockState=false;
            void switchRoom(b);
        }""", [a, b])
        self.local(b)
        p.evaluate("() => releaseResponses.splice(0).forEach(resolve => resolve())")
        p.wait_for_timeout(300)
        self.assertEqual(p.evaluate("S.title"), "本机执行")
        self.assertIn("B 专属记录", p.inner_text("#feed"))
        self.assertNotIn("专属记录", p.inner_text("#feed").replace("B 专属记录", ""))
        self.assertEqual(p.input_value("#ta"), "草稿乙")
        self.assertEqual(len(sent), 1)
        p.locator("#roomList a", has_text="本机讨论").click()
        self.local(a)
        self.assertEqual(p.evaluate("S.mode"), "discuss")
        self.assertEqual(p.input_value("#ta"), "草稿甲")
        self.assertIn("甲 专用.txt", p.inner_text("#pend"))
        self.assertAlmostEqual(p.evaluate("feed.scrollTop"), 38, delta=2)
        self.post(bpath + "/send", text="其他会话的新回复")
        p.wait_for_timeout(300)
        self.assertNotIn("其他会话的新回复", p.inner_text("#feed"))
        if not p.locator("[data-remote-room]").count():
            p.click('[data-host-toggle="remote"]')
        p.locator("[data-remote-room]").click()
        p.wait_for_function("()=>roomNavigation.current.ready")
        self.assertEqual(p.input_value("#ta"), "草稿丙")
        p.reload(wait_until="domcontentloaded")
        p.wait_for_function("()=>window.roomNavigation?.current?.host==='remote' && roomNavigation.current.ready")
        self.assertEqual(p.input_value("#ta"), "草稿丙")
        remote["status"] = 503
        p.wait_for_selector("#roomRetry")
        self.assertTrue(p.is_disabled("#send"))
        remote["status"] = 200
        p.click("#roomRetry")
        p.wait_for_function("()=>roomNavigation.current.ready")
        self.assertEqual(p.input_value("#ta"), "草稿丙")
        remote["status"] = 403
        p.wait_for_selector("#roomRetry")
        self.assertTrue(p.is_disabled("#send"))
        self.assertEqual(p.inner_text("#feed"), "")
        p.click("#remoteBackLocalBtn")
        self.local(a)
        self.assertEqual(p.input_value("#ta"), "草稿甲")
        self.assertIn("甲 专用.txt", p.inner_text("#pend"))
        p.click("#send")
        p.wait_for_function("()=>!ta.value && !document.querySelector('#pend .chip')")
        self.assertTrue(sent[-1].endswith("/" + a + "/dispatch/send"))
        self.assertEqual(sum(url.endswith("/dispatch/send") for url in sent), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
