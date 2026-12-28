"""Cross-platform regression checks for task, listener and updater boundaries."""
import base64
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["ROUNDTABLE_LOG_DIR"] = tempfile.mkdtemp(prefix="any-hardening-")
import bridge_boot
from bridge import common, detached_jobs as jobs, drivers, pal, registry, updater, web
from bridge.pal import _posix, _win32


class Jobs(unittest.TestCase):
    def test_immediate_result_survives_spawn_and_failed_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            room = Mock(id="room", dir=tmp, meta={}, keys={}, recalled=set())
            room.effective_models.return_value = ("", "")
            room.workdir.return_value = room.title.return_value = room.session_name.return_value = tmp
            room.goal.return_value = room.system_instructions.return_value = ""

            def fast_worker(cmd, **kwargs):
                path = cmd[-1]
                data = common.read_json(path)
                self.assertEqual(data["status"], "starting")
                common.write_json(path, dict(data, status="done", result={"text": "finished"}))
                return Mock(pid=12345)

            with patch.object(jobs.subprocess, "Popen", fast_worker), patch.object(jobs.execution, "binding", return_value={}):
                path = jobs.spawn_job(room, "fast", "hi", None, [], "discuss",
                                      upto=0, ver=1, pre_tree=None, t0=time.time())
            self.assertEqual(jobs.read_job(path)["result"]["text"], "finished")
            self.assertEqual(jobs.read_job(path)["pid"], 12345)
            with patch.object(jobs, "_apply_result", side_effect=OSError("disk full")), self.assertRaises(OSError):
                jobs.collect_for_room(room)
            self.assertEqual(jobs.read_job(path)["status"], "done")
            with patch.object(jobs, "_apply_result", return_value=True):
                self.assertEqual(jobs.collect_for_room(room), 1)
                self.assertEqual(jobs.collect_for_room(room), 0)
            self.assertFalse(list(Path(tmp, "jobs").iterdir()))

    def test_cancel_marker_wins_over_late_worker_write_and_legacy_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            room = Mock(dir=tmp)
            folder = Path(tmp, "jobs")
            folder.mkdir()
            path = str(folder / "job_old.json")
            common.write_json(path, {"status": "running", "ai": "agent", "pid": 123})
            # Untracked stale PIDs from a prior run must not be signalled; cancel marker wins.
            with patch.object(jobs, "kill_pid_tree") as kill:
                self.assertEqual(jobs.cancel_jobs(room), 1)
                kill.assert_not_called()
            self.assertTrue(os.path.exists(path + ".cancel"))
            # Live tracked worker processes matching the job PID are killed immediately.
            live_path = str(folder / "job_live.json")
            common.write_json(live_path, {"status": "running", "ai": "agent", "pid": 456})
            child = Mock(pid=456)
            child.poll.return_value = None
            with patch.dict(jobs._workers, {live_path: child}), patch.object(jobs, "kill_pid_tree") as kill:
                self.assertEqual(jobs.cancel_jobs(room), 1)
                kill.assert_called_once_with(456)
            common.write_json(path, {"status": "done", "pid": 123})
            self.assertEqual(jobs.wait_for_job(path)[0], "cancelled")
            common.write_json(live_path, {"status": "done", "pid": 456})
            self.assertEqual(jobs.wait_for_job(live_path)[0], "cancelled")
            common.write_json(str(folder / "job_past.json"), {"status": "collected"})
            with patch.object(jobs, "pid_alive", return_value=False):
                self.assertEqual(jobs.collect_for_room(room), 0)
            self.assertFalse(list(folder.iterdir()))


class PlatformTests(unittest.TestCase):
    def test_handle_width_and_invalid_snapshot(self):
        api = Mock()
        handle = 0x1_0000_0042
        api.OpenProcess.return_value = handle
        api.CreateToolhelp32Snapshot.return_value = ctypes.c_void_p(-1).value
        with patch.object(ctypes, "WinDLL", create=True, return_value=api):
            _win32.kill_pid_tree(123)
        for fn in (api.OpenProcess, api.CreateToolhelp32Snapshot):
            self.assertIs(fn.restype, ctypes.c_void_p)
        for fn in (api.GetProcessTimes, api.TerminateProcess, api.CloseHandle, api.GetExitCodeProcess):
            self.assertIs(fn.argtypes[0], ctypes.c_void_p)
        api.Process32FirstW.assert_not_called()
        api.TerminateProcess.assert_called_once_with(handle, 1)
        api.CloseHandle.assert_called_with(handle)

    @unittest.skipIf(os.name == "nt", "POSIX process groups")
    def test_kill_group_closes_grandchild_pipe(self):
        script = ("import subprocess, sys, time\n"
                  "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])\n"
                  "print('ready', flush=True)\ntime.sleep(10)")
        with subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                              **pal.agent_process_kwargs()) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), b"ready")
                self.assertEqual(os.getpgid(process.pid), process.pid)
                pal.kill_process_tree(process)
                process.communicate(timeout=3)
                self.assertLess(process.returncode, 0)
            finally:
                if process.poll() is None:
                    process.kill()

    def test_macos_gui_discovery(self):
        with patch.object(sys, "platform", "darwin"):
            paths = _posix.platform_command_dirs("/home/test")
            self.assertIn("/opt/homebrew/bin", paths)
            self.assertIn("/usr/local/bin", paths)
            self.assertIn(os.path.join("/home/test", ".npm-global", "bin"), paths)
            self.assertEqual(_posix.tailscale_command_path(lambda _: None, lambda _: True),
                             "/Applications/Tailscale.app/Contents/MacOS/Tailscale")


class NetworkTests(unittest.TestCase):
    def test_shutdown_sentinels_fit_even_before_busy_workers_dequeue(self):
        class Server(web.ExclusiveServer):
            max_workers = 2

        with Server(("127.0.0.1", 0), web.Handler) as server:
            with patch("bridge.http_server.common.context_thread"):
                for _ in range(server.max_workers):
                    server.process_request(Mock(), ("127.0.0.1", 1))
                server.server_close()
                server.server_close()
                self.assertEqual(server._requests.qsize(), 2 * server.max_workers)
                for _ in range(server.max_workers):
                    self.assertIsNotNone(server._requests.get_nowait())
                for _ in range(server.max_workers):
                    self.assertIsNone(server._requests.get_nowait())

    def test_long_polls_leave_capacity_and_release_on_failure(self):
        from bridge import mcp, members

        class Server(web.ExclusiveServer):
            max_workers = 2

        observed = []
        class Handler(web.Handler):
            def do_GET(self):
                with common.poll_window(55) as seconds:
                    observed.append(seconds)
                    self._json(200, seconds)

        with Server(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
            thread.start()
            try:
                with patch.object(common.poll_worker, "slots", server._poll_slots, create=True):
                    with self.assertRaisesRegex(RuntimeError, "disconnect"), common.poll_window(30) as duration:
                        self.assertEqual(duration, 30)
                        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=3) as response:
                            self.assertEqual(json.load(response), 0)
                        with patch.object(members.Broker, "_receive", return_value={}) as receive:
                            members.broker.receive("ai", "key", {"timeout": 55})
                            self.assertEqual(receive.call_args.args[-1], 0)
                        with patch.object(mcp, "_room_for") as get, patch.object(mcp.access, "external_allowed", return_value=True):
                            get.return_value.messages_since.return_value = {"messages": []}
                            result = mcp.call_ext_tool("wait_for_message", {"room": "r", "timeout": 5}, "ai")
                            self.assertIn("0 秒内", result)
                            get.return_value.messages_since.assert_called_once()
                        raise RuntimeError("disconnect")
                    with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=3) as response:
                        self.assertEqual(json.load(response), 55)
                    self.assertEqual(observed, [0, 55])
            finally:
                server.shutdown()
                thread.join(2)


    def test_bounded_pool_rejects_overflow_then_reuses_worker_after_timeout(self):
        ready = threading.Event()
        workers = []

        class Handler(web.Handler):
            def setup(self):
                super().setup()
                workers.append(threading.current_thread())
                ready.set()

        class Server(web.ExclusiveServer):
            max_workers = 1
            request_timeout = .4

        with Server(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
            thread.start()
            try:
                with socket.create_connection(server.server_address, 3) as idle:
                    self.assertTrue(ready.wait(2))
                    with socket.create_connection(server.server_address, 3) as overflow:
                        self.assertEqual(overflow.recv(1), b"")
                    self.assertEqual(idle.recv(1), b"")
                deadline = time.monotonic() + 2
                while server._inflight and time.monotonic() < deadline:
                    time.sleep(.01)
                with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/api/server/info", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertIs(workers[0], workers[1])
            finally:
                server.shutdown()
                thread.join(2)

    def test_http_rejects_non_http_and_origin_changes(self):
        for endpoint in ("file:///tmp", "ftp://host", "http:///empty", "http://host:bad"):
            with self.assertRaises(ValueError):
                registry._norm({"id": "test", "driver": "http", "endpoint": endpoint})
        redirect = drivers._SameOriginRedirect()
        req = urllib.request.Request("https://host/a", data=b'{"bridge_key":"secret"}',
                                     headers={"Authorization": "Bearer secret"})
        for url in ("https://other/a", "http://host/a", "https://host:444/b"):
            with self.assertRaises(urllib.error.HTTPError):
                redirect.redirect_request(req, None, 302, "", {}, url)
        self.assertIsNotNone(redirect.redirect_request(req, None, 302, "", {}, "https://host:443/b"))

    def test_caches_remain_bounded(self):
        from bridge import room_history as room, workspace
        old = {str(i): None for i in range(512)}
        with tempfile.TemporaryDirectory() as tmp, patch.object(room, "_log_cache", old.copy()), \
                patch.object(workspace, "_info_cache", old.copy()), patch.object(workspace, "git") as git:
            Path(tmp, "log.jsonl").write_text("{}\n")
            git.return_value.returncode = 1
            room.log_stats(tmp)
            workspace.git_info(tmp)
            for cache in (room._log_cache, workspace._info_cache):
                self.assertIn(tmp, cache)
                self.assertEqual(len(cache), 512)

    def test_shutdown_is_idempotent_and_acp_survives_codex_error(self):
        self.addCleanup(jobs.reset_shutdown)
        with patch.object(web.R.rooms, "all", return_value=[]), patch.object(web.acp, "stop") as stop, \
             patch.object(web.agents, "stop_all_codex", side_effect=OSError), self.assertLogs("bridge.web"):
            web._stop_runtime()
            web._stop_runtime()
            stop.assert_called_once_with()


class Updates(unittest.TestCase):
    def test_retry_after_read_exception_resumes_at_committed_offset(self):
        class Response(io.BytesIO):
            status = 206
            headers = {"Content-Range": "bytes 0-5/6"}

            def read(self, n):
                if self.tell() == 3:
                    raise OSError("connection reset")
                return super().read(n)

        retry = Response(b"def")
        retry.headers = {"Content-Range": "bytes 3-5/6"}
        tracker = updater._ProgressTracker(6)
        output = io.BytesIO()
        with patch.object(updater, "_open", return_value=retry) as opened, patch.object(updater, "CHUNK_SIZE", 3):
            updater._download_slice("url", 0, 5, 6, output, threading.Lock(), tracker, Response(b"abcdef"))
        opened.assert_called_once_with("url", headers={"Range": "bytes=3-5"})
        self.assertEqual((tracker.total, output.getvalue()), (6, b"abcdef"))

    def test_slice_failure_aborts_siblings_without_cancelling_future_downloads(self):
        size = 1024 * 1024
        ready = threading.Event()
        aborted = threading.Event()

        def download(url, start, end, total, out, lock, tracker, initial_response=None):
            if start:
                ready.set()
                if tracker.abort.wait(2):
                    aborted.set()
                return
            initial_response.close()
            self.assertTrue(ready.wait(2))
            raise OSError("fatal")

        response = io.BytesIO()
        response.status = 206
        response.headers = {"Content-Range": f"bytes 0-524287/{size}"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(updater, "_open", return_value=response), \
                patch.object(updater, "_download_slice", download):
            fd, _ = tempfile.mkstemp(dir=tmp)
            with self.assertRaisesRegex(OSError, "fatal"):
                updater._download_to_temp("url", size, fd)
        self.assertTrue(aborted.is_set())
        self.assertFalse(updater._CANCEL_EVENT.is_set())

    def test_post_exit_hash_check_precedes_use_and_copy_failure_restores_backup(self):
        for script, operation in ((updater._INSTALL_HELPER, "Start-Process"), (updater._PORTABLE_INSTALL_HELPER, "Copy-Item")):
            self.assertLess(script.index("while ("), script.index("ComputeHash"))
            self.assertLess(script.index("ComputeHash"), script.index(operation))
            self.assertIn("$env:ANY_UPDATE_SHA256", script)
        self.assertIn("Move-Item -LiteralPath $bak -Destination $exe", updater._PORTABLE_INSTALL_HELPER)

    @unittest.skipUnless(shutil.which("powershell") or shutil.which("pwsh"), "PowerShell unavailable")
    def test_portable_helper_restores_original_after_partial_copy(self):
        # Execute the helper with a simulated disk failure and no GUI or process launch.
        shell = shutil.which("powershell") or shutil.which("pwsh")
        script = updater._PORTABLE_INSTALL_HELPER.replace("try {\n  $targetPid", """
function ReportFailure($message) { Write-Output $message }
function Start-Process { throw 'unexpected launch' }
function Copy-Item {
  [IO.File]::WriteAllText($env:ANY_UPDATE_CORE_EXECUTABLE, 'partial')
  throw 'copy failed'
}
try {
  $targetPid""".strip())
        encoded = base64.b64encode(script.encode("utf-16le")).decode()
        with tempfile.TemporaryDirectory() as tmp:
            exe, installer = Path(tmp, "AnY.exe"), Path(tmp, "new.exe")
            exe.write_bytes(b"original")
            installer.write_bytes(b"replacement")
            env = dict(os.environ, ANY_UPDATE_INSTALLER=str(installer), ANY_UPDATE_CORE_EXECUTABLE=str(exe),
                       ANY_UPDATE_CORE_PID="2147483647", ANY_UPDATE_SHA256=hashlib.sha256(b"replacement").hexdigest())
            result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                                    env=env, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"copy failed", result.stdout)
            self.assertEqual(exe.read_bytes(), b"original")
            self.assertFalse(Path(str(exe) + ".old").exists())

    def test_download_uses_private_update_directory(self):
        payload = b"verified"
        release = {"version": "3.0.0", "url": "url", "size": len(payload),
                   "sha256": hashlib.sha256(payload).hexdigest()}
        with tempfile.TemporaryDirectory() as tmp, patch.object(updater, "_current_log_dir", return_value=tmp), \
                patch.object(updater, "_open", return_value=io.BytesIO(payload)), patch.object(updater, "STATE", {}):
            updater._download(release)
            path = Path(updater.STATE["path"])
            self.assertEqual(path.parent, Path(tmp, "updates"))
            self.assertEqual(path.read_bytes(), payload)

    def test_state_flush_and_transient_replace_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            original = os.replace
            attempts = []

            def replace(src, dst):
                attempts.append(dst)
                if len(attempts) == 1:
                    raise PermissionError("locked")
                original(src, dst)

            with patch.object(os, "fsync", wraps=os.fsync) as sync, patch.object(os, "replace", replace):
                bridge_boot.write_state_atomic(folder, {"ok": True})
                common.write_json(str(folder / "job.json"), {})
            self.assertEqual(sync.call_count, 2)
            self.assertEqual(json.loads((folder / "state.json").read_text()), {"ok": True})
            self.assertEqual(len(attempts), 3)

    def test_web_io_ignores_client_abort_errors(self):
        from bridge import web_io

        class AbortingWriter:
            def write(self, _data):
                raise ConnectionAbortedError("client reset")

        fake = Mock(command="GET", path="/api/server/info", wfile=AbortingWriter())
        web_io._send(fake, 200, b"{}", "application/json")
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"abc")
            fname = tmp.name
        try:
            web_io._send_file(fake, 200, fname, "application/octet-stream")
        finally:
            os.remove(fname)


if __name__ == "__main__":
    unittest.main()
