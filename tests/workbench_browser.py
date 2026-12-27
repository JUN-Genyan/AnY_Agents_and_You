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
