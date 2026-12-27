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
            if(url==='/api/rooms/new/status') lookups.push(JSON.parse(options.body).request_id);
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
        p.wait_for_function("()=>document.getElementById('nStatus').innerText.includes('秒')", timeout=15000)
        self.assertEqual(p.evaluate("lookups.length"), 0)
        self.shot("creation-wait")
        p.wait_for_function("()=>RID===window.persisted && roomNavigation.localReady(RID)", timeout=27000)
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
