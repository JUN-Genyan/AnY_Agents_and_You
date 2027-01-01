"""Quiet Agent inputs and one-step contact removal, using isolated data only."""
import copy
import os
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_contacts_access import DATA, R, access, agents, call, common, registry


class SimplifiedWorkflows(unittest.TestCase):
    def setUp(self):
        self.pid = 'cleanup-agent'
        registry.save_agent({'id': self.pid, 'driver': 'external', 'enabled': True})
        self.key = access.credential(self.pid)
        self.a = R.rooms.create('delete contact a', '', DATA, participants=[self.pid, 'claude'])
        self.b = R.rooms.create('delete contact b', '', DATA, participants=[self.pid])

    def test_delete_detaches_loaded_unloaded_archived_and_trashed_rooms(self):
        self.a.add_message(self.pid, 'keep historical reply')
        R.set_archived(self.b.id, True)
        R.rooms.unload(self.b.id)
        trash = R.rooms.create('contact in trash', '', DATA, participants=[self.pid])
        self.assertTrue(R.trash_meeting(trash.id)[0])
        code, result = call('/api/agents/remove', {'id': self.pid}, owner=True)
        self.assertEqual(code, 200, result)
        self.assertIsNone(registry.get(self.pid))
        self.assertIsNone(access.identify(self.key))
        self.assertNotIn(self.pid, self.a.ais)
        self.assertEqual(self.a.messages[-1]['text'], 'keep historical reply')
        for base in (common.MEET_DIR, common.TRASH_DIR):
            for row in R.scan(base):
                meta = common.read_json(os.path.join(base, row['id'], 'meeting.json'))
                self.assertNotIn(self.pid, meta.get('participants', []))

    def test_busy_target_refuses_without_partial_detach(self):
        self.a.state['running'].append(self.pid)
        try:
            self.assertEqual(call('/api/agents/remove', {'id': self.pid}, owner=True)[0], 409)
            self.assertIn(self.pid, self.a.ais)
            self.assertIn(self.pid, self.b.ais)
            self.assertEqual(access.identify(self.key), self.pid)
        finally:
            self.a.state['running'].clear()

    def test_other_agent_running_does_not_prevent_contact_removal(self):
        self.a.state['running'].append('claude')
        try:
            self.assertEqual(call('/api/agents/remove', {'id': self.pid}, owner=True)[0], 200)
            self.assertEqual(self.a.state['running'], ['claude'])
            self.assertEqual(self.a.ais, ['claude'])
        finally:
            self.a.state['running'].clear()

    def test_failed_metadata_write_rolls_back_and_preserves_contact(self):
        original = R.write_json
        calls = 0

        def fail_once(path, value):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError('fixture disk failure')
            return original(path, value)

        before = copy.deepcopy(self.a.meta)
        with patch.object(R, 'write_json', side_effect=fail_once):
            self.assertEqual(call('/api/agents/remove', {'id': self.pid}, owner=True)[0], 500)
        self.assertEqual(self.a.meta, before)
        self.assertEqual(common.read_json(os.path.join(self.a.dir, 'meeting.json')), before)
        self.assertIsNotNone(registry.get(self.pid))
        self.assertEqual(access.identify(self.key), self.pid)

    def test_claude_rules_are_system_instructions_not_chat_text(self):
        prompt = self.a.build_prompt('claude')[0]
        self.assertNotIn('本会话授予你的权限', prompt)
        self.assertNotIn(common.BRIDGE_RULES, prompt)
        cmd = agents.build_cmd('claude', 'discuss', None, ['claude'], room=self.a)
        self.assertIn('--append-system-prompt', cmd)
        self.assertIn('false 表示禁止', cmd[cmd.index('--append-system-prompt') + 1])
        self.assertNotIn('还没写目标', prompt)

    def test_cleanup_does_not_hold_room_and_credential_locks(self):
        from bridge import members

        def cleanup(pid):
            completed = threading.Event()

            def concurrent_reader():
                R.rooms.listing()
                access.identify(self.key)
                completed.set()

            reader = threading.Thread(target=concurrent_reader, daemon=True)
            reader.start()
            self.assertTrue(completed.wait(2), 'cleanup must not block concurrent room/credential readers')
            reader.join()

        with patch.object(members.broker, 'stop_standby', side_effect=cleanup):
            self.assertEqual(call('/api/agents/remove', {'id':self.pid}, owner=True)[0], 200)

    def test_deleting_contact_keeps_other_contact_credentials(self):
        registry.save_agent({'id':'keep-agent','driver':'external','enabled':True})
        other_key = access.credential('keep-agent')
        self.assertEqual(call('/api/agents/remove', {'id':self.pid}, owner=True)[0], 200)
        self.assertEqual(access.identify(other_key), 'keep-agent')

    def test_codex_start_and_resume_receive_developer_instructions(self):
        class Captured(Exception):
            pass

        for sid, method in [(None, 'thread/start'), ('existing', 'thread/resume')]:
            server = agents.CodexServer()
            with patch.object(server, 'ensure'), patch.object(server, 'request', side_effect=Captured) as request:
                with self.assertRaises(Captured):
                    server.run_turn(sid, 'hello', [], 'discuss', '', '', [], {}, instructions='private rules')
            self.assertEqual(request.call_args.args[0], method)
            self.assertEqual(request.call_args.args[1]['developerInstructions'], 'private rules')

    def test_codex_writer_conflict_releases_the_process_and_preserves_the_binding(self):
        server = agents.CodexServer()
        with (patch.object(server, 'ensure'),
              patch.object(server, 'request', side_effect=RuntimeError('already has an active writer')) as request,
              patch.object(server, 'stop') as stop):
            ok, message, sid = server.run_turn('existing', 'hello', [], 'discuss', '', '', [], {})
        self.assertFalse(ok)
        self.assertIn('正被另一个 Codex 实例写入', message)
        self.assertEqual(sid, 'existing')
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0], 'thread/resume')
        stop.assert_called_once_with(graceful=True)

    def test_codex_config_change_closes_the_old_executor_without_locking_up(self):
        old = agents.CodexServer(['old'], {})
        room = SimpleNamespace(codex=old)
        with patch.object(agents, 'codex_launch', return_value=(['new'], {})):
            worker = threading.Thread(target=agents.codex_for, args=(room, 'work'), daemon=True)
            worker.start()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertIsNot(room.codex, old)
        self.assertEqual(room.codex.cmd, ['new'])

    def test_background_activity_uses_loaded_rooms_without_scanning_history(self):
        route = '/api/server/activity'
        self.assertEqual(call(route)[0], 403)
        with patch.object(R.rooms, 'listing', side_effect=AssertionError('must not scan room history')):
            self.assertEqual(call(route, owner=True), (200, {'busy': False}))
            self.a.state['running'].append(self.pid)
            try:
                self.assertEqual(call(route, owner=True), (200, {'busy': True}))
            finally:
                self.a.state['running'].remove(self.pid)

    def test_generic_stateless_prompt_uses_short_rules(self):
        registry.save_agent({'id':'short-cli', 'driver':'cli', 'bin':[sys.executable], 'context':'full'})
        room = R.rooms.create('short prompt', '', DATA, participants=['short-cli'])
        room.add_message('你', 'hello')
        prompt = room.build_prompt('short-cli')[0]
        self.assertIn('hello', prompt)
        self.assertIn('讨论模式，只读', prompt)
        self.assertNotIn(common.BRIDGE_RULES, prompt)
        self.assertLess(len(prompt), 400)

    def test_unchanged_stateful_rules_are_not_repeated(self):
        registry.save_agent({'id':'short-cli', 'driver':'cli', 'bin':[sys.executable], 'context':'delta'})
        room = R.rooms.create('delta prompt', '', DATA, participants=['short-cli'])
        room.meta['short-cli_session'] = 'native-session'
        room.meta['instruction_seen'] = {'short-cli':room.instruction_signature('short-cli')}
        prompt = room.build_prompt('short-cli')[0]
        self.assertNotIn('【AnY】', prompt)
        room.meta['permissions'] = {'short-cli':{'post':False}}
        self.assertIn('【AnY】', room.build_prompt('short-cli')[0])

    def test_onboarding_note_and_harness_use_the_client_language(self):
        registry.save_agent({'id': 'prompt-agent', 'driver': 'cli', 'bin': [sys.executable], 'context': 'delta'})
        room = R.rooms.create('First conversation', '', DATA, participants=[])
        ok, error = room.set_members(['prompt-agent'], {})
        self.assertTrue(ok, error)
        note = room.store.messages()[-1]
        self.assertTrue(note['quiet'])
        self.assertIn('新加入：prompt-agent', note['text'])
        self.assertIn('Joined: prompt-agent', note['text_en'])

        def send(text, ui_lang, request_id='test-language'):
            return call(f'/api/r/{room.id}/send', {
                'text': text, 'request_id': request_id, 'ui_lang': ui_lang,
            }, owner=True)

        with patch.object(type(room), 'enqueue'):
            status, response = send('@prompt-agent', 'en')
            self.assertEqual(status, 200, response)
            # Retrying after a UI language switch preserves the language of the original send.
            self.assertEqual(send('@prompt-agent', 'zh'), (status, response))
            room.turn_sources['prompt-agent'] = response['id']
            prompt, _, _, _ = room.build_prompt('prompt-agent')
            self.assertIn('Discuss mode (read-only)', prompt)
            self.assertIn('reply in English', prompt)
            self.assertIn('[User] @prompt-agent', prompt)
            self.assertNotIn('新加入', prompt)
            self.assertNotIn('讨论模式', prompt)
            room.meta['instruction_seen'] = {'prompt-agent': room.instruction_signature('prompt-agent')}
            room.meta['prompt-agent_session'] = 'previous-run'

            status, response = send('@prompt-agent 请用中文解释', 'en', 'explicit-language')
            self.assertEqual(status, 200, response)
            room.turn_sources['prompt-agent'] = response['id']
            prompt, _, _, _ = room.build_prompt('prompt-agent')
            self.assertIn("Follow the user's explicit reply-language request", prompt)
            self.assertIn('[User] @prompt-agent 请用中文解释', prompt)

            status, response = send('@prompt-agent', 'zh', 'changed-language')
            self.assertEqual(status, 200, response)
            room.turn_sources['prompt-agent'] = response['id']
            prompt, _, _, _ = room.build_prompt('prompt-agent')
            self.assertIn('讨论模式，只读', prompt)
            self.assertIn('默认用中文回复', prompt)


if __name__ == '__main__':
    unittest.main()
