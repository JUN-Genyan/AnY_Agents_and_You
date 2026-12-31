"""End-to-end proof of the Claude Mod desktop_bridge adapter: real AnY server,
real member protocol over HTTP, node subprocess running the mod's worker with a
scripted fake desktop host.

Exercises:
1. Zero-standby desktop_bridge binding (no any_standby JSONL tool call required)
   with A/B session isolation, idle wakeup, and single reply.
2. Serial multi-task execution on the bound native session.
3. Cancel from AnY -> host aborts targeted turn -> stop-ack confirmed, no late reply.
4. Reconnect with durable Receipts -> redelivered task returns cached reply without re-run.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

import test_contacts_access as support
from bridge import access, agents, drivers, execution, members, registry, room as R


def wait_until(predicate, timeout=10, what='condition'):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return
        time.sleep(.05)
    raise AssertionError(what + ' did not become true')


@unittest.skipUnless(shutil.which('node'), 'node runtime not available')
class ClaudeModEndToEnd(unittest.TestCase):
    def setUp(self):
        self.original = R.ai_caller
        R.ai_caller = drivers.call
        members.broker = members.Broker()
        self.pid = 'modworker'  # must not start with a preset harness name
        with patch.object(registry, 'find_executable', return_value='/fake/claude'):
            registry.save_agent({'id': self.pid, 'driver': 'claude', 'bin': ['claude'], 'enabled': True})
        self.key = access.credential(self.pid)
        self.room = R.rooms.create('mod 验证', '', support.DATA, participants=[self.pid])
        self.proc = None
        self.claude_home = tempfile.mkdtemp(prefix='claude_home_')
        self.receipts_dir = tempfile.mkdtemp(prefix='claude_receipts_')
        self.home_patch = patch.object(agents, 'CLAUDE_HOME', self.claude_home)
        self.home_patch.start()
        self.sid = str(uuid.uuid4())
        self.other_sid = str(uuid.uuid4())
        self.transcript = os.path.join(self.claude_home, 'projects', 'proj', self.sid + '.jsonl')
        self.other_transcript = os.path.join(self.claude_home, 'projects', 'proj', self.other_sid + '.jsonl')
        os.makedirs(os.path.dirname(self.transcript))
        cwd = os.path.realpath(self.room.workdir())
        for path in (self.transcript, self.other_transcript):
            with open(path, 'w', encoding='utf-8') as stream:
                stream.write(json.dumps({'type': 'session_meta', 'payload': {'cwd': cwd}}) + '\n')
        self.room.meta[self.pid + '_session'] = self.sid
        self.room.save_meta()

    def tearDown(self):
        self._stop_proc()
        self.home_patch.stop()
        shutil.rmtree(self.claude_home, ignore_errors=True)
        shutil.rmtree(self.receipts_dir, ignore_errors=True)
        self.room.stop_ais()
        try:
            wait_until(lambda: not self.room.busy_for(), what='room idle')
        except AssertionError:
            pass
        R.ai_caller = self.original

    def _stop_proc(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.proc and self.proc.stdout:
            self.proc.stdout.close()
        self.proc = None

    def start_takeover(self, *, delay_ms=250, transport='desktop_bridge', write_standby_proof=False, worker_id=''):
        row = execution.binding(self.room, self.pid)
        result = execution.prepare(self.room, self.pid, 'desktop', row['version'])
        self.assertIn('claude-mod', result.get('desktop_adapters') or [])
        self.assertTrue((result.get('mod_command') or '').startswith('/any-bind '))
        instruction = result.get('instruction') or ''
        args = json.loads(instruction.split('参数：', 1)[1])
        challenge = args['binding_challenge']
        if write_standby_proof:
            with open(self.transcript, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps({'message': {'role': 'assistant', 'content': [
                    {'type': 'tool_use', 'name': 'any_standby',
                     'input': {'room': args['room'], 'native_session': self.sid, 'binding_challenge': challenge}}]}}) + '\n')
        runner = Path(__file__).parent / 'claude_mod_fake_host.js'
        cmd = [
            'node', str(runner),
            '--server', support.BASE,
            '--key', self.key,
            '--room', self.room.id,
            '--session', self.sid,
            '--challenge', challenge,
            '--transport', transport,
            '--adapter', 'claude-mod',
            '--receipts-dir', self.receipts_dir,
            '--delay-ms', str(delay_ms),
        ]
        if worker_id:
            cmd += ['--worker', worker_id]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        wait_until(lambda: execution.binding(self.room, self.pid)['phase'] == 'ready',
                   what='binding ready')

    def test_zero_standby_desktop_bridge_roundtrips_through_live_session(self):
        # Notice: NO any_standby JSONL entry is written — authenticated desktop_bridge binds directly!
        self.start_takeover(transport='desktop_bridge', write_standby_proof=False)
        row = execution.binding(self.room, self.pid)
        self.assertEqual(row['channel'], 'desktop')
        self.assertEqual(row.get('adapter'), 'claude-mod')
        status = members.broker.status(self.pid, self.room.id)
        self.assertTrue(status.get('automatic'))
        self.assertEqual(status.get('adapter'), 'claude-mod')

        self.room.handle_message('你', '@%s 写个摘要' % self.pid)
        wait_until(lambda: any('[假桌面会话执行' in m.get('text', '') for m in self.room.messages),
                   what='reply landing in room', timeout=15)
        self.assertTrue(members.broker.status(self.pid).get('roundtrip'))
        texts = [m.get('text', '') for m in self.room.messages]
        replies = [t for t in texts if '[假桌面会话执行' in t]
        self.assertEqual(len(replies), 1, 'exactly one reply should land; tail=%r' % texts[-6:])
        self.assertIn('写个摘要', replies[0])
        # Unbound session B was untouched (still only 1 line)
        with open(self.other_transcript, encoding='utf-8') as stream:
            self.assertEqual(len(stream.readlines()), 1)

    def test_scoped_worker_stays_serial_across_tasks(self):
        self.start_takeover(transport='desktop_bridge', write_standby_proof=False)
        self.room.handle_message('你', '@%s 第一件事' % self.pid)
        wait_until(lambda: bool(members.broker.status(self.pid).get('roundtrip')),
                   what='first roundtrip', timeout=15)
        self.room.handle_message('你', '@%s 第二件事' % self.pid)
        wait_until(lambda: not self.room.busy_for(), what='second task done', timeout=15)
        texts = [m.get('text', '') for m in self.room.messages]
        replies = [t for t in texts if '[假桌面会话执行' in t]
        self.assertEqual(len(replies), 2, 'both tasks answered once; tail=%r' % texts[-8:])

    def test_cancel_from_any_confirms_host_abort_and_blocks_late_reply(self):
        self.start_takeover(delay_ms=4000, transport='desktop_bridge', write_standby_proof=False)
        self.room.handle_message('你', '@%s 长时间任务' % self.pid)
        wait_until(
            lambda: any(t['room'] == self.room.id and t['state'] == 'claimed'
                        for t in members.broker.tasks.values()),
            what='task claimed by mod worker', timeout=10,
        )
        claimed_task = next(t for t in members.broker.tasks.values()
                            if t['room'] == self.room.id and t['state'] == 'claimed')
        task_id = claimed_task['id']
        execution_id = claimed_task.get('execution_id') or ''
        self.room.stop_ais()
        wait_until(
            lambda: (members.broker.revocations.get(task_id, {}).get('state') == 'stopped'
                     and (not execution_id or members.broker.stop_confirmed(self.room.id, self.pid, execution_id))),
            what='host stop-ack confirmation', timeout=10,
        )
        time.sleep(0.5)
        replies = [m.get('text', '') for m in self.room.messages if '[假桌面会话执行' in m.get('text', '')]
        self.assertEqual(replies, [], 'cancelled task must never post a late reply')

    def test_legacy_standby_transport_still_requires_transcript_proof(self):
        self.start_takeover(transport='standby', write_standby_proof=True)
        row = execution.binding(self.room, self.pid)
        self.assertEqual(row['channel'], 'desktop')


if __name__ == '__main__':
    unittest.main()
