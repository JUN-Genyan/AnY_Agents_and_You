"""Daily settings stay simple and the active conversation can be deleted."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node is needed for UI regression tests')
class SimplifiedFrontend(unittest.TestCase):
    def run_node(self, script):
        result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_contact_opens_lightweight_config_with_collapsed_advanced_details(self):
        self.run_node(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/agent-settings.js','utf8');
let html='';const elements={};
const node=id=>elements[id]||=({id,value:'My AI',dataset:{},checked:false,disabled:false,hidden:false,open:false,
  classList:{add(){},remove(){}},addEventListener(){},
  querySelector:sel=>node(sel.slice(1)),querySelectorAll:()=>[]});
const ctx=vm.createContext({tr:(zh)=>zh, agentSettingsSequence:0,AG_DRV:{cli:'CLI'},PERM_LABELS:{read:'Read',post:'Post',trigger:'Trigger',board:'Board',files:'Files',work:'Work'},
  window:{addEventListener(){}},ROOMS:[],
  document:{body:{classList:{remove(){}}},getElementById:id=>html.includes('id="'+id+'"')?node(id):null},
  stopConnectionWizard(){},showModal:value=>html=value,connectionGet:async()=>[true,{id:'demo',driver:'cli',enabled:true,
    values:{label:'My AI',bin:['demo.exe'],args:{},models:[],efforts:[],model_efforts:{},context_window:null,model_context_windows:{},default:['',''],desktop:{},default_join:null,default_permissions:{}},
    capabilities:{models:['m1'],efforts_by_model:{m1:['medium']}},program_default:{model:'m1',effort:'medium'},
    connection:{state:'unchecked',label:'尚未验证'},hosts:[]}],
  pollRooms:async()=>{},refreshContacts:async()=>{},
  esc:String,hideModal(){}});
vm.runInContext(source,ctx);
(async()=>{
  await ctx.openAgentSettings('demo','cli');
  assert.match(html,/id="agentSettings"/);
  assert.match(html,/id="agentQuickVerify"/);
  assert.match(html,/id="agentAssignRoom"/);
  assert.match(html,/id="agentContextWindow"/);
  assert.match(html,/<details id="agentAdvancedDetails" class="hc-advanced">/);
  assert.doesNotMatch(html,/<details id="agentAdvancedDetails" class="hc-advanced" open>/);
  await ctx.openAgentAdvancedSettings('demo','cli');
  assert.match(html,/<details id="agentAdvancedDetails" class="hc-advanced" open>/);
})().catch(e=>{console.error(e);process.exitCode=1});
''')

    def test_deleting_current_room_resets_view_and_picks_replacement(self):
        self.run_node(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/app-meeting.js','utf8');
const code=source.slice(source.indexOf('async function openList('),source.indexOf('function openAi('));
const buttons={},node=id=>buttons[id]||={style:{},dataset:{},textContent:'Current'};let html='',reset=0,picked=0,hidden=0,href='';
const row={dataset:{id:'current'},querySelector:selector=>node(selector),closest:()=>null};
const ctx=vm.createContext({tr:(zh)=>zh, RID:'current',roomViewGeneration:0,URLSearchParams,location:{search:'?r=current&owner_tab=keep',pathname:'/'},
 history:{replaceState:(a,b,url)=>href=url},fetch:async url=>({json:async()=>url==='/api/rooms'?{rooms:[{id:'current',title:'Current',created:'2026-11-15',running:[],queued:0}]}:{trash:[]}}),
 roomBadge:()=>null,esc:String,showModal:value=>html=value,hideModal:()=>hidden++,document:{getElementById:id=>node(id)},
 mbox:{querySelectorAll:selector=>selector==='.item'||selector==='.item[data-id]'?[row]:[]},post:async()=>[true,{}],confirm:()=>true,alert:message=>{throw Error(message)},
 resetRoomView:()=>reset++,pickRoom:async()=>picked++,pollRooms:async()=>{},closeMeetingTools(){},switchRoom(){}});
vm.runInContext(code,ctx);
(async()=>{await ctx.openList();assert.match(html,/<button type="button" class="db">删除/);await node('.db').onclick({stopPropagation(){}});
 assert.equal(ctx.RID,null);assert.equal(ctx.roomViewGeneration,1);assert.equal(reset,1);assert.equal(picked,1);assert.equal(hidden,1);assert.equal(href,'/?owner_tab=keep');
})().catch(e=>{console.error(e);process.exitCode=1});
''')

    def test_secondary_modals_support_back_navigation(self):
        self.run_node(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const coreJs=fs.readFileSync('static/app-core.js','utf8');
const agentJs=fs.readFileSync('static/agent-settings.js','utf8');
const guideJs=require('./tests/frontend_sources.cjs')('guide-center.js');
const connJs=require('./tests/frontend_sources.cjs')('connections.js');
const modelJs=fs.readFileSync('static/model-settings.js','utf8');
const wsJs=fs.readFileSync('static/workspace.js','utf8');
const meetJs=fs.readFileSync('static/app-meeting.js','utf8');
const execJs=fs.readFileSync('static/execution-settings.js','utf8');
const harnessJs=require('./tests/frontend_sources.cjs')('harness-ui.js');

function makeNode(id){
  const classes=new Set(), attrs={}, listeners={};
  return {
    replaceChildren(...children){this.children=children;},
    id, value:'', hidden:false, disabled:false, style:{}, dataset:{}, innerHTML:'', textContent:'',
    isConnected:true, checked:false, children:[],
    classList:{
      add:c=>classes.add(c), remove:c=>classes.delete(c), contains:c=>classes.has(c),
      toggle:(c,on)=>{if(on===undefined)on=!classes.has(c);on?classes.add(c):classes.delete(c);return on}
    },
    setAttribute:(k,v)=>attrs[k]=String(v),
    getAttribute:k=>attrs[k],
    addEventListener:(k,fn)=>listeners[k]=fn,
    appendChild(child){this.children.push(child);this.innerHTML+=(child.innerHTML||'');return child},
    parentElement:{after(){}},
    focus(){}, select(){}, click(){if(this.onclick)this.onclick()},
    closest:sel=>sel==='#appSettingsModal'&&hasId('appSettingsModal')?getNode('appSettingsModal'):null,
    querySelector:sel=>sel.startsWith('#')?getNode(sel.slice(1)):getNode('__sel:'+sel),
    querySelectorAll:sel=>{const m=sel.match(/^\[([a-z-]+)\]$/);return m?extractDataNodes(m[1]):[];},
  };
}
const pageNodes={}, pageIds=new Set(['modal','mbox','ta','feed','quick','slashMenu','composerPopover','composerBar','composerModeBtn','composerModelBtn','composerExtBtn','composerTargetHint','openSettingsBtn','side','sideTabs','sideAgentsPane']);
let nodes={}, modalHtml='';
function getNode(id){
  const n=pageIds.has(id)?(pageNodes[id]||=makeNode(id)):(nodes[id]||=makeNode(id));
  if(id==='connectionWizard'){const m=modalHtml.match(/id="connectionWizard"[^>]*data-flow="([^"]+)"/);if(m)n.dataset.flow=m[1];}
  return n;
}
function resetNodes(html){
  nodes={};
  modalHtml=html;
}
function combinedHtml(){
  return [modalHtml,nodes.agentJoinedRooms?.innerHTML,nodes.settingsBody?.innerHTML,nodes.guideCenterMount?.innerHTML,nodes.guideLiveOnboardMount?.innerHTML].filter(Boolean).join('\n');
}
function hasId(id){return combinedHtml().includes('id="'+id+'"')}
function extractDataNodes(attr){
  const re=new RegExp(attr+'="([^"]+)"','g'), out=[], src=combinedHtml();
  let m; while((m=re.exec(src))!==null){
    const key=attr+':'+m[1];
    const n=getNode(key);
    const camel=attr.replace(/^data-/,'').replace(/-([a-z])/g,(_,c)=>c.toUpperCase());
    n.dataset[camel]=m[1];
    out.push(n);
  }
  return out;
}

const modal=getNode('modal'), mbox=getNode('mbox');
mbox.querySelector=sel=>{
  if(sel.startsWith('#'))return hasId(sel.slice(1))?getNode(sel.slice(1)):null;
  const m=sel.match(/^\[([a-z-]+)="([^"]+)"\]$/);
  if(m){const list=extractDataNodes(m[1]);return list.find(n=>Object.values(n.dataset).includes(m[2]))||null}
  return null;
};
mbox.querySelectorAll=sel=>{
  const m=sel.match(/^\[([a-z-]+)\]$/);
  if(m)return extractDataNodes(m[1]);
  return [];
};

const doc={
  createElement:makeNode,
  documentElement:{dataset:{},lang:'zh-CN'},
  body:makeNode('body'),
  activeElement:null,
  getElementById:id=>{
    if(['modal','mbox','ta','feed','quick','slashMenu','composerPopover','composerBar','composerModeBtn','composerModelBtn','composerExtBtn','composerTargetHint','openSettingsBtn','side','sideTabs','sideAgentsPane'].includes(id))return getNode(id);
    return hasId(id)?getNode(id):null;
  },
  querySelector:sel=>sel.startsWith('#')?(hasId(sel.slice(1))?getNode(sel.slice(1)):null):null,
  querySelectorAll:sel=>{
    if(sel.startsWith('[data-')){
      const attr=sel.replace(/[\[\]]/g,'');
      return extractDataNodes(attr);
    }
    return [];
  },
  createElement:()=>makeNode('dyn'),
  addEventListener(){},
};

const contacts=[{id:'demo',label:'Demo',driver:'cli',enabled:true,color:'#10a37f',letter:'D',default:['m1',''],default_permissions:{read:true,post:true,trigger:true,board:false,files:false,work:false}}];
const projects=[{id:'p1',name:'Proj 1',workdir:'D:/proj1',workdirs:['D:/proj1']},{id:'p2',name:'Proj 2',workdir:'D:/proj2',workdirs:['D:/proj2']}];
const rooms=[{id:'r1',project:'p1',title:'Room 1',created:'2026-11-25 10:00',archived:false,running:[],queued:0,participants:['demo']}];
const agentConfig={id:'demo',driver:'cli',enabled:true,revision:1,values:{label:'Demo',bin:['demo'],args:{base:[]},desktop:{},default:['m1',''],models:['m1'],efforts:['low','high'],model_efforts:{},default_permissions:{}},connection:{label:'已验证',has_key:false},capabilities:{models:['m1']},hosts:[]};

const ctx=vm.createContext({tr:(zh)=>zh,
  URL, FormData:function(){return {get:()=>''}}, AbortController, setTimeout, clearTimeout, setInterval, clearInterval, navigator:{language:'zh-CN'}, location:{origin:'http://127.0.0.1:8765',search:'?r=r1',pathname:'/'},
  localStorage:{getItem:()=>null,setItem(){}},
  esc:v=>String(v??''),
  document:doc,
  modal, mbox, feed:makeNode('feed'),
  RID:'r1',
  S:{meeting:'r1',project:'p1',title:'Room 1',participants:['demo'],permissions:{demo:{read:true,post:true,trigger:true,work:false}},agents:contacts,ais:{demo:{model:{models:['m1'],efforts:['low','high'],model:'',effort:''},execution:{endpoint:'cli',label:'CLI'}}},execution:{demo:{endpoint:'cli',label:'CLI',handoff_supported:false}}},
  CONTACTS:contacts, PROJECTS:projects, ROOMS:rooms,
  agCat:{local_workspace:true,agents:contacts,connections:{demo:{state:'ready',label:'已验证'}},members:{},hosts:[]},
  AG_DRV:{cli:'CLI',http:'HTTP',external:'External'},
  PERM_LABELS:{read:'读取',post:'发言',trigger:'触发',board:'看板',files:'文件',work:'干活'},
  PERM_GROUPS:[{id:'chat',label:'参与对话',hint:'',keys:['read','post','trigger'],defaults:true}],
  HUMAN_ROOM_PERM_GROUPS:[{id:'read',label:'读消息',hint:'',keys:['read'],defaults:true}],
  groupPermValue:()=>true,
  memberPermissionRow:(a,sel,p,s,ed)=>'<div data-member="'+a.id+'">'+(ed?'<button data-contact-policy="'+a.id+'"></button>':'')+'</div>',
  syncMemberPermissionRow(){},
  readMemberPermissions:()=>({participants:['demo'],permissions:{}}),
  agentMeta:id=>contacts.find(c=>c.id===id)||{},
  contactStatusLabel:()=>'已验证',
  contactChannelLabel:()=>'本机程序',
  uiIcon:()=>'',
  roomBadge:()=>null,
  api:p=>'/api/r/r1/'+p,
  setMeetingSide(){},
  attachWorkspaceFolderPicker(){},
  confirm:()=>true, alert:m=>{throw Error(m)}, loadTools:async()=>{},
  poll:async()=>{}, loadState:async()=>{}, pollRooms:async()=>{}, refreshContacts:async()=>{},
  fetch:async url=>{
    if(url==='/api/server/info')return {ok:true,json:async()=>({app:'AI Bridge',version:'2.8.55',api_revision:3,lan_url:'http://192.168.1.5:8766'})};
    if(url==='/api/rooms')return {ok:true,json:async()=>({projects,rooms})};
    if(url==='/api/trash')return {ok:true,json:async()=>({trash:[]})};
    if(url==='/api/discovery')return {ok:true,json:async()=>({detected:[{id:'demo',label:'Demo',level:'direct',via:'cli',has_cli:true,cli_via:'cli',connected:true,cli_connected:true}]})};
    if(url==='/api/settings/connection')return {ok:true,json:async()=>({global:{heartbeat_interval:10},contacts:{},fields:{heartbeat_interval:{label:'心跳间隔',min:3,max:120,default:10}}})};
    if(url.startsWith('/api/agents/config'))return {ok:true,json:async()=>agentConfig};
    if(url.startsWith('/api/r/r1/state'))return {ok:true,json:async()=>({meeting:'r1',title:'Room 1',participants:['demo'],permissions:{demo:{read:true,post:true}}})};
    if(url.startsWith('/api/r/r1/tools'))return {ok:true,json:async()=>({mcp:[],plugins:[],skills:[]})};
    if(url.startsWith('/api/extensions'))return {ok:true,json:async()=>({skill_roots:[],items:[]})};
    if(url.startsWith('/api/update/'))return {ok:true,json:async()=>({current:'2.8.55',latest:'2.8.55',state:'current'})};
    return {ok:true,json:async()=>({})};
  },
  post:async url=>{
    if(url==='/api/discovery/scan')return [true,{detected:[{id:'demo',label:'Demo',level:'direct',via:'cli',connected:true}]}];
    if(url==='/api/discovery/prepare')return [true,{id:'demo',tab:'cli'}];
    if(url==='/api/agents/config')return [true,{config:agentConfig}];
    return [true,{}];
  },
});

const modalCore=coreJs.slice(coreJs.indexOf('const AnyDOM ='),coreJs.indexOf('function apiError('));
vm.runInContext('this.window = this; this.addEventListener = () => {};',ctx);
vm.runInContext(modalCore,ctx);
const origShow=ctx.showModal, origHide=ctx.hideModal;
ctx.showModal=html=>{resetNodes(html);return origShow(html)};
ctx.hideModal=()=>{resetNodes('');return origHide()};
ctx.uiConfirm=async()=>true;

vm.runInContext(agentJs,ctx);
vm.runInContext(connJs,ctx);
vm.runInContext(modelJs,ctx);
vm.runInContext(execJs,ctx);
vm.runInContext(wsJs.slice(wsJs.indexOf('async function openProject('),wsJs.indexOf('document.getElementById(\'contactsAdd\')')),ctx);
vm.runInContext(meetJs.slice(meetJs.indexOf('function openRename('),meetJs.indexOf('document.getElementById(\'bRename\')')),ctx);
vm.runInContext(meetJs.slice(meetJs.indexOf('function openMoveRoom('),meetJs.indexOf('document.getElementById(\'bList\')')),ctx);
vm.runInContext(guideJs,ctx);
vm.runInContext(harnessJs,ctx);

(async()=>{
  // 1. Settings(agents) -> Unified Dual-Column Discovery -> Lightweight Agent Config -> Agent Membership -> Back all the way!
  ctx.openAppSettings('agents');
  assert.equal(ctx.hasModalBack(),false);
  assert.equal(hasId('settingsBackBtn'),false);

  getNode('settingsAddAgent').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('discoveryModal'), 'Settings add button opens unified dual-column Harness hub');
  assert.ok(hasId('discBack'), 'Discovery opened from Settings must have Back button');
  assert.match(modalHtml, /桌面端.*CLI 端/s);

  await extractDataNodes('data-disc-config')[0].onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('agentSettings'), 'Clicking discovered Harness opens lightweight single-page config directly');
  assert.ok(hasId('agentSettingsBack'), 'Harness config opened from Discovery must have Back button');

  await extractDataNodes('data-agent-room')[0].onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('amBack'), 'Agent Membership must have top Back button, got: '+modalHtml);

  // Walk all the way back step by step
  getNode('amBack').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('agentSettings'), 'Back from Membership returns to Harness config');
  assert.ok(hasId('agentSettingsBack'), 'Harness config still keeps Back button to Discovery');

  getNode('agentSettingsBack').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('discoveryModal'), 'Back from Harness config returns to Discovery');
  assert.ok(hasId('discBack'), 'Discovery still keeps Back button to Settings');

  getNode('discBack').onclick();
  assert.ok(hasId('appSettingsModal'), 'Back from Discovery returns to Settings');
  assert.equal(ctx.hasModalBack(),false);

  // 2. Settings(agents) -> Heartbeat settings -> Back returns to Settings
  getNode('settingsOpenHeartbeat').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('hbBack'), 'Connection settings opened from Settings must have Back button');
  getNode('hbBack').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('appSettingsModal'), 'Back from Connection settings returns to Settings');
  ctx.hideModal();
  assert.equal(ctx.hasModalBack(),false);

  // 3. openAi -> Agent Settings -> Back returns to openAi
  ctx.openAi('demo');
  assert.equal(hasId('aBack'),false);
  getNode('executionAgentSettings').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('agentSettingsBack'), 'Harness config opened from openAi must have Back button');
  getNode('agentSettingsBack').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('modelSettings'), 'Back from Harness config returns to openAi');
  ctx.hideModal();

  // 4. openList -> Project Settings / Rename -> Back / Cancel returns to openList
  await ctx.openList();
  assert.equal(hasId('lBack'),false);
  await extractDataNodes('data-project-edit')[0].onclick();
  await new Promise(r=>setTimeout(r,15));
  assert.ok(hasId('pBack'), 'Project Settings opened from openList must have Back button');
  getNode('pCancel').onclick();
  await new Promise(r=>setTimeout(r,15));
  assert.match(modalHtml,/项目与会话管理/, 'Cancel in Project Settings returns to openList');
  ctx.hideModal();

  // 5. composerExtBtn (openSlashSkillsModal) -> Global Extensions -> Back returns to openSlashSkillsModal
  getNode('composerExtBtn').onclick();
  assert.ok(hasId('slashSkillsModal'));
  assert.equal(hasId('skillsBackBtn'),false);
  getNode('skillsOpenExt').onclick();
  await new Promise(r=>setTimeout(r,15));
  assert.ok(hasId('settingsBackBtn'), 'Global Settings opened from Slash Skills must have Back button');
  getNode('settingsBackBtn').onclick();
  assert.ok(hasId('slashSkillsModal'), 'Back from Global Settings returns to Slash Skills modal');
  ctx.hideModal();

  // 6. openAppSettings('tutorial') opens dedicated persistent Guide tab -> manage members (openAgents) -> contactPolicy -> Back -> Back to Settings tutorial
  ctx.openAppSettings('tutorial');
  assert.ok(hasId('guideCenterMount'), 'Settings tutorial tab must mount guideCenterMount');
  const manageBtn=extractDataNodes('data-onboard-action').find(n=>n.dataset.onboardAction==='manage');
  assert.ok(manageBtn,'Tutorial Module 1 must render manage members button');
  await getNode('guideLiveOnboardMount').children[0].onclick({target:{closest:sel=>sel==='[data-onboard-action]'?manageBtn:null}});
  await new Promise(r=>setTimeout(r,15));
  assert.ok(hasId('mHeaderBack'), 'openAgents opened from Settings tutorial must have Back button');
  extractDataNodes('data-contact-policy')[0].onclick();
  assert.ok(hasId('contactPolicyTopBack'), 'openContactPolicy must have top Back button');
  getNode('contactPolicyTopBack').onclick();
  await new Promise(r=>setTimeout(r,15));
  assert.ok(hasId('memberRows'), 'Back from openContactPolicy returns to openAgents');
  getNode('mHeaderBack').onclick();
  assert.ok(hasId('appSettingsModal'), 'Back from openAgents returns to Settings tutorial');
  assert.ok(hasId('guideCenterMount'), 'Back from openAgents restores tutorial tab');
  ctx.hideModal();

  // 7. Root openAgentSettings has NO Back button
  await ctx.openAgentSettings('demo');
  assert.equal(hasId('agentSettingsBack'),false, 'Root Harness config must not show Back button');
  ctx.hideModal();

  // 8. Contact '+' -> Harness goes straight to unified dual-column hub; Custom drawer exposes Manual CLI, Remote Harness, HTTP
  const choose = type => mbox.querySelector('[data-connection-type="'+type+'"]').onclick();
  const back = () => getNode('connWizardBack').onclick();
  await ctx.startConnectionWizard();
  assert.match(modalHtml, /Harness 接入.*邀请加入会话/s);
  assert.doesNotMatch(modalHtml, /我的设备/);
  choose('user');
  assert.ok(hasId('connGuestGenerate'));
  back();
  choose('harness');
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('discoveryModal'), 'Harness choice must go directly to dual-column hub without local/remote gate');
  assert.doesNotMatch(modalHtml, /Harness 在哪里运行/);
  assert.doesNotMatch(modalHtml, /<span class="eyebrow">Harness 接入<\/span>/);
  assert.match(modalHtml, /<div class="connection-heading">[^]*<h3>Harness(?:\s|<button[^>]*>\?<\/button>)*<\/h3>/);
  assert.ok(hasId('discRescan'));
  assert.ok(hasId('discManual'));
  assert.ok(hasId('discCustomCli'));
  assert.ok(hasId('discCustomRemote'));
  assert.ok(hasId('discCustomHttp'));

  // Custom -> Manual local CLI/ACP
  getNode('discCustomCli').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('connCommand'), 'Custom CLI opens direct manual CLI/ACP form');
  back();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('discoveryModal'), 'Back from custom CLI returns to dual-column hub');

  // Custom -> Other device Harness (remote) still works end to end
  getNode('discCustomRemote').onclick();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(hasId('connRemoteBase'));
  getNode('connRemoteBase').value = 'http://127.0.0.1:8765';
  getNode('connRemoteBase').oninput();
  getNode('connDeviceNext').onclick();
  assert.ok(hasId('connRemoteBase'), 'Remote setup must reject a loopback address');
  getNode('connRemoteBase').value = 'https://any.example.test';
  getNode('connRemoteBase').oninput();
  getNode('connDeviceNext').onclick();
  choose('cli');
  assert.match(modalHtml, /https:\/\/any\.example\.test/);
  assert.match(modalHtml, /生成成员连接配置/);
  back();
  choose('desktop');
  assert.match(modalHtml, /其他设备上的 Harness · 桌面端/);
  assert.match(modalHtml, /生成 MCP 接入密钥/);
  ctx.hideModal();

  let revoked = false, deviceHandlers, renderedIds;
  const previousFetch = ctx.fetch, previousPost = ctx.post;
  ctx.fetch = async url => url === '/api/devices'
    ? {ok:true,json:async()=>({devices:revoked ? [] : [{id:'phone'}]})}
    : previousFetch(url);
  ctx.post = async (url, body) => {
    if(url !== '/api/devices/revoke')return previousPost(url,body);
    assert.equal(body.id,'phone');
    revoked = true;
    return [true,{}];
  };
  const renderList = ctx.renderOwnerDevicesList;
  ctx.renderOwnerDevicesList = (box, rows, rooms, options) => {
    deviceHandlers = options;
    renderedIds = Array.from(rows, row => row.id);
  };
  ctx.openAppSettings('personal');
  await new Promise(r=>setTimeout(r,15));
  assert.deepEqual(renderedIds,['phone']);
  await deviceHandlers.onRevoke('phone');
  assert.deepEqual(renderedIds,[], 'Revocation must immediately refresh the open device list');
  ctx.renderOwnerDevicesList = renderList;
  ctx.fetch = previousFetch;
  ctx.post = previousPost;
  getNode('settingsPersonalDevices').onclick();
  await new Promise(r=>setTimeout(r,15));
  assert.ok(hasId('connDeviceCreate'), 'Personal Settings opens device management');
  back();
  assert.ok(hasId('settingsPersonalDevices'), 'Return reopens Personal Settings');
  ctx.hideModal();
})().catch(e=>{console.error(e);process.exitCode=1});
''')


if __name__ == '__main__':
    unittest.main()
