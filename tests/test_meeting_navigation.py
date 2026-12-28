"""Regression checks for the meeting toolbar and the formerly unbound details button."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('node'), 'Node is required for UI handlers')
class MeetingNavigation(unittest.TestCase):
    def test_toolbar_details_close_and_focus(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const meetingJs=fs.readFileSync('static/app-meeting.js','utf8');
const source=meetingJs.slice(meetingJs.indexOf('const meetingToolsButton='),meetingJs.indexOf('function fmtK('));
const nodes={},events={};let focused='',details=0;
function node(id){return nodes[id]||=(function(){const classes=new Set(),attrs={};return {
 id,style:{},disabled:false,inert:true,
 classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c),toggle(c,on){if(on===undefined)on=!classes.has(c);on?classes.add(c):classes.delete(c);return on}},
 setAttribute:(k,v)=>attrs[k]=v,getAttribute:k=>attrs[k],removeAttribute:k=>delete attrs[k],focus(){focused=id},
 contains:el=>el===nodes[id],querySelector:()=>node('bMode'),querySelectorAll:()=>[],
 getBoundingClientRect:()=>({bottom:60,right:380}),addEventListener:(k,f)=>events[id+':'+k]=f
}})()}
const ctx=vm.createContext({tr:(zh)=>zh, bar:node('bar'),modal:node('modal'),innerHeight:844,innerWidth:390,
 document:{getElementById:node,activeElement:node('menu'),body:node('body'),addEventListener:(k,f)=>events[k]=f},
 addEventListener:(k,f)=>events['window:'+k]=f,drawMeetingDetails:()=>details++,openAi(){}});
vm.runInContext(source,ctx);
const toggle=node('sideToggleBtn');
toggle.onclick();assert.equal(toggle.getAttribute('aria-expanded'),'true');
assert.equal(details,1);assert.equal(node('side').inert,false);assert.ok(node('side').classList.contains('on'));assert.equal(focused,'sideX');
node('sideX').onclick();assert.equal(node('side').inert,true);assert.equal(focused,'sideToggleBtn');
toggle.onclick();toggle.onclick();assert.equal(toggle.getAttribute('aria-expanded'),'false');
toggle.onclick();node('sideBg').onclick();assert.equal(node('side').inert,true);
toggle.onclick();events.keydown({key:'Escape',preventDefault(){}});assert.equal(node('side').inert,true);
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_waiting_notifications_belong_to_sidebar_and_ignore_current_or_archived(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf('const DEFAULT_ROOM_FILTERS='),source.indexOf('// The server supplies'));
const nodes={};function node(id){return nodes[id]||={innerHTML:'',value:'',textContent:'',attrs:{},dataset:{},
 setAttribute(k,v){this.attrs[k]=v},classList:{toggle(k,v){this[k]=v}}}}
const ctx=vm.createContext({tr:(zh)=>zh, PROJECTS:[{id:'project',name:'Project'}],ROOMS:[
 {id:'current',project:'project',title:'Current',waiting:true},
 {id:'waiting',project:'project',title:'Waiting',waiting:true},
 {id:'archived',project:'project',title:'Archived',waiting:true,archived:true}],
 CONTACTS:[],RID:'current',S:{title:'Current'},collapsedProjects:new Set(),roomList:node('roomList'),
 document:{getElementById:node,title:''},drawRoomIdentity(){},roomBadge:m=>m.waiting?['you','等你']:null,
 esc:String,uiIcon:()=>'',legacyProject:()=>''});
vm.runInContext(part,ctx);ctx.drawRooms();
assert.match(node('bList').innerHTML,/管理.*nav-wait.*1/);
assert.match(node('bList').attrs['aria-label'],/1 个其他会话等你回复/);
assert.equal(node('navToggle').classList.attn,true);
assert.match(ctx.document.title,/^\(1\)/);
assert.equal(nodes.menu,undefined,'global waiting state must not affect current meeting tools');
assert.equal((node('roomList').innerHTML.match(/data-project-new=/g)||[]).length,1);
assert.doesNotMatch(node('roomList').innerHTML,/new-conversation/);
ctx.ROOMS[1].waiting=false;ctx.drawRooms();
assert.equal(node('bList').innerHTML,'管理');assert.equal(node('navToggle').classList.attn,false);
assert.doesNotMatch(node('bList').attrs['aria-label'],/等你回复/);
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


    def test_new_room_does_not_preselect_recommended_contacts(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf('async function openNew('),source.indexOf('function syncMemberPermissionRow('));
const nodes={};let markup='';
const ctx=vm.createContext({tr:(zh)=>zh, PROJECTS:[{id:'project',name:'Project'}],S:null,PERM_GROUPS:[],
 CONTACTS:[{id:'claude',label:'Claude',enabled:true},{id:'codex',label:'Codex',enabled:true}],
 agCat:{default_participants:['claude']},esc:String,
 document:{body:{classList:{remove(){}}},getElementById:id=>nodes[id]||={querySelectorAll:()=>[],focus(){}}},
 async pollRooms(){throw Error('opening with cached projects should not fetch')},
 async pollContacts(){throw Error('opening with cached contacts should not fetch')},
 showModal:html=>markup=html,hideModal(){}});
vm.runInContext(part,ctx);
const opened=ctx.openNew();
assert.match(markup,/id="nTitle"/,'cached data should show the form immediately');
opened.then(()=>{
 assert.equal((markup.match(/data-member-check>/g)||[]).length,2);
 assert.doesNotMatch(markup,/data-member-check checked/);
}).catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_dragging_room_moves_it_to_a_different_project(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf('function bindRoomDrag('),source.indexOf('const navSearch='));
const calls=[],events={},collapsedProjects=new Set(['target']);let polls=0,preventions=0;
const node=dataset=>{const classes=new Set();return {dataset,classes,
 classList:{add:c=>classes.add(c),remove:c=>classes.delete(c)}}};
const list={...node({}),addEventListener:(name,fn)=>events[name]=fn};
const link=node({id:'room'}),origin=node({projectDrop:'origin'}),target=node({projectDrop:'target'});
link.closest=selector=>selector.startsWith('a')?link:origin;
target.closest=()=>target;
const ctx=vm.createContext({tr:(zh)=>zh, document:{getElementById:()=>list},collapsedProjects,drawRooms(){},
 async post(url,body){calls.push([url,JSON.parse(JSON.stringify(body))]);return [true,{}]},
 async pollRooms(){polls++}});
vm.runInContext(part,ctx);
const event=target=>({target,dataTransfer:{setData(){}},preventDefault(){preventions++}});
(async()=>{
 await events.drop(event(target));
 assert.equal(calls.length,0);
 events.dragstart(event(link));
 await events.drop(event(link));
 assert.equal(calls.length,0);
 events.dragover(event(target));
 assert.ok(target.classes.has('project-drop-target'));
 assert.equal(list.dataset.dragging,'true');
 await events.drop(event(target));
 assert.deepEqual(calls,[['/api/rooms/move',{id:'room',project:'target'}]]);
 assert.equal(preventions,2);
 assert.equal(polls,1);
 assert.equal(collapsedProjects.has('target'),false);
 assert.equal(list.dataset.dragging,undefined);
 assert.equal(target.classes.size,0);
 events.dragstart(event(link));
 events.dragover(event(target));
 events.dragend();
 assert.equal(target.classes.size,0);
 assert.equal(link.classes.size,0);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sidebar_room_context_menu_and_width_resize(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf('function placeSidebarMenu('));
const calls=[],store=new Map(),winEvents={},resizerEvents={},listEvents={},menuChildren=[];
function makeClassList(){const s=new Set();return {add:c=>s.add(c),remove:c=>s.delete(c),toggle:(c,on)=>on?s.add(c):s.delete(c),contains:c=>s.has(c)}}
const cmenu={style:{},classList:makeClassList(),offsetWidth:160,offsetHeight:120,
 set innerHTML(v){menuChildren.length=0},appendChild:el=>menuChildren.push(el)};
const resizer={addEventListener:(k,fn)=>resizerEvents[k]=fn,setPointerCapture(){}};
const roomsEl={getBoundingClientRect:()=>({width:276})};
const roomList={addEventListener:(k,fn)=>listEvents[k]=fn};
const rootStyle={props:new Map(),setProperty:(k,v)=>rootStyle.props.set(k,v),removeProperty:k=>rootStyle.props.delete(k)};
const ctx=vm.createContext({tr:(zh)=>zh,
  PROJECTS:[{id:'p1',name:'Proj 1'},{id:'p2',name:'Proj 2'}],
  ROOMS:[{id:'r1',project:'p1',title:'Room 1',archived:false,running:[],queued:0}],
  RID:'r1',S:{project:'p1'},collapsedProjects:new Set(['p2']),
  localStorage:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)},
  document:{
    documentElement:{style:rootStyle},
    body:{classList:makeClassList()},
    createElement:tag=>({tag,type:'',className:'',textContent:'',disabled:false,onclick:null,setAttribute(k,v){this[k]=v}}),
    getElementById:id=>({cmenu,navResizer:resizer,rooms:roomsEl,roomList}[id]||null),
  },
  addEventListener:(k,fn)=>winEvents[k]=fn,
  isDesktopNav:()=>true,
  legacyProject:()=>'',
  alert:m=>{throw Error(m)},
  async post(url,body){calls.push([url,body]);return [true,{}]},
  async pollRooms(){calls.push(['pollRooms'])},
});
vm.runInContext(part,ctx);
const link={dataset:{id:'r1'}};
listEvents.contextmenu({target:{closest:sel=>sel==='a[data-id]'?link:null},clientX:40,clientY:60,preventDefault(){}});
assert.ok(cmenu.classList.contains('on'));
const moveBtn=menuChildren.find(el=>el.textContent==='↳ Proj 2');
assert.ok(moveBtn);
(async()=>{
  await moveBtn.onclick();
  assert.deepEqual(JSON.parse(JSON.stringify(calls)),[['/api/rooms/move',{id:'r1',project:'p2'}],['pollRooms']]);
  assert.equal(ctx.S.project,'p2');
  assert.equal(ctx.collapsedProjects.has('p2'),false);
  resizerEvents.pointerdown({button:0,clientX:276,pointerId:1,preventDefault(){}});
  winEvents.pointermove({clientX:350});
  assert.equal(rootStyle.props.get('--nav-w'),'350px');
  winEvents.pointerup({});
  assert.equal(store.get('any_nav_width'),'350');
  resizerEvents.dblclick();
  assert.equal(rootStyle.props.has('--nav-w'),false);
  assert.equal(store.has('any_nav_width'),false);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_debate_continue_button_visibility_and_submit(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const indexHtml=fs.readFileSync('index.html','utf8');
assert.doesNotMatch(indexHtml,/id="debateContinueBtn"/);
const meetingJs=fs.readFileSync('static/app-meeting.js','utf8');
const part=meetingJs.slice(meetingJs.indexOf('const debateBtn='),meetingJs.indexOf('function syncUndo('));
const nodes={},posts=[];let modalHtml='',modalClosed=0,polled=0;
function node(id){return nodes[id]||={id,hidden:false,disabled:false,textContent:'',title:'',parentElement:null,
 children:[],appendChild(c){c.parentElement=this;this.children.push(c)},
 remove(){if(this.parentElement){this.parentElement.children=this.parentElement.children.filter(x=>x!==this);this.parentElement=null}delete nodes[this.id]},
 classList:{toggle(k,v){this[k]=v}},focus(){},addEventListener(){}}}
const msgNode1=node('msg-1'), msgNode2=node('msg-2'), msgNode3=node('msg-3');
const feed={
 querySelector:sel=>{
  const m=sel.match(/\.msg\[data-id="(\d+)"\]/);
  return m?({1:msgNode1,2:msgNode2,3:msgNode3}[m[1]]||null):null;
 }
};
const formObj={
 elements:{namedItem:name=>({moderator:{value:'claude',innerHTML:''},feedback:{focus(){}}}[name])},
 querySelector:()=>({disabled:false}),
 querySelectorAll:()=>[{value:'codex'},{value:'claude'}],
 onchange:null,onsubmit:null,
};
const ctx=vm.createContext({tr:(zh)=>zh,
 RID:'room1',
 S:{meeting:'room1',participants:['codex','claude'],permissions:{codex:{read:true,post:true},claude:{read:true,post:true}},ais:{codex:{},claude:{}},debate:null},
 msgById:{
  1:{id:1,speaker:'codex',origin:'debate',text:'首轮观点'},
  2:{id:2,speaker:'claude',origin:'debate-summary',text:'论道总结'},
  3:{id:3,speaker:'你',text:'论道之后的普通聊天'},
 },
 feed,
 esc:String,
 agentMeta:id=>({label:id,kind:'agent'}),
 api:p=>'/api/r/room1/'+p,
 poll(){polled++},
 hideModal(){modalClosed++},
 showModal(html){modalHtml=html},
 FormData:function(){return {get:k=>({feedback:'请重点补充边界场景',minimum:'1',maximum:'2'}[k]??'')}},
 document:{
  createElement:tag=>({tagName:tag,id:'',type:'',className:'',textContent:'',title:'',parentElement:null,onclick:null,remove(){if(this.parentElement){this.parentElement.children=this.parentElement.children.filter(x=>x!==this);this.parentElement=null}if(this.id)delete nodes[this.id]}}),
  getElementById:id=>id==='debateContinueForm'?formObj:(nodes[id]||(id==='debateContinueBtn'?null:node(id))),
 },
 async post(url,body){posts.push([url,JSON.parse(JSON.stringify(body))]);return [true,{debate:{topic:'议题',status:'running',completed_rounds:1}}]},
});
const origCreate=ctx.document.createElement;
ctx.document.createElement=tag=>{const el=origCreate(tag);return new Proxy(el,{set(target,prop,val){target[prop]=val;if(prop==='id'&&val)nodes[val]=target;return true}})};
vm.runInContext(part,ctx);
ctx.drawDebate();
assert.equal(ctx.document.getElementById('debateContinueBtn'),null);
ctx.S.debate={topic:'议题',status:'running',completed_rounds:0,participants:['codex','claude'],moderator:'claude'};
ctx.drawDebate();
assert.equal(ctx.document.getElementById('debateContinueBtn'),null);
ctx.S.debate={topic:'议题',status:'completed',completed_rounds:1,participants:['codex','claude'],moderator:'claude'};
ctx.drawDebate();
const btn=ctx.document.getElementById('debateContinueBtn');
assert.ok(btn);
assert.equal(btn.parentElement,msgNode2,'button must attach to last debate message, not post-debate chat or composer');
assert.equal(msgNode3.children.length,0);
btn.onclick();
assert.match(modalHtml,/继续论道/);
assert.match(modalHtml,/已辩 1 轮/);
(async()=>{
 await formObj.onsubmit({preventDefault(){}});
 assert.deepEqual(JSON.parse(JSON.stringify(posts)),[['/api/r/room1/debate/continue',{
  feedback:'请重点补充边界场景',participants:['codex','claude'],min_rounds:1,max_rounds:2,moderator:'claude'
 }]]);
 assert.equal(modalClosed,1);
 assert.equal(polled,1);
 assert.equal(ctx.S.debate.status,'running');
 assert.equal(ctx.document.getElementById('debateContinueBtn'),null);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_debate_blind_waiting_card_and_blind_first_toggle(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const meetingJs=fs.readFileSync('static/app-meeting.js','utf8');
const statusPart=meetingJs.slice(0,meetingJs.indexOf('// 公告'));
const debatePart=meetingJs.slice(meetingJs.indexOf('const debateBtn='),meetingJs.indexOf('function syncUndo('));

function makeEl(tag){
  const el={
    tagName:tag,id:'',type:'',className:'',textContent:'',title:'',hidden:false,open:false,disabled:false,
    parentElement:null,children:[],dataset:{},style:{setProperty(k,v){this[k]=v}},
    _classes:new Set(),
    classList:{
      add(...ks){ks.forEach(k=>el._classes.add(k))},
      remove(...ks){ks.forEach(k=>el._classes.delete(k))},
      toggle(k,v){if(v===undefined)v=!el._classes.has(k);if(v)el._classes.add(k);else el._classes.delete(k);return v},
      contains(k){return el._classes.has(k)},
    },
    set innerHTML(v){this._html=v},
    get innerHTML(){return this._html||''},
    appendChild(c){c.parentElement=this;this.children.push(c);return c},
    remove(){if(this.parentElement){this.parentElement.children=this.parentElement.children.filter(x=>x!==this);this.parentElement=null}},
    querySelector(sel){
      if(sel==='.progress-label')return el._label||(el._label=makeEl('span'));
      if(sel==='.progress-text')return el._text||(el._text=makeEl('div'));
      if(sel==='.live-answer-body')return el._answer||(el._answer=makeEl('div'));
      return null;
    },
    focus(){},
  };
  return el;
}

const feed=makeEl('div');
feed.scrollHeight=200;feed.scrollTop=180;feed.clientHeight=200;
feed.querySelector=()=>null;
const st=makeEl('div'), stText=makeEl('span'), debateBtn=makeEl('button');
const nodes={stText,debateBtn};
let modalHtml='', posts=[];
const blindInput={checked:false};
const formObj={
  elements:{namedItem:name=>({moderator:{value:'codex',innerHTML:''},topic:{focus(){}},minimum:{value:'0'},maximum:{value:'3'},blind_first:blindInput}[name])},
  querySelector:()=>({disabled:false,textContent:''}),
  querySelectorAll:()=>[{value:'codex'},{value:'antigravity'}],
  onchange:null,onsubmit:null,
};
const ctx=vm.createContext({tr:(zh)=>zh,
  RID:'room1',
  S:{
    meeting:'room1',
    participants:['codex','antigravity'],
    permissions:{codex:{read:true,post:true},antigravity:{read:true,post:true}},
    ais:{codex:{},antigravity:{}},
    running:['antigravity'],
    live:{},
    debate:{
      topic:'议题',status:'running',completed_rounds:0,
      participants:['codex','antigravity'],moderator:'antigravity',
      blind_active:true,blind_done:['codex'],blind_pending:['antigravity'],
    },
  },
  msgById:{},
  feed,st,
  esc:String,
  agentMeta:id=>({codex:{label:'Codex',kind:'agent'},antigravity:{label:'Antigravity',kind:'agent'}}[id]||null),
  agentColor:()=>'#34a853',
  api:p=>'/api/r/room1/'+p,
  poll(){},
  hideModal(){},
  showModal(html){modalHtml=html},
  fetch:()=>Promise.resolve({json:()=>Promise.resolve({})}),
  window:{__debateDefs:1},
  FormData:function(){return {get:k=>({topic:'新议题',minimum:'1',maximum:'3'}[k]??'')}},
  setInterval:()=>1,clearInterval(){},setTimeout:()=>1,clearTimeout(){},
  document:{
    createElement:makeEl,
    getElementById:id=>id==='debateForm'?formObj:(nodes[id]||(id==='debateContinueBtn'?null:(nodes[id]=makeEl('div')))),
  },
  async post(url,body){posts.push([url,JSON.parse(JSON.stringify(body))]);return [true,{debate:{topic:'新议题',status:'running',completed_rounds:0}}]},
});
vm.runInContext(statusPart+'\n'+debatePart+'\nglobalThis.__liveCards=liveCards;',ctx);

// 1) During blind first round, codex finished while antigravity is still running:
// codex must show a waiting card instead of vanishing, and status bar must mention blind waiting.
ctx.drawStatus();
assert.ok(ctx.__liveCards.has('codex'),'completed blind participant must keep a waiting card');
assert.ok(ctx.__liveCards.has('antigravity'),'still-running participant must keep a running card');
const codexCard=ctx.__liveCards.get('codex');
assert.ok(codexCard.node.classList.contains('is-blind-done'));
assert.match(codexCard.label.textContent,/已完成.*独立表态/);
assert.match(codexCard.label.textContent,/Antigravity/);
assert.match(stText.textContent,/Codex/);
assert.match(stText.textContent,/一并公开/);

// 2) Once blind round finishes, waiting card settles cleanly.
ctx.S.running=[];
ctx.S.debate.blind_active=false;
ctx.S.debate.blind_done=[];
ctx.S.debate.blind_pending=[];
ctx.drawStatus();
assert.equal(ctx.__liveCards.has('codex'),false);
assert.equal(ctx.__liveCards.has('antigravity'),false);

// 3) Opening debate modal exposes blind_first checkbox and passes blind_first:false when unchecked.
ctx.S.debate=null;
(async()=>{
  await debateBtn.onclick();
  assert.match(modalHtml,/name="blind_first"/);
  await formObj.onsubmit({preventDefault(){}});
  assert.equal(posts.length,1);
  assert.equal(posts[0][1].blind_first,false);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_collapsible_debate_bar_effective_rounds_and_compact_feed_event(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const indexHtml=fs.readFileSync('index.html','utf8');
assert.match(indexHtml,/id="debateBar"/);
const harnessCss=require('./tests/frontend_sources.cjs')('harness-ui.css');
assert.match(harnessCss,/#mainCard\s*>\s*#topBanners/);
const chatJs=fs.readFileSync('static/app-chat.js','utf8');
const addPart=chatJs.slice(chatJs.indexOf('function add('),chatJs.indexOf('function roomShareRecipients('));
const meetingJs=fs.readFileSync('static/app-meeting.js','utf8');
const debatePart=meetingJs.slice(meetingJs.indexOf('const debateBtn='),meetingJs.indexOf('function syncUndo('));

function makeNode(tag){
  const el={
    tagName:tag,id:'',className:'',textContent:'',title:'',hidden:false,disabled:false,
    parentElement:null,children:[],dataset:{},style:{setProperty(){},removeProperty(){}},
    _html:'',_classes:new Set(),
    classList:{
      add(...ks){ks.forEach(k=>el._classes.add(k))},
      remove(...ks){ks.forEach(k=>el._classes.delete(k))},
      toggle(k,v){if(v===undefined)v=!el._classes.has(k);if(v)el._classes.add(k);else el._classes.delete(k);return v},
      contains(k){return el._classes.has(k)},
    },
    set innerHTML(v){el._html=v},
    get innerHTML(){return el._html},
    appendChild(c){c.parentElement=el;el.children.push(c);return c},
    remove(){if(el.parentElement){el.parentElement.children=el.parentElement.children.filter(x=>x!==el);el.parentElement=null}},
    querySelector(sel){
      if(sel==='.debate-event-open')return el._openBtn||(el._openBtn=makeNode('button'));
      if(sel==='.debate-bar-summary')return el._sumBtn||(el._sumBtn=makeNode('button'));
      if(sel==='#debateBarToggle')return el._togBtn||(el._togBtn=makeNode('button'));
      if(sel==='#debateBarFinish')return el._finBtn||(el._finBtn=makeNode('button'));
      if(sel==='#debateBarContinue')return el._contBtn||(el._contBtn=makeNode('button'));
      if(sel==='.debate-bar-topic-full')return el._fullTopic||(el._fullTopic=makeNode('div'));
      return null;
    },
    querySelectorAll:()=>[],
    focus(){},
  };
  return el;
}

const feed=makeNode('div'), debateBar=makeNode('section'), debateBtn=makeNode('button');
const nodes={debateBar,debateBtn};
const minEffInput={value:''}, blindInput={checked:true}, finishNowInput={checked:false};
const formObj={
  elements:{namedItem:name=>({moderator:{value:'codex',innerHTML:''},topic:{focus(){}},minimum:{value:'0'},maximum:{value:'3'},min_effective_rounds:minEffInput,blind_first:blindInput,finish_now:finishNowInput}[name])},
  querySelector:()=>({disabled:false,textContent:''}),
  querySelectorAll:()=>[{value:'codex'},{value:'antigravity'}],
  onchange:null,onsubmit:null,
};
let modalHtml='', posts=[];
const ctx=vm.createContext({tr:(zh)=>zh,
  RID:'room1',
  S:{
    meeting:'room1',archived:false,
    participants:['codex','antigravity'],
    permissions:{codex:{read:true,post:true},antigravity:{read:true,post:true}},
    ais:{codex:{},antigravity:{}},
    debate:{
      topic:'第一行长议题\n第二行详细研究问题'.repeat(5),
      status:'running',completed_rounds:1,effective_rounds:1,
      min_rounds:1,min_effective_rounds:2,max_rounds:4,blind_first:true,
      participants:['codex','antigravity'],moderator:'codex',feedback:'',
    },
  },
  lastRun:{running:[],queued:0},
  msgById:{},
  feed,
  esc:String,
  render:t=>t,
  attHtml:()=>'',
  isAgent:()=>false,
  agentMeta:id=>({codex:{label:'Codex',kind:'agent'},antigravity:{label:'Antigravity',kind:'agent'}}[id]||null),
  agentColor:()=>'#34a853',
  agentLetter:()=>'C',
  canShareRoomResult:()=>false,
  api:p=>'/api/r/room1/'+p,
  poll(){},hideModal(){},showModal(h){modalHtml=h},
  fetch:()=>Promise.resolve({json:()=>Promise.resolve({})}),
  window:{__debateDefs:1},
  FormData:function(){return {get:k=>({topic:'新议题',minimum:'1',maximum:'4'}[k]??'')}},
  document:{
    createElement:makeNode,
    getElementById:id=>(id==='debateForm'||id==='debateResumeForm')?formObj:(nodes[id]||(nodes[id]=makeNode('button'))),
  },
  async post(url,body){posts.push([url,JSON.parse(JSON.stringify(body))]);return [true,{debate:{topic:'新议题',status:'running',completed_rounds:0,effective_rounds:0}}]},
});
vm.runInContext(debatePart+'\n'+addPart,ctx);

// 1) Collapsible bar starts collapsed, displays effective rounds badge, and toggles open/closed.
ctx.drawDebate();
assert.match(ctx.debateRoundSummary({completed_rounds:5,phase_start_round:2,max_rounds:5}),/历史 2 轮 · 本次 3\/3 轮/);
assert.match(ctx.debateRoundSummary({completed_rounds:5,max_rounds:3}),/5（原上限 3）/);
assert.match(ctx.debateRoundSummary({completed_rounds:5,effective_rounds:5,min_effective_rounds:3}),/有效 5 轮 · 最低 3/);
assert.equal(debateBar.hidden,false);
assert.equal(debateBar.classList.contains('is-open'),false);
assert.match(debateBar.innerHTML,/有效 1\/2 轮/);
assert.match(debateBar.innerHTML,/hidden>[\s\S]*debate-bar-meta/);

// 2) Long "开始论道：..." message in feed renders compactly without dumping full topic, and opens debateBar on click.
ctx.add({id:0,speaker:'系统',text:'开始论道：'+ctx.S.debate.topic,time:'14:00:00'});
const added=feed.children[0];
assert.ok(added.classList.contains('debate-event'));
assert.doesNotMatch(added.innerHTML,/第二行详细研究问题/);
added.querySelector('.debate-event-open').onclick();
assert.equal(debateBar.classList.contains('is-open'),true);
assert.doesNotMatch(debateBar.innerHTML,/debate-bar-body" hidden/);

// 3) Finished debate hides top debateBar, moves collapsed record to right sidebar, and renders summary as standalone card.
const sideDebateCard=makeNode('section'), sideDebateBox=makeNode('div'), sideDebateStatus=makeNode('span');
sideDebateCard.classList.add('shut');
nodes.sideDebateCard=sideDebateCard; nodes.sideDebateBox=sideDebateBox; nodes.sideDebateStatus=sideDebateStatus;
let openedInspectorTab='';
ctx.openInspectorTab=tab=>{openedInspectorTab=tab};
ctx.S.debate={...ctx.S.debate,status:'completed',completed_rounds:2,effective_rounds:2};
ctx.add({id:5,speaker:'antigravity',origin:'debate-summary',text:'## 最终结论\n\n采用方案 B。',time:'14:10:00'});
const summaryNode=feed.children.find(n=>n.dataset.id===5);
assert.ok(summaryNode.className.includes('debate-summary-card'));
assert.match(summaryNode.innerHTML,/debate-summary-banner/);
assert.match(summaryNode.innerHTML,/论道总结/);
assert.match(summaryNode.innerHTML,/debate-summary-body/);
ctx.drawDebate();
assert.equal(debateBar.hidden,true);
assert.equal(sideDebateCard.hidden,false);
assert.equal(sideDebateCard.classList.contains('shut'),true);
assert.match(sideDebateStatus.textContent,/已总结/);
assert.match(sideDebateBox.innerHTML,/定位到总结/);
assert.match(sideDebateBox.innerHTML,/继续论道/);
ctx.setDebateBarOpen(true);
assert.equal(openedInspectorTab,'board');
assert.equal(sideDebateCard.classList.contains('shut'),false);

// 4) debateForm leaves min_effective_rounds null when blank, and sends integer when filled.
ctx.S.debate=null;
(async()=>{
  await debateBtn.onclick();
  assert.match(modalHtml,/name="min_effective_rounds"/);
  assert.match(modalHtml,/可选/);
  minEffInput.value='';
  await formObj.onsubmit({preventDefault(){}});
  assert.equal(posts[0][1].min_effective_rounds,null);
  minEffInput.value='2';
  await formObj.onsubmit({preventDefault(){}});
  assert.equal(posts[1][1].min_effective_rounds,2);

  // 5) Retrying debate shows live retry badge in debateBar, failed debate shows resume controls and submits debate/resume.
  ctx.S.debate={
    topic:'断线恢复议题',status:'running',completed_rounds:0,effective_rounds:0,
    min_rounds:1,max_rounds:2,blind_first:true,participants:['codex','antigravity'],moderator:'codex',
    retrying:[{ai:'antigravity',attempt:3,max_retries:5,error:'timeout'}],
  };
  ctx.drawDebate();
  assert.match(debateBar.innerHTML,/自动重试 Antigravity \(3\/5\)/);

  ctx.S.debate={
    topic:'断线恢复议题',status:'failed',can_resume:true,completed_rounds:0,effective_rounds:0,
    min_rounds:1,max_rounds:2,blind_first:true,participants:['codex','antigravity'],moderator:'codex',
    checkpoint:{stage:'blind',round:0,done:['codex'],failed_agents:['antigravity'],has_stashed_blind:true},
    last_error:{ai:'antigravity',stage:'blind',message:'远端连接断开',retries:5},
  };
  ctx.add({id:9,speaker:'系统',text:'恢复论道：断线恢复议题',time:'14:12:00'});
  const resumeEvent=feed.children.find(n=>n.dataset.id===9);
  assert.ok(resumeEvent.classList.contains('debate-event'));
  assert.match(resumeEvent.innerHTML,/恢复了论道/);
  ctx.drawDebate();
  assert.match(sideDebateBox.innerHTML,/从断点恢复/);
  assert.match(sideDebateBox.innerHTML,/断点：第 1 轮（独立盲发）/);
  assert.match(sideDebateBox.innerHTML,/远端连接断开/);
  ctx.openDebateResume();
  assert.match(modalHtml,/从断点恢复论道/);
  assert.match(modalHtml,/上次失败/);
  finishNowInput.checked=true;
  await formObj.onsubmit({preventDefault(){}});
  assert.equal(posts[2][0],'/api/r/room1/debate/resume');
  assert.equal(posts[2][1].finish_now,true);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sidebar_switches_between_sessions_and_contacts(self):
        script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const src = fs.readFileSync('static/workspace.js', 'utf8');
const start = src.indexOf('const navSearch=document.getElementById(\'navSearch\');');
const end = src.indexOf('if(!/Mac|iPhone|iPad/', start);
const nodes = {};
const node = id => nodes[id] ||= {
  id, hidden: false, value: '', attrs: {}, listeners: {}, onclick: null,
  setAttribute(k, v) { this.attrs[k] = String(v); },
  addEventListener(type, fn) { this.listeners[type] = fn; },
  focus() {}, select() {}, blur() {},
};
node('contactsSection').hidden = true;
node('navSessionsButton').setAttribute('aria-pressed', 'true');
node('navContactsButton').setAttribute('aria-pressed', 'false');
const ctx = vm.createContext({tr:(zh)=>zh,
  document: { getElementById: node, addEventListener() {}, body: { classList: { add() {} } } },
  navigator: { platform: 'Win32' },
  isDesktopNav: () => true,
  setNavCollapsed() {},
  drawRooms() {},
});
vm.runInContext(src.slice(start, end), ctx);
assert.equal(node('navSessions').hidden, false);
assert.equal(node('contactsSection').hidden, true);
node('navContactsButton').onclick();
assert.equal(node('navSessions').hidden, true);
assert.equal(node('contactsSection').hidden, false);
assert.equal(node('navSessionsButton').attrs['aria-pressed'], 'false');
assert.equal(node('navContactsButton').attrs['aria-pressed'], 'true');
node('navSessionsButton').onclick();
assert.equal(node('navSessions').hidden, false);
assert.equal(node('contactsSection').hidden, true);
assert.equal(node('navSessionsButton').attrs['aria-pressed'], 'true');
assert.equal(node('navContactsButton').attrs['aria-pressed'], 'false');
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_open_new_and_draw_rooms_support_standalone_sessions(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const drawPart=source.slice(source.indexOf('const DEFAULT_ROOM_FILTERS='),source.indexOf('// The server supplies'));
const newPart=source.slice(source.indexOf('async function openNew('),source.indexOf('function syncMemberPermissionRow('));
const nodes={};function node(id){return nodes[id]||={innerHTML:'',value:'',textContent:'',attrs:{},dataset:{},
 setAttribute(k,v){this.attrs[k]=v},classList:{toggle(k,v){this[k]=v}},querySelectorAll:()=>[],focus(){}}}
let modalHtml='',projectOpened=false;
const ctx=vm.createContext({tr:(zh)=>zh,
  PROJECTS:[],ROOMS:[{id:'s1',project:'',standalone:true,title:'随手聊'}],
  RID:'s1',S:{title:'随手聊',project:'',standalone:true},collapsedProjects:new Set(),
  roomList:node('roomList'),CONTACTS:[],PERM_GROUPS:[],agCat:{default_dir:'/tmp'},
  document:{body:{classList:{remove(){}}},getElementById:node,title:''},
  drawRoomIdentity(){},roomBadge:()=>null,esc:String,uiIcon:()=>'',legacyProject:()=>'legacy-dir',
  openProject(){projectOpened=true},showModal:html=>modalHtml=html,hideModal(){},
  async pollRooms(){return {rooms:[],projects:[]}},async pollContacts(){},
});
vm.runInContext(drawPart+'\n'+newPart,ctx);
ctx.drawRooms();
assert.match(node('roomList').innerHTML,/独立会话/);
assert.match(node('roomList').innerHTML,/随手聊/);
ctx.openNew(true);
assert.equal(projectOpened,false,'openNew must not force creating a project');
assert.match(modalHtml,/value="" selected>独立会话<\/option>/);
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
