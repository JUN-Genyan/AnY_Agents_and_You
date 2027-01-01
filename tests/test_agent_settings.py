"""Owner-facing Agent forms persist and reach runtime; tests use isolated fake agents."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_contacts_access as support
from bridge import access, agent_settings, agents, connections, install, registry, room as R

DATA = support.DATA
call = support.call


class AgentSettings(unittest.TestCase):
    def setUp(self):
        self.settings_path = Path(DATA, 'agent_settings.json')
        if self.settings_path.exists():
            self.settings_path.unlink()
        self.spec = {'id':'editable', 'driver':'cli', 'bin':[sys.executable], 'label':'Editable',
                     'models':['fast','reasoning'], 'efforts':['low','high'], 'default':['reasoning','high'],
                     'model_efforts':{'fast':[], 'reasoning':['low','high']},
                     'env':{'PRIVATE_VARIABLE':'secret-env'}, 'parse':{'type':'json','text':'text'},
                     'args':{'new':['fake.py','{prompt}'], 'model':['--model','{model}'], 'effort':['--effort','{effort}']}}
        registry.save_agent(self.spec)
        registry.load()
        for room in R.rooms.all():
            room.state['running'].clear()
            room.state['queued'].clear() if isinstance(room.state.get('queued'), list) else None

    def config(self, pid='editable'):
        status, data = call('/api/agents/config?id='+pid, owner=True)
        self.assertEqual(status, 200, data)
        return data

    def save(self, changes, pid='editable', revision=None):
        return call('/api/agents/config', {'id':pid, 'revision':revision or self.config(pid)['revision'],
                                         'changes':changes}, owner=True)

    def test_owner_only_and_no_credential_or_environment_in_view(self):
        registry.save_agent({'id':'viewer','driver':'external','enabled':True})
        key = access.credential('viewer')
        self.assertEqual(call('/api/agents/config?id=editable', key=key)[0], 403)
        self.assertEqual(call('/api/agents/config', {'id':'editable','changes':{}}, key=key)[0], 403)
        text = json.dumps(self.config())
        self.assertNotIn('secret-env', text)
        self.assertNotIn(key, text)
        self.assertNotIn('token', self.config()['values'])

    def test_antigravity_desktop_is_an_explicit_separate_member(self):
        desktop = {"host": "antigravity", "path": sys.executable, "mcp_path": str(Path(DATA, "panel.json"))}
        registry.save_agent(dict(self.spec, id="antigravity", desktop=desktop))
        key = access.credential("antigravity")
        room = R.rooms.create("keep CLI", "", DATA, participants=["antigravity"])
        api = "/api/agents/config/desktop"
        with patch("bridge.model_catalog.capabilities", return_value={}):
            params = {"id": "antigravity", "revision": self.config("antigravity")["revision"]}
            self.assertEqual(call(api, params, key=key)[0], 403)
            self.assertEqual(call(api, dict(params, revision="stale"), owner=True)[0], 400)
            code, data = call(api, params, owner=True)
            self.assertEqual(code, 200, data)
            target = data["id"]
            self.assertEqual(target, "antigravity_desktop")
            self.assertEqual(call(api, params, owner=True)[1]["id"], target)
            self.assertEqual(registry.get(target)["driver"], "external")
            self.assertIs(registry.get(target)["default_join"], False)
            self.assertEqual(registry.get("antigravity")["driver"], "cli")
            self.assertNotIn(target, room.ais)
            self.assertEqual(access.identify(key), "antigravity")
            self.assertEqual(self.config(target)["values"]["desktop"], desktop)
            message = agent_settings.install_mcp(target, False, self.config(target)["revision"])
            self.assertIn("自动接听", message)
            self.assertNotIn("/any_standby", message)
            new_key = json.loads(Path(desktop["mcp_path"]).read_text("utf8"))["mcpServers"]["ai-bridge"]["headers"]["Authorization"][7:]
            self.assertEqual(access.identify(new_key), target)
            self.assertEqual(access.identify(key), "antigravity")

    def test_cursor_scan_preserves_cli_and_sets_up_the_desktop_member(self):
        from bridge import discovery
        desktop = {"host": "cursor", "path": sys.executable, "mcp_path": str(Path(DATA, "cursor-panel.json"))}
        registry.save_agent(dict(self.spec, id="cursor", desktop=desktop))
        key = access.credential("cursor")
        saved = {"id": "cursor", "present": True, "options": ["cli","mcp"], "via": "cli", "has_desktop": True}
        with patch.dict(discovery._state, items=[saved]), patch("bridge.model_catalog.capabilities", return_value={}):
            prepared = discovery.prepare("cursor", "mcp")
            target = prepared["id"]
            self.assertEqual(target, "cursor_desktop")
            self.assertEqual(discovery.prepare("cursor", "mcp")["id"], target)
            self.assertEqual(self.config(target)["values"]["desktop"], desktop)
            self.assertEqual(registry.get("cursor")["driver"], "cli")
            self.assertFalse(registry.get(target)["default_join"])
            message = agent_settings.install_mcp(target, False, self.config(target)["revision"])
            self.assertIn("any_desktop", message)
            self.assertIn("any_standby", message)
            self.assertEqual(access.identify(key), "cursor")
            self.assertEqual(call("/api/members/standby/stop", {"id": target}, key=key)[0], 403)

    def test_reopen_edit_preserves_driver_parser_env_and_session(self):
        room = R.rooms.create('settings session', '', DATA, participants=['editable'])
        room.meta['editable_session'] = 'native-session'
        status, result = self.save({'label':'Changed', 'args':dict(self.spec['args'], base=['--profile','has spaces'])})
        self.assertEqual(status, 200, result)
        self.assertEqual(self.config()['values']['label'], 'Changed')
        self.assertEqual(self.save({'label':'Changed again'})[0], 200)
        registry.load()
        self.assertEqual(registry.get('editable')['label'], 'Changed again')
        self.assertEqual(registry.get('editable')['env']['PRIVATE_VARIABLE'], 'secret-env')
        self.assertEqual(registry.get('editable')['parse']['text'], 'text')
        self.assertEqual(registry.get('editable')['driver'], 'cli')
        self.assertEqual(room.meta['editable_session'], 'native-session')

    def test_builtin_path_and_defaults_reach_actual_command(self):
        status, result = self.save({'bin':[sys.executable], 'default':['custom-model','high'],
                                    'args':{'base':['--profile','my profile']}}, 'claude')
        self.assertEqual(status, 200, result)
        self.assertEqual(agents.agent_executable('claude'), [sys.executable])
        self.assertEqual(agents.ROOM_DEFAULTS['claude'], ('custom-model','high'))
        room = R.rooms.create('builtin preference', '', DATA, participants=['claude'])
        self.assertEqual(room.effective_models('claude'), ('custom-model','high'))
        room.meta['models']['claude'] = {'model':'room-model','effort':'low'}
        self.assertEqual(room.effective_models('claude'), ('room-model','low'))
        command = agents.build_cmd('claude','discuss','native',[sys.executable],model='custom-model',effort='high')
        self.assertEqual(command[:3], [sys.executable,'--profile','my profile'])
        self.assertIn('custom-model', command)
        self.assertIn('native', command)

    def test_codex_launch_uses_configured_executable_and_arguments(self):
        self.assertEqual(self.save({'bin':[sys.executable], 'args':{'base':['--profile','changed']}},'codex')[0],200)
        with patch.object(agents,'codex_mcp_names',return_value=[]), patch.object(agents,'codex_plugins',return_value=[{'id':'plugins'}]), patch.object(agents,'plugin_on',return_value=True):
            command, _ = agents.codex_launch(None,'discuss')
        self.assertEqual(command[:3], [sys.executable,'--profile','changed'])
        self.assertIn('app-server',command)

    def test_codex_first_turn_uses_cojam_default_model_and_effort(self):
        status, result = self.save({"bin": [sys.executable], "default": ["gpt-6.2-sol", "medium"]}, "codex")
        self.assertEqual(status, 200, result)
        room = R.rooms.create("Codex 默认模型", "", DATA, participants=["codex"])
        with patch.object(agents, "CODEX_BACKEND", "appserver"), \
             patch.object(agents, "call_codex_appserver", return_value=(True, "收到", "new-thread")) as call:
            ok, _, sid, _ = agents.call_ai("codex", "测试", room=room)
        self.assertTrue(ok)
        self.assertEqual(sid, "new-thread")
        self.assertIsNone(call.call_args.args[2])
        self.assertEqual(call.call_args.args[5:7], ("gpt-6.2-sol", "medium"))

    def test_missing_program_settings_remain_editable(self):
        missing = str(Path(DATA,'not installed.exe'))
        self.assertEqual(self.save({'bin':[missing]})[0],200)
        self.assertFalse(self.config()['enabled'])
        self.assertEqual(self.save({'bin':[sys.executable]})[0],200)
        self.assertTrue(self.config()['enabled'])

    def test_stale_revision_and_busy_room_cannot_overwrite(self):
        old = self.config()['revision']
        self.assertEqual(self.save({'label':'first'})[0],200)
        self.assertEqual(self.save({'label':'stale'},revision=old)[0],409)
        room = R.rooms.create('busy settings', '', DATA, participants=['editable'])
        room.state['running'].append('editable')
        try:
            self.assertEqual(self.save({'label':'busy'})[0],409)
        finally:
            room.state['running'].clear()
        self.assertEqual(self.config()['values']['label'],'first')

    def test_invalid_changes_do_not_write(self):
        for change in [{'driver':'external'}, {'id':'other'}, {'args':{'new':'not a list'}},
                       {'default':['fast','high']}, {'default_permissions':{'admin':True}},
                       {'desktop':{'path':'relative.exe'}}, {'model_efforts':{'reasoning':['bad effort']}}]:
            with self.subTest(change=change):
                self.assertEqual(self.save(change)[0],400)
                self.assertFalse(self.settings_path.exists())

    def test_write_failure_retains_previous_settings(self):
        self.assertEqual(self.save({'label':'kept'})[0],200)
        original = self.settings_path.read_bytes()
        with patch.object(agent_settings,'write_json',side_effect=PermissionError('locked')):
            self.assertEqual(self.save({'label':'lost'})[0],500)
        self.assertEqual(self.settings_path.read_bytes(),original)
        self.assertEqual(self.config()['values']['label'],'kept')

    def test_default_join_and_permissions_only_affect_new_memberships(self):
        old = R.rooms.create('old settings', '', DATA, participants=['editable'])
        before = copy.deepcopy(old.meta['permissions'])
        changes = {'default_join':True,'default_permissions':{'read':True,'post':True,'work':True,'trigger':False}}
        self.assertEqual(self.save(changes)[0],200)
        self.assertIn('editable', registry.default_participants())
        new = R.rooms.create('new settings', '', DATA, participants=['editable'])
        self.assertTrue(access.permissions(new,'editable')['work'])
        self.assertFalse(access.permissions(new,'editable')['trigger'])
        self.assertEqual(old.meta['permissions'],before)
        self.assertEqual(self.save({'default_join':False})[0],200)
        self.assertNotIn('editable',registry.default_participants())

    def test_membership_edit_and_leave_preserve_other_members(self):
        registry.save_agent({'id':'another','driver':'external','enabled':True})
        room = R.rooms.create('member preferences', '', DATA, participants=['editable','another'])
        room.set_members(['editable','another'], {'editable':{},'another':{'post':False,'work':True}})
        before = access.permissions(room,'another')
        path = '/api/r/'+support.quote(room.id)+'/invite'
        self.assertEqual(call(path,{'contact':'editable','joined':True,'permissions':{'post':False}},owner=True)[0],200)
        self.assertFalse(access.permissions(room,'editable')['post'])
        self.assertEqual(access.permissions(room,'another'),before)
        self.assertEqual(call(path,{'contact':'editable','joined':False,'permissions':{}},owner=True)[0],200)
        self.assertEqual(room.ais,['another'])
        self.assertEqual(access.permissions(room,'another'),before)

    def test_cli_change_invalidates_verification_but_rename_does_not(self):
        result = connections.check('editable')
        self.assertEqual(result['state'], 'ready')
        self.assertEqual(result['label_en'], 'Program launches')
        self.assertIn('first reply', result['detail_en'])
        self.assertEqual(self.save({'label':'Renamed'})[0],200)
        self.assertEqual(connections.status('editable')['state'],'ready')
        self.assertEqual(self.save({'args':dict(self.spec['args'],base=['--different'])})[0],200)
        self.assertEqual(connections.status('editable')['state'],'unchecked')

    def test_mcp_requests_and_cli_validation_keep_separate_evidence(self):
        key=access.credential('editable')
        self.assertEqual(connections.check('editable')['state'],'ready')
        connections.seen('editable',key,'mcp','desktop')
        self.assertEqual(connections.status('editable')['state'],'ready')
        connections.check('editable')
        evidence=json.loads(Path(DATA,'connections.json').read_text(encoding='utf-8'))['editable']
        self.assertIn('digest',evidence);self.assertIn('signature',evidence)

    def test_workbuddy_ai_preview_protects_existing_service_and_checks_key(self):
        from bridge import discovery
        hosts = {h["id"]: h for h in install.HOSTS}
        self.assertEqual(Path(hosts["workbuddy_ai"]["path"]).parent.name, ".workbuddy-ai")
        self.assertEqual(Path(hosts["workbuddy"]["path"]).parent.name, ".workbuddy")
        with patch("bridge.common.installed_app_names", return_value={"workbuddy ai 5.13.4"}):
            self.assertTrue(install.present(dict(hosts["workbuddy_ai"], detect=[])))
            self.assertFalse(install.present(dict(hosts["workbuddy"], detect=[])))
        for names, expected in [({"workbuddy"}, [True, False]), ({"workbuddy ai"}, [False, True]),
                                ({"workbuddy", "workbuddy ai"}, [True, True])]:
            found = [bool(discovery._find_desktop({"uninstall": hosts[h]["uninstall"]}, names))
                     for h in ("workbuddy", "workbuddy_ai")]
            self.assertEqual(found, expected)
        pid = "workbuddy_ai"
        path = Path(DATA, "workbuddy-ai-test.json")
        host = dict(hosts[pid], path=str(path), detect=[sys.executable])
        item = {"id": pid, "label": "WorkBuddy AI", "desktop_path": sys.executable, "present": True,
                "options": ["mcp"], "mcp_host": pid}
        with patch.dict(discovery._state, items=[item]), patch.object(install, "HOSTS", [host]):
            discovery.prepare(pid, "mcp")
            self.assertIsNone(registry.get(pid))
            config = self.config(pid)
            self.assertEqual(config["values"]["desktop"]["mcp_path"], str(path))
            revision = config["revision"]
            for original in ('{"note":"ai-bridge","mcpServers":[]}', '{"mcpServers":null}', '{bad json'):
                path.write_text(original, encoding="utf8")
                self.assertFalse(install.installed(host))
                with self.assertRaises(ValueError):
                    agent_settings.install_mcp(pid, True, revision)
                self.assertEqual(path.read_text("utf8"), original)
                self.assertIsNone(registry.get(pid))
            original = '{"mcpServers":{"ai-bridge":{"disabled":true,"url":"other"},"keep":{}}}'
            path.write_text(original, encoding="utf8")
            self.assertTrue(self.config(pid)["desktop_entry"])
            self.assertFalse(install.installed(host))
            with self.assertRaisesRegex(ValueError, "已有 ai-bridge"):
                agent_settings.install_mcp(pid, False, revision)
            self.assertEqual(path.read_text("utf8"), original)
            agent_settings.install_mcp(pid, True, revision)
            self.assertTrue(registry.get(pid)["enabled"])
            self.assertTrue(install.installed(host, pid))
            self.assertFalse(install.installed(host, "editable"))
            self.assertTrue(any(f.read_text("utf8") == original for f in path.parent.glob(path.name + ".bak-*")))
            data = json.loads(path.read_text("utf8"))
            self.assertIn("keep", data["mcpServers"])
            for invalid in ({"enabled": False}, {"disabled": True}, {"url": "other"}, {"headers": {"Authorization": "Bearer stale"}}):
                copy_data = copy.deepcopy(data)
                copy_data["mcpServers"]["ai-bridge"].update(invalid)
                path.write_text(json.dumps(copy_data), encoding="utf8")
                self.assertFalse(install.installed(host))
            entry = next(row for row in discovery.load_catalog() if row["id"] == pid)
            with patch.object(discovery, "_find_desktop", return_value=sys.executable):
                current = discovery._inspect_entry(entry, set(), {pid: registry.get(pid)},
                                                   {pid: {"has_key": True}}, {pid: host}, set())
            self.assertFalse(current["desktop_configured"])
            self.assertFalse(current["mcp_configured"])

    def test_unsupported_desktop_does_not_create_contact(self):
        from bridge import discovery
        for pid in ("opencode", "goose", "qoder", "devin"):
            current = registry.get(pid)
            with patch.dict(discovery._state, items=[{"id": pid, "present": True, "has_desktop": True}]):
                with self.assertRaises(ValueError):
                    discovery.prepare(pid, "mcp")
            self.assertEqual(registry.get(pid), current)

    def test_mcp_install_success_and_failure_preserve_identity_and_old_key(self):
        host = {'id':'test-ui-host','label':'Test Desktop','kind':'json','detect':[sys.executable],
                'path':str(Path(DATA,'test-mcp.json'))}
        install.HOSTS.append(host)
        self.addCleanup(lambda:install.HOSTS.remove(host))
        self.assertEqual(self.save({'desktop':{'host':host['id'],'path':sys.executable,'mcp_path':host['path']}})[0],200)
        Path(host['path']).write_text('{"other":"keep"}',encoding='utf-8')
        oldkey = access.credential('editable')
        revision = self.config()['revision']
        with self.assertRaises(ValueError):
            agent_settings.install_mcp('editable',False,revision)
        before = Path(host['path']).read_bytes()
        def broken(value):
            Path(value['path']).write_text('partial write',encoding='utf-8')
            return False,'fake failure'
        with patch.dict(install.INSTALLERS,{'json':broken}):
            with self.assertRaisesRegex(ValueError,'fake failure'):
                agent_settings.install_mcp('editable',True,revision)
        self.assertEqual(Path(host['path']).read_bytes(),before)
        self.assertEqual(access.identify(oldkey),'editable')
        message = agent_settings.install_mcp('editable',True,revision)
        data = json.loads(Path(host['path']).read_text(encoding='utf-8'))
        self.assertEqual(data['other'],'keep')
        token = data['mcpServers']['ai-bridge']['headers']['Authorization'].split(' ',1)[1]
        self.assertEqual(access.identify(token),'editable')
        self.assertIsNone(access.identify(oldkey))
        self.assertNotIn(token,message)
        self.assertNotIn(token,Path(DATA,'contact_keys.json').read_text(encoding='utf-8'))
        self.assertEqual(registry.get('editable')['driver'],'cli')


@unittest.skipUnless(shutil.which('node'),'Node is needed for form regression')
class AgentSettingsForm(unittest.TestCase):
    def test_default_model_lists_every_known_option_with_a_custom_choice(self):
        code = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const ctx=vm.createContext({esc:String});
vm.runInContext(fs.readFileSync('static/agent-settings.js','utf8'),ctx);
const catalog={models:['gemini-4-hydrogen','another-model'],model_labels:{'another-model':'Another model'}};
const known=ctx.agentDefaultModelOptions(catalog,['another-model','configured-model'],'gemini-4-hydrogen');
assert.equal(known.showCustom,false);
assert.match(known.options,/<option value="gemini-4-hydrogen" selected>/);
assert.match(known.options,/<option value="another-model">Another model<\/option>/);
assert.equal((known.options.match(/value="another-model"/g)||[]).length,1);
assert.match(known.options,/<option value="configured-model">/);
const custom=ctx.agentDefaultModelOptions(catalog,[],'manual-model');
assert.equal(custom.showCustom,true);
assert.match(custom.options,/<option value="__custom__" selected>/);
assert.match(custom.options,/<option value="another-model">/);
const fallback=ctx.agentDefaultModelOptions(catalog,[],'');
assert.equal(fallback.selected,'gemini-4-hydrogen');
assert.match(fallback.options,/<option value="gemini-4-hydrogen" selected>/);
assert.doesNotMatch(fallback.options,/由程序决定/);
'''
        result = subprocess.run(['node','-e',code],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_collect_unchanged_and_structured_edits(self):
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const ctx=vm.createContext({esc:String,AG_DRV:{cli:'CLI'},PERM_LABELS:{read:'Read',post:'Post',trigger:'Trigger',board:'Board',files:'Files',work:'Work'}});
vm.runInContext(fs.readFileSync('static/agent-settings.js','utf8'),ctx);
const v={label:'Agent',bin:['my agent.exe'],args:{new:['-p','{prompt}']},prompt:'arg',context:'full',models:['reasoning'],efforts:['low','high'],model_efforts:{},context_window:null,model_context_windows:{},default:['reasoning','high'],desktop:{host:'cursor',mcp_path:'C:/mcp.json',path:'C:/Cursor.exe'},default_join:null,default_permissions:{}};
const input=value=>({value}),boxes={agentLabel:input(v.label),agentDesktopPath:input(v.desktop.path),agentDesktopHost:input(v.desktop.host),agentMcpPath:input(v.desktop.mcp_path),agentDefaultModel:input('reasoning'),agentDefaultEffort:input('high'),agentDefaultJoin:input('auto'),agentPrompt:input('arg'),agentContext:input('full'),agentContextWindow:input('')};
const permissions=Object.keys(ctx.PERM_LABELS).map((key,i)=>({dataset:{agentDefaultPermission:key},checked:i<3||key==='files'}));
const modelRow={querySelector:sel=>sel==='[data-agent-model-ctx]'?input(''):input('reasoning'),querySelectorAll:()=>['low','high'].map(level=>({dataset:{agentModelEffort:level}}))};
const lists=[['bin',v.bin],['arg-new',v.args.new]].map(([key,values])=>({dataset:{agentList:key},querySelectorAll:()=>values.map(input)}));
const root={querySelector:id=>boxes[id.slice(1)],querySelectorAll:selector=>selector==='[data-agent-list]'?lists:selector==='[data-agent-default-permission]'?permissions:selector==='.agent-model-row'?[modelRow]:[]};
const config={values:v,driver:'cli',connection:{},capabilities:{},hosts:[]};
assert.deepEqual(JSON.parse(JSON.stringify(ctx.collectAgentSettings(root,config))),{});
boxes.agentLabel.value='Renamed';boxes.agentDefaultEffort.value='low';boxes.agentContextWindow.value='1M';permissions[5].checked=true;boxes.agentDefaultJoin.value='yes';
const changes=JSON.parse(JSON.stringify(ctx.collectAgentSettings(root,config)));
assert.equal(changes.label,'Renamed');assert.deepEqual(changes.default,['reasoning','low']);assert.equal(changes.context_window,1000000);assert.equal(changes.default_join,true);assert.equal(changes.default_permissions.work,true);assert.equal(changes.driver,undefined);assert.equal(changes.model_efforts,undefined);
const html=ctx.agentSettingsMarkup(config);
const agy={...config,id:'antigravity',cli_available:true,hosts:[{id:'antigravity'}],values:{...v,desktop:{host:'antigravity'}}};
const desktop=ctx.agentSettingsMarkup(agy,{mode:'desktop'});
assert.ok(desktop.includes('agentHeartbeatBtn') && desktop.indexOf('agentHeartbeatBtn')<desktop.indexOf('agentAdvancedDetails'));
const cursor=ctx.agentSettingsMarkup({...config,id:'cursor_desktop',driver:'external',hosts:[{id:'cursor'}]},{mode:'desktop'});
assert.match(cursor,/复制接听说明/);
assert.match(cursor,/any_desktop/);
assert.match(cursor,/any_standby/);
assert.match(desktop,/配置独立桌面成员/);
assert.match(desktop,/本机 CLI 已就绪/);
assert.doesNotMatch(desktop,/等待待命心跳/);
const panel={...agy,id:'antigravity_desktop',driver:'external'};
assert.match(ctx.desktopEvidence(panel,{mcp_recent:true},{})[1],/未接听/);
assert.match(ctx.desktopEvidence(panel,{},{standby:true})[1],/正在接听/);
assert.match(html,/id="agentQuickVerify"/);assert.match(html,/id="agentContextWindow"/);assert.match(html,/id="agentAdvancedDetails"/);assert.match(html,/data-agent-list="bin"/);assert.doesNotMatch(html,/<textarea|调用参数（JSON/);
'''
        result = subprocess.run(['node','-e',script],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_context_window_validation_and_persistence(self):
        cfg = agent_settings.view('claude')
        saved = agent_settings.save(
            'claude',
            {'context_window': '1M', 'model_context_windows': {'claude-opus-5': '200k'}},
            cfg['revision'],
        )
        self.assertEqual(saved['values']['context_window'], 1000000)
        self.assertEqual(saved['values']['model_context_windows'], {'claude-opus-5': 200000})
        cleared = agent_settings.save('claude', {'context_window': ''}, saved['revision'])
        self.assertIsNone(cleared['values']['context_window'])
        with self.assertRaises(ValueError):
            agent_settings.save('claude', {'context_window': 'not-a-number'}, cleared['revision'])


if __name__ == '__main__':
    unittest.main()
