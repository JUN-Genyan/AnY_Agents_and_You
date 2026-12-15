"""End-to-end proof of the Claude mod prototype: real AnY server, real member
protocol over HTTP, node subprocess running the mod's worker with a scripted
fake desktop host. Exercises the full desktop-takeover ceremony: user-initiated
prepare, transcript proof, scoped registration, dispatch, reply, roundtrip."""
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
        self.pid = 'modworker'  # must not start with a preset harness name: mentions match registered ids, and 'claude…' would resolve to the preset 'claude'
        with patch.object(registry, 'find_executable', return_value='/fake/claude'):
            registry.save_agent({'id': self.pid, 'driver': 'claude', 'bin': ['claude'], 'enabled': True})
        self.key = access.credential(self.pid)
        self.room = R.rooms.create('mod 验证', '', support.DATA, participants=[self.pid])
        self.proc = None
        # Fake native-session transcript home, patched over agents.CLAUDE_HOME so
        # native_session.locate/prove read our crafted log.
        self.claude_home = tempfile.mkdtemp(prefix='claude_home_')
        self.home_patch = patch.object(agents, 'CLAUDE_HOME', self.claude_home)
        self.home_patch.start()
        self.sid = str(uuid.uuid4())
        self.transcript = os.path.join(self.claude_home, 'projects', 'proj', self.sid + '.jsonl')
        os.makedirs(os.path.dirname(self.transcript))
        cwd = os.path.realpath(self.room.workdir())
        with open(self.transcript, 'w', encoding='utf-8') as stream:
            stream.write(json.dumps({'type': 'session_meta', 'payload': {'cwd': cwd}}) + '\n')
        self.room.meta[self.pid + '_session'] = self.sid
        self.room.save_meta()

    def tearDown(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.proc and self.proc.stdout:
            self.proc.stdout.close()
        self.home_patch.stop()
        shutil.rmtree(self.claude_home, ignore_errors=True)
        self.room.stop_ais()
        try:
            wait_until(lambda: not self.room.busy_for(), what='room idle')
        except AssertionError:
            pass
        R.ai_caller = self.original

    def node_output(self):
        if self.proc and self.proc.stdout:
            try:
                return self.proc.stdout.read() or ''
            except Exception:
                return ''
        return ''

    def start_takeover(self):
        """User initiates desktop takeover in the room; the challenge is pasted
        into the native session (here: written into the fake transcript, the way
        an any_standby tool call would record it); the mod worker then registers
        scoped and the binding becomes ready."""
        row = execution.binding(self.room, self.pid)
        result = execution.prepare(self.room, self.pid, 'desktop', row['version'])
        instruction = result.get('instruction') or ''
        args = json.loads(instruction.split('参数：', 1)[1])
        challenge = args['binding_challenge']
        with open(self.transcript, 'a', encoding='utf-8') as stream:
            stream.write(json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'tool_use', 'name': 'any_standby',
                 'input': {'room': args['room'], 'native_session': self.sid, 'binding_challenge': challenge}}]}}) + '\n')
        runner = Path(__file__).parent / 'claude_mod_fake_host.js'
        self.proc = subprocess.Popen(
            ['node', str(runner), '--server', support.BASE, '--key', self.key,
             '--room', self.room.id, '--session', self.sid, '--challenge', challenge],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        wait_until(lambda: execution.binding(self.room, self.pid)['phase'] == 'ready',
                   what='binding ready')

    def test_takeover_then_task_roundtrips_through_live_session(self):
        self.start_takeover()
        row = execution.binding(self.room, self.pid)
        self.assertEqual(row['channel'], 'desktop')
        self.assertTrue(members.broker.status(self.pid, self.room.id).get('automatic'))
        self.room.handle_message('你', '@%s 写个摘要' % self.pid)
        wait_until(lambda: any('[假桌面会话执行]' in m.get('text', '') for m in self.room.messages),
                   what='reply landing in room', timeout=15)
        self.assertTrue(members.broker.status(self.pid).get('roundtrip'))
        texts = [m.get('text', '') for m in self.room.messages]
        replies = [t for t in texts if '[假桌面会话执行]' in t]
        self.assertTrue(replies, 'fake host reply should land in the room; tail=%r' % texts[-6:])
        self.assertIn('写个摘要', replies[-1])

    def test_scoped_worker_stays_serial_across_tasks(self):
        self.start_takeover()
        self.room.handle_message('你', '@%s 第一件事' % self.pid)
        wait_until(lambda: bool(members.broker.status(self.pid).get('roundtrip')),
                   what='first roundtrip', timeout=15)
        self.room.handle_message('你', '@%s 第二件事' % self.pid)
        wait_until(lambda: not self.room.busy_for(), what='second task done', timeout=15)
        texts = [m.get('text', '') for m in self.room.messages]
        replies = [t for t in texts if '[假桌面会话执行]' in t]
        self.assertGreaterEqual(len(replies), 2, 'both tasks answered; tail=%r' % texts[-8:])


if __name__ == '__main__':
    unittest.main()
