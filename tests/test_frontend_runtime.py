"""The original failure was hidden by the browser's non-JSON error handling."""
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest import mock


class ContactRoutes(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed for reply settings tests')
    def test_reply_settings_have_separate_message_and_room_controls(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const html=fs.readFileSync('index.html','utf8');
assert.match(html,/<header class="chat-toolbar">[\s\S]*?id="replyTargets"[\s\S]*?<\/header>/);
assert.doesNotMatch(html.match(/<footer>[\s\S]*?<\/footer>/)[0],/replyTargets|relayRequests/);

const chat=fs.readFileSync('static/app-chat.js','utf8');
const source=chat.slice(chat.indexOf('function semanticSettings('),chat.indexOf('function editTasks('));
const S={participants:['codex','antigravity'],reply_policy:{mode:'lead',lead:'codex',limit:4}};
const draft={},sent=[],nodes={};
let modal;
const ctx=vm.createContext({tr:(zh)=>zh,
  S,RID:'r',quote:null,routeKey:'',getDraft:()=>draft,routingKey:()=>'draft',
  getPlan:async()=>({targets:['antigravity'],policy:S.reply_policy}),
  document:{getElementById:id=>nodes[id]??=(id==='replyPolicyForm'?{
    elements:{mode:{},lead:{},limit:{value:4}}
  }:{})},
  esc:String,showModal:html=>{modal=html},hideModal(){},refreshRouting(){},saveDraft(){},poll(){},
  api:path=>path,post:async(path,body)=>{sent.push(path);return [true,body]},
  FormData:class{getAll(){return ['antigravity']}}
});
vm.runInContext(source,ctx);
(async()=>{
  await ctx.editRouting();
  assert.match(modal,/value="antigravity" checked/);
  assert.doesNotMatch(modal,/name="mode"/);
  nodes.routingForm.onsubmit({preventDefault(){}});
  assert.deepEqual(draft.targets,['antigravity']);
  nodes.openReplyPolicy.onclick();
  assert.match(modal,/name="mode"/);
  assert.doesNotMatch(modal,/name="target"/);
  nodes.replyPolicyForm.elements.mode.value='named';
  await nodes.replyPolicyForm.onsubmit({preventDefault(){}});
  assert.deepEqual(sent,['dispatch/settings']);
  assert.deepEqual(draft.targets,['antigravity']);
  assert.equal(S.reply_policy.mode,'named');
  S.participants=['observer']; S.members={observer:{transport:'human'}};
  await ctx.editRouting();
  assert.match(modal,/当前会话没有 AI/);
  assert.doesNotMatch(modal,/勾选|name="target"/);
  let opened=false;
  nodes.bAgents={click:()=>{opened=true}};
  nodes.manageReplyMembers.onclick();
  assert.equal(opened,true);
  ctx.S=null;
  vm.runInContext(chat.slice(chat.indexOf('function routingKey(){'),chat.indexOf('function previewMentions(){')),ctx);
  assert.equal(ctx.routingKey(),null);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for suggestion tests')
    def test_semantic_advice_requires_click_and_respects_newer_choices(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const chat=fs.readFileSync('static/app-chat.js','utf8');
const source=chat.slice(chat.indexOf('function semanticSettings('),chat.indexOf('async function editRouting('));
const S={semantic_routing:{revision:3},preview_rev:2},draft={},sent=[],note={},button={};
const boxes=['codex','claude'].map(value=>({value,checked:true,defaultChecked:true}));
const form={isConnected:true,querySelector:id=>id==='#semanticNote'?note:button,querySelectorAll:()=>boxes};
const ctx=vm.createContext({tr:(zh)=>zh, ta:{value:'侧栏按钮歪了'},S,RID:'r',pend:[],quote:null,esc:String,
  getDraft:()=>draft,routingKey:()=>'key',api:s=>s,post:async(path,data)=>{
    sent.push([path,data.text,data.suggest]);
    return [true,{preview_rev:2,branch_rev:0,targets:['codex','claude'],
      suggestion:{target:'claude',topic:'界面',revision:3}}]
  }});
vm.runInContext(source,ctx);
(async()=>{
  const html=ctx.semanticSettings({topics:{ui:'界面'},owners:{ui:'claude'},mode:'suggest',stats:{}},['claude'],String);
  assert.match(html,/topic-ui/);assert.equal(sent.length,0);
  const run=()=>ctx.suggestRecipients(form,'key');
  const stale=run();S.preview_rev=3;await stale;assert.ok(boxes[0].checked);
  S.preview_rev=2;const manual=run();boxes[1].checked=false;await manual;
  assert.ok(boxes[0].checked&&!boxes[1].checked);
  await run();assert.equal(sent.length,2);
  boxes[1].checked=true;await run();
  assert.deepEqual(sent[2],['dispatch/preview','侧栏按钮歪了',true]);
  assert.ok(!boxes[0].checked&&boxes[1].checked);assert.match(note.textContent,/建议只叫 claude/);
  assert.deepEqual(draft,{});assert.equal(button.disabled,false);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for preview and retry tests')
    def test_wait_preview_privacy_and_retry_after_lost_response(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const chat=fs.readFileSync('static/app-chat.js','utf8');
const preview=chat.slice(chat.indexOf('function routingApprovals()'),chat.indexOf('async function getPlan('));
const send=chat.slice(chat.indexOf('async function send(){'),chat.indexOf("document.getElementById('send').onclick"));
const draft={text:'可以',attachments:[]}, sent=[], errors=[];
const S={reply_policy:{},participants:['codex','claude'],task_waits:[{message_id:1}]};
const ta={value:''};
const ctx=vm.createContext({tr:(zh)=>zh, ta,S,RID:'r',quote:null,pend:[],sendingRooms:new Set(),uploads:new Map(),
  getDraft:()=>draft,persistDraft(){},saveDraft(){},restoreDraft(){},poll(){},setTimeout(){},api:s=>s,
  routingKey:()=>'x',routeKey:'',routePlan:null,alert:msg=>errors.push(msg),
  getPlan:async()=>S.task_waits.length ? {targets:['codex'],relay:['codex'],wait_message_id:1,preview_rev:2}
      : {targets:['codex','claude'],relay:['codex','claude'],wait_message_id:null,preview_rev:2},
  fetch:async(url,{body})=>{sent.push(JSON.parse(body));if(sent.length===1)throw Error('lost');return {ok:true}}
});
vm.runInContext(preview+'\n'+send,ctx);
for(const [text,want] of [['可以！','可以'],['测试通过了','测试通过了'],['@codex 继续','@codex 继续'],
  ['@codex 可以，但凭据不能发','@codex'],['可以吗？',''],['@陌生人 继续',''],['继续执行','']]){
  ta.value=text;assert.equal(ctx.previewMentions(),want);
}
(async()=>{
  ta.value='可以';await ctx.send();
  S.task_waits=[];assert.equal(ctx.previewMentions(),'');
  await ctx.send();assert.deepEqual(errors,['lost']);assert.equal(sent.length,2);
  assert.deepEqual(sent[0],sent[1]);assert.deepEqual(sent[0].targets,['codex']);
  assert.equal(sent[0].wait_message_id,1);assert.ok(sent[0].request_id);
  draft.text=ta.value='分支消息';
  S.task_branches={active:'linux',revision:1};
  ctx.getPlan=async()=>({targets:['codex'],relay:['codex'],branch_id:'old',branch_rev:0});
  await ctx.send();assert.equal(sent.length,2);assert.match(errors[1],/任务已变化/);
  ctx.getPlan=async()=>({targets:['codex'],relay:['codex'],branch_id:'linux',branch_rev:1});
  await ctx.send();assert.equal(sent[2].branch_id,'linux');assert.equal(sent[2].branch_rev,1);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(['node', '-e', script], cwd=root, check=True, timeout=15)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the streaming test')
    def test_event_stream_fallback_and_resume(self):
        subprocess.run(['node', 'tests/event-stream.cjs'], cwd=Path(__file__).resolve().parents[1],
                       check=True, timeout=15)

    def test_workspace_templates_have_no_inline_event_handlers(self):
        root = Path(__file__).resolve().parents[1]
        for path in [root / 'index.html', *(root / 'static').rglob('*.js'), *(root / 'static').glob('*.html')]:
            if path.name.endswith('.min.js'):
                continue
            with self.subTest(template=path.name):
                self.assertNotRegex(path.read_text(encoding='utf-8'), r"(?i)\son[a-z]+\s*=\s*['\"]")


    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test saved drafts')
    def test_drafts_survive_new_windows_and_stay_in_their_room(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const chat=fs.readFileSync('static/app-chat.js','utf8');
const source=chat.slice(chat.indexOf('let pend=[];'),chat.indexOf('const pendEl='));
function storage(){const data=new Map();return {getItem:key=>data.get(key)||null,setItem:(key,val)=>data.set(key,val),removeItem:key=>data.delete(key)}}
const localStorage=storage();
function windowContext(sessionStorage){
  const context=vm.createContext({tr:(zh)=>zh, RID:'first',ta:{},localStorage,sessionStorage,renderQuote(){},resizeComposer(){},drawPend(){}});
  vm.runInContext(source+'\nlet quote=null;',context);return context;
}
const session=storage();
session.setItem('any.draft.first',JSON.stringify({text:'旧草稿',attachments:[],quote:null}));
let context=windowContext(session);context.restoreDraft();assert.equal(context.ta.value,'旧草稿');
vm.runInContext("ta.value='会话一';pend.push({name:'粘贴.png',path:'one.png'});quote={id:4};saveDraft()",context);
context.RID='second';context.restoreDraft();assert.equal(context.ta.value,'');
context.ta.value='会话二';context.saveDraft();
context=windowContext(storage());context.restoreDraft();assert.equal(context.ta.value,'会话一');
assert.equal(vm.runInContext('pend[0].name',context),'粘贴.png');assert.equal(vm.runInContext('quote.id',context),4);
vm.runInContext("ta.value='';pend=[];quote=null;saveDraft()",context);
assert.equal(localStorage.getItem('any.draft.first'),null);
context.RID='second';context.restoreDraft();assert.equal(context.ta.value,'会话二');
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test draft uploads')
    def test_interrupted_paste_upload_resumes_in_its_original_room(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const chat=fs.readFileSync('static/app-chat.js','utf8');
const draft=chat.slice(chat.indexOf('let pend=[];'),chat.indexOf('const pendEl='));
const upload=chat.slice(chat.indexOf('async function upload('),chat.indexOf("document.getElementById('clip').onclick"));
const metadata=new Map(),files=new Map(),localStorage={getItem:k=>metadata.get(k)||null,
 setItem:(k,v)=>metadata.set(k,v),removeItem:k=>metadata.delete(k)};
const picture={name:'粘贴.png',size:256};
function openWindow(fetch){
  const context=vm.createContext({tr:(zh)=>zh, RID:'room-one',ta:{value:'保留的文字'},localStorage,
    sessionStorage:{getItem(){},removeItem(){}},renderQuote(){},resizeComposer(){},drawPend(){},
    crypto:{getRandomValues:()=>[1,2,3,4]},alert:message=>{throw Error(message)},fetch});
  vm.runInContext(draft+'\nlet quote=null;\n'+upload,context);
  context.draftUploadTransaction=async (_,op)=>op({put:entry=>files.set(entry.id,entry),delete:id=>files.delete(id),
    index:()=>({getAll:rid=>[...files.values()].filter(entry=>entry.rid===rid)})});
  return context;
}
(async()=>{
  let started=false;
  const beforeClose=openWindow((url,{body})=>{assert.match(url,/room-one\/upload/);assert.equal(body,picture);
    started=true;return new Promise(()=>{});});
  beforeClose.saveDraft();void beforeClose.upload(picture);await new Promise(setImmediate);
  assert.equal(started,true);assert.equal(files.size,1);
  const reopened=openWindow(async (url,{body})=>{assert.match(url,/room-one\/upload/);assert.equal(body,picture);
    return {ok:true,json:async()=>({name:picture.name,path:'files/one.png',kind:'image'})};});
  reopened.RID='room-two';reopened.restoreDraft();await reopened.resumeDraftUploads('room-two');
  assert.equal(reopened.ta.value,'');assert.equal(files.size,1);
  reopened.RID='room-one';reopened.restoreDraft();await reopened.resumeDraftUploads('room-one');
  assert.equal(reopened.ta.value,'保留的文字');assert.equal(files.size,0);
  assert.equal(JSON.parse(localStorage.getItem('any.draft.room-one')).attachments[0].name,picture.name);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test mobile upload behavior')
    def test_mobile_upload_reads_array_buffer_falls_back_name_and_room_id(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const chat=fs.readFileSync('static/app-chat.js','utf8');
const draft=chat.slice(chat.indexOf('let pend=[];'),chat.indexOf('const pendEl='));
const uploadPart=chat.slice(chat.indexOf('async function upload('),chat.indexOf("document.getElementById('clip').onclick"));
const onchangeLine=chat.match(/fileEl\.onchange=\(\)=>\{[^\n]+\};/)[0];
const storage=new Map(),localStorage={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
const requests=[],alerts=[];
const ctx=vm.createContext({tr:(zh)=>zh,
  RID:'room-mobile',
  ta:{value:''},
  fileEl:{files:[{name:'',type:'image/jpeg',size:4,arrayBuffer:async()=>new Uint8Array([1,2,3,4]).buffer}],value:'C:\\fakepath\\x.jpg'},
  filePickerRoom:null,
  localStorage,sessionStorage:{getItem(){},removeItem(){}},
  renderQuote(){},resizeComposer(){},drawPend(){},
  crypto:{getRandomValues:()=>[9,8,7,6]},
  Blob,Uint8Array,setTimeout,clearTimeout,
  alert:m=>alerts.push(m),
  fetch:async(url,opts)=>{
    requests.push({url,opts});
    if(url.includes('fail'))return {ok:false,status:502,text:async()=>'<html>Bad Gateway</html>'};
    return {ok:true,status:200,text:async()=>JSON.stringify({name:'upload.jpg',path:'room-mobile/files/upload.jpg',kind:'image'})};
  },
});
vm.runInContext(draft+'\nlet quote=null;\n'+uploadPart+'\n'+onchangeLine,ctx);
ctx.draftUploadTransaction=()=>new Promise(()=>{});
(async()=>{
  ctx.fileEl.onchange();
  for(let i=0;i<50&&!requests.length;i++)await new Promise(r=>setTimeout(r,20));
  assert.equal(requests.length,1);
  assert.match(requests[0].url,/\/api\/r\/room-mobile\/upload\?name=upload_\d{6}\.jpg/);
  assert.ok(requests[0].opts.body instanceof ArrayBuffer);
  assert.equal(requests[0].opts.headers['Content-Type'],'image/jpeg');
  assert.equal(alerts.length,0);
  const ok2=await ctx.upload({name:'fail.png',type:'image/png',size:2,arrayBuffer:async()=>new Uint8Array([5,6]).buffer},'room-mobile');
  assert.equal(ok2,false);
  assert.match(alerts[0],/HTTP 502/);
  const draft=ctx.getDraft(ctx.RID);
  assert.equal(draft.attachments.length,1);
  const over=await ctx.uploadFiles(Array(10).fill(ctx.fileEl.files[0]),ctx.RID);
  assert.equal(over.length,10);
  assert.ok(over.every(v=>!v));
  assert.equal(requests.length,2);
  assert.equal(draft.attachments.length,1);
  assert.match(alerts[1],/最多 10 个附件/);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test draft sending')
    def test_send_preserves_text_entered_before_response(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const chat=fs.readFileSync('static/app-chat.js','utf8');
const draft=chat.slice(chat.indexOf('let pend=[];'),chat.indexOf('const pendEl='));
const send=chat.slice(chat.indexOf('async function send(){'),chat.indexOf("document.getElementById('send').onclick"));
const data=new Map(),storage={getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)};
let value='第一条',writes=0,finish;
const ta={get value(){return value},set value(next){writes++;value=next}};
const context=vm.createContext({tr:(zh)=>zh, RID:'first',ta,localStorage:storage,sessionStorage:{getItem(){},removeItem(){}},
 renderQuote(){},resizeComposer(){},drawPend(){},poll(){},setTimeout(){},api:()=>'/api/send',
 alert:message=>{throw Error(message)},fetch:(url,{body})=>{
   assert.equal(JSON.parse(body).text,'第一条');
   return new Promise(resolve=>{finish=()=>resolve({ok:true})});
 }});
vm.runInContext(draft+'\nlet quote=null;\n'+send,context);
(async()=>{
  vm.runInContext("pend.push({path:'sent.png',kind:'image'});",context);
  const sending=context.send();
  value='正在输入第二条';
  vm.runInContext("pend.push({path:'next.png',kind:'image'});",context);
  finish();await sending;
  const saved=JSON.parse(storage.getItem('any.draft.first'));
  assert.equal(saved.text,value);assert.deepEqual(saved.attachments,[{path:'next.png',kind:'image'}]);
  assert.equal(writes,0);
  const ids=[];
  context.alert=()=>{};
  context.fetch=async(url,{body})=>{
    ids.push(JSON.parse(body).request_id);
    if(ids.length===1)throw Error('lost response');
    return {ok:true};
  };
  await context.send();
  vm.runInContext("drafts.clear();restoreDraft();",context);
  await context.send();
  assert.ok(ids[0]);assert.equal(ids[0],ids[1]);
  value='正在输入第二条';
  await context.send();
  assert.notEqual(ids[2],ids[1]);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test message recall draft restoration')
    def test_recall_restores_text_images_and_quote_to_original_room_composer(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const chat=fs.readFileSync('static/app-chat.js','utf8');
const draft=chat.slice(chat.indexOf('let pend=[];'),chat.indexOf('const pendEl='));
const recallPart=chat.slice(chat.indexOf('function applyMessageRecalls('),chat.indexOf('let attachmentPreviewController'));
const store=new Map();
const localStorage={getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
const img={name:'shot.png',path:'room-a/files/shot.png',url:'/files/room-a/files/shot.png',kind:'image'};
const origMsg={id:5,speaker:'你',time:'15:00',text:'撤回这句话',attachments:[img],reply_to:{id:2,speaker:'claude',text:'上文'}};
const ta={value:'',selection:null,focused:false,focus(){this.focused=true},setSelectionRange(a,b){this.selection=[a,b]}};
let pendingResolve,synced=0,polled=0;
const feedMap=new Map([[5,{className:'msg me'}]]);
const ctx=vm.createContext({tr:(zh)=>zh,
  RID:'room-a',ta,localStorage,sessionStorage:{getItem(){},removeItem(){}},
  renderQuote(){},resizeComposer(){},drawPend(){},hideMenu(){},poll(){polled++;},
  syncComposerBar(){synced++;},confirm:()=>true,alert:m=>{throw Error(m)},api:a=>'/api/r/'+ctx.RID+'/'+a,
  feed:{querySelector:sel=>{const m=sel.match(/data-id="(\d+)"/);return m?feedMap.get(+m[1])||null:null}},
  msgById:{2:{id:2,speaker:'claude',text:'上文'},5:origMsg,7:{id:7,speaker:'codex',text:'已发的回复'}},
  add(m,el){ctx.msgById[m.id]=m;if(el)el.recalled=m},
  post:()=>new Promise(r=>{pendingResolve=r}),
});
vm.runInContext(draft+'\nlet quote=null;\n'+recallPart,ctx);
(async()=>{
  // 1. Same-room recall restores text, image, quote into composer and localStorage
  const p1=ctx.recallMessage(5);
  pendingResolve([true,{ok:true,recalled:[5,7],draft:{text:'撤回这句话',attachments:[img],reply_to:{id:2,speaker:'claude',text:'上文'}}}]);
  await p1;
  assert.equal(ctx.msgById[7].recalled,true);
  assert.equal(ctx.ta.value,'撤回这句话');
  assert.equal(vm.runInContext('pend',ctx).length,1);
  assert.equal(vm.runInContext('pend[0].path',ctx),img.path);
  assert.equal(vm.runInContext('quote.id',ctx),2);
  assert.equal(ctx.ta.focused,true);
  assert.deepEqual(ctx.ta.selection,[5,5]);
  assert.equal(synced,1);
  assert.equal(polled,1);
  const saved=JSON.parse(localStorage.getItem('any.draft.room-a'));
  assert.equal(saved.text,'撤回这句话');
  assert.equal(saved.attachments[0].path,img.path);

  // 2. Switching rooms before recall response finishes only updates original room draft
  ctx.ta.value='草稿尾部';ctx.saveDraft();
  ctx.msgById[6]={id:6,speaker:'你',time:'15:01',text:'另一条撤回',attachments:[{name:'p2.png',path:'room-a/files/p2.png',kind:'image'}]};
  const p2=ctx.recallMessage(6);
  ctx.RID='room-b';ctx.restoreDraft();
  assert.equal(ctx.ta.value,'');
  pendingResolve([true,{ok:true,draft:{text:'另一条撤回',attachments:[{name:'p2.png',path:'room-a/files/p2.png',kind:'image'}],reply_to:null}}]);
  await p2;
  assert.equal(ctx.ta.value,'','room-b composer must stay clean');
  assert.equal(vm.runInContext('pend',ctx).length,0);
  const savedA=JSON.parse(localStorage.getItem('any.draft.room-a'));
  assert.equal(savedA.text,'另一条撤回\n草稿尾部');
  assert.equal(savedA.attachments.length,2);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test contact refresh')
    def test_contact_refresh_ignores_stale_responses_and_preserves_list(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const part=source.slice(source.indexOf('let contactsRequestSequence'),source.indexOf('function drawRoomIdentity'));
let pending=[],urls=[],writes=0,markup='';
const list={scrollTop:37,set innerHTML(v){writes++;markup=v},get innerHTML(){return markup}};
const context=vm.createContext({tr:(zh)=>zh, fetch:url=>{urls.push(url);return new Promise(resolve=>pending.push(resolve))},
 document:{activeElement:null,getElementById:id=>id==='contactList'?list:{}},
 esc:String,CONTACTS:[],agCat:{},drawQuick:()=>{}});
vm.runInContext(part,context);
const response=label=>({ok:true,json:async()=>({agents:[{id:'a',label,letter:'A',color:'#fff',driver:'cli',enabled:true,user:true}]})});
(async()=>{const old=context.refreshContacts(),fresh=context.refreshContacts();pending[1](response('新'));await fresh;
 pending[0](response('旧'));await old;assert.match(markup,/新/);assert.doesNotMatch(markup,/旧/);assert.equal(writes,1);
 const same=context.refreshContacts();pending[2](response('新'));await same;assert.equal(writes,1);assert.equal(list.scrollTop,37);
 const full=context.refreshContacts(null,true);
 const poll=context.pollContacts();
 assert.equal(context.pollContacts(),poll,'background polling should share an in-flight request');
 pending[4](response('新'));await poll;
 pending[3]({ok:true,json:async()=>({agents:[],hosts:[{id:'local'}],discovered_presets:[{id:'preset'}]})});await full;
 assert.equal(context.agCat.hosts[0].id,'local');
 assert.equal(context.agCat.discovered_presets[0].id,'preset');
 assert.equal(context.CONTACTS[0].label,'新');
 assert.deepEqual(urls,['/api/agents?summary=1','/api/agents?summary=1','/api/agents?summary=1','/api/agents?reload=1','/api/agents?summary=1']);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result=subprocess.run(['node','-e',script],cwd=root,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test contact routing UI')
    def test_same_brand_contacts_keep_separate_mentions_and_channels(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const ws=fs.readFileSync('static/workspace.js','utf8'), meeting=fs.readFileSync('static/app-meeting.js','utf8');
const part=ws.slice(ws.indexOf('function contactStatusLabel'),ws.indexOf('function drawRoomIdentity'));
const quick=meeting.match(/const pickMention=[\s\S]*?function drawQuick\(\)\{[\s\S]*?\n\}/)[0];
const boxes={contactList:{innerHTML:''},contactCount:{},quick:{innerHTML:'',dataset:{},querySelectorAll(){return []}}};
const contacts=[{id:'codex',label:'我的 Codex',kind:'agent',driver:'codex',enabled:true,builtin:true,color:'#fff',letter:'C'},
 {id:'friend-codex',label:'朋友的 Codex',kind:'agent',driver:'external',enabled:true,user:true,color:'#fff',letter:'C'}];
const ctx=vm.createContext({tr:(zh)=>zh, document:{getElementById:id=>boxes[id]},esc:s=>String(s),CONTACTS:contacts,
 agCat:{owner_devices:[{label:'我的手机',online:true}],connections:{'friend-codex':{state:'connected',label:'已连接'}},members:{'friend-codex':{automatic:true,device:'朋友的 Mac'}}},
 AG_DRV:{},S:{participants:['codex','friend-codex']},quickEl:boxes.quick});
vm.runInContext(part+'\n'+quick,ctx);ctx.drawContacts();ctx.drawQuick();
assert.doesNotMatch(boxes.contactList.innerHTML,/我的手机/);assert.match(boxes.contactList.innerHTML,/朋友的 Mac/);assert.match(boxes.contactList.innerHTML,/@friend-codex/);
assert.match(boxes.quick.innerHTML,/data-ins="@codex "[^>]*>@我的 Codex/);
assert.match(boxes.quick.innerHTML,/data-ins="@friend-codex "[^>]*>@朋友的 Codex/);
'''
        result=subprocess.run(['node','-e',script],cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test message rendering')
    def test_history_render_yields_and_stops_after_room_switch(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const runtime=require('./tests/frontend_sources.cjs')('app-runtime.js');
const source=runtime.match(/async function poll\(\)\{[\s\S]*?\n\}/)[0];
let rendered=[], yielded=0;
const context=vm.createContext({tr:(zh)=>zh, RID:'first', roomViewGeneration:0, polling:null, S:{}, since:0, curMeeting:'first',
 api:()=>'', fetch:async()=>({status:200,json:async()=>({meeting:'first',messages:Array.from({length:45},(_,id)=>({id})),next:45})}),
 feed:{scrollHeight:0,scrollTop:0,clientHeight:0}, add:m=>rendered.push(m.id), syncUndo:()=>{},
 setTimeout:f=>{yielded++; if(yielded===1)context.roomViewGeneration++; f()},
 document:{hidden:true}, loadState:async()=>{}, drawStatus:()=>{}, markSeen:()=>{}});
vm.runInContext(source,context);
(async()=>{await context.poll(); assert.equal(yielded,1); assert.equal(rendered.length,20); assert.equal(context.since,0)})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result=subprocess.run(['node','-e',script],cwd=root,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


class WorkspaceFolderPicker(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test the workspace picker')
    def test_macos_browser_picker_fills_both_project_forms_and_handles_cancel(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const workspace=fs.readFileSync('static/workspace.js','utf8');
const connections=require('./tests/frontend_sources.cjs')('connections.js');
assert.ok(workspace.includes("attachWorkspaceFolderPicker('pWd')"));
assert.ok(connections.includes("attachWorkspaceFolderPicker('connWorkdir')"));
const picker=workspace.match(/function attachWorkspaceFolderPicker\(inputId\)\{[\s\S]*?\n\}/)[0];
const agCat={local_workspace:true,macos_workspace_picker:true};
let next='/Users/demo/项目 A', events=0, button;
const input={value:'old',parentElement:{after(b){button=b}},dispatchEvent(){events++}};
const context=vm.createContext({tr:(zh)=>zh, agCat,document:{getElementById:()=>input,createElement:()=>({setAttribute(){}})},
  post:async url=>{assert.equal(url,'/api/projects/choose-workdir');return [true,{workdir:next}]},
  Event:function(){},alert:()=>{throw Error('unexpected alert')}});
vm.runInContext(picker,context);
(async()=>{
  context.attachWorkspaceFolderPicker('pWd');
  assert.equal(button.hidden,false);
  await button.onclick();
  assert.equal(input.value,next);
  next=null;
  await button.onclick();
  assert.equal(input.value,'/Users/demo/项目 A');
  assert.equal(events,1);
  assert.equal(button.disabled,false);
  agCat.local_workspace=false;
  button=null;
  context.attachWorkspaceFolderPicker('connWorkdir');
  assert.equal(button,null);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test the desktop bridge')
    def test_selection_and_cancel_keep_the_expected_path(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/workspace.js','utf8');
const helper=source.match(/function attachWorkspaceFolderPicker\(inputId\)\{[\s\S]*?\n\}/)[0];
let button, next='D:\\Project';
const parent={after(b){button=b}}, input={value:'old',parentElement:parent,dispatchEvent(){}};
const context=vm.createContext({tr:(zh)=>zh, document:{getElementById:()=>input,createElement:()=>({setAttribute(){}})},
 window:{pywebview:{api:{choose_workdir:async()=>next}},addEventListener(){}},Event:function(){},alert:()=>{throw Error('unexpected alert')}});
vm.runInContext(helper,context);context.attachWorkspaceFolderPicker('pWd');
(async()=>{assert.equal(button.hidden,false);await button.onclick();assert.equal(input.value,'D:\\Project');
 next=null;await button.onclick();assert.equal(input.value,'D:\\Project');assert.equal(button.disabled,false)})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node','-e',script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test the desktop bridge')
    def test_any_desktop_adapter_supports_tauri_without_faking_pywebview(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const ws=fs.readFileSync('static/workspace.js','utf8');
const bridgeCode=ws.slice(ws.indexOf('function createAnYDesktop'),ws.indexOf('// Contacts belong to the application'));
const pickerHelper=ws.match(/function attachWorkspaceFolderPicker\(inputId\)\{[\s\S]*?\n\}/)[0];
const invocations=[];
let button;
const input={value:'old',parentElement:{after(b){button=b}},dispatchEvent(){}};
const ctx=vm.createContext({tr:(zh)=>zh,
  document:{getElementById:()=>input,createElement:()=>({setAttribute(){}})},
  Event:function(){},
  alert:()=>{throw Error('unexpected alert')},
  addEventListener(){},
  removeEventListener(){},
  __TAURI_INTERNALS__:{invoke:async(cmd)=>{invocations.push(cmd);return cmd==='any_choose_workdir'?'D:\\TauriProject':'D:\\Agent\\bin.exe'}},
  __ANY_NATIVE_HEARTBEAT__:true,
});
ctx.window=ctx;
vm.runInContext(bridgeCode+'\n'+pickerHelper,ctx);
assert.equal(ctx.anyDesktop.kind,'tauri');
assert.equal(ctx.anyDesktop.nativeHeartbeat,true);
assert.equal(ctx.pywebview,undefined);
ctx.attachWorkspaceFolderPicker('pWd');
assert.equal(button.hidden,false);
(async()=>{
  await button.onclick();
  assert.equal(input.value,'D:\\TauriProject');
  const agentPath=await ctx.anyDesktop.chooseAgentFile();
  assert.equal(agentPath,'D:\\Agent\\bin.exe');
  assert.deepEqual(invocations,['any_choose_workdir','any_choose_agent_file']);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node','-e',script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ToolSettingsResponseLifetime(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed for deferred UI responses')
    def test_closed_or_replaced_agent_dialog_discards_old_tool_response(self):
        root=Path(__file__).resolve().parents[1]
        script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const meeting=fs.readFileSync('static/app-meeting.js','utf8');
const source=meeting.match(/async function loadTools\(a,x\)\{[\s\S]*?\n\}/)[0];
(async()=>{
 for(const replace of [true,false]){
  let pending,box={innerHTML:'original'},old=box;
  const ctx=vm.createContext({tr:(zh)=>zh, RID:'room-a',api:()=>'/api/r/room-a/tools',fetch:()=>new Promise(resolve=>pending=resolve),document:{getElementById:id=>{if(id==='toolsBox')return box;throw Error('stale dialog access')}}});
  vm.runInContext(source,ctx);
  const request=ctx.loadTools('claude',{});
  if(replace)box={innerHTML:'new dialog'};else ctx.RID='room-b';
  pending({ok:true,json:async()=>({mcp:[],plugins:[],skills:[]})});await request;
  assert.equal(old.innerHTML,'original');if(replace)assert.equal(box.innerHTML,'new dialog');
 }
})().catch(error=>{console.error(error);process.exitCode=1});
'''
        result=subprocess.run(['node','-e',script],cwd=root,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


class GuestInvitation(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_full_invitation_url_can_be_pasted_as_key(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const html = fs.readFileSync('static/join.html', 'utf8');
const match = html.match(/function invitationKey\(value\) \{[\s\S]*?\n\}/);
assert.ok(match, 'invitationKey missing');
const context = vm.createContext({tr:(zh)=>zh, URL, URLSearchParams});
vm.runInContext(match[0], context);
const key = 'VOTx5vAXUUhog34gr3_xomX_RhsF4KLFcpklNsDCVrA';
assert.equal(context.invitationKey('http://192.168.1.5:8766/join#key=' + key), key);
assert.equal(context.invitationKey('https://example.test/join#key=' + encodeURIComponent(key)), key);
assert.equal(context.invitationKey('  ' + key + '  '), key);
assert.equal(context.invitationKey(''), '');
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_join_page_script_runs_and_autoconnects_from_hash(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const html = fs.readFileSync('static/join.html', 'utf8');
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const key = 'VOTx5vAXUUhog34gr3_xomX_RhsF4KLFcpklNsDCVrA';
const elements = {};
function node(id) {
  if (!elements[id]) elements[id] = {
    id, value: '', textContent: '', disabled: false, onclick: null, onsubmit: null,
    children: [], replaceChildren() { this.children = []; },
    append(child) { this.children.push(child); },
    classList: { toggle() {} }, scrollTop: 0, scrollHeight: 0
  };
  return elements[id];
}
const calls = [], historyCalls = [];
const context = vm.createContext({tr:(zh)=>zh,
  URL, URLSearchParams,
  document: { getElementById: node, createElement: () => node('created-' + Math.random()) },
  location: { hash: '#key=' + key, pathname: '/join', search: '' },
  history: { replaceState: (state, title, url) => historyCalls.push(url) },
  setInterval: () => 0,
  fetch: async (url, options) => {
    if (url === '/') return {text: async () => 'guest page'};
    calls.push({ url, auth: (options.headers || {}).Authorization, body: options.body });
    if (url === '/api/external/hello') return { ok: true, json: async () => ({ contact: { label: '测试联系人', kind: 'user' } }) };
    if (url === '/api/external/rooms') return { ok: true, json: async () => ({
      contact: { label: '测试联系人', kind: 'user' }, rooms: [{ id: 'room-1', title: '测试会议' }]
    }) };
    if (url.startsWith('/api/external/messages')) return { ok: true, json: async () => ({ messages: [], next: 0, permissions: { post: false } }) };
    throw Error('unexpected ' + url);
  }
});
vm.runInContext(source, context);
setTimeout(() => {
  try {
    assert.equal(calls[0].url, '/api/external/hello');
    assert.equal(calls[0].auth, 'Bearer ' + key);
    assert.equal(historyCalls.length, 1);
    assert.equal(historyCalls[0], '/join');
    assert.equal(node('key').value, '');
    assert.match(node('identity').textContent, /测试联系人/);
    assert.equal(node('list').children.length, 1);
    assert.equal(node('title').textContent, '测试会议');
    assert.ok(calls.some(call => call.url.startsWith('/api/external/messages?room=room-1')),
              'a single invited room should open automatically');
  } catch (error) { console.error(error); process.exitCode = 1; }
}, 20);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class GuestIdentity(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test guest reconnection')
    def test_temporary_unauthorized_response_preserves_credential_and_recovers(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/join.html','utf8').match(/<script>([\s\S]*?)<\/script>/)[1];
const storage={any_guest_token:'guest-token',any_guest_last_room:'room-2'},elements={},timers=[];
const node=id=>elements[id]||(elements[id]={value:'',textContent:'',disabled:false,hidden:false,
 children:[],replaceChildren(){this.children=[]},append(v){this.children.push(v)},
 classList:{toggle(){}},scrollTop:0,scrollHeight:0});
let available=false;
const ctx=vm.createContext({tr:(zh)=>zh, URL,URLSearchParams,document:{getElementById:node,createElement:()=>node('child'+Math.random())},
 location:{hash:'',pathname:'/join',search:''},history:{replaceState(){}},setInterval(fn){timers.push(fn)},
 localStorage:{getItem:k=>storage[k]||null,setItem:(k,v)=>storage[k]=v,removeItem:k=>delete storage[k]},
 fetch:async(url)=>{if(url==='/')return {text:async()=> 'guest page'};
 if(url==='/api/external/rooms')return available?{ok:true,json:async()=>({contact:{label:'访客'},rooms:[{id:'room-2',title:'会话'}]})}:{ok:false,status:401,json:async()=>({error:'暂时无法验证'})};
 if(url.startsWith('/api/external/messages'))return {ok:true,json:async()=>({messages:[],next:0,permissions:{post:true}})};
 throw Error('unexpected '+url)}});
vm.runInContext(source,ctx);
setTimeout(()=>{try{assert.equal(storage.any_guest_token,'guest-token');assert.match(node('error').textContent,/无法验证/);
 available=true;timers[1]();setTimeout(()=>{try{assert.equal(node('title').textContent,'会话');assert.equal(storage.any_guest_token,'guest-token')}
 catch(e){console.error(e);process.exitCode=1}},30)}catch(e){console.error(e);process.exitCode=1}},30);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test restoring a guest room')
    def test_reopening_remembered_guest_restores_last_room(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/join.html','utf8').match(/<script>([\s\S]*?)<\/script>/)[1];
const storage={any_guest_token:'guest-token',any_guest_last_room:'room-2'},elements={};
const node=id=>elements[id]||(elements[id]={value:'',textContent:'',disabled:false,hidden:false,
 children:[],replaceChildren(){this.children=[]},append(v){this.children.push(v)},
 classList:{toggle(){}},scrollTop:0,scrollHeight:0});
const calls=[];
const ctx=vm.createContext({tr:(zh)=>zh, URL,URLSearchParams,document:{getElementById:node,createElement:()=>node('child'+Math.random())},
 location:{hash:'',pathname:'/join',search:''},history:{replaceState(){}},setInterval(){},
 localStorage:{getItem:k=>storage[k]||null,setItem:(k,v)=>storage[k]=v,removeItem:k=>delete storage[k]},
 fetch:async(url,opts)=>{calls.push(url);if(url==='/')return {text:async()=> 'guest page'};
 if(url==='/api/external/rooms')return {ok:true,json:async()=>({contact:{label:'访客'},rooms:[{id:'room-1',title:'一'},{id:'room-2',title:'二'}]})};
 if(url.startsWith('/api/external/messages'))return {ok:true,json:async()=>({messages:[],next:0,permissions:{post:true}})};
 throw Error('unexpected '+url)}});
vm.runInContext(source,ctx);
setTimeout(()=>{try{assert.equal(node('title').textContent,'二');assert.ok(calls.some(x=>x.includes('room=room-2')));
 assert.equal(storage.any_guest_token,'guest-token');assert.equal(storage.any_guest_last_room,'room-2');
 }catch(e){console.error(e);process.exitCode=1}},30);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_helpers_and_page_redeem_flow(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const html = fs.readFileSync('static/join.html', 'utf8');
const match = html.match(/function invitationValue\(value\) \{[\s\S]*?\n\}/);
assert.ok(match, 'invitationValue missing');
const helpers = vm.createContext({tr:(zh)=>zh, URL, URLSearchParams});
vm.runInContext(match[0], helpers);
assert.equal(helpers.invitationValue('http://192.168.1.5:8766/join#invite=inv_abc.def'), 'inv_abc.def');
assert.equal(helpers.invitationValue('  inv_abc.def  '), 'inv_abc.def');
assert.equal(helpers.invitationValue('http://192.168.1.5:8766/join#key=keyvalue'), '');

const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const elements = {};
function node(id) {
  if (!elements[id]) elements[id] = {
    id, value: '', textContent: '', hidden: false, disabled: false, onclick: null, onsubmit: null,
    children: [], replaceChildren() { this.children = []; }, append(c) { this.children.push(c); },
    classList: { toggle() {}, add() {}, remove() {} }, scrollTop: 0, scrollHeight: 0, focus() {}
  };
  return elements[id];
}
const calls = [], historyCalls = [], saved = {};
const store = {getItem: k => (k in saved ? saved[k] : null), setItem: (k, v) => { saved[k] = String(v); },
               removeItem: k => { delete saved[k]; }};
const context = vm.createContext({tr:(zh)=>zh,
  URL, URLSearchParams,
  document: { getElementById: node, createElement: () => node('created-' + Math.random()) },
  location: { hash: '#invite=inv_abc.def', pathname: '/join', search: '' },
  history: { replaceState: (state, title, url) => historyCalls.push(url) },
  localStorage: store,
  setInterval: () => 0,
  navigator: { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari/604.1' },
  crypto: { getRandomValues: array => { array.fill(7); return array; } },
  fetch: async (url, options) => {
    if (url === '/') return {text: async () => 'guest page'};
    calls.push({ url, auth: (options.headers || {}).Authorization, body: options.body ? JSON.parse(options.body) : null });
    if (url === '/api/guest/redeem') return { ok: true, json: async () => ({
      ok: true, token: 'guest-secret', contact: { id: 'guest-11111111', label: '访客' },
      room: 'room-1', rooms: [{ id: 'room-1', title: '测试会话' }], created: true
    }) };
    if (url === '/api/external/hello') return { ok: true, json: async () => ({ contact: { label: '访客', kind: 'user' } }) };
    if (url === '/api/external/rooms') return { ok: true, json: async () => ({
      contact: { label: '访客', kind: 'user' }, rooms: [{ id: 'room-1', title: '测试会话' }]
    }) };
    if (url.startsWith('/api/external/messages')) return { ok: true, json: async () => ({ messages: [], next: 0, permissions: { post: true } }) };
    throw Error('unexpected ' + url);
  }
});
node('namePrompt').hidden = true;
vm.runInContext(source, context);
setTimeout(() => {
  try {
    assert.equal(node('namePrompt').hidden, false, 'name prompt should be shown before redeeming');
    assert.equal(calls.length, 0, 'redeem must wait for the name');
    node('nameConfirm').onclick();
    setTimeout(() => {
      try {
        assert.ok(calls.some(c => c.url === '/api/guest/redeem'));
        const redeem = calls.find(c => c.url === '/api/guest/redeem');
        assert.equal(redeem.body.invite, 'inv_abc.def');
        assert.match(redeem.body.device_key, /^[0-9a-f]{64}$/);
        assert.equal(saved.any_guest_token, 'guest-secret');
        assert.equal(historyCalls[0], '/join');
        assert.ok(calls.some(c => c.url === '/api/external/rooms'));
        assert.equal(node('title').textContent, '测试会话');
        assert.equal(node('text').disabled, false, 'invited guest can send messages');
        node('key').value = 'http://192.168.1.5:8766/join#invite=inv_second.ticket';
        node('connect').onclick();
        setTimeout(() => {
          try {
            assert.ok(calls.some(c => c.url === '/api/guest/redeem' && c.body.invite === 'inv_second.ticket'));
          } catch (error) { console.error(error); process.exitCode = 1; }
        }, 20);
      } catch (error) { console.error(error); process.exitCode = 1; }
    }, 20);
  } catch (error) { console.error(error); process.exitCode = 1; }
}, 20);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class GuestWizard(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test device restoration')
    def test_remembered_device_restores_cookie_and_handles_revocation(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const html=fs.readFileSync('static/join.html','utf8');
const source=html.match(/async function restoreOwnDevice\(\)\{[\s\S]*?\n  \}/)[0];
async function run(revoked, acceptsCookie, hash='', remembered=true) {
 let removed=false, redirected=false, destination='', requests=[]; const own='dev_abc';
 const ctx=vm.createContext({tr:(zh)=>zh, URLSearchParams,saved:()=>remembered?own:'',save:(key,value)=>{if(!value)removed=true},location:{hash,replace:value=>{redirected=true;destination=value}},
  fetch:async (url,options)=>{requests.push(url); if(url==='/api/devices/restore')return {status:revoked?401:200,ok:!revoked};
   if(url==='/api/invites/resolve-owner')return {ok:true,json:async()=>({room:'room-1'})};
   return {text:async()=>acceptsCookie?'<meta name="rt-token" content="dev_abc">':'join page'};}});
 vm.runInContext(source,ctx); const result=await ctx.restoreOwnDevice(); return {result,removed,redirected,destination,requests};
}
(async()=>{let a=await run(false,true);assert.equal(a.redirected,true);assert.equal(a.result,true);
 a=await run(false,true,'#invite=inv_test');assert.equal(a.destination,'/?r=room-1');assert.ok(a.requests.includes('/api/invites/resolve-owner'));
 a=await run(false,true,'#invite=inv_test',false);assert.equal(a.destination,'/?r=room-1');
 a=await run(true,false);assert.equal(a.removed,true);assert.equal(a.redirected,false);
 a=await run(false,false);assert.equal(a.redirected,false);assert.equal(a.removed,false);})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_invite_url_and_status_labels(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const js = require('./tests/frontend_sources.cjs')('connections.js');
const context = vm.createContext({tr:(zh)=>zh, uiIcon: () => '', URL, Date});
vm.runInContext(js, context);
assert.equal(context.connectionGuestUrl('http://192.168.1.9:8766/join#invite=inv_abc.def'),
             'http://192.168.1.9:8766/join#invite=inv_abc.def');
assert.equal(context.connectionGuestUrl('http://192.168.1.9:8766/'), '');
assert.equal(context.connectionGuestUrl('https://test.invalid/join?secret=ignored#invite=inv_abc.def'), '');
assert.equal(context.connectionGuestUrl('javascript:invalid'), '');
assert.equal(context.connectionInviteStatus({revoked: true}), '已撤销');
assert.equal(context.connectionInviteStatus({expires: 1}), '已过期');
assert.equal(context.connectionInviteStatus({expires: 9999999999, guest_count: 2}), '已加入 2 位游客');
assert.equal(context.connectionInviteStatus({expires: 9999999999, guest_count: 0}), '等待加入');
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute the remote room form')
    def test_join_remote_room_opens_target_without_sending_a_local_request(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const input = {value: ''}, form = {elements: {address: input}}, error = {textContent: ''}, opened = [];
const context = vm.createContext({tr:(zh)=>zh,
  uiIcon: () => '', URL, TypeError,
  document: {getElementById: id => id === 'connJoinRoom' ? form : error},
  window: {open: (...args) => opened.push(args)},
});
vm.runInContext(require('./tests/frontend_sources.cjs')('connections.js'), context);
context.wizardFrame = (_wizard, html) => assert.match(html, /加入其他 AnY 会议室/);
context.renderJoinRemoteRoom({});
for (const value of ['http://192.168.1.9:8766', 'https://host.example/join#invite=inv_abc.def']) {
  input.value = value;
  form.onsubmit({preventDefault() {}});
  assert.equal(input.value, '');
  assert.equal(error.textContent, '');
}
assert.deepEqual(opened, [
  ['http://192.168.1.9:8766/join', '_blank', 'noopener,noreferrer'],
  ['https://host.example/join#invite=inv_abc.def', '_blank', 'noopener,noreferrer'],
]);
assert.equal(context.remoteRoomUrl('https://host.example/#key=abc'), 'https://host.example/join#key=abc');
for (const value of ['javascript:alert(1)', 'https://user@host.example/', 'https://host.example/enroll#device=dev_x',
                     'https://host.example/join?invite=abc', 'https://host.example/#invite=']) {
  input.value = value;
  form.onsubmit({preventDefault() {}});
  assert.ok(error.textContent);
}
assert.equal(opened.length, 2);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class LanInvite(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test reusable links')
    def test_reusable_device_link_is_exchanged_only_after_confirmation(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/enroll.html','utf8').match(/<script>([\s\S]*?)<\/script>/)[1];
let saved={},calls=[],redirect='',clean='';const els={};
const el=id=>els[id]||(els[id]={value:'',textContent:'',disabled:false,hidden:false});
const ctx=vm.createContext({tr:(zh)=>zh, URLSearchParams,navigator:{userAgent:'iPhone'},document:{getElementById:el},
 location:{hash:'#device=dev_test',pathname:'/enroll',search:'',origin:'http://example',replace:x=>redirect=x},
 history:{replaceState:(a,b,c)=>clean=c},localStorage:{getItem:k=>saved[k]||'',setItem:(k,v)=>saved[k]=v,removeItem:k=>delete saved[k]},
 fetch:async(url,options)=>{calls.push({url,body:JSON.parse(options.body)});return {ok:true,status:200}}});
vm.runInContext(source,ctx);
assert.equal(clean, '/enroll');
assert.match(el('address').textContent, /http:\/\/example/);
assert.equal(calls.length, 0);
assert.equal(redirect, '');
el('join').onclick().then(() => {
  assert.deepEqual(calls, [{url: '/api/devices/restore', body: {token: 'dev_test'}}]);
  assert.equal(saved.any_owner_device_token, 'dev_test');
  assert.equal(redirect, '/');
}).catch(error => { console.error(error); process.exitCode = 1; });
'''
        result = subprocess.run(['node','-e',script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test the device wizard')
    def test_enrollment_completion_returns_to_settings_after_refresh(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const js=require('./tests/frontend_sources.cjs')('connections.js');
const fn=js.match(/async function pollDeviceEnrollment\(w, id\) \{[\s\S]*?\n\}/)[0];
let closed=0, refreshed=0, cleared=0, status={devices:[]}, message={textContent:''};
const ctx=vm.createContext({tr:(zh)=>zh, wizardCurrent:()=>true, clearInterval:()=>cleared++,
 connectionGet:async()=>[true,status], refreshContacts:async()=>{refreshed++},
 connectionLeaveModal:()=>{assert.equal(refreshed,1);closed++},document:{getElementById:()=>message}});
vm.runInContext(fn,ctx);
(async()=>{const w={type:'mydevice',step:2,timer:1};await ctx.pollDeviceEnrollment(w,'dev_x');
 assert.equal(closed,0);status={devices:[{id:'dev_x',last_seen:123}]};await ctx.pollDeviceEnrollment(w,'dev_x');
 assert.equal(closed,0);assert.match(message.textContent,/复制/);w.deviceCopied=true;await ctx.pollDeviceEnrollment(w,'dev_x');
 assert.equal(closed,1);assert.equal(refreshed,1);assert.equal(cleared,1)})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_my_device_can_enter_custom_tailscale_serve_address(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const elements = {};
function node(id) { return elements[id] ||= {value:'', hidden:false, innerHTML:'', textContent:'',
  replaceChildren(...children){this.children=children}, classList:{toggle(){}}, querySelectorAll(){return []}}; }
const context = vm.createContext({tr:(zh)=>zh, URL, uiIcon:()=>'', esc:s=>s,
  location:{origin:'any-desktop://app'}, document:{createElement:()=>({}),getElementById:id=>id==='connEvidence'?null:node(id),
    querySelector:selector=>selector==='meta[name=any-browser-origin]' ? {content:'http://127.0.0.1:8765'} : null},
  fetch:async()=>({ok:true,json:async()=>({account:{},devices:[]})})});
const core=fs.readFileSync('static/app-core.js','utf8');
vm.runInContext(core.slice(core.indexOf('const AnyDOM ='), core.indexOf('function esc(s)')),context);
vm.runInContext(require('./tests/frontend_sources.cjs')('connections.js'), context);
(async()=>{
  const w={type:'mydevice',base:'http://100.64.0.5:8767',info:{lan_url:'http://192.168.1.5:8766',tailscale_url:'http://100.64.0.5:8767'},form:{}};
  context.wizardFrame = (_wizard, html) => {
    assert.match(html, /<option value="300">5 分钟<\/option>/);
    assert.match(html, /<option value="2592000" selected>30 天<\/option>/);
    assert.match(html, /<option value="7776000">90 天<\/option>/);
    assert.match(html, /<option value="never">永不过期<\/option>/);
  };
  context.renderConnectionSetup(w);
  assert.match(context.deviceStatusText({id:'phone',expires_at:null}), /永不过期/);
  const select=node('connDeviceBase'), custom=node('connDeviceCustomBase');
  const rendered = select.children.map(x => x.textContent + x.value).join(' ');
  assert.match(rendered, /自定义 HTTPS 地址/);
  assert.match(rendered, /http:\/\/127\.0\.0\.1:8765/);
  assert.ok(rendered.indexOf('192.168.1.5:8766') < rendered.indexOf('100.64.0.5:8767'));
  assert.match(node('connDeviceBaseHint').textContent, /远程或局域网地址/);
  select.value='__custom__'; select.onchange();
  assert.equal(custom.hidden,false);
  custom.value='https://host.example.ts.net/'; custom.oninput();
  assert.equal(w.base,'https://host.example.ts.net');
  select.value='http://100.64.0.5:8767'; select.onchange();
  assert.equal(custom.hidden,true);
  assert.equal(w.base,'http://100.64.0.5:8767');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_owner_device_config_renders_and_submits_settings(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const nodes = {};
const posted = [];
let modalHtml = '';
const node = id => (nodes[id] = nodes[id] || {
  id, value: '', textContent: '', innerHTML: '', checked: false, hidden: false, disabled: false,
  attrs: {}, classList: { toggle() {} },
  setAttribute(k, v) { this.attrs[k] = v; },
  querySelectorAll() { return []; },
});
const roomChecks = [
  { dataset: { deviceRoom: 'r1' }, checked: true },
  { dataset: { deviceRoom: 'r2' }, checked: false },
];
const context = vm.createContext({tr:(zh)=>zh,
  URL, esc: s => String(s), uiIcon: () => '', agCat: { local_workspace: true },
  post: async (url, body) => { posted.push([url, body]); return [true, { device: { id: 'dev_1', ...body } }]; },
  refreshContacts: async () => {}, loadState: async () => {},
  hasModalBack: () => true, popModalBack: () => {}, hideModal: () => {},
  showModal: html => { modalHtml = html; },
  document: {
    getElementById: id => node(id),
    querySelectorAll: sel => sel === '#devCfgRooms input[data-device-room]' ? roomChecks : [],
  },
});
vm.runInContext(require('./tests/frontend_sources.cjs')('connections.js'), context);
(async () => {
  const box = node('listBox');
  const dev = { id: 'dev_1', label: '老手机', default_dispatch: false, dispatch_rooms: ['r1'], online: true, current: false };
  const rooms = [{ id: 'r1', title: '会议一', standalone: false, archived: false }, { id: 'r2', title: '独立', standalone: true, archived: false }];
  context.renderOwnerDevicesList(box, [dev], rooms, {});
  assert.match(box.innerHTML, /老手机/);
  assert.match(box.innerHTML, /已授权 1 个会话派活/);
  assert.match(box.innerHTML, /data-device-config="dev_1"/);
  node('devCfgLabel').value = '工作平板';
  node('devCfgDefaultDispatch').checked = true;
  roomChecks[1].checked = true;
  context.openOwnerDeviceConfig(dev, rooms, { onSaved: async () => {} });
  assert.match(modalHtml, /配置设备 · 老手机/);
  await node('devCfgSave').onclick();
  assert.equal(posted.length, 1);
  assert.equal(posted[0][0], '/api/devices/config');
  assert.deepEqual(JSON.parse(JSON.stringify(posted[0][1])), {
    id: 'dev_1', label: '工作平板', default_dispatch: true, dispatch_rooms: ['r1', 'r2'],
  });
  context.openOwnerDeviceConfig({...dev, personal:true, default_dispatch:true,
    configured_dispatch_rooms:['r1','r2'], dispatch_rooms:[], read_only:true}, rooms, {});
  assert.equal(node('devCfgScope').hidden,true);
  assert.ok(roomChecks.every(input=>input.disabled));
  await node('devCfgSave').onclick();
  assert.equal(posted[1][1].read_only,false);
  assert.ok(!('dispatch_rooms' in posted[1][1]));
  node('devCfgDefaultDispatch').checked=false;
  node('devCfgDefaultDispatch').onchange();
  assert.equal(node('devCfgScope').hidden,false);
  assert.ok(roomChecks.every(input=>!input.disabled));
  roomChecks[1].checked=false;
  await node('devCfgSave').onclick();
  assert.deepEqual(Array.from(posted[2][1].dispatch_rooms),['r1']);
})().catch(e => { console.error(e); process.exitCode = 1; });
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_lan_base_and_loopback_warning(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const js = require('./tests/frontend_sources.cjs')('connections.js');
const context = vm.createContext({tr:(zh)=>zh, uiIcon: () => '', URL});
vm.runInContext(js, context);
const origin = 'http://127.0.0.1:8765', lan = 'http://192.168.1.5:8766';
assert.equal(context.connectionDefaultBase('user', {lan_url: lan}, origin), lan);
assert.equal(context.connectionDefaultBase('external', {lan_url: lan}, origin), lan);
assert.equal(context.connectionDefaultBase('http', {lan_url: lan}, origin), origin);
assert.equal(context.connectionDefaultBase('user', {}, origin), origin);
assert.equal(context.connectionDefaultBase('mydevice',
  {tailscale_url: 'http://100.64.0.5:8767', lan_url: lan}, origin), lan);   // 同一 WiFi 默认局域网
assert.equal(context.connectionDefaultBase('mydevice',
  {tailscale_url: 'http://100.64.0.5:8767'}, origin), 'http://100.64.0.5:8767');
assert.equal(context.connectionDefaultBase('mydevice', {lan_url: lan}, origin), lan);
assert.equal(context.connectionDefaultBase('mydevice', {}, origin), origin);
assert.equal(context.connectionDefaultBase('mydevice',
  {lan_url: lan, tailscale_url: 'http://100.64.0.5:8767'}, 'http://100.64.0.5:8767'), 'http://100.64.0.5:8767');
assert.equal(context.connectionDefaultBase('mydevice',
  {lan_url: lan, tailscale_url: 'https://box.example.ts.net:8767'}, origin), 'https://box.example.ts.net:8767');
assert.equal(context.connectionDefaultBase('mydevice',
  {lan_url: lan, tailscale_url: 'https://box.example.ts.net:8767', tailscale_serve_url: 'https://box.example.ts.net'}, origin), 'https://box.example.ts.net');
assert.equal(context.connectionDefaultBase('mydevice',
  {network_mode: 'custom_domain', custom_base_url: 'http://my-host.local:9000', lan_url: lan, tailscale_serve_url: 'https://box.example.ts.net'}, origin), 'http://my-host.local:9000');
assert.equal(context.connectionDefaultBase('mydevice',
  {network_mode: 'cloud_relay', lan_url: lan, tailscale_serve_url: 'https://box.example.ts.net'}, origin), '');
const remote = 'https://bridge.example.test';
for (const type of ['user', 'external', 'mydevice'])
  assert.equal(context.connectionDefaultBase(type, {lan_url: lan, tailscale_url: 'http://100.64.0.5:8767'}, remote), remote);
assert.ok(vm.runInContext('CONNECTION_TYPES.mydevice', context));
assert.match(context.connectionBaseWarning('http://127.0.0.1:8765'), /只有这台电脑/);
assert.match(context.connectionBaseWarning('http://localhost:8765'), /只有这台电脑/);
assert.match(context.connectionBaseWarning('http://[::1]:8765'), /只有这台电脑/);
assert.equal(context.connectionBaseWarning(lan), '');
assert.match(context.connectionBaseWarning('not a url'), /格式/);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_qr_is_generated_locally(self):
        root = Path(__file__).resolve().parents[1]
        self.assertTrue(Path(root, 'static', 'qrcode.min.js').is_file())
        html = Path(root, 'index.html').read_text(encoding='utf-8')
        html = Path(root, 'static', 'app', 'main.js').read_text(encoding='utf-8').replace('../', '/static/')
        self.assertIn('/static/qrcode.min.js', html)
        self.assertLess(html.index('/static/qrcode.min.js'), html.index('/static/connections.js'))
        self.assertNotIn('qrserver', html + Path(root, 'static', 'connections.js').read_text(encoding='utf-8'))


class DesktopOwnerTab(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_owner_tab_validation_and_shared_instance(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const coreJs = fs.readFileSync('static/app-core.js', 'utf8');
const runtimeJs = require('./tests/frontend_sources.cjs')('app-runtime.js');
const valid = 'A'.repeat(32);
const idMatch = coreJs.match(/function ownerTabId\(search\)\{[\s\S]*?\n\}/);
assert.ok(idMatch, 'ownerTabId missing');
const idContext = vm.createContext({tr:(zh)=>zh, URLSearchParams});
vm.runInContext(idMatch[0], idContext);
assert.equal(idContext.ownerTabId('?owner_tab=' + valid), valid);
assert.equal(idContext.ownerTabId('?owner_tab=short'), '');
assert.equal(idContext.ownerTabId('?owner_tab=' + 'B'.repeat(81)), '');
assert.equal(idContext.ownerTabId('?owner_tab=' + encodeURIComponent('bad/id')), '');
assert.equal(idContext.ownerTabId(''), '');

function runOwner(search, reloaded, stored) {
  const marker = '// Each owner tab registers separately.';
  const begin = coreJs.indexOf('(function(){', coreJs.indexOf(marker));
  const end = coreJs.indexOf('})();', begin) + 5;
  const source = coreJs.slice(begin, end);
  const calls = [], listeners = [], storedWrites = [];
  const context = vm.createContext({tr:(zh)=>zh,
    URLSearchParams,
    crypto: {randomUUID: () => '11111111-2222-3333-4444-555555555555'},
    performance: {getEntriesByType: () => [{type: reloaded ? 'reload' : 'navigate'}]},
    sessionStorage: {getItem: () => stored, setItem: (key, value) => storedWrites.push([key, value])},
    fetch: (url, options) => { calls.push({url, body: JSON.parse(options.body)}); return Promise.resolve(); },
    setInterval: () => 1,
    addEventListener: (type, handler) => listeners.push({type, handler}),
    document: {getElementById: () => ({onclick: null})},
    location: {search},
    confirm: () => false, alert: () => {}
  });
  const instanceMatch = coreJs.match(/function ownerInstance\(\)\{[\s\S]*?\n\}/);
  assert.ok(instanceMatch, 'ownerInstance missing');
  vm.runInContext(idMatch[0], context);
  vm.runInContext(instanceMatch[0], context);
  vm.runInContext(source, context);
  return {calls, listeners, storedWrites};
}

let result = runOwner('?owner_tab=' + valid, false, null);
assert.equal(result.calls[0].body.tab, valid);
assert.equal(result.calls[0].body.instance, valid);
assert.equal(result.storedWrites.length, 0);
assert.equal(result.listeners.some(item => item.type === 'beforeunload'), false);
assert.equal(result.listeners.some(item => item.type === 'pagehide'), true);

result = runOwner('', true, 'stored-tab-value');
assert.equal(result.calls[0].body.tab, 'stored-tab-value');
assert.equal(result.calls[0].body.instance, '11111111222233334444555555555555');
assert.deepEqual(result.storedWrites, [['any_owner_tab', 'stored-tab-value']]);
assert.equal(result.listeners.some(item => item.type === 'beforeunload'), true);

result = runOwner('?owner_tab=short');
assert.equal(result.calls[0].body.tab, '11111111222233334444555555555555');
assert.equal(result.storedWrites.length, 1);

const nativeMarker = '// Each owner tab registers separately.';
const nativeInstanceMatch = coreJs.match(/function ownerInstance\(\)\{[\s\S]*?\n\}/);
const nativeBegin = coreJs.indexOf('(function(){', coreJs.indexOf(nativeMarker));
const nativeEnd = coreJs.indexOf('})();', nativeBegin) + 5;
const nativeCalls = [], nativeListeners = [];
const nativeCtx = vm.createContext({tr:(zh)=>zh,
  URLSearchParams,
  crypto: {randomUUID: () => '11111111-2222-3333-4444-555555555555'},
  performance: {getEntriesByType: () => [{type: 'navigate'}]},
  sessionStorage: {getItem: () => null, setItem() {}},
  fetch: (url, options) => { nativeCalls.push({url, body: JSON.parse(options.body)}); return Promise.resolve(); },
  setInterval: () => { throw Error('duplicate timer must not run under nativeHeartbeat'); },
  addEventListener: (type) => nativeListeners.push(type),
  document: {getElementById: () => ({onclick: null})},
  location: {search: '?owner_tab=' + valid},
  window: {anyDesktop: {nativeHeartbeat: true}, __ANY_NATIVE_HEARTBEAT__: true},
  __ANY_NATIVE_HEARTBEAT__: true,
  confirm: () => false, alert: () => {}
});
vm.runInContext(idMatch[0], nativeCtx);
vm.runInContext(nativeInstanceMatch[0], nativeCtx);
vm.runInContext(coreJs.slice(nativeBegin, nativeEnd), nativeCtx);
assert.equal(nativeCalls.length, 0);
assert.equal(nativeListeners.length, 0);

const roomMatch = runtimeJs.match(/function switchRoom\(id,replace,focusComposer=false\)\{[\s\S]*?\n\}/);
assert.ok(roomMatch, 'switchRoom missing');
const resetMatch = runtimeJs.match(/function resetRoomView\(\)\{[\s\S]*?\n\}/);
assert.ok(resetMatch, 'resetRoomView missing');
let pushed = null;
const draftByRoom = {'room-1':'第一场', 'room-2':''};
const composer = {value:'', blur(){}};
const roomContext = vm.createContext({tr:(zh)=>zh,
  RID: null, roomViewGeneration: 0, ta: composer,
  restoreDraft: () => {composer.value=draftByRoom[roomContext.RID]}, post: () => {}, api: () => '', drawRooms: () => {},
  hideMenu(){}, setMeetingSide(){}, selectionTools:{}, msgById:{},
  showAnn(){}, closeEdit(){}, vw:{classList:{contains:()=>false}},
  document:{getElementById:()=>({dataset:{}})},
  saveDraft: () => {throw Error('switching rooms must not save the visual field into a draft')}, resumeDraftUploads: () => {},
  poll: () => Promise.resolve(), feed: {scrollTop: 0, scrollHeight: 0}, queueJump: () => {},
  location: {search: '?owner_tab=' + valid},
  history: {replaceState: (state, title, url) => { pushed = url; },
            pushState: (state, title, url) => { pushed = url; }},
  encodeURIComponent, URLSearchParams
});
vm.runInContext(resetMatch[0]+'\n'+roomMatch[0], roomContext);
roomContext.switchRoom('room-1', true);
assert.ok(pushed.includes('owner_tab=' + valid), pushed);
assert.ok(pushed.includes('r=room-1'), pushed);
assert.equal(composer.value, '第一场');
roomContext.switchRoom('room-2');
assert.equal(composer.value, '');
composer.value='浏览器恢复的旧值';
roomContext.switchRoom('room-1');
assert.equal(composer.value, '第一场');
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class InsecureContext(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_owner_tab_registers_without_random_uuid(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const coreJs = fs.readFileSync('static/app-core.js', 'utf8');
const marker = '// Each owner tab registers separately.';
const begin = coreJs.indexOf('(function(){', coreJs.indexOf(marker));
const end = coreJs.indexOf('})();', begin) + 5;
const source = coreJs.slice(begin, end);
const calls = [], storedWrites = [];
const context = vm.createContext({tr:(zh)=>zh,
  URLSearchParams,
  crypto: {},
  performance: {getEntriesByType: () => [{type: 'navigate'}]},
  sessionStorage: {getItem: () => null, setItem: (key, value) => storedWrites.push([key, value])},
  fetch: (url, options) => { calls.push({url, body: JSON.parse(options.body)}); return Promise.resolve(); },
  setInterval: () => 1,
  addEventListener: () => {},
  document: {getElementById: () => ({onclick: null})},
  location: {search: ''}, confirm: () => false, alert: () => {}
});
const idMatch = coreJs.match(/function ownerTabId\(search\)\{[\s\S]*?\n\}/);
assert.ok(idMatch, 'ownerTabId missing');
const instanceMatch = coreJs.match(/function ownerInstance\(\)\{[\s\S]*?\n\}/);
assert.ok(instanceMatch, 'ownerInstance missing');
vm.runInContext(idMatch[0], context);
vm.runInContext(instanceMatch[0], context);
vm.runInContext(source, context);
assert.equal(calls.length, 1);
const id = calls[0].body.instance;
assert.match(id, /^[A-Za-z0-9_-]{16,80}$/);
assert.equal(calls[0].body.tab, id);
assert.deepEqual(storedWrites, [['any_owner_tab', id]]);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class DeviceWizard(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_device_code_url_and_name(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const js = require('./tests/frontend_sources.cjs')('connections.js');
const context = vm.createContext({tr:(zh)=>zh, uiIcon: () => '', URL});
vm.runInContext(js, context);
assert.equal(context.connectionDeviceName('  '), '我的设备');
assert.equal(context.connectionDeviceName('  我的 iPhone  '), '我的 iPhone');
assert.equal(context.connectionDeviceUrl('http://192.168.1.9:8766', 'code_abc.def'),
             'http://192.168.1.9:8766/enroll#code=code_abc.def');
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class BrowserErrors(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_legacy_backend_and_http_errors_are_actionable(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const coreJs = fs.readFileSync('static/app-core.js', 'utf8');
const js = require('./tests/frontend_sources.cjs')('connections.js');
const context = vm.createContext({tr:(zh)=>zh, });
vm.runInContext(coreJs.match(/^function apiError.*$/m)[0], context);
vm.runInContext(coreJs.match(/^async function post.*$/m)[0], context);
vm.runInContext(js.match(/async function checkConnectionBackend\(signal\) \{[\s\S]*?\n\}/)[0], context);
(async () => {
 context.fetch = async () => ({ok:false,status:404,json:async()=>{throw Error('HTML response')}});
 let result = await context.post('/api/contacts/check', {});
 assert.equal(result[0], false); assert.match(result[1].error, /旧版本/);
 await assert.rejects(context.checkConnectionBackend(), /无法连接/);
 context.fetch = async () => ({ok:false,status:403,json:async()=>({error:'owner only'})});
 result = await context.post('/api/agents/add', {});
 assert.equal(result[0], false); assert.match(result[1].error, /刷新/);
 context.fetch = async () => ({ok:false,status:403,json:async()=>({error:'origin not allowed'})});
 result = await context.post('/api/agents/add', {});
 assert.equal(result[0], false); assert.match(result[1].error, /刷新/);
 context.fetch = async () => ({ok:false,status:403,json:async()=>({error:'这个接口只给网页上的用户用；外部程序请用 /api/post 或 /mcp 并写明自己的身份'})});
 result = await context.post('/api/agents/add', {});
 assert.equal(result[0], false); assert.match(result[1].error, /刷新/);
 const dispatchMsg = '这台设备尚未获准在本会话派活，请在运行 AnY 的电脑上授权';
 context.fetch = async () => ({ok:false,status:403,json:async()=>({error:dispatchMsg})});
 result = await context.post('/api/r/room-1/mode', {mode:'work'});
 assert.equal(result[0], false); assert.equal(result[1].error, dispatchMsg);
 context.fetch = async () => {throw Error('connection refused')};
 result = await context.post('/api/agents/add', {});
 assert.equal(result[0], false); assert.match(result[1].error, /无法连接/);
 const version = fs.readFileSync('pyproject.toml','utf8').match(/^version = "([^"]+)"/m)[1];
 const revision = Number(fs.readFileSync('bridge/version.py','utf8').match(/^API_REVISION = (\d+)/m)[1]);
 context.fetch = async () => ({ok:true,json:async()=>({app:'AI Bridge',version:'old',api_revision:revision})});
 await assert.rejects(context.checkConnectionBackend(), /版本不一致/);
 context.fetch = async () => ({ok:true,json:async()=>({app:'AI Bridge',version,api_revision:revision})});
 await context.checkConnectionBackend();
 context.fetch = async () => ({ok:true,json:async()=>({app:'AI Bridge',version,api_revision:revision+1})});
 await assert.rejects(context.checkConnectionBackend(), /版本不一致/);
})().catch(error=>{console.error(error);process.exitCode=1});
'''
        result = subprocess.run(['node','-e',script],cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class MessageClipboard(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to exercise clipboard fallback')
    def test_http_copy_and_denied_clipboard_restore_selection_and_report_failure(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const coreJs=fs.readFileSync('static/app-core.js','utf8');
const source=coreJs.slice(coreJs.indexOf('function fallbackCopy(t)'),coreJs.indexOf('function seenMap()'));
let restored=false,removed=false,focused=false,payload='',allowCopy=true;
const range={cloneRange(){return this}},selection={rangeCount:1,getRangeAt(){return range},
 removeAllRanges(){restored=false},addRange(r){assert.equal(r,range);restored=true}};
const textarea={value:'',style:{},setAttribute(){},select(){payload=this.value},remove(){removed=true}};
const context=vm.createContext({tr:(zh)=>zh, window:{isSecureContext:false},navigator:{},getSelection:()=>selection,
 document:{activeElement:{focus(){focused=true}},createElement:()=>textarea,body:{appendChild(){}},
 execCommand(command){assert.equal(command,'copy');return allowCopy}}});
vm.runInContext(source,context);
(async()=>{
 assert.equal(await context.copyText('第一行\nsecond line'),true);
 assert.equal(payload,'第一行\nsecond line');assert.ok(restored&&removed&&focused);
 context.window.isSecureContext=true;
 context.navigator.clipboard={writeText:async()=>{throw Error('permission denied')}};
 assert.equal(await context.copyText('denied then fallback'),true);assert.equal(payload,'denied then fallback');
 allowCopy=false;assert.equal(await context.copyText('failed'),false);
 assert.ok(restored&&removed&&focused);
 context.document.execCommand=()=>{throw Error('unsupported')};
 assert.equal(await context.copyText('unsupported'),false);assert.ok(restored&&removed&&focused);
 let securePayload='';context.navigator.clipboard.writeText=async t=>{securePayload=t};
 assert.equal(await context.copyText('secure'),true);assert.equal(securePayload,'secure');
})().catch(error=>{console.error(error);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class DiscoveryAndHeartbeatModals(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute the listener')
    def test_cursor_listener_requires_capabilities_and_click(self):
        script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const src = fs.readFileSync('static/desktop-listener.html','utf8').split('<script>')[1].split('</script>')[0];
const tick = () => new Promise(resolve => setImmediate(resolve));
async function run(host, message, useNewChat = false) {
  const elements = {begin:{hidden:true},stop:{hidden:true},state:{},modeWrap:{hidden:true},newChat:{checked:useNewChat}};
  const calls = [];
  let deliver;
  const parent = {postMessage(msg) {
    if (!msg.id) return;
    calls.push(msg);
    const task = calls.length === 2 ? {status:'task',task:'test-id'} : {status:'stopped'};
    const result = msg.method==='ui/initialize' ? {hostCapabilities:{message,serverTools:true},hostInfo:{name:host}} :
      msg.method==='tools/call' ? {content:[{text:JSON.stringify(task)}]} : {};
    setImmediate(() => deliver({source:parent,data:{jsonrpc:'2.0',id:msg.id,result}}));
  }};
  const ctx = {parent,window:{addEventListener:(type,fn)=>deliver=fn},document:{getElementById:id=>elements[id]},
    crypto:require('crypto').webcrypto,setTimeout,clearTimeout};
  vm.runInNewContext(src.replace('__ANY_PANEL_HOST__',host),ctx);
  await tick();
  assert.equal(calls[0].method,'ui/initialize');
  assert.equal(elements.modeWrap.hidden, host==='cursor');
  if (host==='cursor') {
    assert.equal(calls.length,1);
    assert.equal(elements.begin.hidden,!message);
    if (!message) return;
    elements.begin.onclick();
  }
  for(let i=0;i<6;i++) await tick();
  assert.deepEqual(calls.map(c=>c.method),['ui/initialize','tools/call','ui/message','tools/call']);
  assert.equal(calls[1].params.name,'desktop_listen');
  if (host==='antigravity' && useNewChat) {
    assert.equal(calls[2].params._meta['com.google.antigravity/message'].target,'new');
  } else {
    assert.equal(Boolean(calls[2].params._meta),false);
  }
  assert.ok(calls[2].params.content[0].text.includes('test-id'));
  assert.equal(elements.stop.hidden,true);
}
(async()=>{await run('cursor',false);await run('cursor',true);await run('antigravity',true,false);await run('antigravity',true,true)})()
.catch(e=>{console.error(e);process.exit(1)});
"""
        result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute browser helper functions')
    def test_discovery_and_heartbeat_settings_render_and_submit(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const js = require('./tests/frontend_sources.cjs')('connections.js');
let modalHtml = '', posted = [];
const elements = {};
function node(id) {
  return elements[id] ||= {id, value: '', disabled: false, onclick: null, classList: {contains: () => false, remove() {}}};
}
const mbox = {
  querySelectorAll: sel => {
    if (sel === '[data-hb-field]') return [{dataset: {hbField: 'heartbeat_interval'}, value: '7'}];
    return [];
  },
  querySelector: () => null,
};
const context = vm.createContext({tr:(zh)=>zh,
  URL, uiIcon: () => '', esc: s => String(s ?? ''), mbox,
  agCat: {members: {antigravity: {standby: true}}},
  document: {getElementById: node, body: {classList: {remove() {}}}},
  showModal: html => { modalHtml = html; node('modal').classList.contains = key => key === 'show'; },
  hideModal: () => { modalHtml = ''; node('modal').classList.contains = () => false; },
  refreshContacts: async () => {},
  fetch: async url => {
    if (url === '/api/settings/connection') {
      return {ok: true, json: async () => ({
        global: {heartbeat_interval: 10},
        contacts: {},
        fields: {heartbeat_interval: {label: '心跳间隔（秒）', min: 3, max: 120, default: 10}},
      })};
    }
    return {ok: true, json: async () => ({pending_count: 2, detected: [
      {id: 'antigravity', label: 'Antigravity', level: 'mcp', via: 'mcp', options: ['mcp'], present: true, mcp_installed: true},
      {id: 'myharness', label: 'My Harness', level: 'bridge', via: 'bridge', options: ['bridge'], present: true,
       bridge: {fingerprint: 'ab12cd34ef56ab12cd34ef56', trusted: false, paired: false, name: 'My Harness', version: '0.1.0',
                endpoint: 'http://127.0.0.1:39211', path: 'C:/harnesses/myharness.json', capabilities: {submit_prompt: true, observe_turn: true}}},
    ]})};
  },
  post: async (url, body) => { posted.push([url, body]); return [true, {}]; },
  refreshContacts: async () => {},
  openAgentSettings: () => {},
});
vm.runInContext(js, context);
(async () => {
  assert.equal(modalHtml, "", "startup must not open Agent onboarding");
  const abandoned = context.openDiscoveryModal();
  context.hideModal();
  await abandoned;
  assert.equal(modalHtml, '', 'late discovery does not reopen a closed wizard');
  await context.openDiscoveryModal();
  assert.match(modalHtml, /已发现 2 个/);
  assert.match(modalHtml, /MCP 待命中/);
  assert.match(modalHtml, /接听心跳/);
  assert.match(modalHtml, /any-harness-bridge\/1/);
  assert.match(modalHtml, /查看并信任/);
  await context.openConnectionSettingsModal('antigravity');
  assert.match(modalHtml, /连接与自动响应 · @antigravity/);
  assert.match(modalHtml, /高级连接设置/);
  assert.doesNotMatch(modalHtml, /论道默认/);
  await node('hbSave').onclick({currentTarget: node('hbSave')});
  assert.equal(posted[0][0], '/api/settings/connection');
  assert.equal(posted[0][1].id, 'antigravity');
  assert.equal(posted[0][1].contact.heartbeat_interval, 7);
  posted.length = 0;
  const bridgeItem = {id: 'myharness', label: 'My Harness', level: 'bridge',
    bridge: {fingerprint: 'ab12cd34ef56ab12cd34ef56', trusted: false, paired: false, name: 'My Harness', version: '0.1.0',
             endpoint: 'http://127.0.0.1:39211', path: 'C:/harnesses/myharness.json', capabilities: {submit_prompt: true, observe_turn: true}}};
  context.renderBridgeTrustView(bridgeItem, {});
  assert.match(modalHtml, /信任并配对接入/);
  assert.match(modalHtml, /127\.0\.0\.1:39211/);
  assert.match(modalHtml, /ab12cd34ef56ab12cd34/);
  await node('btConfirm').onclick();
  assert.equal(posted[0][0], '/api/discovery/trust');
  assert.equal(posted[0][1].path, 'C:/harnesses/myharness.json');
  assert.equal(posted[1][0], '/api/discovery/connect');
  assert.equal(posted[1][1].id, 'myharness');
  assert.equal(posted[1][1].via, 'bridge');
})().catch(e => { console.error(e); process.exitCode = 1; });
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test the initial workspace load')
    def test_initial_room_list_failure_recovers_without_showing_an_empty_workspace(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const source = require('./tests/frontend_sources.cjs')('app-runtime.js');
const picker = source.slice(source.indexOf('let initialRoomLoadFailed'), source.indexOf("document.getElementById('rNew')"));
const interval = source.split('\n').find(line => line.startsWith('setInterval') && line.includes('3000'));
const feed = { innerHTML: '' }, retry = {};
let next = null, timer, reloads = 0, opened = null;
const ctx = vm.createContext({tr:(zh)=>zh,
  RID: null, feed, stream: null,
  document: { hidden: false, getElementById(id) { return feed.innerHTML.includes('id="' + id + '"') ? retry : null; } },
  location: { reload() { reloads++; } },
  pollRooms: async () => next,
  drawState() {},
  switchRoom(id, replace) { opened = [id, replace]; ctx.RID = id; feed.innerHTML = ''; },
  setInterval(fn) { timer = fn; }
});
vm.runInContext(picker + interval, ctx);
(async () => {
  await ctx.pickRoom();
  assert.match(feed.innerHTML, /无法读取项目和会话/);
  assert.doesNotMatch(feed.innerHTML, /开始一场新会话/);
  retry.onclick();
  assert.equal(reloads, 1);
  next = { rooms: [{ id: 'archive', archived: true }, { id: 'existing' }], last: '' };
  timer();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(opened, ['existing', true]);
  assert.equal(feed.innerHTML, '');
  ctx.RID = null;
  next = { rooms: [] };
  await ctx.pickRoom();
  assert.equal(feed.innerHTML, '');
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test visibility polling')
    def test_background_tab_pauses_polling_and_resumes_on_visibilitychange(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const runtimeJs = require('./tests/frontend_sources.cjs')('app-runtime.js');
const visMatch = runtimeJs.match(/if\(document\.addEventListener\)document\.addEventListener\('visibilitychange',[^\n]+\);/);
assert.ok(visMatch, 'guarded visibilitychange listener missing in static/app-runtime.js');
const loopMatch = runtimeJs.match(/setInterval\(\(\)=>\{if\(!document\.hidden&&RID&&!stream\?\.active\)poll\(\)\},1500\);[\s\S]*?10000\);/);
assert.ok(loopMatch, 'polling interval block missing in static/app-runtime.js');
const doc = {
  hidden: true,
  listeners: {},
  addEventListener(ev, fn) { this.listeners[ev] = fn; }
};
const intervals = [];
const counts = { markSeen: 0, poll: 0, pollRooms: 0, refresh: 0 };
const ctx = vm.createContext({tr:(zh)=>zh,
  document: doc, stream: null,
  RID: 'r1',
  initialRoomLoadFailed: false,
  since: 5,
  markSeen() { counts.markSeen++; },
  poll() { counts.poll++; },
  pollRooms() { counts.pollRooms++; },
  pollContacts() { counts.refresh++; return Promise.resolve(); },
  switchRoom() {},
  pickRoom() {},
  setInterval(fn) { intervals.push(fn); }
});
vm.runInContext(visMatch[0] + '\n' + loopMatch[0], ctx);
assert.equal(intervals.length, 3);
counts.refresh = 0; // ignore initial mount refreshContacts call
intervals.forEach(fn => fn());
assert.deepEqual(counts, { markSeen: 0, poll: 0, pollRooms: 0, refresh: 0 });
doc.hidden = false;
intervals.forEach(fn => fn());
assert.equal(counts.poll, 1);
assert.equal(counts.pollRooms, 1);
assert.equal(counts.refresh, 1);
doc.listeners.visibilitychange();
assert.equal(counts.markSeen, 1);
assert.equal(counts.poll, 2);
assert.equal(counts.pollRooms, 2);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class FrontendModularStructure(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to test workspace script recovery')
    def test_workspace_loads_dependencies_in_order_and_retries_the_failed_script(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const source = fs.readFileSync('static/workspace-bootstrap.js', 'utf8');
let reloads = 0;
const files = ['/static/workspace.js', '/static/app-core.js', '/static/app-runtime.js'];
async function load(failCount) {
  let start;
  const requests = [], feed = { innerHTML: '' }, button = {};
  vm.runInNewContext(source, {
    addEventListener(type, handler) { assert.equal(type, 'DOMContentLoaded'); start = handler; },
    document: {
      querySelectorAll() { return files.map(src => ({ dataset: { src } })); },
      createElement() { return { remove() {} }; },
      getElementById(id) { return id === 'feed' ? feed : button; },
      head: { append(script) {
        assert.equal(script.type, "module");
        requests.push(script.src);
        if (script.src === files[1] && failCount-- > 0) script.onerror();
        else script.onload();
      } }
    },
    setTimeout(fn) { fn(); },
    location: { reload() { reloads++; } }
  });
  await start();
  return { requests, feed, button };
}
(async () => {
  const recovered = await load(1);
  assert.deepEqual(recovered.requests, [files[0], files[1], files[1], files[2]]);
  assert.equal(recovered.feed.innerHTML, '');
  const unavailable = await load(5);
  assert.deepEqual(unavailable.requests, [files[0], files[1], files[1], files[1]]);
  assert.match(unavailable.feed.innerHTML, /AnY 页面加载不完整/);
  assert.equal(reloads, 0);
  unavailable.button.onclick();
  assert.equal(reloads, 1);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_index_html_has_no_inline_style_or_script_and_valid_static_refs(self):
        import re
        root = Path(__file__).resolve().parents[1]
        html = (root / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('<style', html.lower(), 'index.html must not keep inline <style>')
        self.assertIn('<meta name="rt-token" content="__RT_TOKEN__">', html)
        styles = re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', html)
        expected_styles = ['/static/app.css', '/static/workspace.css', '/static/studio.css', '/static/harness-ui.css', '/static/guide-center.css', '/static/vendor/katex/katex.min.css']
        self.assertEqual(styles, expected_styles)
        for href in styles:
            name = href.removeprefix('/static/')
            self.assertRegex(name, r'^[\w.\-/]+$')
            self.assertNotIn('..', name.split('/'), href)
            self.assertTrue((root / 'static' / name).is_file(), href)
        scripts = re.findall(r'<script([^>]*)>([\s\S]*?)</script>', html)
        expected_scripts = [
            '/static/theme-start.js',
            '/static/workspace.js',
            '/static/qrcode.min.js',
            '/static/connections.js',
            '/static/model-settings.js',
            '/static/agent-settings.js',
            '/static/execution-settings.js',
            '/static/vendor/katex/katex.min.js',
            '/static/app-core.js',
            '/static/app-chat.js',
            '/static/app-viewer.js',
            '/static/app-meeting.js',
            '/static/app-runtime.js',
            '/static/update.js',
            '/static/cloud-account.js',
            '/static/guide-center.js',
            '/static/harness-ui.js',
        ]
        found_srcs = []
        for attrs, body in scripts:
            self.assertEqual(body.strip(), '', 'inline <script> body must be empty in index.html')
            src_match = re.search(r'src="([^"]+)"', attrs)
            self.assertIsNotNone(src_match, attrs)
            src = src_match.group(1)
            name = src.removeprefix('/static/')
            self.assertRegex(name, r'^[\w.\-/]+$')
            self.assertNotIn('..', name.split('/'), src)
            self.assertTrue((root / 'static' / name).is_file(), src)
            found_srcs.append(src)
        self.assertEqual(found_srcs, ['/static/theme-start.js', '/static/app/main.js'])
        entry = (root / 'static/app/main.js').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r"import '\.\./([^']+)';", entry),
                         [path.removeprefix('/static/') for path in expected_scripts[1:]])

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute full app script boot')
    def test_extracted_app_scripts_load_sequentially_without_collisions(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const html = fs.readFileSync('index.html', 'utf8');
const srcs = [...html.matchAll(/<script[^>]+src="\/static\/([^"]+)"/g)].map(m => m[1]);
assert.ok(srcs.includes('app/main.js'));
const elements = {};
function makeEl(tag, id) {
  const classes = new Set(), attrs = {}, listeners = {};
  const list = {
    add: (...c) => c.forEach(x => classes.add(x)),
    remove: (...c) => c.forEach(x => classes.delete(x)),
    contains: c => classes.has(c),
    toggle: (c, on) => { const v = on === undefined ? !classes.has(c) : !!on; v ? classes.add(c) : classes.delete(c); return v; }
  };
  const ctx2d = {
    drawImage() {}, clearRect() {}, strokeRect() {}, fillRect() {},
    beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, stroke() {}, fill() {},
    setLineDash() {}, strokeText() {}, fillText() {},
  };
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    id: id || '',
    value: '',
    textContent: '',
    title: '',
    href: '',
    src: '',
    hidden: false,
    disabled: false,
    inert: false,
    scrollTop: 0,
    scrollHeight: 0,
    clientHeight: 600,
    clientWidth: 800,
    offsetWidth: 100,
    offsetHeight: 30,
    width: 100,
    height: 100,
    naturalWidth: 100,
    complete: true,
    isConnected: true,
    content: '',
    dataset: {},
    style: { setProperty() {} },
    children: [],
    classList: list,
    parentElement: null,
    append(...kids) { this.children.push(...kids); },
    appendChild(kid) { this.children.push(kid); return kid; },
    remove() {},
    closest() { return null; },
    contains() { return false; },
    focus() {},
    blur() {},
    select() {},
    scrollTo() {},
    scrollIntoView() {},
    setPointerCapture() {},
    click() {},
    getContext: () => ctx2d,
    toBlob: cb => cb(null),
    getClientRects: () => [{ left: 0, top: 0, width: 10, height: 10 }],
    getBoundingClientRect: () => ({ left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600 }),
    setAttribute: (k, v) => { attrs[k] = String(v); },
    getAttribute: k => attrs[k] ?? null,
    hasAttribute: k => k in attrs,
    addEventListener: (ev, fn) => { (listeners[ev] ||= []).push(fn); },
    removeEventListener() {},
    dispatchEvent() {},
    querySelector: sel => {
      if (sel === 'meta[name=rt-token]') return { content: 'tok_test_boot' };
      return makeEl('span', '');
    },
    querySelectorAll: sel => {
      if (sel === '#vTools .sw.on') return [];
      return [];
    },
    get innerHTML() { return this._html || ''; },
    set innerHTML(v) { this._html = String(v); }
  };
  el.parentElement = el;
  return el;
}
const doc = {
  hidden: false,
  title: '',
  activeElement: null,
  body: makeEl('body', 'body'),
  documentElement: makeEl('html', 'html'),
  getElementById: id => elements[id] ||= makeEl('div', id),
  createElement: tag => makeEl(tag, ''),
  querySelector: sel => {
    if (sel === 'meta[name=rt-token]') return { content: 'tok_test_boot' };
    if (sel === '.nav-search kbd') return makeEl('kbd', '');
    if (sel === '#vTools .sw.on') return { dataset: { color: '#ef4444' } };
    return makeEl('div', '');
  },
  querySelectorAll: () => [],
  addEventListener() {},
  removeEventListener() {}
};
const fetches = [];
(async () => {
Object.defineProperty(globalThis,'navigator',{value:{}, configurable:true, writable:true});
const context = Object.assign(globalThis, {
  URL, URLSearchParams, Headers,
  Event: function(t) { this.type = t; },
  AbortController: function() { this.signal = { aborted: false }; this.abort = () => { this.signal.aborted = true; }; },
  ResizeObserver: function() { this.observe = () => {}; },
  document: doc,
  location: { href:'http://127.0.0.1:8765/', origin: 'http://127.0.0.1:8765', protocol: 'http:', hostname: '127.0.0.1', search: '' },
  history: { replaceState() {}, pushState() {} },
  navigator: { platform: 'Win32', userAgent: 'Mozilla/5.0' },
  performance: { getEntriesByType: () => [{ type: 'navigate' }] },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  matchMedia: () => ({ matches: false }),
  getSelection: () => null,
  innerWidth: 1280,
  innerHeight: 800,
  requestAnimationFrame: () => 1,
  setInterval: () => 1,
  clearInterval() {},
  setTimeout: () => 1,
  clearTimeout() {},
  addEventListener() {},
  alert() {},
  confirm: () => true,
  prompt: () => '',
  fetch: async (url) => {
    fetches.push(url);
    if (url === '/api/rooms') return { ok: true, status: 200, json: async () => ({ rooms: [], projects: [] }) };
    if (url === '/api/agents?summary=1') return { ok: true, status: 200, json: async () => ({ agents: [], connections: {}, members: {} }) };
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  }
});
context.window = context;
context.self = context;
for (const file of srcs) await import('./static/' + file);
assert.ok(fetches.includes('/api/ui/session'), 'missing startup /api/ui/session ping');
assert.ok(fetches.includes('/api/rooms'), 'missing startup /api/rooms fetch');
assert.ok(fetches.includes('/api/agents?summary=1'), 'missing startup contact summary fetch');
assert.equal(typeof context.poll, 'function');
assert.equal(typeof context.openViewer, 'function');
assert.equal(typeof context.copyText, 'function');
assert.equal(typeof context.openAi, 'function');
assert.equal(typeof context.render, 'function');
})().catch(error => {console.error(error);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_exclusive_server_caches_all_extracted_frontend_assets(self):
        import threading
        import urllib.request
        root = Path(__file__).resolve().parents[1]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from bridge import web
        expected = ('app/main.js', 'app/events.js', 'app/theme.css', 'app.css', 'app-core.js', 'app-chat.js', 'app-viewer.js', 'app-meeting.js', 'app-runtime.js')
        with mock.patch.object(web, 'INDEX', str(root / 'index.html')), \
             mock.patch.object(web, 'STATIC', str(root / 'static')):
            server = web.ExclusiveServer(('127.0.0.1', 0), web.Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{server.server_address[1]}'
            try:
                for name in expected:
                    self.assertIn(name, server.ui_assets)
                    with urllib.request.urlopen(f'{base}/static/{name}') as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.read(), (root / 'static' / name).read_bytes())
            finally:
                server.shutdown()
                thread.join()
                server.server_close()


class AttachmentAndModalInteractions(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to verify image tools')
    def test_mosaic_reduces_selected_pixels_before_export(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const viewer=fs.readFileSync('static/app-viewer.js','utf8');
assert.match(fs.readFileSync('index.html','utf8'),/data-tool="mosaic"[^>]*>马赛克/);
const source=viewer.slice(viewer.indexOf('function applyEdit('),viewer.indexOf('function replay('));
const calls=[];
function canvas(name,width,height){
  const ctx={save(){},restore(){},clearRect(...args){calls.push([name,'clear',...args])},
    drawImage(image,...args){calls.push([name,image.name,this.imageSmoothingEnabled,...args])}};
  return {name,width,height,getContext:()=>ctx};
}
const base=canvas('base',100,100),layer=canvas('layer',100,100),preview=canvas('preview',100,100);
const context=vm.createContext({tr:(zh)=>zh, ed:{base,layer},vCv:preview,vctx:preview.getContext(),fitCanvas(){},
 document:{createElement:()=>canvas('pixels')}});
vm.runInContext(source,context);
context.applyEdit({tool:'mosaic',rect:{x:4,y:8,w:32,h:24},block:8});
context.drawEditedImage();
assert.deepEqual(calls,[['pixels','base',undefined,4,8,32,24,0,0,4,3],
 ['layer','clear',4,8,32,24],['layer','pixels',false,4,8,32,24],['preview','clear',0,0,100,100],
 ['preview','base',undefined,0,0],['preview','layer',undefined,0,0]]);
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to verify UI gestures')
    def test_dragging_out_of_modal_does_not_dismiss_it(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/app-core.js','utf8');
const part=source.slice(source.indexOf('let modalBackdropPress'),source.indexOf('function apiError'));
const handlers={};let closed=0;
const modal={addEventListener:(name,fn)=>handlers[name]=fn};
const ctx=vm.createContext({tr:(zh)=>zh, modal,hideModal:()=>closed++,requestCloseModal:()=>closed++});vm.runInContext(part,ctx);
const inside={};
function event(target,x=10,y=10){return {target,clientX:x,clientY:y,pointerId:1,button:0,isPrimary:true}}
function gesture(start,end,move){handlers.pointerdown(start);if(move)handlers.pointermove(move);handlers.pointerup(end);modal.onclick(end)}
gesture(event(inside),event(modal));assert.equal(closed,0,'drag from dialog to backdrop must not dismiss');
gesture(event(modal),event(modal,80,10),event(modal,80,10));assert.equal(closed,0,'drag on backdrop must not dismiss');
gesture(event(modal),event(modal),event(modal,80,10));assert.equal(closed,0,'drag out and back must not dismiss');
handlers.pointerdown(event(modal));handlers.pointercancel();handlers.pointerup(event(modal));modal.onclick(event(modal));assert.equal(closed,0);
gesture({...event(modal),button:2},event(modal));assert.equal(closed,0);
gesture(event(modal),event(modal));assert.equal(closed,1,'ordinary backdrop click should dismiss');
modal.onclick(event(modal));assert.equal(closed,1,'stale click must not dismiss another dialog');
modal.onclick(event({closest:selector=>selector==='button[data-modal-close]'}));
assert.equal(closed,2,'the modal close button must work without an inline handler');
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to verify attachment preview')
    def test_html_preview_is_isolated_and_close_cancels_loading(self):
        root = Path(__file__).resolve().parents[1]
        script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('static/app-chat.js','utf8');
const part=source.slice(source.indexOf('let attachmentPreviewController'),source.indexOf('// 附件',source.indexOf('let attachmentPreviewController')));
let frames=[],fetches=0,resolveFetch,alerts=[];const status={textContent:''},content={appendChild:el=>frames.push(el)};
const mbox={classList:{add(){}},querySelector:()=>frames.find(f=>!f.removed)||null};
let ctx;
ctx=vm.createContext({tr:(zh)=>zh, URL,AbortController,location:{origin:'http://127.0.0.1:8765'},mbox,
 esc:s=>String(s).replace(/&/g,'&amp;').replace(/"/g,'&quot;'),alert:s=>alerts.push(s),apiError:()=> 'error',
 showModal:()=>ctx.stopAttachmentPreview(),feed:{addEventListener(){}},
 document:{getElementById:id=>id==='attachmentContent'?content:status,createElement:tag=>({tag,setAttribute(k,v){this[k]=v},remove(){this.removed=true}})},
 fetch:()=>{fetches++;return new Promise(resolve=>resolveFetch=resolve)}});
vm.runInContext(part,ctx);
ctx.attachmentHtml=async(text,file)=>'<!doctype html><base href="'+new URL('.',file).href+'">'+text;
function response(text){return {ok:true,headers:{get:()=>String(text.length)},blob:async()=>({size:text.length,text:async()=>text})}}
(async()=>{
 const pending=ctx.openAttachment('/files/room/files/report.html','report.html');resolveFetch(response('<!doctype html><h1>hello</h1><script>parent.stolen=true</script>'));await pending;
 assert.equal(frames.length,1);assert.equal(frames[0].sandbox,'allow-scripts');assert.equal(frames[0].referrerpolicy,'no-referrer');
 assert.match(frames[0].srcdoc,/^<!doctype html><base href="http:\/\/127\.0\.0\.1:8765\/files\/room\/files\//);
 ctx.stopAttachmentPreview();assert.equal(frames[0].removed,true,'closing must stop the embedded document');
 const stale=ctx.openAttachment('/files/room/files/slow.html','slow.html');ctx.stopAttachmentPreview();resolveFetch(response('<h1>late</h1>'));await stale;
 assert.equal(frames.length,1,'closed preview must ignore a late response');
 await ctx.openAttachment('https://foreign.test/files/report.html','report.html');assert.equal(alerts.length,1);assert.equal(fetches,2);
 const text=ctx.openAttachment('/files/room/files/note.txt','note.txt');resolveFetch(response('<script>bad()</script>'));await text;
 assert.equal(frames[1].tag,'pre');assert.equal(frames[1].textContent,'<script>bad()</script>');
 await ctx.openAttachment('/files/room/files/report.pdf','report.pdf');assert.equal(frames[2].src,'http://127.0.0.1:8765/files/room/files/report.pdf');
 await ctx.openAttachment('/files/room/files/archive.zip','archive.zip');assert.match(status.textContent,/下载后/);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', script], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
