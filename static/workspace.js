// Desktop bridge abstraction shared across browser, pywebview and Tauri 2 shells.
const wsAlert=(m,o)=>typeof uiAlert==='function'?uiAlert(m,o):(alert(m),Promise.resolve());
const wsConfirm=(m,o)=>typeof uiConfirm==='function'?uiConfirm(m,o):Promise.resolve(confirm(m));
async function postWithDeviceApproval(path,body){
  const result=await post(path,body);
  if(!result[1]?.approval_required||typeof uiPrompt!=='function')return result;
  const approval=await uiPrompt('输入在主机设备设置中生成的审批密钥。',{title:'确认隔离干活权限',inputType:'password'});
  if(!approval)return [false,{error:'未提交审批密钥'}];
  return post(path,{...body,approval_key:approval.trim()});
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
    throw Error('桌面文件夹选择器不可用');
  };
  const chooseAgentFile=async()=>{
    const inv=tauriInvoke();
    if(inv)return await inv('any_choose_agent_file');
    const api=pyApi();
    if(api&&typeof api.choose_agent_file==='function')return await api.choose_agent_file();
    throw Error('桌面文件选择器不可用');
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
const PERM_GROUPS=[
  {id:'chat',label:'参与对话',hint:'读消息、发言、@成员',keys:['read','post','trigger'],defaults:true},
  {id:'collab',label:'看板',hint:'改看板',keys:['board'],defaults:false},
  {id:'files',label:'分享本机文件',hint:'把图片等本机文件作为附件发到会话',keys:['files'],defaults:true},
  {id:'work',label:'允许干活',hint:'改文件与跑命令（需干活模式）',keys:['work'],defaults:false},
];
const HUMAN_ROOM_PERM_GROUPS=[
  {id:'read',label:'读消息',hint:'查看本人有权看到的会话消息',keys:['read'],defaults:true},
  {id:'post',label:'发言',hint:'在会话中发消息',keys:['post'],defaults:true},
  {id:'trigger',label:'调用开放的 Agent',hint:'点名提问，限独立只读讨论',keys:['trigger'],defaults:false},
];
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
  if(!r.ok)throw Error('读取联系人失败');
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
  showModal('<h3>'+esc(title)+'</h3><p role="status" id="contactPanelStatus">正在读取…</p><div class="btns"><button type="button" id="contactPanelCancel">取消</button></div>');
  const status=document.getElementById('contactPanelStatus');
  const current=()=>status.isConnected&&modal.classList.contains('show');
  document.getElementById('contactPanelCancel').onclick=()=>hasModalBack()?popModalBack():hideModal();
  try{await ready;return current()}
  catch(error){
    if(current()){
      status.textContent=error.message;
      const button=document.getElementById('contactPanelCancel');
      const retryButton=document.createElement('button');
      retryButton.type='button';retryButton.textContent='重试';retryButton.onclick=retry;
      button.before(retryButton);
    }
    return false;
  }
}
function isLegacyDirectContact(a){return !!(a&&a.http_protocol==='openai_chat')}
function contactStatusLabel(a){const c=(agCat.connections||{})[a.id]||{},m=(agCat.members||{})[a.id]||{};if(a&&a.http_protocol==='openai_chat')return 'API Key 直连已停用';if(m.standby)return 'MCP 待命中';if(m.automatic)return '自动响应已连接';if(a.kind==='user'&&c.state==='waiting')return '邀请已生成，从未连接';return c.label||'未验证'}
function contactChannelLabel(a){
  const c=(agCat.connections||{})[a.id]||{},m=(agCat.members||{})[a.id]||{};
  if(a&&a.http_protocol==='openai_chat')return '旧版 API 直连（不可用）';
  if(a.kind==='user')return '网页接入'+(c.client?' · '+c.client:'');
  if(m.standby)return 'MCP 待命'+((m.device)?' · '+m.device:'');   // Claude/Codex 桌面端也能待命，不只 external
  if(a.driver==='external')return (m.automatic?'自动响应端':'外部接入')+((m.device||c.client)?' · '+(m.device||c.client):'');
  if(a.driver==='acp')return 'ACP 直连';
  if(a.driver==='bridge')return '桥接 Harness';
  return a.driver==='http'?'HTTP 服务':'本机程序';
}
let contactListMarkup='';
function isConnectedContact(a){
  if(!a)return false;
  if(a.kind==='user'||!a.builtin)return true;
  const c=(agCat.connections||{})[a.id]||{},m=(agCat.members||{})[a.id]||{};
  return Boolean(m.standby||m.automatic||c.state==='ready'||c.state==='verified'||c.verified);
}
function contactRowMarkup(a,detectedOnly){
  const kindText=a.kind==='user'?'成员':(a.driver==='external'?'会外接入':'AI 助手');
  const statusText=detectedOnly?'本机检出 · 待首次对话':(a.enabled?contactStatusLabel(a):'未找到程序');
  return '<li class="contact-row'+(detectedOnly?' is-detected':'')+'"><button data-contact-open="'+esc(a.id)+'"><span class="avatar" style="--c:'+(a.kind==='user'?'var(--accent)':esc(a.color))+'">'+esc(a.letter)+'</span><span>'+esc(a.label)+'<small>@'+esc(a.id)+' · '+esc(kindText)+'</small><small class="contact-channel">↳ '+esc(contactChannelLabel(a))+' · '+esc(statusText)+'</small></span></button>'+'<button class="contact-delete" data-contact-delete="'+esc(a.id)+'" aria-label="删除联系人 '+esc(a.label)+'" title="删除联系人">×</button></li>';
}
function drawContacts(){
  const box=document.getElementById('contactList');
  const all=CONTACTS.filter(a=>a.enabled||a.user&&!['cli','acp','claude','codex'].includes(a.driver));
  const connected=all.filter(isConnectedContact);
  const detected=all.filter(a=>!isConnectedContact(a));
  let html='';
  if(connected.length){
    html+='<li class="contact-group-heading">已接入联系人 <span>'+connected.length+'</span></li>'+connected.map(a=>contactRowMarkup(a,false)).join('');
  }
  if(detected.length){
    html+='<li class="contact-group-heading">本机检出程序（可直接邀请） <span>'+detected.length+'</span></li>'+detected.map(a=>contactRowMarkup(a,true)).join('');
  }
  if(!html)html='<li class="nav-empty">暂无联系人，点击上方「＋ 接入」添加 AI 或成员。</li>';
  if(html!==contactListMarkup){
    const scroll=box.scrollTop;const active=document.activeElement;
    const id=active&&active.dataset&&(active.dataset.contactOpen||active.dataset.contactDelete);
    const deleting=active&&active.dataset&&!!active.dataset.contactDelete;
    box.innerHTML=html;contactListMarkup=html;box.scrollTop=scroll;
    if(id){const buttons=box.querySelectorAll('button');const target=[...buttons].find(b=>(deleting?b.dataset.contactDelete:b.dataset.contactOpen)===id);if(target)target.focus({preventScroll:true})}
  }
  const countEl=document.getElementById('contactCount');
  countEl.textContent=connected.length?String(connected.length):(detected.length?String(detected.length):'');
  countEl.title=connected.length&&detected.length?('已接入 '+connected.length+' 位，本机另检出 '+detected.length+' 个程序'):(detected.length?('本机检出 '+detected.length+' 个可用程序'):'');
}
function drawRoomIdentity(){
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
    const standaloneMatches=Boolean(query&&'独立会话'.includes(query));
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
    const scopeLabels={projects:'仅项目',standalone:'独立会话'};
    const statusLabels={running:'运行中',waiting:'待回复',pinned:'已置顶',work:'干活模式',discuss:'讨论模式',archived:'已归档'};
    const sortLabels={recent:'最近活跃',name:'按名称'};
    if(roomFilters.scope!=='all')tags.push(['scope',scopeLabels[roomFilters.scope]||roomFilters.scope]);
    if(roomFilters.project){
      const p=PROJECTS.find(x=>x.id===roomFilters.project);
      tags.push(['project','项目：'+(p?p.name:roomFilters.project)]);
    }
    if(roomFilters.status!=='all')tags.push(['status',statusLabels[roomFilters.status]||roomFilters.status]);
    if(roomFilters.agent){
      const a=CONTACTS.find(x=>x.id===roomFilters.agent);
      tags.push(['agent','@'+(a?a.label:roomFilters.agent)]);
    }
    if(roomFilters.sort!=='default')tags.push(['sort',sortLabels[roomFilters.sort]||roomFilters.sort]);
    bar.hidden=false;
    bar.innerHTML=tags.map(([k,lbl])=>'<button type="button" class="rf-active-pill" data-rf-clear="'+esc(k)+'" title="移除筛选">'+esc(lbl)+' ×</button>').join('')
      +'<button type="button" class="rf-clear-all" data-rf-reset="1">重置</button>';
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

  const scopeBtns=[['all','全部'],['projects','仅项目'],['standalone','独立会话']]
    .map(([v,lbl])=>'<button type="button" class="rf-chip'+(roomFilters.scope===v?' is-on':'')+'" data-rf-scope="'+v+'">'+lbl+'</button>').join('');
  const statusBtns=[['all','活跃'],['running','运行中'],['waiting','待回复'],['pinned','置顶'],['work','干活'],['discuss','讨论'],['archived','已归档']]
    .map(([v,lbl])=>'<button type="button" class="rf-chip'+(roomFilters.status===v?' is-on':'')+'" data-rf-status="'+v+'">'+lbl+'</button>').join('');
  const projSelect=PROJECTS.length&&roomFilters.scope!=='standalone'
    ?'<select id="rfProject" aria-label="按项目筛选"><option value="">全部项目</option>'
      +PROJECTS.map(p=>'<option value="'+esc(p.id)+'"'+(roomFilters.project===p.id?' selected':'')+'>'+esc(p.name)+'</option>').join('')
      +'</select>'
    :'';
  const agentSelect='<select id="rfAgent" aria-label="按参与成员筛选"><option value="">全部成员</option>'
    +agentOptions.map(a=>'<option value="'+esc(a.id)+'"'+(roomFilters.agent===a.id?' selected':'')+'>'+esc(a.label)+'</option>').join('')
    +'</select>';
  const sortSelect='<select id="rfSort" aria-label="排序方式">'
    +'<option value="default"'+(roomFilters.sort==='default'?' selected':'')+'>默认排序</option>'
    +'<option value="recent"'+(roomFilters.sort==='recent'?' selected':'')+'>最近活跃</option>'
    +'<option value="name"'+(roomFilters.sort==='name'?' selected':'')+'>按名称</option>'
    +'</select>';

  const summary=filtered
    ?('匹配 '+filtered.totalRooms+' 场会话'+(filtered.totalProjects?' · '+filtered.totalProjects+' 个项目':''))
    :'';
  panel.innerHTML=
    '<div class="rf-row"><span class="rf-label">范围</span><div class="rf-chips">'+scopeBtns+'</div></div>'
    +'<div class="rf-row"><span class="rf-label">状态</span><div class="rf-chips">'+statusBtns+'</div></div>'
    +'<div class="rf-selects">'+projSelect+agentSelect+sortSelect+'</div>'
    +'<div class="rf-foot"><span class="rf-summary">'+esc(summary)+'</span>'
    +(count?'<button type="button" class="rf-reset-btn" data-rf-reset="1">重置筛选</button>':'')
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
    const archTag=m.archived?'<span class="b arch">归档</span>':'';
    return '<li class="'+(m.id===RID?'cur':'')+(isPin?' is-pinned':'')+(m.archived?' is-archived':'')+'"><a href="?r='+encodeURIComponent(m.id)+'" data-id="'+esc(m.id)+'" draggable="'+move+'"'+(move?' title="拖到其他项目可移动会话"':'')+(m.id===RID?' aria-current="page"':'')+'>'+uiIcon('message')+'<span class="dot '+(b?(b[0]||'new'):'')+'"></span>'+(isPin?'<span class="pin-mark" aria-label="已置顶">📌</span>':'')+'<span class="t">'+esc(m.title)+'</span>'+(b?'<span class="b '+b[0]+'">'+esc(b[1])+'</span>':archTag)+'</a></li>';
  };
  let standaloneHtml='';
  if(filtered.standaloneRooms.length){
    const expanded=expandFiltered||!collapsedProjects.has('__standalone__');
    standaloneHtml='<li class="project"><div class="project-head"><button data-project-toggle="__standalone__" aria-expanded="'+expanded+'">'+uiIcon('message')+' <span>独立会话</span><span class="project-count">'+filtered.standaloneRooms.length+'</span></button><button data-project-new="" title="新建独立会话" aria-label="新建独立会话">＋</button></div><ul class="rl project-rooms"'+(expanded?'':' hidden')+'>'+filtered.standaloneRooms.map(row).join('')+'</ul></li>';
  }
  const projectHtml=filtered.projectGroups.map(({project:p,rooms})=>{
    const expanded=expandFiltered||!collapsedProjects.has(p.id);
    const isRemote=typeof agCat!=='undefined'&&agCat&&agCat.local_workspace===false;
    const settings=isRemote?'':'<button data-project-edit="'+esc(p.id)+'" title="项目设置" aria-label="'+esc(p.name)+'的项目设置">⚙</button>';
    return '<li class="project" data-project-drop="'+esc(p.id)+'"><div class="project-head"><button data-project-toggle="'+esc(p.id)+'" aria-expanded="'+expanded+'">'+uiIcon('folder')+' <span>'+esc(p.name)+'</span><span class="project-count">'+rooms.length+'</span></button>'+settings+'<button data-project-new="'+esc(p.id)+'" title="在此项目下新建会话" aria-label="新建会话">＋</button></div><ul class="rl project-rooms"'+(expanded?'':' hidden')+'>'+rooms.map(row).join('')+'</ul></li>';
  }).join('');
  const emptyHtml=filtered.hasActiveFilter
    ?'<li class="nav-empty">没有匹配的项目或会话 <button type="button" class="nav-empty-reset" data-rf-reset="1">清空筛选</button></li>'
    :'<li class="nav-empty">点击「新建会话」开始第一场会话。</li>';
  const html=(standaloneHtml+projectHtml)||emptyHtml;
  if(!roomList.dataset.dragging&&roomList.innerHTML!==html)roomList.innerHTML=html;
  const wait=ROOMS.filter(m=>m.id!==RID&&!m.archived&&(roomBadge(m)||[])[0]==='you').length;
  const manage=document.getElementById('bList');
  manage.innerHTML='管理'+(wait?' <span class="nav-wait">'+wait+'</span>':'');
  manage.setAttribute('aria-label','会话管理、归档与回收站'+(wait?'，'+wait+' 个其他会话等你回复':''));
  manage.title='会话管理、归档与回收站'+(wait?' · '+wait+' 个其他会话等你回复':'');
  const nav=document.getElementById('navToggle');nav.classList.toggle('attn',wait>0);
  nav.setAttribute('aria-label','打开联系人和项目'+(wait?'，'+wait+' 个其他会话等你回复':''));
  document.title=(wait?'('+wait+') ':'')+(S&&S.title?S.title+' · AnY':'AnY');
}
// The server supplies resolved project IDs, including migrated folder groups.
function legacyProject(wd){return (PROJECTS.find(p=>p.workdir===wd)||{}).id||''}
const collapsedProjects=new Set();
async function pollRooms(){try{const r=await fetch('/api/rooms',{cache:'no-store'});if(!r.ok)throw Error('读取项目失败');const j=await r.json();ROOMS=j.rooms||[];PROJECTS=j.projects||[];const m=seenMap();ROOMS.forEach(r=>{if(m[r.id]==null)m[r.id]=r.count});try{localStorage.setItem('rt_seen',JSON.stringify(m))}catch(e){}drawRooms();return j}catch(e){return null}}
function attachWorkspaceFolderPicker(inputId){
  const input=document.getElementById(inputId);if(!input)return;
  const append=input.dataset?.appendFolders!==undefined;
  const catalog=typeof agCat!=='undefined'&&agCat;
  if(catalog&&catalog.local_workspace===false)return;
  const macBrowserPicker=catalog&&catalog.macos_workspace_picker===true;
  const button=document.createElement('button');button.type='button';button.textContent=append?'添加文件夹':'选择文件夹';button.hidden=true;
  button.setAttribute('aria-label','选择文件夹');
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
      await wsAlert('无法打开文件夹选择器，请重试或手动填写路径。',{title:'无法打开选择器'});
    } finally {
      button.disabled=false;
    }
  };
}
async function openProject(project){document.body.classList.remove('nav-open');
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const finish=()=>{if(canBack)popModalBack();else hideModal();};
  if(!agCat){
    try{await refreshContacts()}catch(e){await wsAlert('无法读取本机项目设置，请重试。',{title:'读取失败'});return}
  }
  if(agCat.local_workspace===false){showModal('<div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="pBack">← 返回</button>':'')+'<h3>项目设置</h3><button type="button" id="pClose" aria-label="关闭">×</button></div><p class="hint">请在运行 AnY 的设备上管理项目工作目录。</p><div class="btns">'+(canBack?'<button type="button" id="pCancel">返回</button>':'')+'<button data-modal-close>关闭</button></div>');if(canBack&&document.getElementById('pBack'))document.getElementById('pBack').onclick=()=>popModalBack();if(canBack&&document.getElementById('pCancel'))document.getElementById('pCancel').onclick=()=>popModalBack();if(document.getElementById('pClose'))document.getElementById('pClose').onclick=hideModal;return}
  const paths=project?(project.workdirs||[project.workdir]):[];
  showModal((canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="pBack">← 返回</button><h3>'+(project?'项目设置':'新建项目')+'</h3><button type="button" id="pClose" aria-label="关闭">×</button></div>':'<h3>'+(project?'项目设置':'新建项目')+'</h3>')+'<form id="projectForm"><label>项目名称<input id="pName" maxlength="60" required value="'+esc(project?.name||'')+'" placeholder="例如：我的应用"></label><label>工作文件夹<textarea id="pWd" rows="4" required data-append-folders placeholder="每行一个完整路径">'+esc(paths.join('\n'))+'</textarea></label><p class="hint">每行填一个完整路径。第一行是新会话的默认目录，已有会话保留各自的目录。</p><p id="pErr" class="form-error" role="alert"></p><div class="btns"><button type="button" id="pCancel">取消</button><button id="pSave" class="pri" type="submit">'+(project?'保存设置':'创建项目')+'</button></div></form>');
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
      if(!ok){error.textContent=j.error||'保存失败';return}
      await pollRooms();
      if(document.getElementById('projectForm')!==form||!modal.classList.contains('show'))return;
      if(canBack&&project)popModalBack();
      else{hideModal();if(!project)openNew(false,j.project.id);}
    }finally{button.disabled=false}
  };
  document.getElementById('pName').focus();
}
async function openNew(first,projectId){
  document.body.classList.remove('nav-open');
  if(!agCat){
    const ready=Promise.all([!PROJECTS.length&&typeof ROOMS==='undefined'?pollRooms().then(result=>{if(!result)throw Error('读取项目失败')}):null,pollContacts()]);
    if(!await loadContactPanel('新建会话',ready,()=>openNew(first,projectId)))return;
  }
  const hasExplicit=projectId!==undefined;
  const selected=hasExplicit?(projectId||''):(S?(S.project||(S.standalone?'':legacyProject(S.workdir))):(PROJECTS[0]?.id||''));
  const members=CONTACTS.filter(a=>a.enabled).map(a=>memberPermissionRow(a,a.default_join===true,a.default_permissions||{})).join('');
  const ROOM_TEMPLATES=[
    {label:'代码评审',title:'代码评审与重构',goal:'请各位 AI 分别审阅当前改动，指出潜在 bug、性能隐患和可维护性改进，再给出统一修改建议。'},
    {label:'Bug 排查',title:'Bug 定位与修复',goal:'先复现并定位根因，列出候选方案与风险，确认后再进入干活模式编写最小修复与回归测试。'},
    {label:'方案对比',title:'架构与方案对比',goal:'围绕需求约束先各自提出方案，再交叉质疑利弊，最终输出可执行落地方案。'},
  ];
  const tplHtml='<div class="room-templates" aria-label="快捷场景模板"><span>场景模板：</span>'+ROOM_TEMPLATES.map((t,i)=>'<button type="button" data-room-tpl="'+i+'">'+esc(t.label)+'</button>').join('')+'</div>';
  showModal('<h3>新建会话</h3>'+tplHtml+'<label>所属项目<select id="nProject"><option value=""'+(selected===''?' selected':'')+'>独立会话（不绑定项目）</option>'+PROJECTS.map(p=>'<option value="'+esc(p.id)+'"'+(selected===p.id?' selected':'')+'>'+esc(p.name)+'</option>').join('')+'</select></label><label>会话标题<input id="nTitle" maxlength="60" placeholder="这次想做什么？"></label><label>目标<textarea id="nAnn" placeholder="描述目标，可稍后修改"></textarea></label><h4>邀请联系人和设置权限</h4><div id="nContacts">'+(members||'<p class="hint">可以先创建空会话。</p>')+'</div><div class="btns"><button type="button" id="nCancel">取消</button><button type="button" id="nOk" class="pri">创建会话</button></div>');
  document.querySelectorAll?.('[data-room-tpl]').forEach(btn=>{
    btn.onclick=()=>{
      const tpl=ROOM_TEMPLATES[Number(btn.dataset.roomTpl)];
      if(!tpl)return;
      const tEl=document.getElementById('nTitle'),aEl=document.getElementById('nAnn');
      if(tEl)tEl.value=tpl.title;
      if(aEl)aEl.value=tpl.goal;
    };
  });
  const rows=[...document.getElementById('nContacts').querySelectorAll('[data-member]')];
  const projectChoice=document.getElementById('nProject'),createButton=document.getElementById('nOk');
  let workspaceChoice,workdirInput;
  const localWs=typeof agCat==='undefined'||!agCat||agCat.local_workspace!==false;
  if(localWs&&typeof document.createElement==='function'&&typeof post==='function'){
    const label=document.createElement('label');label.textContent='工作目录与分支';
    workspaceChoice=document.createElement('select');workspaceChoice.id='nWorkspace';label.appendChild(workspaceChoice);
    const wdLabel=document.createElement('label');wdLabel.textContent='工作文件夹（推荐选择项目目录）';
    workdirInput=document.createElement('input');workdirInput.id='nWorkdir';workdirInput.value='';workdirInput.placeholder='留空将使用专属默认工作区目录（含 Git 仓库时支持按步撤回）';
    wdLabel.appendChild(workdirInput);
    const wdTip=document.createElement('p');wdTip.className='hint';wdTip.textContent='为避免暴露整个主目录，建议选择具体的项目文件夹；含 Git 仓库时干活模式会自动快照并支持按步撤回。';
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
      workspaceChoice.innerHTML='<option value="">正在读取工作目录…</option>';
      workspaceChoice.disabled=true;createButton.disabled=true;
      const [ok,j]=await post('/api/projects/workspaces',{id});
      if(current!==request||!workspaceChoice.isConnected)return;
      const options=ok?j.workspaces:folders.map(path=>({path,branch:''}));
      workspaceChoice.innerHTML=options.map(w=>'<option value="'+esc(w.path)+'">'+esc(w.branch?w.branch+' · '+w.path:w.path)+'</option>').join('')||'<option value="">项目没有可用的工作目录</option>';
      workspaceChoice.disabled=!options.length;createButton.disabled=!options.length;
    };
    projectChoice.onchange();
  }
  rows.forEach(row=>{
    const update=()=>syncMemberPermissionRow(row);update();row.querySelector('[data-member-check]').onchange=update;
    row.querySelectorAll('[data-perm-group]').forEach(i=>{i.onchange=()=>{i.dataset.edited='true'}});
  });
  document.getElementById('nCancel').onclick=hideModal;
  document.getElementById('nOk').onclick=async e=>{
    const button=e.currentTarget;if(button.disabled)return;
    const pid=projectChoice.value;
    const wd=workdirInput?workdirInput.value.trim():'';
    const body={title:document.getElementById('nTitle').value,announcement:document.getElementById('nAnn').value,project:pid,...(pid?{workspace:workspaceChoice?.value}:(wd?{workdir:wd}:{})),...readMemberPermissions(rows)};
    projectChoice.disabled=true;if(workspaceChoice)workspaceChoice.disabled=true;if(workdirInput)workdirInput.disabled=true;
    button.disabled=true;button.textContent='正在创建…';
    try{const [ok,j]=await postWithDeviceApproval('/api/rooms/new',body);if(!ok)return await wsAlert(j.error||'创建失败',{title:'创建失败'});if(document.getElementById('nOk')===button){hideModal();switchRoom(j.id)}pollRooms()}
    finally{projectChoice.disabled=false;if(workspaceChoice&&pid)workspaceChoice.disabled=false;if(workdirInput)workdirInput.disabled=false;button.disabled=false;button.textContent='创建会话'}
  };
  document.getElementById('nTitle').focus();
}
function memberPermissionRow(a,selected,p,shared,editable=false){
  const human=a.kind==='user',external=a.driver==='external',isShared=a.identity_kind==='shared_agent'||!!a.share_id;
  const memberStatus=(typeof agCat!=='undefined'&&agCat&&agCat.members&&agCat.members[a.id])||{};
  const externalConnected=Boolean(memberStatus.automatic||memberStatus.standby);
  const groups=human?HUMAN_ROOM_PERM_GROUPS:PERM_GROUPS;
  const preset=memberRolePresetInfo(a,p);
  const driverCaps=(typeof S!=='undefined'&&S&&S.driver_capabilities&&S.driver_capabilities[a.id])||{};
  const canSplitWriteExec=Boolean(driverCaps.split_write_exec||a.driver==='claude');
  const presetOptions=human
    ? [['observer','仅旁观'],['discuss','参与讨论'],['summon_ai','可提问指定 AI']]
    : isShared
      ? [['paused','暂停调用'],['qa_only','纯会话问答'],['qa_and_approve','问答+按次审批读资料/出补丁']]
      : [['discuss','仅讨论'],...(canSplitWriteExec?[['code_only','只改代码（禁命令）']]:[]),['full_work','完整干活（改文件+跑命令）']];
  const presetSelect='<select class="member-preset-select" data-member-preset aria-label="角色预设"'+(selected?'':' disabled')+'>'
    +presetOptions.map(([val,lbl])=>'<option value="'+val+'"'+(preset.id===val?' selected':'')+'>'+esc(lbl)+'</option>').join('')+'</select>';
  const sharing=shared!==undefined&&agCat?.guest_runners?.[a.id]?'<label><input type="checkbox" data-guest-discussion'+(shared?' checked':'')+'><span>接受外部成员提问<small class="perm-sub">仅接收请求正文，在独立执行环境中回复</small></span></label>':'';
  const edit=editable?'<button type="button" class="member-detail-btn" data-contact-policy="'+esc(a.id)+'">'+(human?'调用与历史':'详情与策略')+'</button>':'';
  const roleTag=human?'成员':(isShared?'跨账号共享':(external?(externalConnected?'远端已连接':'远端接入 · 待连接'):'本机 AI'));
  const badgeHtml='<span class="perm-pill is-'+preset.tone+'" data-member-badge>'+esc(preset.label)+'</span>'
    +(p&&p.board&&!human?'<span class="perm-pill">看板</span>':'')
    +(external&&!isShared&&p&&p.work?'<span class="perm-pill is-muted">需远端开干活</span>':'');
  const externalNote=external&&!isShared&&!externalConnected?'<p class="hint member-ext-note"'+(!selected?' hidden':'')+'>此成员在外部应用中运行，需先通过 MCP 或成员连接端建立连接，@ 它后才会自动回复。</p>':'';
  return '<section class="member-row'+(selected?'':' is-collapsed')+'" data-member="'+esc(a.id)+'" data-permissions="'+esc(JSON.stringify(p))+'"><div class="member-row-head"><label class="contact-pick"><input type="checkbox" data-member-check'+(selected?' checked':'')+'><span><b>'+esc(a.label)+'</b> <small>'+esc(roleTag)+' · @'+esc(a.id)+'</small></span></label><div class="member-row-meta">'+badgeHtml+presetSelect+edit+'</div></div>'+externalNote+'<details class="perm-advanced"'+(selected?'':' hidden')+'><summary>展开细项权限</summary><div class="perm-grid"'+(selected?'':' hidden')+'>'+groups.map(g=>'<label><input type="checkbox" data-perm-group="'+g.id+'"'+(groupPermValue(p,g)?' checked':'')+'><span>'+esc(g.label)+'<small class="perm-sub">'+esc(g.hint)+'</small></span></label>').join('')+sharing+'</div></details></section>';
}
function memberRolePresetInfo(a, p) {
  const human = a.kind === 'user';
  const shared = a.identity_kind === 'shared_agent' || !!a.share_id;
  if (human) {
    if (p && p.post === false) return { id: 'observer', label: '仅旁观', tone: 'muted' };
    if (p && p.trigger) return { id: 'summon_ai', label: '可提问指定 AI', tone: 'accent' };
    return { id: 'discuss', label: '参与讨论', tone: 'ok' };
  }
  if (shared) {
    if (p && (!p.read || !p.post)) return { id: 'paused', label: '已暂停', tone: 'muted' };
    if (p && (p.ws_read_approved || p.ws_patch_propose)) return { id: 'qa_and_approve', label: '问答+按次审批', tone: 'accent' };
    return { id: 'qa_only', label: '纯会话问答', tone: 'ok' };
  }
  if (p && p.work) {
    if (p.ws_write === true && p.ws_exec === false) return { id: 'code_only', label: '只改代码(禁命令)', tone: 'warn' };
    return { id: 'full_work', label: '完整干活', tone: 'warn' };
  }
  return { id: 'discuss', label: '仅讨论', tone: 'ok' };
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
function readMemberPermissions(rows,withSharing=false){
  const participants=[],permissions={},guest_discussion={};
  rows.forEach(row=>{
    if(!row.querySelector('[data-member-check]').checked)return;
    const id=row.dataset.member,state={},edited=new Set(),original=JSON.parse(row.dataset.permissions||'{}');
    participants.push(id);
    row.querySelectorAll('[data-perm-group]').forEach(i=>{state[i.dataset.permGroup]=i.checked;if(i.dataset.edited)edited.add(i.dataset.permGroup)});
    const human=CONTACTS.some(a=>a.id===id&&a.kind==='user');
    const groups=human?HUMAN_ROOM_PERM_GROUPS:PERM_GROUPS;
    if(row.querySelectorAll('[data-guest-discussion]')[0]?.checked)guest_discussion[id]=true;
    permissions[id]={};
    groups.forEach(group=>{
      const unchanged=!edited.has(group.id)&&state[group.id]===groupPermValue(original,group);
      group.keys.forEach(key=>{permissions[id][key]=unchanged?(original[key]??group.defaults):!!state[group.id]});
    });
    const presetSel=row.querySelector('[data-member-preset]');
    if(presetSel&&presetSel.dataset&&presetSel.dataset.edited==='true'){
      if(presetSel.value==='code_only'){permissions[id].work=true;permissions[id].ws_write=true;permissions[id].ws_exec=false;}
      else if(presetSel.value==='full_work'){permissions[id].work=true;permissions[id].ws_write=true;permissions[id].ws_exec=true;}
      else if(presetSel.value==='discuss'&&!human){permissions[id].work=false;delete permissions[id].ws_write;delete permissions[id].ws_exec;}
      else if(presetSel.value==='qa_only'){permissions[id].read=true;permissions[id].post=true;permissions[id].trigger=false;permissions[id].ws_read_approved=false;permissions[id].ws_patch_propose=false;}
      else if(presetSel.value==='qa_and_approve'){permissions[id].read=true;permissions[id].post=true;permissions[id].trigger=false;permissions[id].ws_read_approved=true;permissions[id].ws_patch_propose=true;}
      else if(presetSel.value==='paused'){permissions[id].read=false;permissions[id].post=false;}
    }else if(original.ws_write===true&&original.ws_exec===false&&permissions[id].work){
      permissions[id].ws_write=true;permissions[id].ws_exec=false;
    }
  });
  return withSharing?{participants,permissions,guest_discussion}:{participants,permissions};
}
async function openAgents(){
  if(!RID)return;
  contactMode='members';const rid=RID;const canBack=typeof hasModalBack==='function'&&hasModalBack();
  if(!agCat&&!await loadContactPanel('会话成员与权限',pollContacts(),openAgents))return;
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
  const devicePermissions=devices.length?'<h4>允许派活的配对设备</h4><p class="hint">勾选后，这台设备可在本会话派活和审批。</p><div class="perm-grid">'+devices.map(d=>'<label><input type="checkbox" data-dispatch-device="'+esc(d.id)+'"'+(S?.dispatch_devices?.includes(d.id)?' checked':'')+'>'+esc(d.label||d.id)+'</label>').join('')+'</div>':'';
  const bulkBar=canManage?'<div class="perm-bulk-bar"><button type="button" class="perm-bulk-btn" id="mMembersAll"></button><div class="perm-bulk-perms">'+PERM_GROUPS.map(g=>'<button type="button" class="perm-bulk-btn" data-perm-all="'+g.id+'"></button>').join('')+'</div><span id="mBulkFeedback" class="perm-bulk-feedback" role="status"></span></div>':'';
  const shareBar=local?'<div class="members-share-bar"><button type="button" id="mShareAgentBtn">共享我的 Agent…</button><button type="button" id="mShareApprovalsBtn">审批与共享中心</button><button type="button" id="mFriendsBtn">好友与外部接入</button></div>':'';
  const hint=canManage?'默认通过角色预设一目了然管理权限；需要微调单人细项时可点击「展开细项权限」或「详情与策略」。':'请使用有管理权限的个人设备管理本会话成员。';
  const footer=canManage?'<button id="mClose">取消</button><button id="mSave" class="pri">保存成员和权限</button>':'<button id="mClose">关闭</button>';
  const revoked=(S?.revoked_tasks||[]).slice(-8).map(row=>'<p class="hint">@'+esc(row.member)+' · '+esc(row.reason)+'</p>').join('');
  const workRequests=canManage?(S?.guest_work_requests||[]):[];
  const workApprovals=workRequests.length?'<h4>待审批的隔离干活</h4>'+workRequests.map(request=>'<div class="connection-device"><div><b>@'+esc(request.user)+' → @'+esc(request.agent)+'</b><p>'+esc(request.task)+'</p></div><button data-guest-work="'+esc(request.id)+'">审批</button><button data-guest-reject="'+esc(request.id)+'">拒绝</button></div>').join(''):'';
  const workspaceAccess=local?'<p><button type="button" id="mRemoteWorkspace">'+(S?.remote_workspace?'关闭当前目录的远程干活':'开放当前目录给个人设备干活')+'</button></p>':'';
  const hostAdvanced=(workspaceAccess||devicePermissions)?'<details class="members-host-advanced"><summary>主机与设备级设置（全局）</summary>'+workspaceAccess+devicePermissions+'</details>':'';
  const groupedRows=(joinedList.length?'<div class="members-group-head">本会话成员（'+joinedList.length+'）</div>'+joinedList.map(rowHtml).join(''):'')
    +(unjoinedList.length?'<div class="members-group-head is-muted">未加入的联系人（'+unjoinedList.length+'）</div>'+unjoinedList.map(rowHtml).join(''):'');
  showModal('<div id="membersModal">'+(canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="mHeaderBack">← 返回</button><h3>会话成员与权限</h3><button type="button" id="mHeaderClose" aria-label="关闭">×</button></div>':'<div class="connection-heading"><h3>会话成员与权限</h3><button type="button" id="mHeaderClose" aria-label="关闭">×</button></div>')+'<p class="hint">'+hint+'</p>'+shareBar+revoked+workApprovals+bulkBar+'<div id="memberRows">'+groupedRows+'</div>'+hostAdvanced+'<div class="btns">'+footer+'</div></div>');
  if(canBack&&document.getElementById('mHeaderBack'))document.getElementById('mHeaderBack').onclick=()=>popModalBack();
  if(document.getElementById('mHeaderClose'))document.getElementById('mHeaderClose').onclick=hideModal;
  document.getElementById('mClose').onclick=()=>canBack?popModalBack():hideModal();
  if(document.getElementById('mShareAgentBtn'))document.getElementById('mShareAgentBtn').onclick=()=>window.anyAgentShares?.openShareWizard?.();
  if(document.getElementById('mShareApprovalsBtn'))document.getElementById('mShareApprovalsBtn').onclick=()=>window.anyAgentShares?.openApprovals?.();
  if(document.getElementById('mFriendsBtn'))document.getElementById('mFriendsBtn').onclick=()=>window.anyAgentShares?.openFriends?.();
  mbox.querySelectorAll('[data-guest-work], [data-guest-reject]').forEach(button=>button.onclick=async()=>{
    const allow=!!button.dataset.guestWork;
    const reference=allow?await uiPrompt('只输入本次允许提供的文本资料，可留空。结果需要另行分享。',{title:'批准隔离干活',multiline:true}):'';
    if(reference==null)return;
    const [ok,result]=await postWithDeviceApproval('/api/r/'+encodeURIComponent(rid)+'/guest/work/decision',
      {id:button.dataset.guestWork||button.dataset.guestReject,allow,reference});
    if(!ok)return wsAlert(result.error||'审批失败',{title:'审批失败'});
    await loadState();if(RID===rid)openAgents();
  });
  const workspaceButton=document.getElementById('mRemoteWorkspace');
  if(workspaceButton)workspaceButton.onclick=async()=>{
    const allow=!S?.remote_workspace;
    if(allow&&!await wsConfirm('允许已确认的个人设备在此目录派发写文件和运行命令的任务？',{title:'开放远程干活'}))return;
    const [ok,result]=await post('/api/r/'+encodeURIComponent(rid)+'/remote/workspace',{allow});
    if(!ok)return wsAlert(result.error||'保存失败',{title:'保存失败'});
    await loadState();
    if(RID===rid){workspaceButton.textContent=allow?'关闭当前目录的远程干活':'开放当前目录给个人设备干活';}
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
      mBtn.textContent=allM?'✓ 成员已全选（点击全取消）':'全选成员（'+active.length+'/'+rows.length+'）';
    }
    PERM_GROUPS.forEach(g=>{
      const b=mbox.querySelector('[data-perm-all="'+g.id+'"]');if(!b)return;
      const inputs=active.map(r=>r.querySelector('[data-perm-group="'+g.id+'"]')).filter(Boolean);
      const allOn=inputs.length>0&&inputs.every(input=>input.checked);
      b.disabled=!inputs.length;
      b.classList.toggle('on',allOn);
      b.setAttribute('aria-pressed',String(allOn));
      b.textContent=allOn?'✓ '+g.label+'（点此全关）':g.label+'（一键全开）';
    });
  };
  const syncRow=syncMemberPermissionRow;
  rows.forEach(row=>{
    syncRow(row);
    row.querySelector('[data-member-check]').onchange=()=>{syncRow(row);syncBulk();};
    row.querySelectorAll('[data-perm-group]').forEach(i=>{i.onchange=()=>{i.dataset.edited='true';syncBulk()}});
    const presetSel=row.querySelector('[data-member-preset]');
    if(presetSel){
      presetSel.onchange=()=>{
        presetSel.dataset.edited='true';
        const val=presetSel.value;
        const setG=(gid,on)=>{const el=row.querySelector('[data-perm-group="'+gid+'"]');if(el){el.checked=on;el.dataset.edited='true';}};
        const isH=CONTACTS.some(a=>a.id===row.dataset.member&&a.kind==='user');
        if(isH){
          setG('read',true);setG('post',val!=='observer');setG('trigger',val==='summon_ai');
        }else if(val==='discuss'){
          setG('chat',true);setG('work',false);
        }else if(val==='code_only'||val==='full_work'){
          setG('chat',true);setG('work',true);
        }else if(val==='paused'){
          setG('chat',false);setG('work',false);
        }else if(val==='qa_only'||val==='qa_and_approve'){
          setG('chat',true);setG('work',false);
        }
        const badge=row.querySelector('[data-member-badge]');
        if(badge&&presetSel.options&&presetSel.selectedIndex>=0)badge.textContent=presetSel.options[presetSel.selectedIndex].textContent;
        syncBulk();
      };
    }
  });
  const mAllBtn=document.getElementById('mMembersAll');
  if(mAllBtn)mAllBtn.onclick=()=>{
    const allM=rows.length>0&&activeRows().length===rows.length;
    rows.forEach(row=>{row.querySelector('[data-member-check]').checked=!allM;syncRow(row);});
    syncBulk();
    setBulkFeedback(allM?'已取消全选成员':'已选中全部 '+rows.length+' 位联系人');
  };
  mbox.querySelectorAll('[data-perm-all]').forEach(btn=>{
    btn.onclick=()=>{
      const gid=btn.dataset.permAll,active=activeRows(),inputs=active.map(r=>r.querySelector('[data-perm-group="'+gid+'"]')).filter(Boolean);
      if(!inputs.length)return;
      const allOn=inputs.every(input=>input.checked);
      inputs.forEach(input=>{input.checked=!allOn;input.dataset.edited='true'});
      syncBulk();
      const skipped=active.length-inputs.length;
      const gLabel=(PERM_GROUPS.find(g=>g.id===gid)||{}).label||gid;
      setBulkFeedback('已将 '+inputs.length+' 位成员的「'+gLabel+'」'+(allOn?'关闭':'开启')+(skipped?'（跳过 '+skipped+' 位不适用成员）':''));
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
    if(!ok)return await wsAlert(j.error||'保存失败',{title:'保存失败'});await loadState();if(canBack)popModalBack();else hideModal();
  };
}
function contactPolicyChoices(field,title,options,value){
  const selected=value||[];
  const rows=options.map(a=>'<label><input type="checkbox" value="'+esc(a.id)+'" data-policy-value="'+field+'"'+(selected.includes(a.id)?' checked':'')+'>'+esc(a.label||a.id)+'</label>').join('');
  return '<label><input type="checkbox" data-policy-enabled="'+field+'"'+(value!==undefined?' checked':'')+'>'+title+'</label><div class="perm-grid">'+(rows||'<small>本会话暂无可选联系人</small>')+'</div>';
}
function openContactPolicy(id){
  const rid=RID,contact=CONTACTS.find(a=>a.id===id);
  if(!rid||!contact||!S?.participants?.includes(id))return;
  const roster=CONTACTS.filter(a=>S.participants.includes(a.id));
  const humans=roster.filter(a=>a.kind==='user'),others=roster.filter(a=>a.kind!=='user'&&a.id!==id);
  const human=contact.kind==='user',policy=(human?S.user_policies?.[id]:S.agent_policies?.[id])||{};
  const checks=human
    ? '<label>历史消息<select id="contactHistory"><option value="since_join">从加入时开始</option><option value="all_room"'+(policy.history_scope==='all_room'?' selected':'')+'>允许看本房可公开的历史</option></select></label>'
      +contactPolicyChoices('call_agents','只允许调用下列 Agent',others.filter(a=>agCat?.guest_runners?.[a.id]),policy.call_agents)
    : (agCat?.guest_runners?.[id]?contactPolicyChoices('accept_users','只接受下列外部成员提问',humans,policy.accept_users):'')
      +'<label><input type="checkbox" id="policyHandoff"'+(policy.accept_handoff!==false?' checked':'')+'>接收其他 Agent 转派</label>'
      +contactPolicyChoices('accept_agents','只接收这些 Agent 的转派',others,policy.accept_agents)
      +contactPolicyChoices('handoff_targets','只允许转派给下列 Agent',others,policy.handoff_targets)
      +(!contact.http_protocol?'<h4>工作区</h4><p class="hint">'+esc(S.members?.[id]?.workdir||S.workdir||'')+'。如果当前执行端无法强制落实所选限制，任务会被拦下。</p><label><input type="checkbox" id="policyWorkspace"'+(policy.workspace?' checked':'')+'>为此工作区单独授权</label><div class="perm-grid">'+[['read','读取'],['write','写入'],['exec','执行命令']].map(([key,label])=>'<label><input type="checkbox" data-policy-workspace="'+key+'"'+(policy.workspace?.[key]?' checked':'')+'>'+label+'</label>').join('')+'</div>':'');
  const runnerSettings=human?'':'<h4>隔离讨论执行端</h4><label>本机 Docker 镜像 ID<input id="guestRunnerImage" value="'+esc(agCat?.guest_runners?.[id]||'')+'" placeholder="sha256:…"></label><div class="btns"><button type="button" id="guestRunnerSave">保存执行端</button><button type="button" id="guestRunnerRevoke">停止本会话的外部讨论</button></div>';
  const transferSettings=!human&&contact.cli_available?'<details><summary>将 Agent 交接到另一台电脑</summary><label>目标执行 ID<input id="agentTransferTarget" placeholder="host_…"></label><button type="button" id="agentTransferStart">停用本机实例并生成交接数据</button><label>交接数据<textarea id="agentTransferData" rows="3" spellcheck="false"></textarea></label><button type="button" id="agentTransferAccept">在本机接收</button></details>':'';
  const revoke='<button id="contactPolicyRevoke" type="button">立即撤权</button>';
  const goBack=()=>typeof hasModalBack==='function'&&hasModalBack()?popModalBack():openAgents();
  showModal('<div class="connection-heading"><button type="button" class="modal-back" id="contactPolicyTopBack">← 返回</button><h3>'+esc(contact.label||id)+'</h3><button type="button" id="contactPolicyClose" aria-label="关闭">×</button></div>'+checks+runnerSettings+transferSettings+'<div class="btns">'+revoke+'<button id="contactPolicyBack">返回</button><button class="pri" id="contactPolicySave">保存授权</button></div>');
  document.getElementById('contactPolicyClose').onclick=hideModal;
  document.getElementById('contactPolicyTopBack').onclick=goBack;
  document.getElementById('contactPolicyBack').onclick=goBack;
  const startTransfer=document.getElementById('agentTransferStart');
  if(startTransfer)startTransfer.onclick=async()=>{
    const target=document.getElementById('agentTransferTarget').value.trim();
    if(!await wsConfirm('交接后现有会话会停止使用此电脑上的实例。继续？',{title:'交接 Agent'}))return;
    const [ok,result]=await post('/api/agents/transfer',{id,target});
    if(!ok)return wsAlert(result.error||'交接失败',{title:'交接失败'});
    const field=document.getElementById('agentTransferData');
    if(field){field.value=JSON.stringify(result.transfer);field.select();}
  };
  const acceptTransfer=document.getElementById('agentTransferAccept');
  if(acceptTransfer)acceptTransfer.onclick=async()=>{
    let transfer;
    try{transfer=JSON.parse(document.getElementById('agentTransferData').value);}
    catch(error){return wsAlert('请粘贴来源电脑生成的交接数据。',{title:'交接数据无效'});}
    if(!await wsConfirm('确认接收来源电脑上的 Agent 身份？',{title:'接收 Agent'}))return;
    const [ok,result]=await post('/api/agents/accept-transfer',{id,transfer});
    if(!ok)return wsAlert(result.error||'接收失败',{title:'接收失败'});
    await loadState();await goBack();
  };
  const saveRunner=document.getElementById('guestRunnerSave');
  if(saveRunner)saveRunner.onclick=async()=>{
    const image=document.getElementById('guestRunnerImage').value.trim();
    const [ok,result]=await post('/api/agents/guest-runner',{id,image});
    if(!ok)return wsAlert(result.error||'保存失败',{title:'保存失败'});
    await refreshContacts();await loadState();openContactPolicy(id);
  };
  const revokeRunner=document.getElementById('guestRunnerRevoke');
  if(revokeRunner)revokeRunner.onclick=async()=>{
    const [ok,result]=await post('/api/r/'+encodeURIComponent(rid)+'/guest/discussion/revoke',{id});
    if(!ok)return wsAlert(result.error||'撤权失败',{title:'撤权失败'});
    await loadState();await goBack();
  };
  const revokeButton=document.getElementById('contactPolicyRevoke');
  if(revokeButton)revokeButton.onclick=async()=>{
    const prompt=human?'撤销此用户在本会话的权限？':'撤销此 Agent 在本会话的权限，并停止它正在执行的任务？';
    if(rid!==RID||!await wsConfirm(prompt,{title:'撤销权限',confirmText:'立即撤权',danger:true}))return;
    const [ok,j]=await post('/api/r/'+encodeURIComponent(rid)+'/contact/revoke',{contact:id});
    if(!ok)return await wsAlert(j.error||'撤权失败',{title:'撤权失败'});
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
    if(!ok)return await wsAlert(j.error||'保存授权失败',{title:'保存授权失败'});
    if(rid===RID){await loadState();await goBack();}
  };
}
document.getElementById('contactsAdd').onclick=()=>startConnectionWizard();
if(document.getElementById('agentSettingsBtn'))document.getElementById('agentSettingsBtn').onclick=()=>openAgentManager();
document.getElementById('contactList').onclick=async e=>{const del=e.target.closest('[data-contact-delete]');if(del){const id=del.dataset.contactDelete,contact=CONTACTS.find(a=>a.id===id);if(!await wsConfirm('删除联系人 '+(contact?contact.label:id)+'？将自动从所有会话移除，接入密钥失效，历史消息保留。',{title:'删除联系人',confirmText:'删除',danger:true}))return;del.disabled=true;const [ok,j]=await post('/api/agents/remove',{id});if(!ok){del.disabled=false;return await wsAlert(j.error||'删除失败',{title:'删除失败'})}await refreshContacts();if(RID)await loadState();return}const b=e.target.closest('[data-contact-open]');if(b)openConnection(b.dataset.contactOpen)};
document.getElementById('projectAdd').onclick=()=>openProject();
const NAV_COLLAPSE_KEY='any_nav_collapsed';
const LEGACY_NAV_COLLAPSE_KEY='cojam_nav_collapsed';
const isDesktopNav=()=>typeof matchMedia==='function'&&matchMedia('(min-width:850px)').matches;
function setNavCollapsed(collapsed){
  const on=!!collapsed;
  document.body.classList.toggle('nav-collapsed',on);
  try{localStorage.setItem(NAV_COLLAPSE_KEY,on?'1':'0')}catch(e){}
  const t=document.getElementById('navToggle'),c=document.getElementById('navClose'),r=document.getElementById('rooms');
  if(t)t.setAttribute('aria-expanded',String(!on));
  if(c)c.setAttribute('aria-expanded',String(!on));
  if(r&&'inert' in r)r.inert=isDesktopNav()&&on;
}
try{if((localStorage.getItem(NAV_COLLAPSE_KEY)||localStorage.getItem(LEGACY_NAV_COLLAPSE_KEY))==='1')setNavCollapsed(true)}catch(e){}
document.getElementById('navToggle').onclick=()=>isDesktopNav()?setNavCollapsed(false):document.body.classList.toggle('nav-open');
document.getElementById('navClose').onclick=()=>isDesktopNav()?setNavCollapsed(true):document.body.classList.remove('nav-open');
document.getElementById('navShade').onclick=()=>document.body.classList.remove('nav-open');
document.getElementById('roomList').addEventListener('click',e=>{const add=e.target.closest('[data-project-new]'),edit=e.target.closest('[data-project-edit]'),toggle=e.target.closest('[data-project-toggle]');if(add)openNew(false,add.dataset.projectNew);if(edit){const project=PROJECTS.find(p=>p.id===edit.dataset.projectEdit);if(project)openProject(project)}if(toggle){const id=toggle.dataset.projectToggle;collapsedProjects.has(id)?collapsedProjects.delete(id):collapsedProjects.add(id);drawRooms()}if(e.target.closest('a[data-id]'))document.body.classList.remove('nav-open')});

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
    if(!ok)return await wsAlert(result.error||'移动失败',{title:'移动失败'});
    collapsedProjects.delete(project);
    if(typeof RID!=='undefined'&&RID===id&&typeof S!=='undefined'&&S)S.project=project;
    await pollRooms();
  });
}
bindRoomDrag(document.getElementById('roomList'));

const navSearch=document.getElementById('navSearch');
const navSessionsButton=document.getElementById('navSessionsButton'),navContactsButton=document.getElementById('navContactsButton');
function showContactsNav(show){
  document.getElementById('navSessions').hidden=show;
  document.getElementById('contactsSection').hidden=!show;
  navSessionsButton.setAttribute('aria-pressed',String(!show));
  navContactsButton.setAttribute('aria-pressed',String(show));
}
navSessionsButton.onclick=()=>showContactsNav(false);
navContactsButton.onclick=()=>showContactsNav(true);
navSearch.addEventListener('input',drawRooms);
navSearch.addEventListener('keydown',e=>{if(e.key==='Escape'){navSearch.value='';drawRooms();navSearch.blur()}});
(function wireRoomFilterControls(){
  const btn=document.getElementById('roomFilterBtn');
  const panel=document.getElementById('roomFilterPanel');
  const bar=document.getElementById('roomFilterBar');
  const resetAll=()=>{
    roomFilters={...DEFAULT_ROOM_FILTERS};
    if(navSearch&&navSearch.value)navSearch.value='';
    saveRoomFilters();
    drawRooms();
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
    if(isDesktopNav())setNavCollapsed(false);else document.body.classList.add('nav-open');
    showContactsNav(false);
    if(typeof openCommandPalette==='function'&&typeof showModal==='function'){openCommandPalette();return;}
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
if(navCloseBtn)navCloseBtn.title='收起侧栏 ('+(isMacNav?'⌘B':'Ctrl+B')+')';
if(navToggleBtn)navToggleBtn.title='展开侧栏 ('+(isMacNav?'⌘B':'Ctrl+B')+')';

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
  if(!ok){await wsAlert((result&&result.error)||'移动失败',{title:'移动失败'});return false}
  collapsedProjects.delete(targetProjectId);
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
      lbl.className='cm-label';lbl.textContent='移动到项目';
      menu.appendChild(lbl);
      others.forEach(p=>addBtn('↳ '+p.name,()=>moveRoomToProject(room.id,p.id)));
      const sep=document.createElement('div');sep.className='cm-sep';menu.appendChild(sep);
    }
    if(typeof openRename==='function')addBtn('改名',()=>openRename(room.id,room.title));
    const readPins=()=>{try{const arr=JSON.parse((typeof localStorage!=='undefined'?localStorage.getItem('any_pinned_rooms'):'[]')||'[]');return new Set(Array.isArray(arr)?arr:[])}catch(e){return new Set()}};
    addBtn(readPins().has(room.id)?'取消置顶':'置顶会话',()=>{
      const set=readPins();if(set.has(room.id))set.delete(room.id);else set.add(room.id);
      try{localStorage.setItem('any_pinned_rooms',JSON.stringify([...set]))}catch(e){}
      if(typeof drawRooms==='function')drawRooms();
    });
    addBtn(room.archived?'取消归档':'归档',async()=>{
      const [ok,res]=await post('/api/rooms/archive',{id:room.id,on:!room.archived});
      if(!ok)return await wsAlert((res&&res.error)||'失败',{title:'操作失败'});
      if(typeof RID!=='undefined'&&room.id===RID&&typeof loadState==='function')await loadState();
      await pollRooms();
    });
    const busy=!!((room.running&&room.running.length)||room.queued);
    const delSep=document.createElement('div');delSep.className='cm-sep';menu.appendChild(delSep);
    addBtn('删除',async()=>{
      if(!await wsConfirm('删除「'+room.title+'」？（若无成员在终端运行，将同步清理 Agent 端对应会话）',{title:'删除会话',confirmText:'删除',danger:true}))return;
      const [ok,res]=await post('/api/rooms/delete',{id:room.id});
      if(!ok)return await wsAlert((res&&res.error)||'失败',{title:'删除失败'});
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
  const actions=[
    {id:'act:new',label:'新建会话',hint:'Ctrl+N',run:()=>{hideModal();openNew()}},
    {id:'act:mode',label:'切换讨论 / 干活模式',hint:'/mode',run:()=>{hideModal();if(typeof toggleMode==='function')toggleMode()}},
    {id:'act:search',label:'会话内全文搜索',hint:'Ctrl+F',run:()=>{hideModal();if(typeof openRoomSearch==='function')openRoomSearch()}},
    {id:'act:export',label:'导出当前会话为 Markdown',hint:'.md',run:()=>{hideModal();if(typeof exportRoomMarkdown==='function')exportRoomMarkdown()}},
    {id:'act:side',label:'展开 / 收起右侧详情栏',hint:'Ctrl+\\',run:()=>{hideModal();document.getElementById('sideToggleBtn')?.click()}},
    {id:'act:nav',label:'展开 / 收起左侧栏',hint:'Ctrl+B',run:()=>{hideModal();if(isDesktopNav())setNavCollapsed(!document.body.classList.contains('nav-collapsed'));else document.body.classList.toggle('nav-open')}},
    {id:'act:settings',label:'打开设置',hint:'Ctrl+,',run:()=>{hideModal();document.getElementById('openSettingsBtn')?.click()}},
  ];
  const roomItems=(ROOMS||[]).filter(r=>!r.archived).map(r=>({
    id:'room:'+r.id,label:'会话 · '+r.title,hint:r.id===RID?'当前':'切换',run:()=>{hideModal();if(typeof switchRoom==='function')switchRoom(r.id)},
  }));
  const all=[...roomItems,...actions];
  showModal('<div class="cmd-palette"><input id="cmdPalInput" type="search" placeholder="搜索会话或命令…" aria-label="命令面板"><div id="cmdPalList" class="cmd-pal-list" role="listbox"></div></div>');
  const inp=document.getElementById('cmdPalInput'),list=document.getElementById('cmdPalList');
  let filtered=all,active=0;
  const paint=()=>{
    list.innerHTML=filtered.slice(0,18).map((it,i)=>'<button type="button" class="cmd-pal-item'+(i===active?' active':'')+'" data-pal-idx="'+i+'"><span>'+esc(it.label)+'</span><kbd>'+esc(it.hint)+'</kbd></button>').join('')||'<p class="hint">没有匹配的会话或命令。</p>';
  };
  list.onclick=e=>{const b=e.target.closest('[data-pal-idx]');if(b&&filtered[+b.dataset.palIdx])filtered[+b.dataset.palIdx].run()};
  inp.oninput=()=>{
    const q=inp.value.trim().toLowerCase();
    filtered=q?all.filter(it=>it.label.toLowerCase().includes(q)||it.hint.toLowerCase().includes(q)):all;
    active=0;paint();
  };
  inp.onkeydown=e=>{
    if(e.key==='ArrowDown'){e.preventDefault();if(filtered.length){active=(active+1)%Math.min(18,filtered.length);paint()}}
    else if(e.key==='ArrowUp'){e.preventDefault();if(filtered.length){active=(active-1+Math.min(18,filtered.length))%Math.min(18,filtered.length);paint()}}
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
    postWithDeviceApproval, uiIcon, PERM_LABELS, PERM_GROUPS, HUMAN_ROOM_PERM_GROUPS, groupPermValue, expandGroupedPerms, refreshContacts, pollContacts, loadContactPanel, isLegacyDirectContact, contactStatusLabel, contactChannelLabel, drawRoomIdentity, applyRoomFilters, drawRooms, pollRooms, attachWorkspaceFolderPicker, openProject, openNew, openAgents, showContactsNav
  });
  Object.defineProperties(window, {
    PROJECTS: { configurable: true, get: () => PROJECTS, set: value => { PROJECTS = value; } },
    CONTACTS: { configurable: true, get: () => CONTACTS, set: value => { CONTACTS = value; } },
  });
}
