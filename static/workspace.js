// Desktop bridge abstraction shared across browser, pywebview and Tauri 2 shells.
var tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):(typeof globalThis!=='undefined'&&typeof globalThis.anyTr==='function'?globalThis.anyTr(zh,en):zh));
const wsAlert=(m,o)=>typeof uiAlert==='function'?uiAlert(m,o):(alert(m),Promise.resolve());
const wsConfirm=(m,o)=>typeof uiConfirm==='function'?uiConfirm(m,o):Promise.resolve(confirm(m));
async function postWithDeviceApproval(path,body,opts){
  const result=await post(path,body,opts);
  if(!result[1]?.approval_required||typeof uiPrompt!=='function')return result;
  const approval=await uiPrompt(tr('输入在主机设备设置中生成的审批密钥。','Enter the approval key generated in Host Device Settings.'),{title:tr('确认隔离干活权限','Confirm Isolated Work Permission'),inputType:'password'});
  if(!approval)return [false,{error:tr('未提交审批密钥','Approval key not provided')}];
  return post(path,{...body,approval_key:approval.trim()},opts);
}
function createAnYDesktop(win){
  const target=win||(typeof window!=='undefined'?window:globalThis);
  const tauriInvoke=()=>{const t=target&&target.__TAURI_INTERNALS__;return t&&typeof t.invoke==='function'?t.invoke.bind(t):null;};
  const pyApi=()=>{const p=target&&target.pywebview;return p&&p.api?p.api:null;};
  const kind=()=>tauriInvoke()?'tauri':(pyApi()?'pywebview':'web');
  const canChooseWorkdir=()=>Boolean(tauriInvoke()||(pyApi()&&typeof pyApi().choose_workdir==='function'));
  const canChooseAgentFile=()=>Boolean(tauriInvoke()||(pyApi()&&typeof pyApi().choose_agent_file==='function'));
  const chooseWorkdir=async()=>{
    const inv=tauriInvoke();
    if(inv)return await inv('any_choose_workdir');
    const api=pyApi();
    if(api&&typeof api.choose_workdir==='function')return await api.choose_workdir();
    throw Error(tr('桌面文件夹选择器不可用','Desktop folder picker is unavailable'));
  };
  const chooseAgentFile=async()=>{
    const inv=tauriInvoke();
    if(inv)return await inv('any_choose_agent_file');
    const api=pyApi();
    if(api&&typeof api.choose_agent_file==='function')return await api.choose_agent_file();
    throw Error(tr('桌面文件选择器不可用','Desktop file picker is unavailable'));
  };
  const ready=cb=>{
    if(typeof cb!=='function'||!target||typeof target.addEventListener!=='function')return;
    if(canChooseWorkdir()||canChooseAgentFile()){cb();return;}
    const onReady=()=>{
      if(typeof target.removeEventListener==='function'){
        target.removeEventListener('pywebviewready',onReady);
        target.removeEventListener('anydesktopready',onReady);
        target.removeEventListener('cojamdesktopready',onReady);
      }
      cb();
    };
    target.addEventListener('pywebviewready',onReady,{once:true});
    target.addEventListener('anydesktopready',onReady,{once:true});
    target.addEventListener('cojamdesktopready',onReady,{once:true});
  };
  return {
    get kind(){return kind();},
    get nativeHeartbeat(){return Boolean(target&&(target.__ANY_NATIVE_HEARTBEAT__===true||target.__COJAM_NATIVE_HEARTBEAT__===true));},
    canChooseWorkdir,
    canChooseAgentFile,
    chooseWorkdir,
    chooseAgentFile,
    ready,
  };
}
if(typeof window!=='undefined'){
  window.anyDesktop ||= createAnYDesktop(window);
  window.cojamDesktop ||= window.anyDesktop;
}

// Contacts belong to the application. Membership and permissions belong to a conversation.
function initFocusModalityTracking(){
  if(typeof document==='undefined'||typeof document.addEventListener!=='function')return;
  const keyboard=event=>{
    const key=event&&event.key||'';
    if(key==='Tab'||key==='Enter'||key===' '||key==='Escape'||key==='Home'||key==='End'||key==='PageUp'||key==='PageDown'||key.startsWith('Arrow')){
      document.body?.classList.add('any-keyboard-nav');
    }
  };
  const pointer=()=>document.body?.classList.remove('any-keyboard-nav');
  document.addEventListener('keydown',keyboard,true);
  document.addEventListener('pointerdown',pointer,true);
  document.addEventListener('mousedown',pointer,true);
  document.addEventListener('touchstart',pointer,true);
}
initFocusModalityTracking();
let PROJECTS=[],CONTACTS=[],contactMode='global';
function uiIcon(name){const paths={folder:'M3 7V5a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7Z',message:'M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 3V6a2 2 0 0 1 2-2Z',members:'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M16 3a4 4 0 0 1 0 8M22 21v-2a4 4 0 0 0-3-3.87M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',panel:'M4 3h16a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM15 3v18',arrow:'M5 12h14M13 6l6 6-6 6',terminal:'m5 7 4 5-4 5M13 17h6',device:'M4 3h16v13H4ZM8 21h8M12 16v5',link:'m10 13 4-4M8 15l-1 1a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0M13 9l1-1a4 4 0 0 1 6 6l-4 4a4 4 0 0 1-6 0',user:'M20 21v-2a6 6 0 0 0-6-6h-4a6 6 0 0 0-6 6v2M16 5a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z'};return '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+(paths[name]||paths.message)+'"/></svg>'}
const PERM_LABELS={read:'读取会话',post:'发言',trigger:'唤起其他 AI',board:'编辑看板',files:'分享本机文件',work:'允许干活'};
function permLabel(key){
  const en={read:'Read Session',post:'Post Messages',trigger:'Trigger Other AIs',board:'Edit Board',files:'Share Local Files',work:'Allow Work'};
  return PERM_LABELS[key]?tr(PERM_LABELS[key],en[key]||key):key;
}
const PERM_GROUPS=[
  {id:'chat',label:'参与对话',hint:'',keys:['read','post','trigger'],defaults:true},
  {id:'collab',label:'看板',hint:'',keys:['board'],defaults:false},
  {id:'files',label:'分享本机文件',hint:'',keys:['files'],defaults:true},
  {id:'work',label:'允许干活',hint:'需干活模式',keys:['work'],defaults:false},
];
function getPermGroups(){
  const tFn=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  const en={
    chat:['Participate',''],
    collab:['Board',''],
    files:['Share Local Files',''],
    work:['Allow Work','Requires Work mode'],
  };
  return PERM_GROUPS.map(g=>({...g,label:en[g.id]?tFn(g.label,en[g.id][0]):g.label,hint:g.hint&&en[g.id]?tFn(g.hint,en[g.id][1]):''}));
}
const HUMAN_ROOM_PERM_GROUPS=[
  {id:'read',label:'读消息',hint:'',keys:['read'],defaults:true},
  {id:'post',label:'发言',hint:'',keys:['post'],defaults:true},
  {id:'trigger',label:'调用开放的 Agent',hint:'仅只读讨论',keys:['trigger'],defaults:false},
];
function getHumanRoomPermGroups(){
  const tFn=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  const en={
    read:['Read Messages',''],
    post:['Post Messages',''],
    trigger:['Mention Shared Agents','Read-only'],
  };
  return HUMAN_ROOM_PERM_GROUPS.map(g=>({...g,label:en[g.id]?tFn(g.label,en[g.id][0]):g.label,hint:g.hint&&en[g.id]?tFn(g.hint,en[g.id][1]):''}));
}
function groupPermValue(perms,group){
  if(!perms)return group.defaults;
  const defined=group.keys.filter(k=>perms[k]!==undefined);
  return defined.length?defined.some(k=>!!perms[k]):group.defaults;
}
function expandGroupedPerms(groupState){
  const out={};
  PERM_GROUPS.forEach(g=>{const v=!!groupState[g.id];g.keys.forEach(k=>{out[k]=v;});});
  return out;
}
let contactsRequestSequence=0, contactsAppliedSequence=0;
let contactInstallation=null, contactInstallationSequence=0, contactPoll=null;
async function refreshContacts(signal,reload=false){
  const seq=++contactsRequestSequence;
  const r=await fetch('/api/agents'+(reload?'?reload=1':'?summary=1'),{signal});
  if(!r.ok)throw Error(tr('读取联系人失败','Failed to load contacts'));
  const data=await r.json();
  if(signal?.aborted)return;
  // 安装详情只随主动扫描返回。独立排序，避免轻量轮询盖掉接入向导所需的结果。
  if(reload&&seq>=contactInstallationSequence){
    contactInstallationSequence=seq;
    contactInstallation={hosts:data.hosts||[],discovered_presets:data.discovered_presets||[]};
    if(agCat)Object.assign(agCat,contactInstallation);
  }
  if(seq<contactsAppliedSequence)return;
  contactsAppliedSequence=seq;
  agCat={...data,...contactInstallation};
  CONTACTS=agCat.agents||[];
  drawContacts();
  if(typeof drawQuick==='function')drawQuick();
}
function pollContacts(){
  if(!contactPoll)contactPoll=refreshContacts().finally(()=>{contactPoll=null});
  return contactPoll;
}
async function loadContactPanel(title,ready,retry){
  showModal('<h3>'+esc(title)+'</h3><p role="status" id="contactPanelStatus">'+tr('正在读取…','Loading…')+'</p><div class="btns"><button type="button" id="contactPanelCancel">'+tr('取消','Cancel')+'</button></div>');
  const status=document.getElementById('contactPanelStatus');
  const current=()=>status.isConnected&&modal.classList.contains('show');
  document.getElementById('contactPanelCancel').onclick=()=>hasModalBack()?popModalBack():hideModal();
  try{await ready;return current()}
  catch(error){
    if(current()){
      status.textContent=error.message;
      const button=document.getElementById('contactPanelCancel');
      const retryButton=document.createElement('button');
      retryButton.type='button';retryButton.textContent=tr('重试','Retry');retryButton.onclick=retry;
      button.before(retryButton);
    }
    return false;
  }
}
function isLegacyDirectContact(a){return !!(a&&a.http_protocol==='openai_chat')}
function contactStatusLabel(a){const c=(agCat.connections||{})[a.id]||{},m=(agCat.members||{})[a.id]||{};if(a&&a.http_protocol==='openai_chat')return tr('API Key 直连已停用','Direct API Key discontinued');if(m.standby)return tr('MCP 待命中','MCP standby');if(m.automatic)return tr('自动响应已连接','Auto-reply connected');if(a.kind==='user'&&c.state==='waiting')return tr('邀请已生成，从未连接','Invite created, not joined yet');return c.label||tr('未验证','Unverified')}
function contactChannelLabel(a){
  const c=(agCat.connections||{})[a.id]||{},m=(agCat.members||{})[a.id]||{};
  if(a&&a.http_protocol==='openai_chat')return tr('旧版 API 直连（不可用）','Legacy Direct API (unavailable)');
  if(a.kind==='user')return tr('网页接入','Web Guest')+(c.client?' · '+c.client:'');
  if(m.standby)return tr('MCP 待命','MCP Standby')+((m.device)?' · '+m.device:'');   // Claude/Codex 桌面端也能待命，不只 external
  if(a.driver==='external')return (m.automatic?tr('自动响应端','Auto-Reply'):tr('外部接入','External'))+((m.device||c.client)?' · '+(m.device||c.client):'');
  if(a.driver==='acp')return tr('ACP 直连','ACP Direct');
  if(a.driver==='bridge')return tr('桥接 Harness','Bridge Harness');
  return a.driver==='http'?tr('HTTP 服务','HTTP Service'):tr('本机程序','Local CLI');
}
let contactListMarkup='';
let activeContactGroup='all';
function isConnectedContact(a){
  if(!a)return false;
  if(a.kind==='user'||!a.builtin)return true;
  const c=(agCat?.connections||{})[a.id]||{},m=(agCat?.members||{})[a.id]||{};
  return Boolean(m.standby||m.automatic||c.state==='ready'||c.state==='verified'||c.verified);
}
function contactCategory(a){
  if(!a)return 'local_ai';
  if(a.kind==='user')return 'human';
  const m=(agCat?.members||{})[a.id]||{};
  if(a.driver==='external'||a.identity_kind==='shared_agent'||a.share_id||m.transport==='member'||m.transport==='desktop')return 'remote_ai';
  return 'local_ai';
}
function contactOnlineTone(a,detectedOnly){
  if(detectedOnly)return 'is-online';
  if(!a.enabled)return 'is-offline';
  const c=(agCat?.connections||{})[a.id]||{},m=(agCat?.members||{})[a.id]||{};
  if(a.kind==='user')return c.state==='waiting'?'is-pending':'is-online';
  if(a.driver==='external')return (m.automatic||m.standby)?'is-online':'is-pending';
  return 'is-online';
}
function contactRowMarkup(a,detectedOnly){
  const cat=contactCategory(a);
  const kindText=cat==='human'?tr('真人联系人','Human'):(cat==='remote_ai'?tr('远程 AI','Remote AI'):tr('本机 AI','Local AI'));
  const statusText=detectedOnly?tr('本机可用 · 待首次对话','Available locally'):(a.enabled?contactStatusLabel(a):tr('未找到程序','Unavailable'));
  const tone=contactOnlineTone(a,detectedOnly);
  const source=contactChannelLabel(a);
  return '<li class="contact-row'+(detectedOnly?' is-detected':'')+'" data-contact-id="'+esc(a.id)+'"><button type="button" data-contact-open="'+esc(a.id)+'" data-contact-id="'+esc(a.id)+'"><span class="avatar" style="--c:'+(a.kind==='user'?'var(--accent)':esc(a.color))+'">'+esc(a.letter)+'</span><span>'+esc(a.label)+'<small>@'+esc(a.id)+' · '+esc(kindText)+'</small><small class="contact-channel"><span class="contact-status-dot '+tone+'" aria-hidden="true"></span>'+esc(statusText)+' · '+esc(source)+'</small></span></button>'+'<button type="button" class="contact-more-btn" data-contact-more="'+esc(a.id)+'" aria-label="'+esc(tr('更多操作：','More actions: ')+a.label)+'" title="'+esc(tr('更多操作','More actions'))+'">⋯</button></li>';
}
function drawContacts(){
  const box=document.getElementById('contactList');
  const tabsEl=document.getElementById('contactGroupTabs');
  const all=CONTACTS.filter(a=>a.enabled||a.user&&!['cli','acp','claude','codex'].includes(a.driver));
  const contactsViewOpen=!document.getElementById('contactsSection')?.hidden;
  const q=contactsViewOpen?(document.getElementById('navSearch')?.value||'').trim().toLowerCase():'';
  const humans=all.filter(a=>contactCategory(a)==='human');
  const localAis=all.filter(a=>contactCategory(a)==='local_ai');
  const remoteAis=all.filter(a=>contactCategory(a)==='remote_ai');
  const pendingCount=all.filter(a=>{
    const c=(agCat?.connections||{})[a.id]||{},m=(agCat?.members||{})[a.id]||{};
    return (a.kind==='user'&&c.state==='waiting')||(a.driver==='external'&&!m.automatic&&!m.standby);
  }).length;
  const groups=[
    ['all',tr('全部','All'),all.length],
    ...(humans.length?[['human',tr('真人','People'),humans.length]]:[]),
    ...(localAis.length?[['local_ai',tr('本机 AI','Local AI'),localAis.length]]:[]),
    ...(remoteAis.length?[['remote_ai',tr('远程 AI','Remote AI'),remoteAis.length]]:[]),
    ...(pendingCount?[['pending',tr('待接入','Pending'),pendingCount]]:[]),
  ];
  if(!groups.some(([k])=>k===activeContactGroup))activeContactGroup='all';
  if(tabsEl){
    if(groups.length>1){
      tabsEl.hidden=false;
      tabsEl.innerHTML=groups.map(([k,lbl,n])=>'<button type="button" role="tab" data-contact-group="'+k+'" aria-selected="'+String(activeContactGroup===k)+'">'+esc(lbl)+' '+n+'</button>').join('');
      if(typeof tabsEl.querySelectorAll==='function'){
        tabsEl.querySelectorAll('button[data-contact-group]').forEach(btn=>{
          btn.onclick=()=>{activeContactGroup=btn.dataset.contactGroup;contactListMarkup='';drawContacts()};
        });
      }
    }else{
      tabsEl.hidden=true;tabsEl.innerHTML='';
    }
  }
  let filtered=all.filter(a=>{
    if(activeContactGroup==='human')return contactCategory(a)==='human';
    if(activeContactGroup==='local_ai')return contactCategory(a)==='local_ai';
    if(activeContactGroup==='remote_ai')return contactCategory(a)==='remote_ai';
    if(activeContactGroup==='pending'){
      const c=(agCat?.connections||{})[a.id]||{},m=(agCat?.members||{})[a.id]||{};
      return (a.kind==='user'&&c.state==='waiting')||(a.driver==='external'&&!m.automatic&&!m.standby);
    }
    return true;
  });
  if(q){
    filtered=filtered.filter(a=>((a.label||'')+' '+(a.id||'')+' '+contactChannelLabel(a)).toLowerCase().includes(q));
  }
  const connected=filtered.filter(isConnectedContact);
  const detected=filtered.filter(a=>!isConnectedContact(a));
  let html='';
  if(connected.length)html+=connected.map(a=>contactRowMarkup(a,false)).join('');
  if(detected.length){
    html+='<li class="contact-group-heading">'+tr('本机检出（首次对话即启用）','Detected Locally (ready on first chat)')+' <span>'+detected.length+'</span></li>'+detected.map(a=>contactRowMarkup(a,true)).join('');
  }
  if(!html)html='<li class="nav-empty">'+(q?tr('没有匹配的联系人','No matching contacts'):tr('暂无联系人，点击上方「添加联系人」开始','No contacts yet — click "Add Contact" above'))+'</li>';
  if(html!==contactListMarkup){
    const scroll=box.scrollTop;const active=document.activeElement;
    const id=active&&active.dataset&&(active.dataset.contactOpen||active.dataset.contactMore);
    const more=active&&active.dataset&&!!active.dataset.contactMore;
    box.innerHTML=html;contactListMarkup=html;box.scrollTop=scroll;
    if(id){const buttons=box.querySelectorAll('button');const target=[...buttons].find(b=>(more?b.dataset.contactMore:b.dataset.contactOpen)===id);if(target)target.focus({preventScroll:true})}
  }
  const countEl=document.getElementById('contactCount');
  countEl.textContent=all.length?String(all.length):'';
  countEl.title=all.length?(tr('共 ','Total: ')+all.length+tr(' 位联系人',' contact(s)')):'';
}
function drawRoomIdentity(){
  if(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.())return;
  const selected=ROOMS.find(m=>m.id===RID),project=PROJECTS.find(p=>p.id===(selected&&selected.project));
  const context=document.getElementById('roomContext');
  context.hidden=!project;context.textContent=project?.name||'';
}
const DEFAULT_ROOM_FILTERS={scope:'all',project:'',status:'all',agent:'',sort:'default'};
let roomFilters=(()=>{
  try{
    const raw=typeof sessionStorage!=='undefined'?sessionStorage.getItem('any_room_filters'):'';
    if(raw){
      const parsed=JSON.parse(raw);
      if(parsed&&typeof parsed==='object')return {...DEFAULT_ROOM_FILTERS,...parsed};
    }
  }catch(e){}
  return {...DEFAULT_ROOM_FILTERS};
})();
let roomFilterPanelOpen=false;

function saveRoomFilters(){
  try{if(typeof sessionStorage!=='undefined')sessionStorage.setItem('any_room_filters',JSON.stringify(roomFilters));}catch(e){}
}
function activeRoomFilterCount(f){
  const cur=f||roomFilters;
  let n=0;
  if(cur.scope&&cur.scope!=='all')n++;
  if(cur.project)n++;
  if(cur.status&&cur.status!=='all')n++;
  if(cur.agent)n++;
  if(cur.sort&&cur.sort!=='default')n++;
  return n;
}
function applyRoomFilters(rooms,projects,filters,opts){
  const f={...DEFAULT_ROOM_FILTERS,...(filters||{})};
  const options=opts||{};
  const rid=options.rid||'';
  const query=String(options.query||'').trim().toLocaleLowerCase();
  const pinned=(options.pinned&&typeof options.pinned.has==='function')?options.pinned:new Set(Array.isArray(options.pinned)?options.pinned:[]);
  const badgeFn=typeof options.roomBadge==='function'?options.roomBadge:(()=>null);
  const contacts=Array.isArray(options.contacts)?options.contacts:[];
  const contactLabels=new Map(contacts.map(c=>[c.id,String(c.label||c.id).toLocaleLowerCase()]));
  const projByWd=new Map((projects||[]).filter(p=>p&&p.workdir).map(p=>[p.workdir,p.id]));
  const roomProjectId=m=>m.project||(m.standalone?'':(projByWd.get(m.workdir)||''));
  const showArchived=f.status==='archived';
  const baseRooms=(rooms||[]).filter(m=>showArchived?!!m.archived:(!m.archived||m.id===rid));
  const hasRoomNarrow=Boolean(
    f.agent
    ||(f.status&&f.status!=='all')
    ||f.scope==='standalone'
  );
  const roomMatchesText=(m,projectMatches)=>{
    if(!query||projectMatches)return true;
    if(String(m.title||'').toLocaleLowerCase().includes(query))return true;
    if(String(m.workdir||'').toLocaleLowerCase().includes(query))return true;
    const parts=Array.isArray(m.participants)?m.participants:[];
    return parts.some(id=>String(id).toLocaleLowerCase().includes(query)||(contactLabels.get(id)||'').includes(query));
  };
  const roomMatchesFilter=m=>{
    if(f.agent&&!(Array.isArray(m.participants)&&m.participants.includes(f.agent)))return false;
    if(f.status==='running'){
      const running=Array.isArray(m.running)?m.running.filter(x=>!String(x).startsWith('compact:')):[];
      if(!running.length)return false;
    }else if(f.status==='waiting'){
      const b=badgeFn(m);
      if(!b||(b[0]!=='you'&&b[0]!=='new'))return false;
    }else if(f.status==='pinned'){
      if(!pinned.has(m.id))return false;
    }else if(f.status==='work'){
      if(m.mode!=='work')return false;
    }else if(f.status==='discuss'){
      if(m.mode==='work')return false;
    }
    return true;
  };
  const sortRooms=arr=>{
    const list=[...arr];
    if(f.sort==='recent'){
      return list.sort((a,b)=>{
        const pa=pinned.has(a.id)?1:0,pb=pinned.has(b.id)?1:0;
        if(pb!==pa)return pb-pa;
        const ta=String(a.last_time||a.created||''),tb=String(b.last_time||b.created||'');
        return tb.localeCompare(ta);
      });
    }
    if(f.sort==='name'){
      return list.sort((a,b)=>{
        const pa=pinned.has(a.id)?1:0,pb=pinned.has(b.id)?1:0;
        if(pb!==pa)return pb-pa;
        return String(a.title||'').localeCompare(String(b.title||''),'zh-Hans-CN');
      });
    }
    return list.sort((a,b)=>(pinned.has(b.id)?1:0)-(pinned.has(a.id)?1:0));
  };

  let standaloneRooms=[];
  if(f.scope!=='projects'&&!f.project){
    const standaloneMatches=Boolean(query&&('独立会话'.includes(query)||'standalone'.includes(query)));
    standaloneRooms=sortRooms(
      baseRooms.filter(m=>!roomProjectId(m)&&roomMatchesFilter(m)&&roomMatchesText(m,standaloneMatches))
    );
  }

  const projectGroups=[];
  if(f.scope!=='standalone'){
    const projList=f.sort==='name'
      ?[...(projects||[])].sort((a,b)=>String(a.name||'').localeCompare(String(b.name||''),'zh-Hans-CN'))
      :(projects||[]);
    for(const p of projList){
      if(f.project&&p.id!==f.project)continue;
      const matchesProject=Boolean(
        query&&(
          String(p.name||'').toLocaleLowerCase().includes(query)
          ||String(p.workdir||'').toLocaleLowerCase().includes(query)
        )
      );
      const matchedRooms=sortRooms(
        baseRooms.filter(m=>roomProjectId(m)===p.id&&roomMatchesFilter(m)&&roomMatchesText(m,matchesProject))
      );
      if(hasRoomNarrow&&!matchedRooms.length)continue;
      if(query&&!matchesProject&&!matchedRooms.length)continue;
      projectGroups.push({project:p,rooms:matchedRooms,matchesProject});
    }
  }
  const totalRooms=standaloneRooms.length+projectGroups.reduce((sum,g)=>sum+g.rooms.length,0);
  return {
    standaloneRooms,
    projectGroups,
    totalRooms,
    totalProjects:projectGroups.length,
    hasActiveFilter:Boolean(query||activeRoomFilterCount(f)>0),
  };
}
if(typeof globalThis!=='undefined')globalThis.applyRoomFilters=applyRoomFilters;

function renderRoomFilterUi(filtered){
  const btn=document.getElementById('roomFilterBtn');
  const dot=document.getElementById('roomFilterCount');
  const panel=document.getElementById('roomFilterPanel');
  const bar=document.getElementById('roomFilterBar');
  if(!btn||!panel||!bar)return;
  if(roomFilters.project&&!PROJECTS.some(p=>p.id===roomFilters.project)){
    roomFilters.project='';saveRoomFilters();
  }
  const count=activeRoomFilterCount(roomFilters);
  btn.classList.toggle('is-active',count>0||roomFilterPanelOpen);
  btn.setAttribute('aria-expanded',String(roomFilterPanelOpen));
  if(dot){dot.hidden=count===0;dot.textContent=count?String(count):'';}

  // Active summary chips when panel is collapsed but filters are on
  if(!roomFilterPanelOpen&&count>0){
    const tags=[];
    const scopeLabels={projects:tr('仅项目','Projects'),standalone:tr('独立会话','Standalone')};
    const statusLabels={running:tr('运行中','Running'),waiting:tr('待回复','Waiting'),pinned:tr('已置顶','Pinned'),work:tr('干活模式','Work'),discuss:tr('讨论模式','Discuss'),archived:tr('已归档','Archived')};
    const sortLabels={recent:tr('最近活跃','Recent'),name:tr('按名称','Name')};
    if(roomFilters.scope!=='all')tags.push(['scope',scopeLabels[roomFilters.scope]||roomFilters.scope]);
    if(roomFilters.project){
      const p=PROJECTS.find(x=>x.id===roomFilters.project);
      tags.push(['project',tr('项目：','Project: ')+(p?p.name:roomFilters.project)]);
    }
    if(roomFilters.status!=='all')tags.push(['status',statusLabels[roomFilters.status]||roomFilters.status]);
    if(roomFilters.agent){
      const a=CONTACTS.find(x=>x.id===roomFilters.agent);
      tags.push(['agent','@'+(a?a.label:roomFilters.agent)]);
    }
    if(roomFilters.sort!=='default')tags.push(['sort',sortLabels[roomFilters.sort]||roomFilters.sort]);
    bar.hidden=false;
    bar.innerHTML=tags.map(([k,lbl])=>'<button type="button" class="rf-active-pill" data-rf-clear="'+esc(k)+'" title="'+esc(tr('移除筛选','Remove filter'))+'">'+esc(lbl)+' ×</button>').join('')
      +'<button type="button" class="rf-clear-all" data-rf-reset="1">'+tr('重置','Reset')+'</button>';
  }else{
    bar.hidden=true;
    bar.innerHTML='';
  }

  panel.hidden=!roomFilterPanelOpen;
  if(!roomFilterPanelOpen)return;

  const participantIds=new Set();
  ROOMS.forEach(r=>(r.participants||[]).forEach(id=>participantIds.add(id)));
  CONTACTS.forEach(c=>{if(c&&c.enabled)participantIds.add(c.id);});
  const agentOptions=[...participantIds].map(id=>{
    const c=CONTACTS.find(x=>x&&x.id===id);
    return {id,label:(c&&c.label)||id};
  }).sort((a,b)=>a.label.localeCompare(b.label,'zh-Hans-CN'));

  const scopeBtns=[['all',tr('全部','All')],['projects',tr('仅项目','Projects')],['standalone',tr('独立会话','Standalone')]]
    .map(([v,lbl])=>'<button type="button" class="rf-chip'+(roomFilters.scope===v?' is-on':'')+'" data-rf-scope="'+v+'">'+lbl+'</button>').join('');
  const statusBtns=[['all',tr('活跃','Active')],['running',tr('运行中','Running')],['waiting',tr('待回复','Waiting')],['pinned',tr('置顶','Pinned')],['work',tr('干活','Work')],['discuss',tr('讨论','Discuss')],['archived',tr('已归档','Archived')]]
    .map(([v,lbl])=>'<button type="button" class="rf-chip'+(roomFilters.status===v?' is-on':'')+'" data-rf-status="'+v+'">'+lbl+'</button>').join('');
  const projSelect=PROJECTS.length&&roomFilters.scope!=='standalone'
    ?'<select id="rfProject" aria-label="'+esc(tr('按项目筛选','Filter by project'))+'"><option value="">'+tr('全部项目','All projects')+'</option>'
      +PROJECTS.map(p=>'<option value="'+esc(p.id)+'"'+(roomFilters.project===p.id?' selected':'')+'>'+esc(p.name)+'</option>').join('')
      +'</select>'
    :'';
  const agentSelect='<select id="rfAgent" aria-label="'+esc(tr('按参与成员筛选','Filter by member'))+'"><option value="">'+tr('全部成员','All members')+'</option>'
    +agentOptions.map(a=>'<option value="'+esc(a.id)+'"'+(roomFilters.agent===a.id?' selected':'')+'>'+esc(a.label)+'</option>').join('')
    +'</select>';
  const sortSelect='<select id="rfSort" aria-label="'+esc(tr('排序方式','Sort order'))+'">'
    +'<option value="default"'+(roomFilters.sort==='default'?' selected':'')+'>'+tr('默认排序','Default order')+'</option>'
    +'<option value="recent"'+(roomFilters.sort==='recent'?' selected':'')+'>'+tr('最近活跃','Most recent')+'</option>'
    +'<option value="name"'+(roomFilters.sort==='name'?' selected':'')+'>'+tr('按名称','Name')+'</option>'
    +'</select>';

  const summary=filtered
    ?(tr('匹配 ','Matched ')+filtered.totalRooms+tr(' 场会话',' session(s)')+(filtered.totalProjects?' · '+filtered.totalProjects+tr(' 个项目',' project(s)'):''))
    :'';
  panel.innerHTML=
    '<div class="rf-row"><span class="rf-label">'+tr('范围','Scope')+'</span><div class="rf-chips">'+scopeBtns+'</div></div>'
    +'<div class="rf-row"><span class="rf-label">'+tr('状态','Status')+'</span><div class="rf-chips">'+statusBtns+'</div></div>'
    +'<div class="rf-selects">'+projSelect+agentSelect+sortSelect+'</div>'
    +'<div class="rf-foot"><span class="rf-summary">'+esc(summary)+'</span>'
    +(count?'<button type="button" class="rf-reset-btn" data-rf-reset="1">'+tr('重置筛选','Reset Filters')+'</button>':'')
    +'</div>';
}

function drawRooms(){
  const query=document.getElementById('navSearch').value.trim().toLocaleLowerCase();
  const pinned=(()=>{try{const arr=JSON.parse((typeof localStorage!=='undefined'?localStorage.getItem('any_pinned_rooms'):'[]')||'[]');return new Set(Array.isArray(arr)?arr:[])}catch(e){return new Set()}})();
  drawRoomIdentity();
  const filtered=applyRoomFilters(ROOMS,PROJECTS,roomFilters,{rid:RID,query,pinned,roomBadge,contacts:CONTACTS});
  renderRoomFilterUi(filtered);
  const expandFiltered=Boolean(query||activeRoomFilterCount(roomFilters)>0);
  const roomCanMove=m=>(!m.project&&PROJECTS.length>0)||PROJECTS.length>1;
  const row=m=>{
    const b=roomBadge(m),move=roomCanMove(m),isPin=pinned.has(m.id);
    const archTag=m.archived?'<span class="b arch">'+tr('归档','Archived')+'</span>':'';
    return '<li class="'+(m.id===RID?'cur':'')+(isPin?' is-pinned':'')+(m.archived?' is-archived':'')+'"><a href="?r='+encodeURIComponent(m.id)+'" data-id="'+esc(m.id)+'" draggable="'+move+'"'+(m.id===RID?' aria-current="page"':'')+'>'+uiIcon('message')+'<span class="dot '+(b?(b[0]||'new'):'')+'"></span>'+(isPin?'<span class="pin-mark" aria-label="'+esc(tr('已置顶','Pinned'))+'">📌</span>':'')+'<span class="t">'+esc(m.title)+'</span>'+(b?'<span class="b '+b[0]+'">'+esc(b[1])+'</span>':archTag)+'</a></li>';
  };
  let standaloneHtml='';
  if(filtered.standaloneRooms.length){
    const expanded=expandFiltered||!collapsedProjects.has('__standalone__');
    standaloneHtml='<li class="project"><div class="project-head"><button data-project-toggle="__standalone__" aria-expanded="'+expanded+'">'+uiIcon('message')+' <span>'+tr('独立会话','Standalone Sessions')+'</span><span class="project-count">'+filtered.standaloneRooms.length+'</span></button><button data-project-new="" title="'+esc(tr('新建独立会话','New standalone session'))+'" aria-label="'+esc(tr('新建独立会话','New standalone session'))+'">＋</button></div><ul class="rl project-rooms"'+(expanded?'':' hidden')+'>'+filtered.standaloneRooms.map(row).join('')+'</ul></li>';
  }
  const projectHtml=filtered.projectGroups.map(({project:p,rooms})=>{
    const expanded=expandFiltered||!collapsedProjects.has(p.id);
    const isRemote=typeof agCat!=='undefined'&&agCat&&agCat.local_workspace===false;
    const settings=isRemote?'':'<button data-project-edit="'+esc(p.id)+'" title="'+esc(tr('项目设置','Project settings'))+'" aria-label="'+esc(p.name+tr('的项目设置',' project settings'))+'">⚙</button>';
    return '<li class="project" data-project-drop="'+esc(p.id)+'"><div class="project-head"><button data-project-toggle="'+esc(p.id)+'" aria-expanded="'+expanded+'">'+uiIcon('folder')+' <span>'+esc(p.name)+'</span><span class="project-count">'+rooms.length+'</span></button>'+settings+'<button data-project-new="'+esc(p.id)+'" title="'+esc(tr('在此项目下新建会话','New session in this project'))+'" aria-label="'+esc(tr('新建会话','New session'))+'">＋</button></div><ul class="rl project-rooms"'+(expanded?'':' hidden')+'>'+rooms.map(row).join('')+'</ul></li>';
  }).join('');
  const emptyHtml=filtered.hasActiveFilter
    ?'<li class="nav-empty">'+tr('没有匹配的项目或会话 ','No matching projects or sessions ')+'<button type="button" class="nav-empty-reset" data-rf-reset="1">'+tr('清空筛选','Clear Filters')+'</button></li>'
    :'<li class="nav-empty">'+tr('暂无会话','No sessions yet')+'</li>';
  const html=(standaloneHtml+projectHtml)||emptyHtml;
  if(!roomList.dataset.dragging&&roomList.innerHTML!==html)roomList.innerHTML=html;
  const wait=ROOMS.filter(m=>m.id!==RID&&!m.archived&&(roomBadge(m)||[])[0]==='you').length;
  const manage=document.getElementById('bList');
  manage.innerHTML=tr('管理','Manage')+(wait?' <span class="nav-wait">'+wait+'</span>':'');
  manage.setAttribute('aria-label',tr('会话管理、归档与回收站','Manage sessions, archive & trash')+(wait?(tr('，',', ')+wait+tr(' 个其他会话等你回复',' other session(s) waiting for you')):''));
  manage.title=tr('会话管理、归档与回收站','Manage sessions, archive & trash')+(wait?(' · '+wait+tr(' 个其他会话等你回复',' other session(s) waiting')):'');
  const nav=document.getElementById('navToggle');nav.classList.toggle('attn',wait>0);
  nav.setAttribute('aria-label',tr('打开联系人和项目','Open contacts and projects')+(wait?(tr('，',', ')+wait+tr(' 个其他会话等你回复',' other session(s) waiting')):''));
  document.title=(wait?'('+wait+') ':'')+(S&&S.title?S.title+' · AnY':'AnY');
}
// The server supplies resolved project IDs, including migrated folder groups.
function legacyProject(wd){return (PROJECTS.find(p=>p.workdir===wd)||{}).id||''}
const COLLAPSED_PROJECTS_KEY='any_collapsed_projects';
const collapsedProjects=(()=>{
  try{
    const arr=JSON.parse(localStorage.getItem(COLLAPSED_PROJECTS_KEY)||'[]');
    return new Set(Array.isArray(arr)?arr.filter(x=>typeof x==='string'):[]);
  }catch(e){return new Set()}
})();
function saveCollapsedProjects(){
  try{localStorage.setItem(COLLAPSED_PROJECTS_KEY,JSON.stringify([...collapsedProjects]))}catch(e){}
}
async function pollRooms(){try{const r=await fetch('/api/rooms',{cache:'no-store'});if(!r.ok)throw Error(tr('读取项目失败','Failed to load projects'));const j=await r.json();ROOMS=j.rooms||[];PROJECTS=j.projects||[];const m=seenMap();ROOMS.forEach(r=>{if(m[r.id]==null)m[r.id]=r.count});try{localStorage.setItem('rt_seen',JSON.stringify(m))}catch(e){}drawRooms();return j}catch(e){return null}}
function attachWorkspaceFolderPicker(inputId){
  const input=document.getElementById(inputId);if(!input)return;
  const append=input.dataset?.appendFolders!==undefined;
  const catalog=typeof agCat!=='undefined'&&agCat;
  if(catalog&&catalog.local_workspace===false)return;
  const macBrowserPicker=catalog&&catalog.macos_workspace_picker===true;
  const button=document.createElement('button');button.type='button';button.textContent=append?tr('添加文件夹','Add Folder'):tr('选择文件夹','Choose Folder');button.hidden=true;
  button.setAttribute('aria-label',tr('选择文件夹','Choose folder'));
  button.className='workspace-folder-picker';
  input.parentElement.after(button);
  const bridge=(typeof window!=='undefined'&&(window.anyDesktop||window.cojamDesktop))||null;
  const legacy=()=>typeof window!=='undefined'&&window.pywebview&&window.pywebview.api&&typeof window.pywebview.api.choose_workdir==='function'?window.pywebview.api:null;
  const canPickNatively=()=>bridge?bridge.canChooseWorkdir():!!legacy();
  const enable=()=>{button.hidden=!(canPickNatively()||macBrowserPicker)};
  enable();
  if(bridge&&typeof bridge.ready==='function')bridge.ready(enable);
  else if(typeof window!=='undefined'&&typeof window.addEventListener==='function')window.addEventListener('pywebviewready',enable,{once:true});
  button.onclick=async()=>{
    button.disabled=true;
    try {
      let path;
      if(canPickNatively()){
        path=await (bridge?bridge.chooseWorkdir():legacy().choose_workdir());
      } else if(macBrowserPicker){
        const [ok,result]=await post('/api/projects/choose-workdir',{});
        if(!ok)throw Error(result.error);
        path=result.workdir;
      }
      if(path){input.value=append&&input.value.trim()?input.value.trimEnd()+'\n'+path:path;input.dispatchEvent(new Event('input',{bubbles:true}))}
    } catch(e){
      await wsAlert(tr('无法打开文件夹选择器，请重试或手动填写路径。','Unable to open folder picker. Retry or type the path manually.'),{title:tr('无法打开选择器','Picker Unavailable')});
    } finally {
      button.disabled=false;
    }
  };
}
async function openProject(project){document.body.classList.remove('nav-open');
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const finish=()=>{if(canBack)popModalBack();else hideModal();};
  if(!agCat){
    try{await refreshContacts()}catch(e){await wsAlert(tr('无法读取本机项目设置，请重试。','Failed to load local project settings. Please retry.'),{title:tr('读取失败','Load Failed')});return}
  }
  if(agCat.local_workspace===false){showModal('<div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="pBack">'+tr('← 返回','← Back')+'</button>':'')+'<h3>'+tr('项目设置','Project Settings')+'</h3><button type="button" id="pClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div><p class="hint">'+tr('请在运行 AnY 的设备上管理项目工作目录。','Manage project folders directly on the device running AnY.')+'</p><div class="btns">'+(canBack?'<button type="button" id="pCancel">'+tr('返回','Back')+'</button>':'')+'<button data-modal-close>'+tr('关闭','Close')+'</button></div>');if(canBack&&document.getElementById('pBack'))document.getElementById('pBack').onclick=()=>popModalBack();if(canBack&&document.getElementById('pCancel'))document.getElementById('pCancel').onclick=()=>popModalBack();if(document.getElementById('pClose'))document.getElementById('pClose').onclick=hideModal;return}
  const paths=project?(project.workdirs||[project.workdir]):[];
  const projTitle=project?tr('项目设置','Project Settings'):tr('新建项目','New Project');
  showModal((canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="pBack">'+tr('← 返回','← Back')+'</button><h3>'+projTitle+'</h3><button type="button" id="pClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>':'<h3>'+projTitle+'</h3>')+'<form id="projectForm"><label>'+tr('项目名称','Project Name')+'<input id="pName" maxlength="60" required value="'+esc(project?.name||'')+'" placeholder="'+esc(tr('例如：我的应用','e.g. My App'))+'"></label><label>'+tr('工作文件夹','Working Folders')+'<textarea id="pWd" rows="4" required data-append-folders placeholder="'+esc(tr('每行一个完整路径（首行为默认）','One path per line (first is default)'))+'">'+esc(paths.join('\n'))+'</textarea></label><p id="pErr" class="form-error" role="alert"></p><div class="btns"><button type="button" id="pCancel">'+tr('取消','Cancel')+'</button><button id="pSave" class="pri" type="submit">'+(project?tr('保存设置','Save'):tr('创建项目','Create Project'))+'</button></div></form>');
  attachWorkspaceFolderPicker('pWd');
  const form=document.getElementById('projectForm'),button=document.getElementById('pSave');
  if(canBack&&document.getElementById('pBack'))document.getElementById('pBack').onclick=()=>popModalBack();
  if(document.getElementById('pClose'))document.getElementById('pClose').onclick=hideModal;
  document.getElementById('pCancel').onclick=finish;
  form.onsubmit=async e=>{
    e.preventDefault();if(button.disabled)return;
    const name=document.getElementById('pName').value;
    const workdirs=document.getElementById('pWd').value.split(/\r?\n/).map(path=>path.trim()).filter(Boolean);
    const error=document.getElementById('pErr');
    button.disabled=true;error.textContent='';
    try{
      const [ok,j]=await post(project?'/api/projects/update':'/api/projects/new',{id:project?.id,name,workdirs});
      if(!ok){error.textContent=j.error||tr('保存失败','Save failed');return}
      await pollRooms();
      if(document.getElementById('projectForm')!==form||!modal.classList.contains('show'))return;
      if(canBack&&project)popModalBack();
      else{hideModal();if(!project)openNew(false,j.project.id);}
    }finally{button.disabled=false}
  };
  document.getElementById('pName').focus();
}
async function openNew(first,projectId){
  const tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  document.body.classList.remove('nav-open');
  if(!agCat){
    const ready=Promise.all([!PROJECTS.length&&typeof ROOMS==='undefined'?pollRooms().then(result=>{if(!result)throw Error(tr('读取项目失败','Failed to load projects'))}):null,pollContacts()]);
    if(!await loadContactPanel(tr('新建会话','New Session'),ready,()=>openNew(first,projectId)))return;
  }
  const hasExplicit=projectId!==undefined;
  const selected=hasExplicit?(projectId||''):(S?(S.project||(S.standalone?'':legacyProject(S.workdir))):(PROJECTS[0]?.id||''));
  const members=CONTACTS.filter(a=>a.enabled).map(a=>memberPermissionRow(a,a.default_join===true,a.default_permissions||{})).join('');
  const ROOM_TEMPLATES=[
    {label:tr('代码评审','Code Review'),title:tr('代码评审与重构','Code Review & Refactor'),goal:tr('请各位 AI 分别审阅当前改动，指出潜在 bug、性能隐患和可维护性改进，再给出统一修改建议。','Review the current changes independently, call out potential bugs, performance issues, and maintainability improvements, then align on a unified action plan.')},
    {label:tr('Bug 排查','Bug Triage'),title:tr('Bug 定位与修复','Bug Investigation & Fix'),goal:tr('先复现并定位根因，列出候选方案与风险，确认后再进入干活模式编写最小修复与回归测试。','Reproduce and identify the root cause first, compare candidate fixes and risks, then switch to Work mode for a minimal fix with regression tests.')},
    {label:tr('方案对比','Design Trade-off'),title:tr('架构与方案对比','Architecture & Design Trade-offs'),goal:tr('围绕需求约束先各自提出方案，再交叉质疑利弊，最终输出可执行落地方案。','Propose independent approaches against requirements, cross-critique trade-offs, and produce an actionable plan.')},
  ];
  const tplHtml='<div class="room-templates" aria-label="'+esc(tr('快捷场景模板','Quick templates'))+'"><span>'+tr('场景模板：','Templates:')+'</span>'+ROOM_TEMPLATES.map((t,i)=>'<button type="button" data-room-tpl="'+i+'">'+esc(t.label)+'</button>').join('')+'</div>';
  showModal('<h3>'+tr('新建会话','New Session')+'</h3>'+tplHtml+'<div id="templateNotice" class="hint" role="status" hidden>'+tr('保留了你填写的内容。','Your edits were kept.')+' <button type="button" id="replaceTemplate">'+tr('用模板替换','Use template')+'</button></div><label>'+tr('所属项目','Project')+'<select id="nProject"><option value=""'+(selected===''?' selected':'')+'>'+tr('独立会话','Standalone')+'</option>'+PROJECTS.map(p=>'<option value="'+esc(p.id)+'"'+(selected===p.id?' selected':'')+'>'+esc(p.name)+'</option>').join('')+'</select></label><label>'+tr('会话标题','Session Title')+'<input id="nTitle" maxlength="60" placeholder="'+esc(tr('这次想做什么？','Session title'))+'"></label><label>'+tr('目标','Goal')+'<textarea id="nAnn" placeholder="'+esc(tr('会话目标（可选）','Session goal (optional)'))+'"></textarea></label><h4>'+tr('邀请成员与权限','Members & Permissions')+(typeof helpTip==='function'?helpTip('members-permissions'):'')+'</h4><div id="nContacts">'+(members||'<p class="hint">'+tr('暂无联系人','No contacts yet')+'</p>')+'</div><div class="btns"><button type="button" id="nCancel">'+tr('取消','Cancel')+'</button><button type="button" id="nOk" class="pri">'+tr('创建会话','Create Session')+'</button></div>');
  let previousTemplate;
  document.querySelectorAll?.('[data-room-tpl]').forEach(btn=>{
    btn.onclick=()=>{
      const tpl=ROOM_TEMPLATES[Number(btn.dataset.roomTpl)];
      if(!tpl)return;
      const tEl=document.getElementById('nTitle'),aEl=document.getElementById('nAnn');
      const keepTitle=tEl.value.trim()&&tEl.value!==previousTemplate?.title;
      const keepGoal=aEl.value.trim()&&aEl.value!==previousTemplate?.goal;
      if(!keepTitle)tEl.value=tpl.title;
      if(!keepGoal)aEl.value=tpl.goal;
      previousTemplate=tpl;
      const notice=document.getElementById('templateNotice');
      notice.hidden=!keepTitle&&!keepGoal;
      document.getElementById('replaceTemplate').onclick=()=>{
        tEl.value=tpl.title;aEl.value=tpl.goal;notice.hidden=true;tEl.focus();
      };
    };
  });
  const rows=[...document.getElementById('nContacts').querySelectorAll('[data-member]')];
  const projectChoice=document.getElementById('nProject'),createButton=document.getElementById('nOk');
  let workspaceChoice,workdirInput;
  const localWs=typeof agCat==='undefined'||!agCat||agCat.local_workspace!==false;
  if(localWs&&typeof document.createElement==='function'&&typeof post==='function'){
    const label=document.createElement('label');label.textContent=tr('工作目录与分支','Workspace Folder & Branch');
    workspaceChoice=document.createElement('select');workspaceChoice.id='nWorkspace';label.appendChild(workspaceChoice);
    const wdLabel=document.createElement('label');wdLabel.innerHTML=esc(tr('工作文件夹','Working Folder'))+(typeof helpTip==='function'?helpTip('execution-safety'):'');
    workdirInput=document.createElement('input');workdirInput.id='nWorkdir';workdirInput.value='';workdirInput.placeholder=tr('留空使用默认工作区','Leave blank for default workspace');
    wdLabel.appendChild(workdirInput);
    const wdTip=document.createElement('p');wdTip.className='hint';wdTip.textContent=tr('推荐选择 Git 项目目录以支持按步撤回。','Use a Git folder for step-by-step undo.');
    projectChoice.parentElement.after(label,wdLabel,wdTip);
    if(typeof attachWorkspaceFolderPicker==='function')attachWorkspaceFolderPicker('nWorkdir');
    let request=0;
    projectChoice.onchange=async()=>{
      const id=projectChoice.value,current=++request;
      if(!id){
        label.hidden=true;wdLabel.hidden=false;wdTip.hidden=false;
        workspaceChoice.disabled=true;createButton.disabled=false;
        return;
      }
      label.hidden=false;wdLabel.hidden=true;wdTip.hidden=true;
      const project=PROJECTS.find(p=>p.id===id);
      const folders=(project?.workdirs||[project?.workdir]).filter(Boolean);
      workspaceChoice.innerHTML='<option value="">'+tr('正在读取工作目录…','Loading workspaces…')+'</option>';
      workspaceChoice.disabled=true;createButton.disabled=true;
      const [ok,j]=await post('/api/projects/workspaces',{id});
      if(current!==request||!workspaceChoice.isConnected)return;
      const options=ok?j.workspaces:folders.map(path=>({path,branch:''}));
      workspaceChoice.innerHTML=options.map(w=>'<option value="'+esc(w.path)+'">'+esc(w.branch?w.branch+' · '+w.path:w.path)+'</option>').join('')||'<option value="">'+tr('项目没有可用的工作目录','No available folders in this project')+'</option>';
      workspaceChoice.disabled=!options.length;createButton.disabled=!options.length;
    };
    projectChoice.onchange();
  }
  rows.forEach(row=>bindMemberPermissionRow(row));
  document.getElementById('nCancel').onclick=hideModal;
  document.getElementById('nOk').onclick=async e=>{
    const button=e.currentTarget;if(button.disabled)return;
    const pid=projectChoice.value;
    const wd=workdirInput?workdirInput.value.trim():'';
    const body={title:document.getElementById('nTitle').value,announcement:document.getElementById('nAnn').value,project:pid,...(pid?{workspace:workspaceChoice?.value}:(wd?{workdir:wd}:{})),...readMemberPermissions(rows)};
    projectChoice.disabled=true;if(workspaceChoice)workspaceChoice.disabled=true;if(workdirInput)workdirInput.disabled=true;
    button.disabled=true;button.textContent=tr('正在创建…','Creating…');
    try{const [ok,j]=await postWithDeviceApproval('/api/rooms/new',body);if(!ok)return await wsAlert(j.error||tr('创建失败','Failed to create session'),{title:tr('创建失败','Create Failed')});if(document.getElementById('nOk')===button){hideModal();switchRoom(j.id,false,true)}pollRooms()}
    finally{projectChoice.disabled=false;if(workspaceChoice&&pid)workspaceChoice.disabled=false;if(workdirInput)workdirInput.disabled=false;button.disabled=false;button.textContent=tr('创建会话','Create Session')}
  };
  document.getElementById('nTitle').focus();
}
function memberPermissionRow(a,selected,p,shared,editable=false){
  const tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  const human=a.kind==='user',external=a.driver==='external',isShared=a.identity_kind==='shared_agent'||!!a.share_id;
  const memberStatus=(typeof agCat!=='undefined'&&agCat&&agCat.members&&agCat.members[a.id])||{};
  const externalConnected=Boolean(memberStatus.automatic||memberStatus.standby);
  const groups=human?(typeof getHumanRoomPermGroups==='function'?getHumanRoomPermGroups():HUMAN_ROOM_PERM_GROUPS):(typeof getPermGroups==='function'?getPermGroups():PERM_GROUPS);
  if(isShared){
    p={read:true,post:true,...p,trigger:false,files:false,board:false,work:false};
  }
  const preset=memberRolePresetInfo(a,p);
  const driverCaps=(typeof S!=='undefined'&&S&&S.driver_capabilities&&S.driver_capabilities[a.id])||{};
  const canSplitWriteExec=Boolean(driverCaps.split_write_exec||a.driver==='claude');
  const presetOptions=human
    ? [['observer',tr('仅旁观','Observer')],['discuss',tr('参与讨论','Participant')],['summon_ai',tr('可提问指定 AI','Can Ask AIs')]]
    : isShared
      ? [['paused',tr('暂停调用','Paused')],['qa_only',tr('纯会话问答','Chat Q&A Only')],['qa_and_approve',tr('问答+按次审批读资料/出补丁','Q&A + Approved Read/Patch')]]
      : [['discuss',tr('仅讨论','Discuss Only')],...(canSplitWriteExec?[['code_only',tr('只改代码','Edit Code Only')]]:[]),['full_work',tr('完整干活','Full Work')]];
  const presetSelect='<select class="member-preset-select" data-member-preset aria-label="'+esc(tr('角色预设','Role preset'))+'"'+(selected?'':' disabled')+'>'
    +'<option disabled hidden value="custom"'+(preset.id==='custom'?' selected':'')+'>'+tr('自定义','Custom')+'</option>'
    +presetOptions.map(([val,lbl])=>'<option value="'+val+'"'+(preset.id===val?' selected':'')+'>'+esc(lbl)+'</option>').join('')+'</select>';
  const sharing=shared!==undefined&&agCat?.guest_runners?.[a.id]?'<label><input type="checkbox" data-guest-discussion'+(shared?' checked':'')+'><span>'+tr('接受外部成员提问','Accept external questions')+'</span></label>':'';
  const edit=editable?'<button type="button" class="member-detail-btn" data-contact-policy="'+esc(a.id)+'">'+(human?tr('调用与历史','Access & History'):tr('详情与策略','Details & Policy'))+'</button>':'';
  const roleTag=human?tr('成员','Member'):(isShared?tr('跨账号共享','Shared Agent'):(external?(externalConnected?tr('远端已连接','Remote Connected'):tr('远端待连接','Remote · Pending')):tr('本机 AI','Local AI')));
  const badgeHtml='<span class="perm-pill is-'+preset.tone+'" data-member-badge>'+esc(preset.label)+'</span>'
    +(!human&&!isShared?'<span class="perm-pill" data-board-badge'+(p?.board?'':' hidden')+'>'+tr('看板','Board')+'</span>':'')
    +(external&&!isShared&&!human?'<span class="perm-pill is-muted" data-remote-work-badge'+(p?.work?'':' hidden')+'>'+tr('需远端开干活','Needs remote work')+'</span>':'');
  const externalNote=external&&!isShared&&!externalConnected?'<p class="hint member-ext-note"'+(!selected?' hidden':'')+'>'+tr('尚未连接，需先通过 MCP 或成员连接端上线。','Not connected yet — connect via MCP or Member Connector.')+'</p>':'';
  return '<section class="member-row'+(selected?'':' is-collapsed')+'" data-member="'+esc(a.id)+'" data-permissions="'+esc(JSON.stringify(p))+'"><div class="member-row-head"><label class="contact-pick"><input type="checkbox" data-member-check'+(selected?' checked':'')+'><span><b>'+esc(a.label)+'</b> <small>'+esc(roleTag)+' · @'+esc(a.id)+'</small></span></label><div class="member-row-meta">'+badgeHtml+presetSelect+edit+'</div></div>'+externalNote+'<details class="perm-advanced"'+(selected?'':' hidden')+'><summary>'+tr('展开细项权限','Granular Permissions')+'</summary><div class="perm-grid"'+(selected?'':' hidden')+'>'+groups.filter(g=>!isShared||g.id==='chat').map(g=>'<label><input type="checkbox" data-perm-group="'+g.id+'"'+(groupPermValue(p,g)?' checked':'')+'><span>'+esc(g.label)+(g.hint?'<small class="perm-sub">'+esc(g.hint)+'</small>':'')+'</span></label>').join('')+sharing+'</div></details></section>';
}
function memberRolePresetInfo(a, p) {
  const tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  const human = a.kind === 'user';
  const shared = a.identity_kind === 'shared_agent' || !!a.share_id;
  const custom={id:'custom',label:tr('自定义','Custom'),tone:'muted'};
  if (human) {
    if (p && (p.read === false || (p.post === false && p.trigger))) return custom;
    if (p && p.post === false) return { id: 'observer', label: tr('仅旁观','Observer'), tone: 'muted' };
    if (p && p.trigger) return { id: 'summon_ai', label: tr('可提问指定 AI','Can Ask AIs'), tone: 'accent' };
    return { id: 'discuss', label: tr('参与讨论','Participant'), tone: 'ok' };
  }
  if (shared) {
    if (p && (!p.read || !p.post)) return { id: 'paused', label: tr('已暂停','Paused'), tone: 'muted' };
    if (p && (p.ws_read_approved || p.ws_patch_propose)) return { id: 'qa_and_approve', label: tr('问答+按次审批','Q&A + Approval'), tone: 'accent' };
    return { id: 'qa_only', label: tr('纯会话问答','Chat Q&A'), tone: 'ok' };
  }
  if (p && p.work) {
    if (p.ws_write === false) return {id:'custom',label:tr('可跑命令，禁改文件','Commands Only'),tone:'warn'};
    if (p.ws_write === true && p.ws_exec === false) return { id: 'code_only', label: tr('只改代码(禁命令)','Code Only'), tone: 'warn' };
    return { id: 'full_work', label: tr('完整干活','Full Work'), tone: 'warn' };
  }
  if (p && (p.read === false || p.post === false)) return custom;
  return { id: 'discuss', label: tr('仅讨论','Discuss Only'), tone: 'ok' };
}
function syncMemberPermissionRow(row){
  const on=row.querySelector('[data-member-check]').checked;
  row.classList.toggle('is-collapsed',!on);
  const adv=row.querySelector('.perm-advanced');
  if(adv)adv.hidden=!on;
  const grid=row.querySelector('.perm-grid');
  if(grid)grid.hidden=!on;
  const note=row.querySelector('.member-ext-note');
  if(note)note.hidden=!on;
  const presetSel=row.querySelector('[data-member-preset]');
  if(presetSel)presetSel.disabled=!on;
  row.querySelectorAll('[data-perm-group]').forEach(i=>i.disabled=!on);
  row.querySelectorAll('[data-guest-discussion]').forEach(i=>i.disabled=!on);
}
// Keep one current permission snapshot per row. Presets and individual / bulk
// edits update the same snapshot, so saving never reapplies a stale preset.
function memberRowPermissions(row){
  const contact=CONTACTS.find(a=>a.id===row.dataset.member)||{};
  const human=contact.kind==='user',shared=contact.identity_kind==='shared_agent'||!!contact.share_id;
  const permissions=JSON.parse(row.dataset.permissions||'{}');
  const groups=human?HUMAN_ROOM_PERM_GROUPS:PERM_GROUPS;
  for(const input of row.querySelectorAll('[data-perm-group]')){
    const group=groups.find(g=>g.id===input.dataset.permGroup);
    if(!group)continue;
    const changed=input.checked!==groupPermValue(permissions,group);
    for(const key of group.keys)permissions[key]=changed?input.checked:(permissions[key]??group.defaults);
    if(changed&&group.id==='work'){
      delete permissions.ws_write;
      delete permissions.ws_exec;
    }
  }
  if(shared)Object.assign(permissions,{board:false,files:false,work:false,trigger:false});
  return permissions;
}
function bindMemberPermissionRow(row,onChange=()=>{}){
  const contact=CONTACTS.find(a=>a.id===row.dataset.member)||{};
  const human=contact.kind==='user',shared=contact.identity_kind==='shared_agent'||!!contact.share_id;
  const groups=human?HUMAN_ROOM_PERM_GROUPS:PERM_GROUPS;
  const select=row.querySelector('[data-member-preset]');
  const inputs=[...row.querySelectorAll('[data-perm-group]')];
  const render=p=>{
    row.dataset.permissions=JSON.stringify(p);
    for(const input of inputs){
      const group=groups.find(g=>g.id===input.dataset.permGroup);
      if(group)input.checked=groupPermValue(p,group);
    }
    const preset=memberRolePresetInfo(contact,p);
    if(select)select.value=preset.id;
    const badge=row.querySelector('[data-member-badge]');
    if(badge){badge.textContent=preset.label;badge.className='perm-pill is-'+preset.tone}
    const board=row.querySelector('[data-board-badge]');
    if(board)board.hidden=!p.board;
    const remote=row.querySelector('[data-remote-work-badge]');
    if(remote)remote.hidden=!p.work;
    onChange();
  };
  syncMemberPermissionRow(row);
  row.querySelector('[data-member-check]').onchange=()=>{syncMemberPermissionRow(row);onChange()};
  for(const input of inputs)input.onchange=()=>{
    const p=memberRowPermissions(row);
    if(shared&&input.dataset.permGroup==='chat'){
      p.result_auto_deliver=input.checked;
      if(!input.checked){p.ws_read_approved=false;p.ws_patch_propose=false}
    }
    render(p);
  };
  if(select)select.onchange=()=>{
    const value=select.value,p=memberRowPermissions(row);
    if(human){
      Object.assign(p,{read:true,post:value!=='observer',trigger:value==='summon_ai'});
    }else if(shared){
      const enabled=value!=='paused',approved=value==='qa_and_approve';
      Object.assign(p,{read:enabled,post:enabled,trigger:false,work:false,files:false,board:false,
        ws_read_approved:approved,ws_patch_propose:approved,result_auto_deliver:enabled});
    }else{
      Object.assign(p,{read:true,post:true,work:value==='full_work'||value==='code_only'});
      delete p.ws_write;
      delete p.ws_exec;
      if(value==='code_only'){p.ws_write=true;p.ws_exec=false}
    }
    render(p);
  };
}
function readMemberPermissions(rows,withSharing=false){
  const participants=[],permissions={},guest_discussion={};
  rows.forEach(row=>{
    if(!row.querySelector('[data-member-check]').checked)return;
    const id=row.dataset.member;
    participants.push(id);
    permissions[id]=memberRowPermissions(row);
    if(row.querySelectorAll('[data-guest-discussion]')[0]?.checked)guest_discussion[id]=true;
  });
  return withSharing?{participants,permissions,guest_discussion}:{participants,permissions};
}
async function openAgents(){
  const tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  if(!RID)return;
  contactMode='members';const rid=RID;const canBack=typeof hasModalBack==='function'&&hasModalBack();
  if(!agCat&&!await loadContactPanel(tr('会话成员与权限','Members & Permissions'),pollContacts(),openAgents))return;
  if(rid!==RID)return;
  const ids=(S&&S.participants)||[],perms=(S&&S.permissions)||{};
  const memberList=CONTACTS.filter(a=>a.enabled||ids.includes(a.id));
  const joinedList=memberList.filter(a=>ids.includes(a.id));
  const unjoinedList=memberList.filter(a=>!ids.includes(a.id));
  const catalog=typeof agCat==='undefined'?null:agCat;
  const local=catalog?.local_workspace!==false;
  const canManage=local||catalog?.manage_collaboration===true;
  const rowHtml=a=>memberPermissionRow(a,ids.includes(a.id),perms[a.id]||a.default_permissions||{},
    canManage&&!S?.agent_policies?.[a.id]?.accept_users?!!S?.guest_discussion?.[a.id]:undefined,local&&ids.includes(a.id));
  const devices=local?(catalog?.owner_devices||[]).filter(device=>!device.personal):[];
  const devicePermissions=devices.length?'<h4>'+tr('允许派活的配对设备','Paired Devices Allowed to Dispatch')+'</h4><div class="perm-grid">'+devices.map(d=>'<label><input type="checkbox" data-dispatch-device="'+esc(d.id)+'"'+(S?.dispatch_devices?.includes(d.id)?' checked':'')+'>'+esc(d.label||d.id)+'</label>').join('')+'</div>':'';
  const permGroups=typeof getPermGroups==='function'?getPermGroups():PERM_GROUPS;
  const bulkBar=canManage&&memberList.length?'<div class="perm-bulk-bar"><button type="button" class="perm-bulk-btn" id="mMembersAll"></button><div class="perm-bulk-perms">'+permGroups.map(g=>'<button type="button" class="perm-bulk-btn" data-perm-all="'+g.id+'"></button>').join('')+'</div><span id="mBulkFeedback" class="perm-bulk-feedback" role="status"></span></div>':'';
  const shareBar=local?'<div class="members-share-bar"><button type="button" id="mShareAgentBtn">'+tr('共享我的 Agent…','Share My Agent…')+'</button><button type="button" id="mShareApprovalsBtn">'+tr('审批与共享中心','Approvals & Shares')+'</button><button type="button" id="mFriendsBtn">'+tr('好友与外部接入','Friends & External')+'</button></div>':'';
  const hint=!memberList.length?tr('暂无可邀请的联系人。','No contacts available.'):canManage?'':tr('请使用有管理权限的个人设备管理成员。','Use an authorized personal device to manage members.');
  const helpBtn=typeof helpTip==='function'?helpTip('members-permissions'):'';
  const footer=canManage?'<button id="mClose">'+tr('取消','Cancel')+'</button><button id="mSave" class="pri">'+tr('保存成员和权限','Save Members & Permissions')+'</button>':'<button id="mClose">'+tr('关闭','Close')+'</button>';
  const revoked=(S?.revoked_tasks||[]).slice(-8).map(row=>'<p class="hint">@'+esc(row.member)+' · '+esc(row.reason)+'</p>').join('');
  const workRequests=canManage?(S?.guest_work_requests||[]):[];
  const workApprovals=workRequests.length?'<h4>'+tr('待审批的隔离干活','Pending Isolated Work Requests')+'</h4>'+workRequests.map(request=>'<div class="connection-device"><div><b>@'+esc(request.user)+' → @'+esc(request.agent)+'</b><p>'+esc(request.task)+'</p></div><button data-guest-work="'+esc(request.id)+'">'+tr('审批','Approve')+'</button><button data-guest-reject="'+esc(request.id)+'">'+tr('拒绝','Reject')+'</button></div>').join(''):'';
  const workspaceAccess=local?'<p><button type="button" id="mRemoteWorkspace">'+(S?.remote_workspace?tr('关闭当前目录的远程干活','Disable Remote Work for This Folder'):tr('开放当前目录给个人设备干活','Allow Personal Devices to Work Here'))+'</button></p>':'';
  const hostAdvanced=(workspaceAccess||devicePermissions)?'<details class="members-host-advanced"><summary>'+tr('主机与设备级设置（全局）','Host & Device Settings (Global)')+'</summary>'+workspaceAccess+devicePermissions+'</details>':'';
  const connectFirst=local&&!memberList.length?'<p><button type="button" class="pri" id="mConnectFirst">'+tr('接入 AI 或成员','Connect an AI or Member')+'</button></p>':'';
  const groupedRows=(joinedList.length?'<div class="members-group-head">'+tr('本会话成员（','In This Session (')+joinedList.length+tr('）',')')+'</div>'+joinedList.map(rowHtml).join(''):'')
    +(unjoinedList.length?'<div class="members-group-head is-muted">'+tr('未加入的联系人（','Available Contacts (')+unjoinedList.length+tr('）',')')+'</div>'+unjoinedList.map(rowHtml).join(''):'');
  showModal('<div id="membersModal">'+(canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="mHeaderBack">'+tr('← 返回','← Back')+'</button><h3>'+tr('会话成员与权限','Members & Permissions')+helpBtn+'</h3><button type="button" id="mHeaderClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>':'<div class="connection-heading"><h3>'+tr('会话成员与权限','Members & Permissions')+helpBtn+'</h3><button type="button" id="mHeaderClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>')+(hint?'<p class="hint">'+hint+'</p>':'')+connectFirst+shareBar+revoked+workApprovals+bulkBar+'<div id="memberRows">'+groupedRows+'</div>'+hostAdvanced+'<div class="btns">'+footer+'</div></div>');
  if(canBack&&document.getElementById('mHeaderBack'))document.getElementById('mHeaderBack').onclick=()=>popModalBack();
  if(document.getElementById('mHeaderClose'))document.getElementById('mHeaderClose').onclick=hideModal;
  document.getElementById('mClose').onclick=()=>canBack?popModalBack():hideModal();
  const connectButton=document.getElementById('mConnectFirst');
  if(connectButton)connectButton.onclick=()=>{
    if(RID!==rid)return;
    if(typeof pushModalBack==='function')pushModalBack(()=>{if(RID===rid)openAgents()});
    startConnectionWizard();
  };
  if(document.getElementById('mShareAgentBtn'))document.getElementById('mShareAgentBtn').onclick=()=>window.anyAgentShares?.openShareWizard?.();
  if(document.getElementById('mShareApprovalsBtn'))document.getElementById('mShareApprovalsBtn').onclick=()=>window.anyAgentShares?.openApprovals?.();
  if(document.getElementById('mFriendsBtn'))document.getElementById('mFriendsBtn').onclick=()=>window.anyAgentShares?.openFriends?.();
  mbox.querySelectorAll('[data-guest-work], [data-guest-reject]').forEach(button=>button.onclick=async()=>{
    const allow=!!button.dataset.guestWork;
    const reference=allow?await uiPrompt(tr('只输入本次允许提供的文本资料，可留空。结果需要另行分享。','Optional reference text to share for this task (leave blank if none). Output must be shared separately.'),{title:tr('批准隔离干活','Approve Isolated Work'),multiline:true}):'';
    if(reference==null)return;
    const [ok,result]=await postWithDeviceApproval('/api/r/'+encodeURIComponent(rid)+'/guest/work/decision',
      {id:button.dataset.guestWork||button.dataset.guestReject,allow,reference});
    if(!ok)return wsAlert(result.error||tr('审批失败','Decision failed'),{title:tr('审批失败','Decision Failed')});
    await loadState();if(RID===rid)openAgents();
  });
  const workspaceButton=document.getElementById('mRemoteWorkspace');
  if(workspaceButton)workspaceButton.onclick=async()=>{
    const allow=!S?.remote_workspace;
    if(allow&&!await wsConfirm(tr('允许已确认的个人设备在此目录派发写文件和运行命令的任务？','Allow verified personal devices to dispatch file-edit and command tasks in this folder?'),{title:tr('开放远程干活','Enable Remote Work')}))return;
    const [ok,result]=await post('/api/r/'+encodeURIComponent(rid)+'/remote/workspace',{allow});
    if(!ok)return wsAlert(result.error||tr('保存失败','Save failed'),{title:tr('保存失败','Save Failed')});
    await loadState();
    if(RID===rid){workspaceButton.textContent=allow?tr('关闭当前目录的远程干活','Disable Remote Work for This Folder'):tr('开放当前目录给个人设备干活','Allow Personal Devices to Work Here');}
  };
  if(!canManage){mbox.querySelectorAll('#memberRows input, #memberRows select').forEach(input=>input.disabled=true);return;}
  mbox.querySelectorAll('[data-contact-policy]').forEach(button=>button.onclick=()=>{if(typeof pushModalBack==='function')pushModalBack(()=>openAgents());openContactPolicy(button.dataset.contactPolicy);});
  const rows=[...mbox.querySelectorAll('[data-member]')];
  const activeRows=()=>rows.filter(r=>r.querySelector('[data-member-check]').checked);
  const setBulkFeedback=msg=>{const el=document.getElementById('mBulkFeedback');if(el)el.textContent=msg||'';};
  const syncBulk=()=>{
    const active=activeRows();
    const mBtn=document.getElementById('mMembersAll');
    if(mBtn){
      const allM=rows.length>0&&active.length===rows.length;
      mBtn.disabled=!rows.length;
      mBtn.classList.toggle('on',allM);
      mBtn.setAttribute('aria-pressed',String(allM));
      mBtn.textContent=allM?tr('✓ 已全选','✓ All Selected'):tr('全选 ','Select All ')+active.length+'/'+rows.length;
    }
    permGroups.forEach(g=>{
      const b=mbox.querySelector('[data-perm-all="'+g.id+'"]');if(!b)return;
      const inputs=active.map(r=>r.querySelector('[data-perm-group="'+g.id+'"]')).filter(Boolean);
      const allOn=inputs.length>0&&inputs.every(input=>input.checked);
      b.disabled=!inputs.length;
      b.classList.toggle('on',allOn);
      b.setAttribute('aria-pressed',String(allOn));
      b.textContent=(allOn?'✓ ':'')+g.label;
    });
  };
  rows.forEach(row=>bindMemberPermissionRow(row,syncBulk));
  const mAllBtn=document.getElementById('mMembersAll');
  if(mAllBtn)mAllBtn.onclick=()=>{
    const allM=rows.length>0&&activeRows().length===rows.length;
    rows.forEach(row=>{row.querySelector('[data-member-check]').checked=!allM;syncMemberPermissionRow(row);});
    syncBulk();
    setBulkFeedback(allM?tr('已取消全选成员','Unselected all members'):tr('已选中全部 ','Selected all ')+rows.length+tr(' 位联系人',' contact(s)'));
  };
  mbox.querySelectorAll('[data-perm-all]').forEach(btn=>{
    btn.onclick=()=>{
      const gid=btn.dataset.permAll,active=activeRows(),inputs=active.map(r=>r.querySelector('[data-perm-group="'+gid+'"]')).filter(Boolean);
      if(!inputs.length)return;
      const allOn=inputs.every(input=>input.checked);
      inputs.forEach(input=>{if(input.checked===allOn){input.checked=!allOn;input.onchange()}});
      syncBulk();
      const skipped=active.length-inputs.length;
      const gLabel=(permGroups.find(g=>g.id===gid)||{}).label||gid;
      setBulkFeedback(tr('已将 ','Set "')+inputs.length+tr(' 位成员的「', '" for ')+gLabel+tr('」', ' to ')+(allOn?tr('关闭','Off'):tr('开启','On'))+(skipped?(tr('（跳过 ',' (skipped ')+skipped+tr(' 位不适用成员）',' ineligible)')):''));
    };
  });
  syncBulk();
  document.getElementById('mSave').onclick=async()=>{
    const body=readMemberPermissions(rows,!!mbox.querySelector('[data-guest-discussion]'));
    if(body.guest_discussion){
      for(const id of body.participants){
        const existing=S?.guest_discussion?.[id];
        const input=rows.find(row=>row.dataset.member===id)?.querySelector('[data-guest-discussion]');
        if(existing&&!input&&agCat?.guest_runners?.[id])body.guest_discussion[id]=true;
      }
    }
    if(local)body.dispatch_devices=[...mbox.querySelectorAll('[data-dispatch-device]:checked')].map(input=>input.dataset.dispatchDevice);
    const [ok,j]=await postWithDeviceApproval('/api/r/'+encodeURIComponent(rid)+'/members',body);
    if(!ok)return await wsAlert(j.error||tr('保存失败','Save failed'),{title:tr('保存失败','Save Failed')});await loadState();if(canBack)popModalBack();else hideModal();
  };
}
function contactPolicyChoices(field,title,options,value){
  const selected=value||[];
  const rows=options.map(a=>'<label><input type="checkbox" value="'+esc(a.id)+'" data-policy-value="'+field+'"'+(selected.includes(a.id)?' checked':'')+'>'+esc(a.label||a.id)+'</label>').join('');
  return '<label><input type="checkbox" data-policy-enabled="'+field+'"'+(value!==undefined?' checked':'')+'>'+title+'</label><div class="perm-grid">'+(rows||'<small>'+tr('本会话暂无可选联系人','No eligible contacts in this session')+'</small>')+'</div>';
}
function openContactPolicy(id){
  const rid=RID,contact=CONTACTS.find(a=>a.id===id);
  if(!rid||!contact||!S?.participants?.includes(id))return;
  const roster=CONTACTS.filter(a=>S.participants.includes(a.id));
  const humans=roster.filter(a=>a.kind==='user'),others=roster.filter(a=>a.kind!=='user'&&a.id!==id);
  const human=contact.kind==='user',policy=(human?S.user_policies?.[id]:S.agent_policies?.[id])||{};
  const checks=human
    ? '<label>'+tr('历史消息','History Access')+'<select id="contactHistory"><option value="since_join">'+tr('从加入时开始','Since joining')+'</option><option value="all_room"'+(policy.history_scope==='all_room'?' selected':'')+'>'+tr('允许看本房可公开的历史','Allow viewing room history')+'</option></select></label>'
      +contactPolicyChoices('call_agents',tr('只允许调用下列 Agent','Only allow mentioning these Agents'),others.filter(a=>agCat?.guest_runners?.[a.id]),policy.call_agents)
    : (agCat?.guest_runners?.[id]?contactPolicyChoices('accept_users',tr('只接受下列外部成员提问','Only accept questions from these external members'),humans,policy.accept_users):'')
      +'<label><input type="checkbox" id="policyHandoff"'+(policy.accept_handoff!==false?' checked':'')+'>'+tr('接收其他 Agent 转派','Accept handoffs from other Agents')+'</label>'
      +contactPolicyChoices('accept_agents',tr('只接收这些 Agent 的转派','Only accept handoffs from these Agents'),others,policy.accept_agents)
      +contactPolicyChoices('handoff_targets',tr('只允许转派给下列 Agent','Only allow handoffs to these Agents'),others,policy.handoff_targets)
      +(!contact.http_protocol?'<h4>'+tr('工作区','Workspace')+'</h4><p class="hint">'+esc(S.members?.[id]?.workdir||S.workdir||'')+'</p><label><input type="checkbox" id="policyWorkspace"'+(policy.workspace?' checked':'')+'>'+tr('为此工作区单独授权','Custom workspace permissions')+'</label><div class="perm-grid">'+[['read',tr('读取','Read')],['write',tr('写入','Write')],['exec',tr('执行命令','Run Commands')]].map(([key,label])=>'<label><input type="checkbox" data-policy-workspace="'+key+'"'+(policy.workspace?.[key]?' checked':'')+'>'+label+'</label>').join('')+'</div>':'');
  const runnerSettings=human?'':'<h4>'+tr('隔离讨论执行端','Isolated Discussion Runner')+'</h4><label>'+tr('本机 Docker 镜像 ID','Local Docker Image ID')+'<input id="guestRunnerImage" value="'+esc(agCat?.guest_runners?.[id]||'')+'" placeholder="sha256:…"></label><div class="btns"><button type="button" id="guestRunnerSave">'+tr('保存执行端','Save Runner')+'</button><button type="button" id="guestRunnerRevoke">'+tr('停止本会话的外部讨论','Disable External Chat Here')+'</button></div>';
  const transferSettings=!human&&contact.cli_available?'<details><summary>'+tr('将 Agent 交接到另一台电脑','Transfer Agent to Another Computer')+'</summary><label>'+tr('目标执行 ID','Target Host ID')+'<input id="agentTransferTarget" placeholder="host_…"></label><button type="button" id="agentTransferStart">'+tr('停用本机实例并生成交接数据','Disable Local & Export Transfer Data')+'</button><label>'+tr('交接数据','Transfer Payload')+'<textarea id="agentTransferData" rows="3" spellcheck="false"></textarea></label><button type="button" id="agentTransferAccept">'+tr('在本机接收','Accept on This Host')+'</button></details>':'';
  const revoke='<button id="contactPolicyRevoke" type="button">'+tr('立即撤权','Revoke Now')+'</button>';
  const goBack=()=>typeof hasModalBack==='function'&&hasModalBack()?popModalBack():openAgents();
  showModal('<div class="connection-heading"><button type="button" class="modal-back" id="contactPolicyTopBack">'+tr('← 返回','← Back')+'</button><h3>'+esc(contact.label||id)+'</h3><button type="button" id="contactPolicyClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'+checks+runnerSettings+transferSettings+'<div class="btns">'+revoke+'<button id="contactPolicyBack">'+tr('返回','Back')+'</button><button class="pri" id="contactPolicySave">'+tr('保存授权','Save Policy')+'</button></div>');
  document.getElementById('contactPolicyClose').onclick=hideModal;
  document.getElementById('contactPolicyTopBack').onclick=goBack;
  document.getElementById('contactPolicyBack').onclick=goBack;
  const startTransfer=document.getElementById('agentTransferStart');
  if(startTransfer)startTransfer.onclick=async()=>{
    const target=document.getElementById('agentTransferTarget').value.trim();
    if(!await wsConfirm(tr('交接后现有会话会停止使用此电脑上的实例。继续？','Transferring will stop using this computer’s instance in active sessions. Continue?'),{title:tr('交接 Agent','Transfer Agent')}))return;
    const [ok,result]=await post('/api/agents/transfer',{id,target});
    if(!ok)return wsAlert(result.error||tr('交接失败','Transfer failed'),{title:tr('交接失败','Transfer Failed')});
    const field=document.getElementById('agentTransferData');
    if(field){field.value=JSON.stringify(result.transfer);field.select();}
  };
  const acceptTransfer=document.getElementById('agentTransferAccept');
  if(acceptTransfer)acceptTransfer.onclick=async()=>{
    let transfer;
    try{transfer=JSON.parse(document.getElementById('agentTransferData').value);}
    catch(error){return wsAlert(tr('请粘贴来源电脑生成的交接数据。','Paste the transfer JSON exported from the source computer.'),{title:tr('交接数据无效','Invalid Transfer Payload')});}
    if(!await wsConfirm(tr('确认接收来源电脑上的 Agent 身份？','Accept the Agent identity from the source computer?'),{title:tr('接收 Agent','Accept Agent')}))return;
    const [ok,result]=await post('/api/agents/accept-transfer',{id,transfer});
    if(!ok)return wsAlert(result.error||tr('接收失败','Accept failed'),{title:tr('接收失败','Accept Failed')});
    await loadState();await goBack();
  };
  const saveRunner=document.getElementById('guestRunnerSave');
  if(saveRunner)saveRunner.onclick=async()=>{
    const image=document.getElementById('guestRunnerImage').value.trim();
    const [ok,result]=await post('/api/agents/guest-runner',{id,image});
    if(!ok)return wsAlert(result.error||tr('保存失败','Save failed'),{title:tr('保存失败','Save Failed')});
    await refreshContacts();await loadState();openContactPolicy(id);
  };
  const revokeRunner=document.getElementById('guestRunnerRevoke');
  if(revokeRunner)revokeRunner.onclick=async()=>{
    const [ok,result]=await post('/api/r/'+encodeURIComponent(rid)+'/guest/discussion/revoke',{id});
    if(!ok)return wsAlert(result.error||tr('撤权失败','Revoke failed'),{title:tr('撤权失败','Revoke Failed')});
    await loadState();await goBack();
  };
  const revokeButton=document.getElementById('contactPolicyRevoke');
  if(revokeButton)revokeButton.onclick=async()=>{
    const prompt=human?tr('撤销此用户在本会话的权限？','Revoke this user’s permissions in this session?'):tr('撤销此 Agent 在本会话的权限，并停止它正在执行的任务？','Revoke this Agent’s permissions in this session and stop its active tasks?');
    if(rid!==RID||!await wsConfirm(prompt,{title:tr('撤销权限','Revoke Access'),confirmText:tr('立即撤权','Revoke'),danger:true}))return;
    const [ok,j]=await post('/api/r/'+encodeURIComponent(rid)+'/contact/revoke',{contact:id});
    if(!ok)return await wsAlert(j.error||tr('撤权失败','Revoke failed'),{title:tr('撤权失败','Revoke Failed')});
    if(rid===RID){await loadState();await goBack();}
  };
  document.getElementById('contactPolicySave').onclick=async()=>{
    if(rid!==RID)return;
    const next={};
    for(const field of ['call_agents','accept_users','accept_agents','handoff_targets']){
      if(mbox.querySelector('[data-policy-enabled="'+field+'"]')?.checked){
        next[field]=[...mbox.querySelectorAll('[data-policy-value="'+field+'"]:checked')].map(input=>input.value);
      }
    }
    if(human){next.history_scope=document.getElementById('contactHistory').value;}
    else{
      next.accept_handoff=document.getElementById('policyHandoff').checked;
      if(document.getElementById('policyWorkspace')?.checked){
        next.workspace=Object.fromEntries([...mbox.querySelectorAll('[data-policy-workspace]')].map(input=>[input.dataset.policyWorkspace,input.checked]));
      }
    }
    const [ok,j]=await post('/api/r/'+encodeURIComponent(rid)+'/contact/policies',{contact:id,policy:next});
    if(!ok)return await wsAlert(j.error||tr('保存授权失败','Failed to save policy'),{title:tr('保存授权失败','Save Failed')});
    if(rid===RID){await loadState();await goBack();}
  };
}
function openAddContactMenu(anchor){
  const menu=document.getElementById('cmenu');
  if(!menu){startConnectionWizard();return}
  menu.innerHTML='';
  const addBtn=(label,fn)=>{
    const b=document.createElement('button');
    b.type='button';b.setAttribute('role','menuitem');b.textContent=label;
    b.onclick=()=>{closeSidebarMenu();fn()};
    menu.appendChild(b);
  };
  addBtn(tr('添加真人好友','Add Friend (Human)'),()=>{
    if(window.anyAgentShares?.openFriends)window.anyAgentShares.openFriends();
    else startConnectionWizard('','person');
  });
  addBtn(tr('接入本机 / 远程 AI','Connect Local or Remote AI'),()=>startConnectionWizard('','ai'));
  addBtn(tr('外部 AI 接入与探针验证','External AI Wizard & Probe'),()=>{
    if(window.anyContactsWizard?.open)window.anyContactsWizard.open();
    else startConnectionWizard('','ai');
  });
  const sep=document.createElement('div');sep.className='cm-sep';menu.appendChild(sep);
  addBtn(tr('查看好友与共享申请','View Requests & Shares'),()=>{
    if(window.anyAgentShares?.openFriends)window.anyAgentShares.openFriends();
    else if(window.anyAgentShares?.openApprovals)window.anyAgentShares.openApprovals();
    else startConnectionWizard();
  });
  const rect=anchor.getBoundingClientRect();
  menu.classList.add('on');
  placeSidebarMenu(menu,rect.left,rect.bottom+4);
}
function openContactMoreMenu(contact,anchor){
  const menu=document.getElementById('cmenu');
  if(!menu||!contact)return;
  menu.innerHTML='';
  const addBtn=(label,fn,cls='')=>{
    const b=document.createElement('button');
    b.type='button';b.setAttribute('role','menuitem');b.textContent=label;
    if(cls)b.className=cls;
    b.onclick=()=>{closeSidebarMenu();void fn()};
    menu.appendChild(b);
  };
  addBtn(tr('查看详情与连接','Details & Connection'),()=>openConnection(contact.id));
  if(contact.driver==='external'&&contact.kind!=='user'){
    addBtn(tr('测试连接（环回探针）','Test Connection (Probe)'),()=>{
      if(window.anyContactsWizard?.open)window.anyContactsWizard.open(contact.id);
      else openConnection(contact.id);
    });
  }
  if(RID&&!window.anyWorkspaceDir?.isRemoteActive?.()&&S&&!(S.participants||[]).includes(contact.id)){
    addBtn(tr('邀请加入当前会话','Invite to Current Session'),()=>openAgents());
  }
  const sep=document.createElement('div');sep.className='cm-sep';menu.appendChild(sep);
  addBtn(tr('删除 / 撤销接入','Remove / Revoke'),async()=>{
    if(!await wsConfirm(tr('确定移除联系人「','Remove contact "')+(contact.label||contact.id)+tr('」吗？将从所有会话移除并撤销其接入凭证，历史聊天记录会保留。','"? It will be removed from all sessions and its access credentials revoked, while chat history is kept.'),{title:tr('移除联系人','Remove Contact'),confirmText:tr('确认移除','Remove'),danger:true}))return;
    const [ok,j]=await post('/api/agents/remove',{id:contact.id});
    if(!ok)return await wsAlert(j.error||tr('删除失败','Remove failed'),{title:tr('移除失败','Remove Failed')});
    await refreshContacts();if(RID)await loadState();
  },'danger');
  const rect=anchor.getBoundingClientRect();
  menu.classList.add('on');
  placeSidebarMenu(menu,rect.right,rect.bottom+4);
}
document.getElementById('contactsAdd').onclick=e=>openAddContactMenu(e.currentTarget);
if(document.getElementById('agentSettingsBtn'))document.getElementById('agentSettingsBtn').onclick=()=>openAgentManager();
document.getElementById('contactList').onclick=e=>{
  const more=e.target.closest('[data-contact-more]');
  if(more){
    e.stopPropagation();
    const contact=CONTACTS.find(a=>a.id===more.dataset.contactMore);
    if(contact)openContactMoreMenu(contact,more);
    return;
  }
  const b=e.target.closest('[data-contact-open]');
  if(b)openConnection(b.dataset.contactOpen);
};
document.getElementById('projectAdd').onclick=()=>openProject();
const NAV_COLLAPSE_KEY='any_nav_collapsed';
const LEGACY_NAV_COLLAPSE_KEY='cojam_nav_collapsed';
const desktopNavMedia=typeof matchMedia==='function'?matchMedia('(min-width:850px)'):null;
const isDesktopNav=()=>typeof matchMedia==='function'?Boolean(matchMedia('(min-width:850px)').matches):true;
function setNavCollapsed(collapsed){
  const on=!!collapsed;
  document.body.classList.toggle('nav-collapsed',on);
  try{localStorage.setItem(NAV_COLLAPSE_KEY,on?'1':'0')}catch(e){}
  const t=document.getElementById('navToggle'),c=document.getElementById('navClose'),r=document.getElementById('rooms');
  if(t)t.setAttribute('aria-expanded',String(!on));
  if(c)c.setAttribute('aria-expanded',String(!on));
  if(r&&'inert' in r)r.inert=isDesktopNav()&&on;
}
// Section 11.4: clean responsive transitions across 850px without leaving #rooms inert or nav-open stuck.
desktopNavMedia?.addEventListener?.('change',()=>{
  const r=document.getElementById('rooms');
  if(isDesktopNav()){
    document.body.classList.remove('nav-open');
    if(r&&'inert' in r)r.inert=document.body.classList.contains('nav-collapsed');
  }else{
    if(r&&'inert' in r)r.inert=false;
  }
});
try{if((localStorage.getItem(NAV_COLLAPSE_KEY)||localStorage.getItem(LEGACY_NAV_COLLAPSE_KEY))==='1')setNavCollapsed(true)}catch(e){}
document.getElementById('navToggle').onclick=()=>isDesktopNav()?setNavCollapsed(false):document.body.classList.toggle('nav-open');
document.getElementById('navClose').onclick=()=>isDesktopNav()?setNavCollapsed(true):document.body.classList.remove('nav-open');
document.getElementById('navShade').onclick=()=>document.body.classList.remove('nav-open');
document.getElementById('roomList').addEventListener('click',e=>{const add=e.target.closest('[data-project-new]'),edit=e.target.closest('[data-project-edit]'),toggle=e.target.closest('[data-project-toggle]');if(add)openNew(false,add.dataset.projectNew);if(edit){const project=PROJECTS.find(p=>p.id===edit.dataset.projectEdit);if(project)openProject(project)}if(toggle){const id=toggle.dataset.projectToggle;collapsedProjects.has(id)?collapsedProjects.delete(id):collapsedProjects.add(id);if(typeof saveCollapsedProjects==='function')saveCollapsedProjects();drawRooms()}if(e.target.closest('a[data-id]'))document.body.classList.remove('nav-open')});

function bindRoomDrag(list){
  let source=null,highlight=null;
  function mark(project){
    if(highlight===project)return;
    if(highlight)highlight.classList.remove('project-drop-target');
    highlight=project;
    if(highlight)highlight.classList.add('project-drop-target');
  }
  function destination(event){
    const project=event.target.closest('[data-project-drop]');
    return source&&project&&project!==source.project?project:null;
  }
  function endDrag(){
    if(!source)return;
    mark(null);
    source.link.classList.remove('room-drag-source');
    source=null;
    delete list.dataset.dragging;
    drawRooms();
  }
  list.addEventListener('dragstart',event=>{
    const link=event.target.closest('a[data-id][draggable="true"]');
    if(!link)return;
    source={link,project:link.closest('[data-project-drop]')};
    event.dataTransfer.setData('application/x-any-room',link.dataset.id);
    event.dataTransfer.effectAllowed='move';
    list.dataset.dragging='true';
    link.classList.add('room-drag-source');
  });
  list.addEventListener('dragover',event=>{
    const project=destination(event);
    mark(project);
    if(!project)return;
    event.preventDefault();
    event.dataTransfer.dropEffect='move';
  });
  list.addEventListener('dragleave',event=>{
    if(highlight&&!highlight.contains(event.relatedTarget))mark(null);
  });
  list.addEventListener('dragend',endDrag);
  list.addEventListener('drop',async event=>{
    const target=destination(event);
    if(!target)return;
    event.preventDefault();
    const id=source.link.dataset.id,project=target.dataset.projectDrop;
    endDrag();
    const [ok,result]=await post('/api/rooms/move',{id,project});
    if(!ok)return await wsAlert(result.error||tr('移动失败','Failed to move session'),{title:tr('移动失败','Move Failed')});
    collapsedProjects.delete(project);if(typeof saveCollapsedProjects==='function')saveCollapsedProjects();
    if(typeof RID!=='undefined'&&RID===id&&typeof S!=='undefined'&&S)S.project=project;
    await pollRooms();
  });
}
bindRoomDrag(document.getElementById('roomList'));

const navSearch=document.getElementById('navSearch');
const navSessionsButton=document.getElementById('navSessionsButton'),navContactsButton=document.getElementById('navContactsButton');
function syncNavSearchPlaceholder(contactsOpen){
  if(!navSearch)return;
  navSearch.placeholder=contactsOpen?tr('搜索联系人或成员','Search contacts or members'):tr('搜索项目、会话或设备','Search projects, sessions, or devices');
  navSearch.setAttribute('aria-label',navSearch.placeholder);
}
function showContactsNav(show){
  document.getElementById('navSessions').hidden=show;
  document.getElementById('contactsSection').hidden=!show;
  navSessionsButton.setAttribute('aria-pressed',String(!show));
  navContactsButton.setAttribute('aria-pressed',String(show));
  syncNavSearchPlaceholder(show);
  if(show){if(typeof contactListMarkup!=='undefined')contactListMarkup='';if(typeof drawContacts==='function')drawContacts();}
  else{if(typeof drawRooms==='function')drawRooms();if(typeof window!=='undefined')window.anyWorkspaceDir?.renderDirectory?.();}
}
navSessionsButton.onclick=()=>showContactsNav(false);
navContactsButton.onclick=()=>showContactsNav(true);
const handleNavSearch=()=>{
  const contactsOpen=!document.getElementById('contactsSection')?.hidden;
  if(contactsOpen){if(typeof contactListMarkup!=='undefined')contactListMarkup='';if(typeof drawContacts==='function')drawContacts();}
  else{if(typeof drawRooms==='function')drawRooms();if(typeof window!=='undefined')window.anyWorkspaceDir?.renderDirectory?.();}
};
navSearch.addEventListener('input',handleNavSearch);
navSearch.addEventListener('keydown',e=>{if(e.key==='Escape'){navSearch.value='';handleNavSearch();navSearch.blur()}});
(function wireRoomFilterControls(){
  const btn=document.getElementById('roomFilterBtn');
  const panel=document.getElementById('roomFilterPanel');
  const bar=document.getElementById('roomFilterBar');
  const resetAll=()=>{
    roomFilters={...DEFAULT_ROOM_FILTERS};
    if(navSearch&&navSearch.value)navSearch.value='';
    saveRoomFilters();
    drawRooms();
    window.anyWorkspaceDir?.renderDirectory?.();
  };
  if(btn){
    btn.addEventListener('click',()=>{
      roomFilterPanelOpen=!roomFilterPanelOpen;
      drawRooms();
    });
  }
  if(panel){
    panel.addEventListener('click',e=>{
      const scopeBtn=e.target.closest('[data-rf-scope]');
      if(scopeBtn){
        roomFilters.scope=scopeBtn.dataset.rfScope;
        if(roomFilters.scope==='standalone')roomFilters.project='';
        saveRoomFilters();drawRooms();return;
      }
      const statusBtn=e.target.closest('[data-rf-status]');
      if(statusBtn){
        roomFilters.status=statusBtn.dataset.rfStatus;
        saveRoomFilters();drawRooms();return;
      }
      if(e.target.closest('[data-rf-reset]'))resetAll();
    });
    panel.addEventListener('change',e=>{
      if(e.target.id==='rfProject'){roomFilters.project=e.target.value;saveRoomFilters();drawRooms();}
      else if(e.target.id==='rfAgent'){roomFilters.agent=e.target.value;saveRoomFilters();drawRooms();}
      else if(e.target.id==='rfSort'){roomFilters.sort=e.target.value;saveRoomFilters();drawRooms();}
    });
  }
  if(bar){
    bar.addEventListener('click',e=>{
      const clearBtn=e.target.closest('[data-rf-clear]');
      if(clearBtn){
        const key=clearBtn.dataset.rfClear;
        roomFilters[key]=DEFAULT_ROOM_FILTERS[key];
        saveRoomFilters();drawRooms();return;
      }
      if(e.target.closest('[data-rf-reset]'))resetAll();
    });
  }
  if(typeof roomList!=='undefined'&&roomList){
    roomList.addEventListener('click',e=>{
      if(e.target.closest('[data-rf-reset]')){e.preventDefault();resetAll();}
    });
  }
})();
document.addEventListener('keydown',e=>{
  if(!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey)return;
  if(document.getElementById('modal').classList.contains('show'))return;
  const key=e.key.toLowerCase();
  if(key==='k'){
    e.preventDefault();
    if(typeof openCommandPalette==='function'&&typeof showModal==='function'){openCommandPalette();return;}
    if(isDesktopNav())setNavCollapsed(false);else document.body.classList.add('nav-open');
    navSearch.focus();navSearch.select();
  }else if(key==='b'){
    e.preventDefault();
    if(isDesktopNav())setNavCollapsed(!document.body.classList.contains('nav-collapsed'));
    else document.body.classList.toggle('nav-open');
  }else if(key==='\\'){
    e.preventDefault();
    document.getElementById('sideToggleBtn')?.click();
  }else if(key==='n'){
    e.preventDefault();
    if(typeof openNew==='function')openNew();
  }else if(key===','){
    e.preventDefault();
    document.getElementById('openSettingsBtn')?.click();
  }else if(key==='f'){
    e.preventDefault();
    if(typeof openRoomSearch==='function')openRoomSearch();
    else if(typeof openToc==='function')openToc();
  }
});
const isMacNav=/Mac|iPhone|iPad/.test(navigator.platform||'');
const navSearchKbd=typeof document.querySelector==='function'?document.querySelector('.nav-search kbd'):null;
if(navSearchKbd)navSearchKbd.textContent=isMacNav?'⌘ K':'Ctrl K';
const navCloseBtn=document.getElementById('navClose'),navToggleBtn=document.getElementById('navToggle');
function syncNavButtonTitles(){
  const _tr=typeof tr==='function'?tr:(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  if(navCloseBtn)navCloseBtn.title=_tr('收起侧栏','Collapse sidebar')+' ('+(isMacNav?'⌘B':'Ctrl+B')+')';
  if(navToggleBtn)navToggleBtn.title=_tr('展开侧栏','Expand sidebar')+' ('+(isMacNav?'⌘B':'Ctrl+B')+')';
}
syncNavButtonTitles();
if(typeof window!=='undefined'&&typeof window.addEventListener==='function'){
  window.addEventListener('any:lang-changed',()=>{syncNavButtonTitles();syncNavSearchPlaceholder(!document.getElementById('contactsSection')?.hidden);contactListMarkup='';drawContacts();drawRooms();});
}

function placeSidebarMenu(menu,x,y){
  if(typeof placeMessageTools==='function')return placeMessageTools(menu,x,y);
  const w=menu.offsetWidth||160,h=menu.offsetHeight||120;
  menu.style.left=Math.max(8,Math.min(x,(typeof innerWidth==='number'?innerWidth:800)-w-8))+'px';
  menu.style.top=Math.max(8,Math.min(y,(typeof innerHeight==='number'?innerHeight:600)-h-8))+'px';
}
function closeSidebarMenu(){
  if(typeof hideMenu==='function')return hideMenu();
  const menu=document.getElementById('cmenu');
  if(menu)menu.classList.remove('on');
}
async function moveRoomToProject(roomId,targetProjectId){
  const room=ROOMS.find(m=>m.id===roomId);
  const currentProject=room?(room.project||legacyProject(room.workdir)):'';
  if(!targetProjectId||targetProjectId===currentProject)return false;
  const [ok,result]=await post('/api/rooms/move',{id:roomId,project:targetProjectId});
  if(!ok){await wsAlert((result&&result.error)||tr('移动失败','Failed to move session'),{title:tr('移动失败','Move Failed')});return false}
  collapsedProjects.delete(targetProjectId);if(typeof saveCollapsedProjects==='function')saveCollapsedProjects();
  if(typeof RID!=='undefined'&&RID===roomId&&typeof S!=='undefined'&&S)S.project=targetProjectId;
  await pollRooms();
  return true;
}
function bindRoomContextMenu(list){
  if(!list)return;
  list.addEventListener('contextmenu',e=>{
    const link=e.target.closest('a[data-id]');
    const menu=document.getElementById('cmenu');
    if(!link||!menu)return;
    const room=ROOMS.find(m=>m.id===link.dataset.id);
    if(!room)return;
    e.preventDefault();
    menu.innerHTML='';
    const addBtn=(label,fn,disabled=false,cls='')=>{
      const b=document.createElement('button');
      b.type='button';b.setAttribute('role','menuitem');b.textContent=label;b.disabled=disabled;
      if(cls)b.className=cls;
      b.onclick=()=>{closeSidebarMenu();return fn()};
      menu.appendChild(b);
    };
    const curPid=room.project||(room.standalone?'':legacyProject(room.workdir));
    const others=PROJECTS.filter(p=>p.id!==curPid);
    if(others.length){
      const lbl=document.createElement('div');
      lbl.className='cm-label';lbl.textContent=tr('移动到项目','Move to Project');
      menu.appendChild(lbl);
      others.forEach(p=>addBtn('↳ '+p.name,()=>moveRoomToProject(room.id,p.id)));
      const sep=document.createElement('div');sep.className='cm-sep';menu.appendChild(sep);
    }
    if(typeof openRename==='function')addBtn(tr('改名','Rename'),()=>openRename(room.id,room.title));
    const readPins=()=>{try{const arr=JSON.parse((typeof localStorage!=='undefined'?localStorage.getItem('any_pinned_rooms'):'[]')||'[]');return new Set(Array.isArray(arr)?arr:[])}catch(e){return new Set()}};
    addBtn(readPins().has(room.id)?tr('取消置顶','Unpin'):tr('置顶会话','Pin Session'),()=>{
      const set=readPins();if(set.has(room.id))set.delete(room.id);else set.add(room.id);
      try{localStorage.setItem('any_pinned_rooms',JSON.stringify([...set]))}catch(e){}
      if(typeof drawRooms==='function')drawRooms();
    });
    addBtn(room.archived?tr('取消归档','Unarchive'):tr('归档','Archive'),async()=>{
      const [ok,res]=await post('/api/rooms/archive',{id:room.id,on:!room.archived});
      if(!ok)return await wsAlert((res&&res.error)||tr('失败','Action failed'),{title:tr('操作失败','Action Failed')});
      if(typeof RID!=='undefined'&&room.id===RID&&typeof loadState==='function')await loadState();
      await pollRooms();
    });
    const busy=!!((room.running&&room.running.length)||room.queued);
    const delSep=document.createElement('div');delSep.className='cm-sep';menu.appendChild(delSep);
    addBtn(tr('删除','Delete'),async()=>{
      if(!await wsConfirm(tr('删除「','Delete "')+room.title+tr('」？（若无成员在终端运行，将同步清理 Agent 端对应会话）','"? (Linked agent sessions will also be cleaned up if none are active in terminal.)'),{title:tr('删除会话','Delete Session'),confirmText:tr('删除','Delete'),danger:true}))return;
      const [ok,res]=await post('/api/rooms/delete',{id:room.id});
      if(!ok)return await wsAlert((res&&res.error)||tr('失败','Delete failed'),{title:tr('删除失败','Delete Failed')});
      if(typeof RID!=='undefined'&&room.id===RID){
        roomViewGeneration++;RID=null;resetRoomView();
        const params=new URLSearchParams(location.search);params.delete('r');
        history.replaceState({},'',location.pathname+(params.size?'?'+params.toString():''));
        await pickRoom();
      }else{await pollRooms()}
    },busy,'danger');
    menu.classList.add('on');
    placeSidebarMenu(menu,e.clientX,e.clientY);
  });
}
bindRoomContextMenu(document.getElementById('roomList'));

function openCommandPalette(){
  if(typeof showModal!=='function')return;
  const projMap=new Map((PROJECTS||[]).map(p=>[p.id,p.name]));
  const actions=[
    {id:'act:new',label:tr('新建会话','New Session'),hint:'Ctrl+N',run:()=>{hideModal();openNew()}},
    {id:'act:mode',label:tr('切换讨论 / 干活模式','Toggle Discuss / Work Mode'),hint:'/mode',run:()=>{hideModal();if(typeof toggleMode==='function')toggleMode()}},
    {id:'act:search',label:tr('会话内全文搜索','Find in Current Session'),hint:'Ctrl+F',run:()=>{hideModal();if(typeof openRoomSearch==='function')openRoomSearch()}},
    {id:'act:export',label:tr('导出当前会话为 Markdown','Export Session as Markdown'),hint:'.md',run:()=>{hideModal();if(typeof exportRoomMarkdown==='function')exportRoomMarkdown()}},
    {id:'act:side',label:tr('展开 / 收起右侧详情栏','Toggle Right Inspector'),hint:'Ctrl+\\',run:()=>{hideModal();document.getElementById('sideToggleBtn')?.click()}},
    {id:'act:nav',label:tr('展开 / 收起左侧栏','Toggle Left Sidebar'),hint:'Ctrl+B',run:()=>{hideModal();if(isDesktopNav())setNavCollapsed(!document.body.classList.contains('nav-collapsed'));else document.body.classList.toggle('nav-open')}},
    {id:'act:settings',label:tr('打开设置','Open Settings'),hint:'Ctrl+,',run:()=>{hideModal();document.getElementById('openSettingsBtn')?.click()}},
  ];
  const projectItems=(PROJECTS||[]).map(p=>({
    id:'proj:'+p.id,
    label:tr('项目 · ','Project · ')+p.name,
    hint:tr('本机','Local'),
    run:()=>{hideModal();showContactsNav(false);collapsedProjects.delete(p.id);if(typeof saveCollapsedProjects==='function')saveCollapsedProjects();drawRooms();openNew(false,p.id)},
  }));
  const roomItems=(ROOMS||[]).filter(r=>!r.archived).map(r=>{
    const pName=projMap.get(r.project)||(r.standalone?tr('独立会话','Standalone'):'');
    const isCur=!window.anyWorkspaceDir?.isRemoteActive?.()&&r.id===RID;
    return {
      id:'local-room:'+r.id,
      label:r.title+(pName?' · '+pName:''),
      hint:isCur?tr('本机 · 当前','Local · Current'):tr('本机','Local'),
      run:()=>{hideModal();if(typeof switchRoom==='function')switchRoom(r.id)},
    };
  });
  const remoteSearch=window.anyWorkspaceDir?.getSearchItems?.()||{items:[],offlineCount:0};
  const contactItems=(CONTACTS||[]).filter(c=>c.enabled).map(c=>({
    id:'contact:'+c.id,
    label:tr('联系人 · ','Contact · ')+(c.label||c.id)+' (@'+c.id+')',
    hint:c.kind==='user'?tr('真人','Human'):(c.driver==='external'?tr('远程 AI','Remote AI'):tr('本机 AI','Local AI')),
    run:()=>{hideModal();openConnection(c.id)},
  }));
  const all=[...roomItems,...remoteSearch.items,...projectItems,...contactItems,...actions];
  const offlineNote=remoteSearch.offlineCount>0?'<p class="hint" style="margin:6px 2px 0;font-size:11.5px">'+esc(tr('注：'+remoteSearch.offlineCount+' 台离线或未授权设备的会话不在搜索范围内。','Note: sessions on '+remoteSearch.offlineCount+' offline or unauthorized device(s) are excluded.'))+'</p>':'';
  showModal('<div class="cmd-palette"><input id="cmdPalInput" type="search" placeholder="'+esc(tr('搜索项目、会话、设备、联系人或命令…','Search projects, sessions, devices, contacts, or commands…'))+'" aria-label="'+esc(tr('全局搜索','Global search'))+'"><div id="cmdPalList" class="cmd-pal-list" role="listbox"></div>'+offlineNote+'</div>');
  const inp=document.getElementById('cmdPalInput'),list=document.getElementById('cmdPalList');
  let filtered=all,active=0;
  const paint=()=>{
    list.innerHTML=filtered.slice(0,22).map((it,i)=>'<button type="button" class="cmd-pal-item'+(i===active?' active':'')+'" data-pal-idx="'+i+'"><span>'+esc(it.label)+'</span><kbd>'+esc(it.hint)+'</kbd></button>').join('')||'<p class="hint">'+tr('没有匹配的项目、会话、设备或联系人。','No matching projects, sessions, devices, or contacts.')+'</p>';
  };
  list.onclick=e=>{const b=e.target.closest('[data-pal-idx]');if(b&&filtered[+b.dataset.palIdx])filtered[+b.dataset.palIdx].run()};
  inp.oninput=()=>{
    const q=inp.value.trim().toLowerCase();
    filtered=q?all.filter(it=>it.label.toLowerCase().includes(q)||it.hint.toLowerCase().includes(q)):all;
    active=0;paint();
  };
  inp.onkeydown=e=>{
    if(e.key==='ArrowDown'){e.preventDefault();if(filtered.length){active=(active+1)%Math.min(22,filtered.length);paint()}}
    else if(e.key==='ArrowUp'){e.preventDefault();if(filtered.length){active=(active-1+Math.min(22,filtered.length))%Math.min(22,filtered.length);paint()}}
    else if(e.key==='Enter'){e.preventDefault();if(filtered[active])filtered[active].run()}
  };
  paint();inp.focus();
}

const NAV_WIDTH_KEY='any_nav_width';
function applyNavWidth(px){
  const root=document.documentElement;
  if(!root||!root.style)return;
  if(px==null){root.style.removeProperty('--nav-w');return}
  const w=Math.round(Math.min(420,Math.max(220,px)));
  root.style.setProperty('--nav-w',w+'px');
  return w;
}
function initSidebarResize(){
  try{
    const saved=Number(localStorage.getItem(NAV_WIDTH_KEY));
    if(saved>=220&&saved<=420)applyNavWidth(saved);
  }catch(e){}
  const resizer=document.getElementById('navResizer'),nav=document.getElementById('rooms');
  if(!resizer||!nav)return;
  let drag=null;
  resizer.addEventListener('pointerdown',e=>{
    if(!isDesktopNav()||document.body.classList.contains('nav-collapsed')||e.button!==0)return;
    e.preventDefault();
    const rect=nav.getBoundingClientRect();
    drag={startX:e.clientX,startW:rect&&rect.width?rect.width:276,width:rect&&rect.width?rect.width:276};
    document.body.classList.add('nav-resizing');
    if(resizer.setPointerCapture)try{resizer.setPointerCapture(e.pointerId)}catch(err){}
  });
  const onMove=e=>{
    if(!drag)return;
    drag.width=applyNavWidth(drag.startW+(e.clientX-drag.startX));
  };
  const onEnd=()=>{
    if(!drag)return;
    const w=drag.width;drag=null;
    document.body.classList.remove('nav-resizing');
    try{localStorage.setItem(NAV_WIDTH_KEY,String(w))}catch(e){}
  };
  if(typeof addEventListener==='function'){
    addEventListener('pointermove',onMove);
    addEventListener('pointerup',onEnd);
    addEventListener('pointercancel',onEnd);
  }
  resizer.addEventListener('dblclick',()=>{
    applyNavWidth(null);
    try{localStorage.removeItem(NAV_WIDTH_KEY)}catch(e){}
  });
}
initSidebarResize();

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    postWithDeviceApproval, uiIcon, PERM_LABELS, permLabel, PERM_GROUPS, getPermGroups, HUMAN_ROOM_PERM_GROUPS, getHumanRoomPermGroups, groupPermValue, expandGroupedPerms, refreshContacts, pollContacts, loadContactPanel, isLegacyDirectContact, contactStatusLabel, contactChannelLabel, drawRoomIdentity, applyRoomFilters, drawRooms, pollRooms, attachWorkspaceFolderPicker, openProject, openNew, openAgents, showContactsNav
  });
  Object.defineProperties(window, {
    PROJECTS: { configurable: true, get: () => PROJECTS, set: value => { PROJECTS = value; } },
    CONTACTS: { configurable: true, get: () => CONTACTS, set: value => { CONTACTS = value; } },
  });
}
