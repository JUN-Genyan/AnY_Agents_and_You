"""End-to-end tests for Detached CLI Job Runner & Startup Dialogue Collector."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DetachedJobsTests(unittest.TestCase):
    def _run_isolated(self, script: str):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            env = dict(os.environ, ROUNDTABLE_LOG_DIR=tmp, ROUNDTABLE_DETACHED_CLI='1')
            result = subprocess.run(
                [sys.executable, '-c', script],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=35,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_reattach_checks_permissions_and_restores_retry_device(self):
        self._run_isolated(r'''
import threading
from unittest.mock import patch
from bridge import access, detached_jobs as jobs, registry, room as R
assert registry.save_agent({"id": "resume-fixture", "driver": "external", "enabled": True})[0]
r = R.rooms.create("reattach", participants=["resume-fixture"])
context = access.DispatchContext("你", "你", "phone", "work", retry_device="tablet")
data = {"ai": "resume-fixture", "mode": "work", "dispatch": context.stored()}
started, finish = threading.Event(), threading.Event()
def wait(*args, **kwargs):
    started.set()
    finish.wait(5)
    return "cancelled", None
with patch.object(r, "device_can_dispatch", return_value=True), patch.object(jobs, "wait_for_job", wait), \
     patch.object(jobs, "cancel_jobs") as cancel, patch.object(r, "_interrupt_turns"):
    jobs._reattach_watcher(r, "restored", data)
    assert started.wait(5)
    assert r.turn_dispatch["resume-fixture"] == context
    r.revoke_dispatch_device("tablet")
    cancel.assert_called_once_with(r, ["resume-fixture"])
    assert "resume-fixture" in r.state["stopped"]
    finish.set()
    with r.turn_ready:
        assert r.turn_ready.wait_for(lambda: "resume-fixture" not in r.turn_dispatch, timeout=5)
denied = threading.Event()
with patch.object(r, "device_can_dispatch", return_value=False), \
     patch.object(jobs, "cancel_jobs", side_effect=lambda *a, **kw: denied.set()):
    jobs._reattach_watcher(r, "denied", data)
    assert denied.wait(5)
    assert "resume-fixture" not in r.state["running"]
''')

    def test_cli_job_survives_cojam_shutdown_and_collects_on_reopen(self):
        self._run_isolated(r'''
import os, sys, tempfile, time
from pathlib import Path
from bridge import detached_jobs, registry, room as R
from bridge.common import read_json

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as wd:
    # Register a fast local CLI agent that sleeps 1.2s then prints a reply
    worker_py = Path(wd) / 'fake_cli.py'
    worker_py.write_text(
        'import sys, time\n'
        'time.sleep(1.2)\n'
        'print("DETACHED_OK_FROM_CLI")\n',
        encoding='utf-8',
    )
    registry.save_agent({
        'id': 'detached-cli',
        'label': 'Detached CLI',
        'driver': 'cli',
        'bin': [sys.executable],
        'args': {'base': [str(worker_py)], 'new': [], 'resume': [], 'read': [], 'work': []},
        'prompt': 'stdin',
    })

    r = R.rooms.create('detached room', '', wd, participants=['detached-cli'])
    assert detached_jobs.should_detach(r, 'detached-cli', R.ai_caller)

    # Spawn detached job directly as run_job would
    r.add_message('你', '@detached-cli do work')
    prompt, upto, ver, imgs = r.build_prompt('detached-cli', 'discuss')
    job_path = detached_jobs.spawn_job(
        r, 'detached-cli', prompt, None, imgs, 'discuss',
        upto=upto, ver=ver, pre_tree=None, t0=time.time(),
    )

    # Simulate Cojam shutting down immediately while the CLI job is still running
    detached_jobs.begin_shutdown()
    state, _ = detached_jobs.wait_for_job(job_path)
    assert state == 'detached', f'Expected detached on shutdown, got {state}'

    # Worker must STILL finish on its own while Cojam is "closed"
    deadline = time.time() + 10
    while time.time() < deadline:
        d = read_json(job_path) or {}
        if d.get('status') == 'done':
            break
        time.sleep(0.15)
    d = read_json(job_path) or {}
    assert d.get('status') == 'done', d
    assert d['result']['ok'] is True, d['result']
    assert 'DETACHED_OK_FROM_CLI' in d['result']['text'], d['result']

    # Simulate Cojam reopening: collect_for_room collects the reply exactly once
    detached_jobs.reset_shutdown()
    n1 = detached_jobs.collect_for_room(r)
    assert n1 == 1, n1
    assert any(m['speaker'] == 'detached-cli' and 'DETACHED_OK_FROM_CLI' in m['text'] for m in r.messages), r.messages

    # Second collection must be a no-op (idempotent)
    n2 = detached_jobs.collect_for_room(r)
    assert n2 == 0, n2
''')

    def test_explicit_stop_cancels_detached_job(self):
        self._run_isolated(r'''
import os, sys, tempfile, time
from pathlib import Path
from bridge import detached_jobs, registry, room as R
from bridge.common import read_json

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as wd:
    worker_py = Path(wd) / 'slow_cli.py'
    worker_py.write_text('import time\ntime.sleep(30)\nprint("SHOULD_NOT_FINISH")\n', encoding='utf-8')
    registry.save_agent({
        'id': 'slow-cli',
        'label': 'Slow CLI',
        'driver': 'cli',
        'bin': [sys.executable],
        'args': {'base': [str(worker_py)], 'new': [], 'resume': [], 'read': [], 'work': []},
        'prompt': 'stdin',
    })

    r = R.rooms.create('cancel room', '', wd, participants=['slow-cli'])
    job_path = detached_jobs.spawn_job(
        r, 'slow-cli', 'hi', None, [], 'discuss',
        upto=0, ver=1, pre_tree=None, t0=time.time(),
    )
    time.sleep(0.5)
    killed = detached_jobs.cancel_jobs(r, ['slow-cli'])
    assert killed == 1
    d = detached_jobs.read_job(job_path) or {}
    assert d.get('status') == 'cancelled'
    deadline = time.time() + 5
    while time.time() < deadline and detached_jobs.pid_alive(int(d.get('pid') or 0)):
        time.sleep(0.1)
    assert not detached_jobs.pid_alive(int(d.get('pid') or 0))
    r.close()
''')

    def test_recall_stops_only_the_detached_worker_from_that_message(self):
        self._run_isolated(r'''
import os, sys, time
from pathlib import Path
from bridge import detached_jobs, registry, room as R
from bridge.common import read_json

wd = Path(os.environ['ROUNDTABLE_LOG_DIR'])
worker_py = wd / 'recall_cli.py'
worker_py.write_text('import time\ntime.sleep(30)\nprint("LATE_REPLY")\n', encoding='utf-8')
registry.save_agent({'id': 'recall-cli', 'driver': 'cli', 'bin': [sys.executable],
                     'args': {'base': [str(worker_py)]}, 'prompt': 'stdin'})
r = R.rooms.create('recall', '', str(wd), participants=['recall-cli'])
first = r.add_message('你', 'recall this')['id']
second = r.add_message('你', 'keep this')['id']
paths = [detached_jobs.spawn_job(r, 'recall-cli', 'test', None, [], 'discuss', upto=mid,
                                ver=1, pre_tree=None, t0=time.time(), source=mid)
         for mid in (first, second)]
try:
    code, result = r.recall_message(first, '你')
    assert code == 200 and result['draft']['text'] == 'recall this', result
    stopped, untouched = map(detached_jobs.read_job, paths)
    assert stopped['status'] == 'cancelled', stopped
    assert untouched['status'] in ('starting', 'running'), untouched
    deadline = time.monotonic() + 5
    while detached_jobs.pid_alive(stopped['pid']) and time.monotonic() < deadline:
        time.sleep(.05)
    assert not detached_jobs.pid_alive(stopped['pid'])
    assert detached_jobs.pid_alive(untouched['pid'])
finally:
    detached_jobs.cancel_jobs(r)
    r.close()
''')

    def test_detached_job_handles_hex_model_revision(self):
        self._run_isolated(r'''
import sys, tempfile, time
from pathlib import Path
from bridge import detached_jobs, model_catalog, registry, room as R
from bridge.common import read_json

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as wd:
    worker_py = Path(wd) / 'hex_rev_cli.py'
    worker_py.write_text('print("HEX_REVISION_REPLY_OK")\n', encoding='utf-8')
    registry.save_agent({
        'id': 'detached-cli',
        'label': 'Detached CLI',
        'driver': 'cli',
        'bin': [sys.executable],
        'args': {'base': [str(worker_py)], 'new': [], 'resume': [], 'read': [], 'work': []},
        'prompt': 'stdin',
    })

    r = R.rooms.create('hex revision room', '', wd, participants=['detached-cli'])
    r.add_message('你', '@detached-cli test hex revision')
    prompt, upto, ver, imgs = r.build_prompt('detached-cli', 'discuss')
    rev = model_catalog.request_id(r, 'detached-cli')
    assert isinstance(rev, str) and len(rev) == 24
    int(rev, 16)
    job_path = detached_jobs.spawn_job(
        r, 'detached-cli', prompt, None, imgs, 'discuss',
        upto=upto, ver=ver, pre_tree=None, t0=time.time(), model_revision=rev,
    )

    deadline = time.time() + 10
    while time.time() < deadline:
        d = read_json(job_path) or {}
        if d.get('status') == 'done':
            break
        time.sleep(0.1)
    d = read_json(job_path) or {}
    assert d.get('status') == 'done', d
    assert d.get('model_revision') == rev, d
    detached_jobs.apply_job_result(r, job_path, d)
    assert any(m['speaker'] == 'detached-cli' and 'HEX_REVISION_REPLY_OK' in m['text'] for m in r.messages), r.messages
    assert not any(m['speaker'] == '系统' and '内部错误' in m.get('text', '') for m in r.messages), r.messages
    r.close()
''')

    def test_stop_runtime_keeps_detached_jobs_alive_by_default(self):
        self._run_isolated(r'''
import os, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch
from bridge import detached_jobs, registry, room as R, web
from bridge.common import read_json

os.environ.pop('ROUNDTABLE_KEEP_DETACHED_ON_EXIT', None)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as wd:
    worker_py = Path(wd) / 'slow_ok.py'
    worker_py.write_text('import time\ntime.sleep(1.0)\nprint("SURVIVED_STOP_RUNTIME")\n', encoding='utf-8')
    registry.save_agent({
        'id': 'detached-cli',
        'label': 'Detached CLI',
        'driver': 'cli',
        'bin': [sys.executable],
        'args': {'base': [str(worker_py)], 'new': [], 'resume': [], 'read': [], 'work': []},
        'prompt': 'stdin',
    })
    r = R.rooms.create('stop runtime room', '', wd, participants=['detached-cli'])
    r.add_message('你', '@detached-cli run')
    prompt, upto, ver, imgs = r.build_prompt('detached-cli', 'discuss')
    job_path = detached_jobs.spawn_job(
        r, 'detached-cli', prompt, None, imgs, 'discuss',
        upto=upto, ver=ver, pre_tree=None, t0=time.time(),
    )
    with patch.object(web.R.rooms, 'all', return_value=[r]):
        web._stop_runtime()
    d = read_json(job_path) or {}
    assert d.get('status') in ('starting', 'running', 'done'), d
    assert detached_jobs.is_shutting_down()
    deadline = time.time() + 10
    while time.time() < deadline:
        d = read_json(job_path) or {}
        if d.get('status') == 'done':
            break
        time.sleep(0.1)
    assert (read_json(job_path) or {}).get('status') == 'done'
    detached_jobs.reset_shutdown()
    assert detached_jobs.collect_for_room(r) == 1
    assert any(m['speaker'] == 'detached-cli' and 'SURVIVED_STOP_RUNTIME' in m['text'] for m in r.messages)
    r.close()
''')

    def test_http_and_acp_drivers_detach_and_survive_shutdown(self):
        self._run_isolated(r'''
import http.server, json, sys, tempfile, threading, time
from pathlib import Path
from bridge import detached_jobs, registry, room as R
from bridge.common import read_json

class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        return
    def do_POST(self):
        ln = int(self.headers.get('Content-Length') or 0)
        _ = self.rfile.read(ln)
        time.sleep(0.6)
        body = json.dumps({'text': 'HTTP_DETACHED_OK', 'session': 'http-s1'}).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

from bridge.http_server import BoundedServer
srv = BoundedServer(('127.0.0.1', 0), _Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

FAKE_ACP = """import json, sys, time
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get('id')
    m = msg.get('method')
    if m == 'initialize':
        res = {'protocolVersion': 1}
    elif m == 'session/new':
        res = {'sessionId': 'acp-s1'}
    elif m == 'session/prompt':
        time.sleep(0.6)
        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'ACP_DETACHED_OK'}}}}) + '\\n')
        sys.stdout.flush()
        res = {'stopReason': 'end_turn'}
    else:
        res = {}
    sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': res}) + '\\n')
    sys.stdout.flush()
"""

try:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as wd:
        acp_py = Path(wd) / 'fake_acp.py'
        acp_py.write_text(FAKE_ACP, encoding='utf-8')
        registry.save_agent({
            'id': 'detached-http',
            'label': 'Detached HTTP',
            'driver': 'http',
            'endpoint': f'http://127.0.0.1:{port}/turn',
        })
        registry.save_agent({
            'id': 'detached-acp',
            'label': 'Detached ACP',
            'driver': 'acp',
            'bin': [sys.executable],
            'args': {'acp': [str(acp_py)]},
        })
        r = R.rooms.create('detach multi drivers', '', wd, participants=['detached-http', 'detached-acp'])
        assert detached_jobs.should_detach(r, 'detached-http', R.ai_caller)
        assert detached_jobs.should_detach(r, 'detached-acp', R.ai_caller)

        r.add_message('你', '@detached-http @detached-acp go')
        p_http, u_h, v_h, _ = r.build_prompt('detached-http', 'discuss')
        p_acp, u_a, v_a, _ = r.build_prompt('detached-acp', 'discuss')
        jh = detached_jobs.spawn_job(r, 'detached-http', p_http, None, [], 'discuss', upto=u_h, ver=v_h, pre_tree=None, t0=time.time())
        ja = detached_jobs.spawn_job(r, 'detached-acp', p_acp, None, [], 'discuss', upto=u_a, ver=v_a, pre_tree=None, t0=time.time())

        detached_jobs.begin_shutdown()
        sh, _ = detached_jobs.wait_for_job(jh)
        sa, _ = detached_jobs.wait_for_job(ja)
        assert sh == 'detached' and sa == 'detached'

        deadline = time.time() + 12
        while time.time() < deadline:
            dh, da = read_json(jh) or {}, read_json(ja) or {}
            if dh.get('status') == 'done' and da.get('status') == 'done':
                break
            time.sleep(0.1)
        assert (read_json(jh) or {}).get('status') == 'done'
        assert (read_json(ja) or {}).get('status') == 'done'

        detached_jobs.reset_shutdown()
        assert detached_jobs.collect_for_room(r) == 2
        assert any(m['speaker'] == 'detached-http' and 'HTTP_DETACHED_OK' in m['text'] for m in r.messages), r.messages
        assert any(m['speaker'] == 'detached-acp' and 'ACP_DETACHED_OK' in m['text'] for m in r.messages), r.messages
        r.close()
finally:
    srv.shutdown()
    srv.server_close()
''')

    def test_proxy_allow_send_live_reattach_and_claude_cache(self):
        self._run_isolated(r'''
import json, tempfile, threading, time
from pathlib import Path
from unittest.mock import patch
from bridge import agents, detached_jobs, guard, room as R
from bridge.common import read_json, write_json

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as wd, \
     tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as ext_dir:
    r = R.rooms.create('proxy fixes', '', wd, participants=['claude', 'codex'])

    # 1. Live streaming forwarding (tool / live / answer_delta) & pop semantics
    job_path = Path(detached_jobs.jobs_dir(r.dir)) / 'job_live.json'
    job_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(str(job_path), {'id': 'job_live', 'room_id': r.id, 'ai': 'codex', 'status': 'running', 'tools': {}})
    proxy = detached_jobs._DetachedRoomProxy({'room_id': r.id, 'ai': 'codex', 'tools': {}}, str(job_path))
    ev = {'tool': 'read_file src/app.py', 'live': 'reading file'}
    proxy.push_live('codex', ev)
    assert 'tool' not in ev and 'live' not in ev, ev
    proxy.push_live('codex', {'answer_item': 'msg-1', 'answer_delta': 'hello '})
    time.sleep(0.4)
    proxy.push_live('codex', {'answer_item': 'msg-1', 'answer_delta': 'world'})

    r.live['codex'] = {'text': '', 'time': '', 'since': time.time()}
    emitted = []
    def fake_live(rr):
        emitted.append(dict(rr))
        r.push_live('codex', rr)
    # Trigger a single non-blocking poll cycle by marking done right after first read via watcher
    orig_sleep = time.sleep
    calls = {'n': 0}
    def finish_after_first_poll(sec):
        calls['n'] += 1
        d = read_json(str(job_path))
        d['status'] = 'done'
        write_json(str(job_path), d)
    with patch.object(detached_jobs.time, 'sleep', side_effect=finish_after_first_poll):
        state, _ = detached_jobs.wait_for_job(str(job_path), on_live=fake_live, poll_interval=0.01)
    assert state == 'done'
    assert r.live['codex'].get('answer') == 'hello world', r.live['codex']
    assert 'read_file src/app.py' in r.live['codex'].get('details', ''), r.live['codex']
    r.live.pop('codex', None)

    # 2. allow_send_paths round-trip from worker result lets send_file accept outside image
    img = Path(ext_dir) / 'codex_gen.png'
    img.write_bytes(b'\x89PNG\r\n\x1a\nfake')
    jp2 = Path(detached_jobs.jobs_dir(r.dir)) / 'job_gen.json'
    write_json(str(jp2), {
        'id': 'job_gen', 'room_id': r.id, 'ai': 'codex', 'status': 'done',
        'mode': 'discuss', 'upto': -1, 'ver': 0,
        'result': {'ok': True, 'text': f'generated\n【发送】{img}', 'sid': 'x-1', 'edits': [], 'ctx': None,
                   'allowed_send_paths': [str(img)]},
    })
    assert detached_jobs.apply_job_result(r, str(jp2), read_json(str(jp2))) is True
    assert any(m.get('attachments') for m in r.messages), r.messages

    # 3. _reattach_watcher notifies turn_ready waiters and releases guard turn
    f = Path(wd) / 'a.txt'
    f.write_text('x', encoding='utf-8')
    guard.guard.touch((r.id, 'codex'), str(f), r.title())
    jp3 = Path(detached_jobs.jobs_dir(r.dir)) / 'job_reattach.json'
    write_json(str(jp3), {
        'id': 'job_reattach', 'room_id': r.id, 'ai': 'codex', 'status': 'running', 'pid': 999999,
        'mode': 'discuss', 'upto': -1, 'ver': 0, 'source_message': None,
    })
    woken = threading.Event()
    def waiter():
        with r.turn_ready:
            if r.turn_ready.wait_for(lambda: 'codex' not in r.state['running'], timeout=5):
                woken.set()
    with patch.object(detached_jobs, 'wait_for_job', return_value=('cancelled', read_json(str(jp3)))):
        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        time.sleep(0.05)
        detached_jobs._reattach_watcher(r, str(jp3), read_json(str(jp3)))
        assert woken.wait(timeout=4), 'turn_ready condition was not notified'
    deadline = time.time() + 2
    while time.time() < deadline and guard.guard.listing(r.id):
        time.sleep(0.02)
    assert guard.guard.listing(r.id) == [], f'guard turn lock was not released: {guard.guard.listing(r.id)}'

    # 4. Claude precomputed plugins & session_named avoid claude_plugins() subprocess and duplicate -n
    agents.named[('claude', 'c-sid-1')] = r.session_name()
    dummy_proc = type('Proc', (), {'pid': 43210, 'wait': lambda self: 0})()
    with patch.object(agents, 'claude_plugins', return_value=[{'id': 'p1@m', 'enabled': True, 'hooks': False, 'synced': False}]) as cp_mock, \
         patch.object(detached_jobs.subprocess, 'Popen', return_value=dummy_proc):
        with agents._disc_lock:
            agents._disc_cache.pop(('cplug', r.workdir()), None)
        jp4 = detached_jobs.spawn_job(r, 'claude', 'hi', 'c-sid-1', [], 'discuss', upto=-1, ver=0, pre_tree=None, t0=time.time())
        assert cp_mock.call_count == 1
        d4 = read_json(jp4)
        assert d4['claude_enabled_plugins'] == {'p1@m': True}
        assert d4['session_named'] is True
    with patch.object(agents, 'claude_plugins', side_effect=AssertionError('should not call claude_plugins in worker')):
        proxy4 = detached_jobs._DetachedRoomProxy(d4, jp4)
        st = json.loads(agents.claude_settings(proxy4, 'discuss', 'k'))
        assert st['enabledPlugins'] == {'p1@m': True}
    agents.named.pop(('claude', 'c-sid-1'), None)
    r.close()
''')


if __name__ == '__main__':
    unittest.main()
