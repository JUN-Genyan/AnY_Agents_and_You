// Agent 进度放在消息流里，头像可展开公开的进度文本。
const meetAlert=(m,o)=>typeof uiAlert==='function'?uiAlert(m,o):(alert(m),Promise.resolve());
const meetConfirm=(m,o)=>typeof uiConfirm==='function'?uiConfirm(m,o):Promise.resolve(confirm(m));
let lastRun={running:[],queued:0};
const liveCards=new Map();
const PROGRESS_CHEVRON='<svg class="progress-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>';
let progressTicker=0;
function fmtElapsed(s){s=Math.max(0,Math.floor(s||0));return s<60?s+'s':s<3600?Math.floor(s/60)+'m '+s%60+'s':Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m'}
function newAgentProgress(id){
  const name=(agentMeta(id)||{}).label||id;
  const node=document.createElement('details');node.className='agent-progress';node.style.setProperty('--c',agentColor(id));
  node.innerHTML='<summary>'+PROGRESS_CHEVRON+'<span class="progress-who"><span class="progress-dot"></span>'+esc(name)+'</span><span class="progress-label"></span></summary><div class="progress-text"></div>';
  const answerNode=document.createElement('div');answerNode.className='live-answer-preview';answerNode.style.setProperty('--c',agentColor(id));answerNode.hidden=true;
  answerNode.innerHTML='<div class="live-answer-head"><span class="live-answer-dot"></span><span>'+esc(name)+' 正在回复…</span></div><div class="live-answer-body"></div>';
  return {node,label:node.querySelector('.progress-label'),text:node.querySelector('.progress-text'),answerNode,answerBody:answerNode.querySelector('.live-answer-body'),startAt:0};
}
function syncProgressDetail(card){card.node.classList.toggle('no-detail',!card.text.textContent)}
function attachAgentProgress(message,element){
  const active=liveCards.get(message.speaker);
  if(active&&active.answerNode)active.answerNode.remove();
  if(!message.progress&&!message.duration){settleAgentProgress(message.speaker);return}
  const card=active||newAgentProgress(message.speaker);
  liveCards.delete(message.speaker);
  card.node.classList.remove('is-running');card.node.classList.add('is-done');card.node.open=false;
  card.text.textContent=message.progress||'';syncProgressDetail(card);
  card.label.textContent=message.duration?'已工作 '+fmtElapsed(message.duration):'过程';
  const who=[...element.children].find(child=>child.classList.contains('who'));
  if(who)who.after(card.node);else element.prepend(card.node);
}
function settleAgentProgress(ai){
  const card=liveCards.get(ai);if(!card)return;
  liveCards.delete(ai);
  card.node.classList.remove('is-running');
  if(card.answerNode)card.answerNode.remove();
  if(!card.text.textContent)card.node.remove();else{card.node.classList.add('is-done');card.label.textContent=card.startAt?'已工作 '+fmtElapsed((Date.now()-card.startAt)/1000):'过程'}
}
function tickAgentProgress(){
  for(const card of liveCards.values())if(card.startAt)card.label.textContent='工作中 '+fmtElapsed((Date.now()-card.startAt)/1000);
  if(!liveCards.size&&progressTicker){clearInterval(progressTicker);progressTicker=0}
}
function renderLiveAnswer(card,answer){
  if(card.lastAnswer===answer)return;
  card.lastAnswer=answer;
  const now=Date.now();
  const apply=()=>{
    card.renderTimer=null;
    card.lastRenderAt=Date.now();
    if(typeof render==='function')card.answerBody.innerHTML=render(card.lastAnswer||'',true);
    else card.answerBody.textContent=card.lastAnswer||'';
  };
  if(!card.lastRenderAt||now-card.lastRenderAt>=120){
    if(card.renderTimer){clearTimeout(card.renderTimer);card.renderTimer=null}
    apply();
  }else if(!card.renderTimer){
    card.renderTimer=setTimeout(apply,120-(now-card.lastRenderAt));
  }
}
function blindDebateState(running){
  const d=S&&S.debate;
  if(!d||!d.blind_active||d.status!=='running')return {active:false,done:[],pending:[]};
  const done=(d.blind_done||[]).filter(id=>!running.includes(id));
  const pending=(d.blind_pending||[]).filter(id=>!done.includes(id));
  return {active:true,done,pending};
}
function drawLiveCards(running,live){
  const blind=blindDebateState(running);
  const visible=[...running,...blind.done];
  for(const id of liveCards.keys())if(!visible.includes(id))settleAgentProgress(id);
  const atBottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<60;
  for(const id of running){
    let card=liveCards.get(id);
    if(!card){
      card=newAgentProgress(id);card.node.classList.add('is-running');liveCards.set(id,card);feed.appendChild(card.node);feed.appendChild(card.answerNode);
    }else{
      card.node.classList.remove('is-blind-done');card.node.classList.add('is-running');
    }
    const entry=live[id]||{};
    const startAt=Date.now()-(Number(entry.secs)||0)*1000;
    if(!card.startAt||Math.abs(card.startAt-startAt)>3000)card.startAt=startAt;
    const text=entry.details||entry.text;if(text&&card.text.textContent!==text)card.text.textContent=text;
    syncProgressDetail(card);
    const answer=String(entry.answer||'');
    if(answer){
      card.answerNode.hidden=false;
      renderLiveAnswer(card,answer);
    }else{
      card.answerNode.hidden=true;
    }
  }
  const labelOf=x=>(typeof agentMeta==='function'?(agentMeta(x)||{}).label:null)||x;
  const waitText=blind.pending.length?blind.pending.map(labelOf).join('、'):'其他成员';
  for(const id of blind.done){
    let card=liveCards.get(id);
    if(!card){
      card=newAgentProgress(id);liveCards.set(id,card);feed.appendChild(card.node);feed.appendChild(card.answerNode);
    }
    card.node.classList.remove('is-running');card.node.classList.add('is-blind-done');
    card.startAt=0;
    if(card.answerNode)card.answerNode.hidden=true;
    card.label.textContent='已完成首轮独立表态，等待 '+waitText+' 完成后一并公开';
    syncProgressDetail(card);
  }
  tickAgentProgress();
  if(liveCards.size&&!progressTicker)progressTicker=setInterval(tickAgentProgress,1000);
  if(atBottom&&visible.length)feed.scrollTop=feed.scrollHeight;
}
function fmtDur(s){return s<60?s+' 秒':s<3600?Math.floor(s/60)+' 分钟':Math.floor(s/3600)+' 小时 '+Math.floor(s%3600/60)+' 分'}
function drawStatus(){
  const lv=(S&&S.live)||{};
  const running=(S&&S.running)||lastRun.running;
  const rn=running.map(x=>x.startsWith('compact:')?x.slice(8)+' 正在压缩':x==='compact'?'正在压缩':x+' 正在想'+(lv[x]&&lv[x].secs>=60?'（'+fmtDur(lv[x].secs)+'）':''));
  const blind=blindDebateState(running);
  const labelOf=x=>(typeof agentMeta==='function'?(agentMeta(x)||{}).label:null)||x;
  const blindNote=blind.active&&blind.done.length?('已完成首轮独立表态：'+blind.done.map(labelOf).join('、')+'（等待全员完成后一并公开）'):'';
  const stT=document.getElementById('stText');
  if(rn.length){st.classList.add('on');stT.textContent=rn.join('，')+'…'+(blindNote?' · '+blindNote:'')+(lastRun.queued?' · 排队 '+lastRun.queued+' 条':'')}
  else if(blindNote){st.classList.add('on');stT.textContent=blindNote+(lastRun.queued?' · 排队 '+lastRun.queued+' 条':'')}
  else if(lastRun.queued){st.classList.add('on');stT.textContent='队列还有 '+lastRun.queued+' 条'}
  else st.classList.remove('on');
  drawLiveCards(running.filter(id=>!id.startsWith('compact')),lv);
}
// 公告
const annEl=document.getElementById('ann'),annText=document.getElementById('annText'),annEdit=document.getElementById('annEdit'),annTa=document.getElementById('annTa'),annBtn=document.getElementById('annBtn');
let annVal='';
function showAnn(){annText.textContent=annVal.trim()||'（还没写这场会话的目标，点“编辑”写一句：要做成什么）'}
function loadAnn(){if(S&&annEdit.style.display!=='block'){annVal=S.announcement||'';showAnn()}}
annText.onclick=()=>annEl.classList.toggle('open');
annBtn.onclick=()=>{annTa.value=annVal;annEdit.style.display='block';annEl.classList.remove('open');annText.style.display='none';annBtn.style.display='none';annTa.focus()};
function closeEdit(){annEdit.style.display='none';annText.style.display='';annBtn.style.display=''}
document.getElementById('annCancel').onclick=closeEdit;
document.getElementById('annSave').onclick=async()=>{
  try{
    const r=await fetch(api('announcement'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:annTa.value})});
    if(!r.ok)throw 0;annVal=annTa.value;showAnn();closeEdit();poll();
  }catch(e){await meetAlert('目标保存失败（可能超过 16KB）',{title:'保存失败'})}
};

// 看板
const boardList=document.getElementById('boardList'),boardBtn=document.getElementById('boardBtn'),bText=document.getElementById('bText');
let boardSig='';
boardBtn.onclick=()=>annEl.classList.toggle('open');
function drawBoard(){
  const items=(S&&S.board)||[];
  const todo=items.filter(i=>i.kind==='todo'&&!i.done).length;
  boardBtn.textContent='看板'+(items.length?' '+(todo?todo+' 待办':items.length):'');
  const sig=JSON.stringify(items);if(sig===boardSig)return;boardSig=sig;
  const sections=[
    ['todo','待办',items.filter(i=>i.kind==='todo'&&!i.done)],
    ['note','公告',items.filter(i=>i.kind!=='todo')],
    ['done','已完成',items.filter(i=>i.kind==='todo'&&i.done)],
  ];
  boardList.innerHTML=items.length?sections.filter(([, , rows])=>rows.length).map(([key,label,rows])=>
    '<li class="board-section-heading" data-board-section="'+key+'"><strong>'+label+'</strong><span>'+rows.length+'</span></li>'+
    rows.sort((a,b)=>a.id-b.id).map(i=>'<li class="'+(i.done?'done':'')+'" data-id="'+i.id+'">'+
      (i.kind==='todo'?'<input type="checkbox" aria-label="标记待办 #'+i.id+'"'+(i.done?' checked':'')+'>':'<span class="pin" aria-hidden="true">›</span>')+
      '<span class="bt">#'+i.id+' '+esc(i.text)+'<small>'+esc(i.by)+'</small></span><button type="button" class="bx" title="删掉">&times;</button></li>').join('')
  ).join('')
    :'<li class="empty">（空的。你和会里的 AI 都能往这写公告、待办）</li>';
}
async function boardPost(o){const [ok,j]=await post(api('board'),o);if(!ok)await meetAlert(j.error||'失败',{title:'操作失败'});await loadState();poll()}
boardList.onclick=async e=>{
  const li=e.target.closest('li[data-id]');if(!li)return;const id=+li.dataset.id;
  if(e.target.matches('input[type=checkbox]'))boardPost({op:e.target.checked?'done':'undone',id});
  else if(e.target.closest('.bx')&&await meetConfirm('删掉看板条目 #'+id+'？',{title:'删除看板条目',confirmText:'删除',danger:true}))boardPost({op:'del',id});
};
async function boardAdd(){const t=bText.value.trim();if(!t)return;bText.value='';await boardPost({op:'add',kind:document.getElementById('bKind').value,text:t})}
document.getElementById('bAdd').onclick=boardAdd;
bText.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();boardAdd()}});

// 会议状态 / 顶部按钮
const titleEl=document.getElementById('title');
const meetingToolsButton=document.getElementById('sideToggleBtn');
const meetingSide=document.getElementById('side'),meetingSideBg=document.getElementById('sideBg');
const meetingSidePin=document.getElementById('sidePin');
const wideMeetingSide=typeof matchMedia==='function'?matchMedia('(min-width:1100px)'):null;
let meetingSidePinned=(()=>{try{const v=localStorage.getItem('any_side_pinned');return v===null?true:v==='1'}catch(e){return true}})();
function syncMeetingSideLayout(){
  const open=meetingSide.classList.contains('on'),docked=open&&meetingSidePinned&&wideMeetingSide?.matches;
  document.body.classList.toggle('meeting-side-docked',!!docked);
  meetingSideBg.classList.toggle('on',open&&!docked);
  meetingSide.setAttribute('role',docked?'complementary':'dialog');
  if(docked)meetingSide.removeAttribute('aria-modal');else meetingSide.setAttribute('aria-modal','true');
  if(meetingSidePin){
    meetingSidePin.setAttribute('aria-pressed',String(meetingSidePinned));
    meetingSidePin.textContent=meetingSidePinned?'取消固定':'固定';
  }
}
wideMeetingSide?.addEventListener?.('change',syncMeetingSideLayout);
if(meetingSidePin)meetingSidePin.onclick=()=>{meetingSidePinned=!meetingSidePinned;try{localStorage.setItem('any_side_pinned',meetingSidePinned?'1':'0')}catch(e){}syncMeetingSideLayout()};
function setMeetingSide(open){
  const wasOpen=meetingSide.classList.contains('on');
  if(open)document.body.classList.remove('nav-open');
  meetingSide.classList.toggle('on',open);syncMeetingSideLayout();
  meetingSide.inert=!open;meetingToolsButton.setAttribute('aria-expanded',String(open));
  if(open){drawMeetingDetails();document.getElementById('sideX').focus();}
  else if(wasOpen)meetingToolsButton.focus();
}
meetingToolsButton.onclick=()=>setMeetingSide(!meetingSide.classList.contains('on'));
document.getElementById('sideX').onclick=()=>setMeetingSide(false);
meetingSideBg.onclick=()=>setMeetingSide(false);
meetingSide.querySelectorAll('.card').forEach(card=>{
  const heading=card.querySelector('h4'),button=document.createElement('button');
  const label=heading.querySelector('.ct').textContent;
  const initiallyClosed=card.classList.contains('shut');
  button.type='button';button.className='card-fold';button.textContent='⌄';button.setAttribute('aria-label',(initiallyClosed?'展开':'收起')+label);button.setAttribute('aria-expanded',String(!initiallyClosed));
  button.onclick=()=>{const closed=card.classList.toggle('shut');button.setAttribute('aria-expanded',String(!closed));button.setAttribute('aria-label',(closed?'展开':'收起')+label)};
  heading.appendChild(button);
});
meetingSide.addEventListener('click',e=>{const button=e.target.closest('[data-detail-agent]');if(button){const id=button.dataset.detailAgent;setMeetingSide(false);openAi(id)}});
document.addEventListener('keydown',e=>{
  if(document.body.classList.contains('meeting-side-docked'))return;
  if(e.key==='Escape'){
    if(meetingSide.classList.contains('on')){e.preventDefault();setMeetingSide(false)}
  }
  if(e.key==='Tab'&&meetingSide.classList.contains('on')&&!modal.classList.contains('show')){
    const buttons=[...meetingSide.querySelectorAll('button,input,textarea,select,a[href]')].filter(el=>!el.disabled&&el.getClientRects().length);
    const first=buttons[0],last=buttons[buttons.length-1];
    if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}
    else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}
  }
});
function fmtK(n){return n>=1e6?(n/1e6).toFixed(n%1e6?1:0)+'M':Math.round(n/1000)+'k'}
function ctxTitle(x){
  const c=x&&x.ctx;
  if(!c||(!c.used&&!(c.ratio>0)))return '上下文：还没数据（回过一轮话后显示）';
  if(c.used&&c.window){
    const pct=Math.min(100,Math.round(c.used*100/c.window));
    const tag=c.window_source==='reference'?'参考上限 · ':c.window_source==='custom'?'自定义上限 · ':'';
    return '上下文：'+fmtK(c.used)+' / '+fmtK(c.window)+' tokens（'+tag+pct+'% · '+c.time+'）';
  }
  if(c.ratio>0){
    const pct=Math.min(100,Math.round(c.ratio*100));
    return '上下文：'+pct+'%（'+c.time+' 那轮结束时）';
  }
  return '上下文：已用 '+fmtK(c.used)+' tokens · 上限未知（'+c.time+' 那轮结束时）';
}
// ===== 参会者（不止 claude / codex）：颜色、首字母、胶囊 =====
function agentMeta(id){return ((S&&S.agents)||CONTACTS||[]).find(a=>a.id===id)||null}
function isAgent(id){return !!(id&&id!=='你'&&id!=='系统')}
function agentColor(id){const a=agentMeta(id);return (a&&a.color)||'#888'}
function agentLetter(id){const a=agentMeta(id);return (a&&a.letter)||(id||'?').slice(0,1).toUpperCase()}

const quickEl=document.getElementById('quick');
function drawQuick(){          // 输入框上面那排 @：跟着这场会议的参会者走
  if(!quickEl)return;
  const ids=(S&&S.participants)||[];
  const key=ids.join(',');
  if(quickEl.dataset.k===key)return;
  quickEl.dataset.k=key;
  quickEl.innerHTML=[...ids,'用户'].map(id=>{const contact=CONTACTS.find(a=>a.id===id),label=contact&&contact.label||id;return '<button type="button" data-ins="@'+esc(id)+' " data-mention="'+esc(id)+'" aria-pressed="false" title="@'+esc(id)+'">@'+esc(label)+'</button>'}).join('');
  quickEl.querySelectorAll('button').forEach(b=>b.onclick=()=>{
    const t=document.getElementById('ta');if(!t)return;
    t.value=(window.AnYHarness||window.CojamHarness).composerMention(t.value,S,b.dataset.mention).text;
    t.dispatchEvent(new Event('input',{bubbles:true}));t.focus();
  });
}
const AG_DRV={cli:'命令行程序',acp:'ACP 常驻协议',http:'网页服务',bridge:'桥接 Harness 服务',external:'在它自己的界面里',claude:'Claude Code 命令行',codex:'Codex 常驻服务'};
let agCat=null;
function wrapupTarget(){
  if(!S||!S.meeting)return null;
  if(Object.prototype.hasOwnProperty.call(S,'wrapup_target'))return S.wrapup_target||null;
  const parts=S.participants||[];
  const candidates=['claude','codex'].filter(id=>parts.includes(id)).concat(parts.filter(id=>id!=='claude'&&id!=='codex'));
  for(const id of candidates){
    if((agentMeta(id)||{}).kind==='user')continue;
    if(S.ais&&S.ais[id]&&S.permissions?.[id]?.work!==false)return id;
  }
  return null;
}
function drawState(){
  window.refreshRouting?.();
  drawRoomIdentity();
  const has=S&&S.meeting;
  document.getElementById('bAgents').disabled=!has;document.getElementById('ta').disabled=!has;document.getElementById('send').disabled=!has;
  const wd=has?(S.workdir||''):'',other=has&&wd&&wd!==S.default_workdir;
  const wdName=wd.replace(/[\\/]+$/,'').split(/[\\/]/).pop();
  AnyDOM.text(titleEl, has ? S.title : '会议室', other ? wdName : '');
  titleEl.title=wd;
  document.getElementById('wd').textContent=has?'📁 '+wd:'';
  drawRooms();
  drawQuick();
  const wrapBtn=document.getElementById('bWrap');
  const wrapId=wrapupTarget();
  const wrapAi=wrapId&&S&&S.ais&&S.ais[wrapId];
  const wrapLabel=wrapId?((agentMeta(wrapId)||{}).label||wrapId):'';
  wrapBtn.disabled=!has||!wrapAi||wrapAi.handed_off||wrapAi.busy;
  if(!has)wrapBtn.title='请先打开一个会话';
  else if(!wrapAi)wrapBtn.title='需要至少一位开启「允许干活」权限的 AI 成员才能整理并落盘';
  else if(wrapAi.handed_off)wrapBtn.title=wrapLabel+' 当前在终端里，请先收回后再落盘';
  else if(wrapAi.busy)wrapBtn.title=wrapLabel+' 正在处理中，请稍候再落盘';
  else wrapBtn.title='由 '+wrapLabel+' 整理本场结论并落盘';
  const work=!!(has&&S.mode==='work');
  document.body.classList.toggle('work',work);
  document.getElementById('bRename').disabled=!has;
  drawDebate();
  syncUndo();
  loadAnn();
  drawBoard();
  drawStops();
  drawClaims();
  drawMeetingDetails();
  if(typeof syncHarnessUi==='function')syncHarnessUi();
}
function joinWorkdirPath(base,rel){
  if(!base||!rel)return '';
  if(/^[a-zA-Z]:[\\/]|^\//.test(rel))return rel;
  const sep=base.includes('\\')?'\\':'/';
  return base.replace(/[\\/]+$/,'')+sep+rel.replace(/^[\\/]+/,'').replace(/[\\/]/g,sep);
}
function pathActionsHtml(targetPath,isDir){
  if(!targetPath)return '';
  const hasDesktop=typeof window!=='undefined'&&window.anyDesktop&&typeof window.anyDesktop.openPath==='function';
  return '<div class="path-actions">'
    +'<button type="button" data-copy-path="'+esc(targetPath)+'">复制路径</button>'
    +(hasDesktop?'<button type="button" data-open-path="'+esc(targetPath)+'">'+(isDir?'打开目录':'定位文件')+'</button>':'')
    +(hasDesktop&&isDir&&typeof window.anyDesktop.openTerminal==='function'?'<button type="button" data-open-terminal="'+esc(targetPath)+'">终端打开</button>':'')
    +'</div>';
}
function drawMeetingDetails(){
  const state=S||{},ais=Object.entries(state.ais||{}),empty=text=>'<p class="hint">'+esc(text)+'</p>';
  const label=id=>(agentMeta(id)||{}).label||id;
  const put=(id,html)=>{const el=document.getElementById(id);if(el&&el.innerHTML!==html)el.innerHTML=html};
  const git=state.git;
  put('envBox',state.workdir?'<p class="detail-path">'+esc(state.workdir)+'</p>'+pathActionsHtml(state.workdir,true)+'<p class="hint">'+(git?'分支 '+esc(git.branch)+' · '+esc(git.changed)+' 处未提交改动'+(git.track?' · '+esc(git.track):''):'此工作目录未提供 Git 状态')+'</p>':empty('尚未选择会议工作目录。'));
  put('ctxBox',ais.map(([id,x])=>'<div class="detail-agent"><b>'+esc(label(id))+'</b><p class="hint">'+esc(ctxTitle(x))+'</p><button data-detail-agent="'+esc(id)+'">模型与执行端</button></div>').join('')||empty('邀请 Agent 后可查看其上下文状态。'));
  const steps=(state.steps||[]).filter(step=>!step.undone&&step.files&&step.files.length);
  const files=steps.slice(-8).reverse().map(step=>'<div class="detail-agent"><b>'+esc(label(step.ai))+' · 第 '+esc(step.seq)+' 步</b>'+step.files.map(file=>{const full=joinWorkdirPath(state.workdir,file.path);return '<div class="detail-file-row"><p class="detail-path">'+esc(file.st)+' · '+esc(file.path)+'</p>'+pathActionsHtml(full||file.path,false)+'</div>'}).join('')+'</div>').join('');
  put('outBox',files||empty('暂无已记录的文件改动；共享附件请在消息中查看。'));
  document.getElementById('outN').textContent=steps.length?steps.length+' 步':'';
  document.getElementById('claimN').textContent=(state.claims||[]).length||'';
  if(typeof drawSideAgentsPane==='function')drawSideAgentsPane();
}
meetingSide?.addEventListener?.('click',async e=>{
  const copyBtn=e.target.closest?.('[data-copy-path]');
  if(copyBtn){
    const val=copyBtn.dataset.copyPath;
    try{await navigator.clipboard?.writeText?.(val);const old=copyBtn.textContent;copyBtn.textContent='已复制';setTimeout(()=>{if(copyBtn.isConnected)copyBtn.textContent=old},1400);}catch{}
    return;
  }
  const openBtn=e.target.closest?.('[data-open-path]');
  if(openBtn){window.anyDesktop?.openPath?.(openBtn.dataset.openPath).catch(()=>{});return;}
  const termBtn=e.target.closest?.('[data-open-terminal]');
  if(termBtn){window.anyDesktop?.openTerminal?.(termBtn.dataset.openTerminal).catch(()=>{});return;}
});
function openRename(rid,title,after=loadState){
  setMeetingSide(false);
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const finish=()=>{if(canBack)popModalBack();else hideModal();};
  showModal((canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="renameBack">← 返回</button><h3>修改会话名称</h3><button type="button" id="renameClose" aria-label="关闭">×</button></div>':'<h3>修改会话名称</h3>')+'<form id="renameForm"><label>会话名称<input id="renameTitle" maxlength="60" required></label><p class="form-error" role="alert"></p><div class="btns"><button type="button" id="renameCancel">取消</button><button class="pri" type="submit">保存</button></div></form>');
  const form=document.getElementById('renameForm'),input=document.getElementById('renameTitle'),submit=form.querySelector('[type=submit]');
  input.value=title;input.focus();input.select();
  if(canBack&&document.getElementById('renameBack'))document.getElementById('renameBack').onclick=()=>popModalBack();
  if(document.getElementById('renameClose'))document.getElementById('renameClose').onclick=hideModal;
  document.getElementById('renameCancel').onclick=finish;
  form.onsubmit=async e=>{
    e.preventDefault();if(submit.disabled)return;submit.disabled=true;
    const [ok,j]=await post('/api/r/'+encodeURIComponent(rid)+'/rename',{title:input.value});
    submit.disabled=false;
    if(!ok){form.querySelector('.form-error').textContent=j.error||'保存失败';return}
    if(document.getElementById('renameForm')!==form)return pollRooms();
    if(rid===RID)await loadState();await pollRooms();
    if(canBack)popModalBack();
    else{hideModal();if(after!==loadState)await after();}
  };
}
document.getElementById('bRename').onclick=()=>{if(S&&S.meeting===RID)openRename(RID,S.title)};

function exportRoomMarkdown(){
  if(!S||!S.meeting)return;
  const msgs=Object.values(msgById||{}).filter(m=>m&&!m.recalled).sort((a,b)=>Number(a.id)-Number(b.id));
  const lines=['# '+(S.title||S.meeting),''];
  if(S.announcement&&S.announcement.trim()){
    lines.push('> 目标：'+S.announcement.trim().replace(/\n+/g,' '),'');
  }
  if(S.workdir)lines.push('- 工作目录：`'+S.workdir+'`');
  lines.push('- 导出时间：'+new Date().toLocaleString(),'','---','');
  for(const m of msgs){
    const label=(typeof agentMeta==='function'?(agentMeta(m.speaker)||{}).label:null)||m.speaker;
    lines.push('### '+label+(m.time?' ('+m.time+')':''),'');
    if(m.text)lines.push(m.text,'');
  }
  const blob=new Blob([lines.join('\n')],{type:'text/markdown;charset=utf-8'});
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  const safeName=(S.title||S.meeting).replace(/[\\/:*?"<>|]+/g,'_').slice(0,48)||'session';
  a.href=url;a.download=safeName+'.md';
  document.body.appendChild(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
const sideActionsBar=document.querySelector('#side .side-actions');
if(sideActionsBar&&!document.getElementById('bExportMd')){
  const expBtn=document.createElement('button');
  expBtn.type='button';expBtn.id='bExportMd';expBtn.textContent='导出 MD';expBtn.title='将本场会话记录导出为 Markdown 文件';
  expBtn.onclick=exportRoomMarkdown;
  sideActionsBar.appendChild(expBtn);
}

const debateBtn=document.getElementById('debateBtn');
const debateBarOpen=new Map();
let lastDebateBarSig='', lastSideDebateSig='';
function isDebateActive(d){return !!(d&&d.topic&&['running','summarizing'].includes(d.status))}
function isDebateBarOpen(){return !!(RID&&debateBarOpen.get(RID))}
function setSideDebateExpanded(open){
  const card=document.getElementById('sideDebateCard');
  if(!card)return;
  card.classList.toggle('shut',!open);
  const fold=card.querySelector?.('.card-fold');
  if(fold){
    fold.setAttribute('aria-expanded',String(!!open));
    fold.setAttribute('aria-label',(open?'收起':'展开')+'论道记录');
  }
}
function setDebateBarOpen(open){
  if(!RID)return;
  const d=S&&S.debate;
  if(d&&d.topic&&!isDebateActive(d)){
    if(open){
      if(typeof openInspectorTab==='function')openInspectorTab('board');
      else if(typeof setMeetingSide==='function')setMeetingSide(true);
      drawSideDebate(d);
      setSideDebateExpanded(true);
      document.getElementById('sideDebateCard')?.scrollIntoView?.({block:'nearest',behavior:'smooth'});
    }else{
      setSideDebateExpanded(false);
    }
    return;
  }
  debateBarOpen.set(RID,!!open);
  lastDebateBarSig='';
  drawDebateBar(d);
}
function canContinueDebate(){
  return !!(S&&S.meeting===RID&&!S.archived&&['completed','cancelled','failed','interrupted'].includes(S.debate?.status));
}
function canResumeDebate(){
  return !!(S&&S.meeting===RID&&!S.archived&&(S.debate?.can_resume||['cancelled','failed','interrupted'].includes(S.debate?.status)));
}
function debateCheckpointText(d,label){
  const cp=d&&d.checkpoint;
  if(!cp)return '';
  const bits=[];
  if(cp.stage==='summarizing'){
    bits.push('断点：总结阶段'+(d.moderator?'（主持人 '+label(d.moderator)+'）':''));
  }else{
    const roundNo=(Number(cp.round)||0)+1;
    bits.push('断点：第 '+roundNo+' 轮'+(cp.stage==='blind'?'（独立盲发）':''));
    if(Array.isArray(cp.done)&&cp.done.length)bits.push('已完成 '+cp.done.map(label).join('、'));
  }
  if(Array.isArray(cp.failed_agents)&&cp.failed_agents.length)bits.push('未完成 '+cp.failed_agents.map(label).join('、'));
  return bits.join(' · ');
}
async function requestDebateFinish(){
  const rid=RID;if(!S||S.meeting!==rid)return;
  debateBtn.disabled=true;
  const barFin=document.getElementById('debateBarFinish');
  if(barFin)barFin.disabled=true;
  const [ok,j]=await post(api('debate/finish'),{});
  if(rid!==RID)return;
  if(!ok){await meetAlert(j.error||'操作失败',{title:'操作失败'});drawDebate();return}
  S.debate=j.debate;drawDebate();poll();
}
function debateRoundSummary(d){
  if(!d)return '';
  const done=Number(d.completed_rounds)||0, eff=Number(d.effective_rounds)||0;
  const minEff=d.min_effective_rounds, max=d.max_rounds;
  const head=d.status==='running'?'第 '+(done+1)+(max!=null?'/'+max:'')+' 轮':(d.status==='summarizing'?'总结中 · '+done+' 轮':done+(max!=null?'/'+max:'')+' 轮');
  if(minEff!=null)return head+' · 有效 '+eff+'/'+minEff+' 轮';
  if(eff>0&&eff!==done)return head+' · 有效 '+eff+' 轮';
  return head;
}
function debateMetaParts(d,label){
  const metaParts=[];
  if(Array.isArray(d.participants)&&d.participants.length)metaParts.push('参辩：'+d.participants.map(label).join('、'));
  if(d.moderator)metaParts.push('总结：'+label(d.moderator));
  const roundBits=['已完成 '+(Number(d.completed_rounds)||0)+' 轮'];
  if(d.min_effective_rounds!=null)roundBits.push('有效 '+(Number(d.effective_rounds)||0)+'/'+d.min_effective_rounds+' 轮');
  else if(d.effective_rounds)roundBits.push('有效 '+d.effective_rounds+' 轮');
  roundBits.push('最少 '+(Number(d.min_rounds)||0)+' 轮');
  if(d.max_rounds!=null)roundBits.push('最多 '+d.max_rounds+' 轮');
  metaParts.push(roundBits.join(' · '));
  metaParts.push('首轮盲发：'+(d.blind_first===false?'关':'开'));
  return metaParts;
}
function drawDebateBar(d){
  const bar=document.getElementById('debateBar');
  if(!bar)return;
  if(!(S&&S.meeting===RID&&isDebateActive(d))){
    lastDebateBarSig='';bar.hidden=true;bar.innerHTML='';return;
  }
  bar.hidden=false;
  const open=isDebateBarOpen();
  const label=id=>(typeof agentMeta==='function'&&(agentMeta(id)||{}).label)||id;
  const running=typeof lastRun!=='undefined'&&Array.isArray(lastRun?.running)?lastRun.running:[];
  const blindDone=(d.status==='running'&&d.blind_active&&Array.isArray(d.blind_done))?d.blind_done.filter(id=>!running.includes(id)):[];
  const blindPending=(d.status==='running'&&d.blind_active&&Array.isArray(d.blind_pending))?d.blind_pending.filter(id=>!blindDone.includes(id)):[];
  const retrying=Array.isArray(d.retrying)?d.retrying:[];
  const sig=JSON.stringify([RID,open,d.topic,d.status,d.completed_rounds,d.effective_rounds,d.min_rounds,d.max_rounds,d.min_effective_rounds,d.blind_first,d.finish_requested,d.moderator,d.feedback,d.participants,blindDone,blindPending,retrying,!!S.archived]);
  if(sig===lastDebateBarSig)return;
  const prevTopic=bar.querySelector?.('.debate-bar-topic-full');
  const prevScroll=prevTopic?prevTopic.scrollTop:0;
  lastDebateBarSig=sig;
  const statusMap={running:['is-running','论道中'],summarizing:['is-running','总结中']};
  const [badgeCls,badgeText]=statusMap[d.status]||['is-muted',d.status||'论道'];
  const firstLine=(String(d.topic).trim().split(/\r?\n/)[0]||'').trim();
  const roundText=debateRoundSummary(d);
  const blindText=blindDone.length?' · 已完成 '+blindDone.map(label).join('、')+'（等 '+(blindPending.length?blindPending.map(label).join('、'):'其他成员')+'）':'';
  const retryText=retrying.length?' · 自动重试 '+retrying.map(r=>label(r.ai)+' ('+r.attempt+'/'+r.max_retries+')').join('、'):'';
  const acts=[];
  if(d.status==='running')acts.push('<button type="button" id="debateBarFinish" class="debate-bar-act"'+(d.finish_requested?' disabled':'')+'>'+(d.finish_requested?'等待总结':'结束并总结')+'</button>');
  acts.push('<button type="button" id="debateBarToggle" class="debate-bar-toggle" aria-expanded="'+(open?'true':'false')+'">'+(open?'收起':'展开')+'<svg class="debate-bar-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>');
  const metaParts=debateMetaParts(d,label);
  bar.classList.toggle('is-open',open);
  bar.innerHTML='<div class="debate-bar-head">'
    +'<button type="button" class="debate-bar-summary" aria-expanded="'+(open?'true':'false')+'">'
    +'<span class="debate-bar-badge '+badgeCls+'">'+esc(badgeText)+'</span>'
    +'<span class="debate-bar-rounds">'+esc(roundText+blindText+retryText)+'</span>'
    +'<span class="debate-bar-topic">'+esc(firstLine)+'</span>'
    +'</button>'
    +'<div class="debate-bar-actions">'+acts.join('')+'</div>'
    +'</div>'
    +'<div class="debate-bar-body"'+(open?'':' hidden')+'>'
    +'<div class="debate-bar-meta">'+esc(metaParts.join(' ｜ '))+'</div>'
    +'<div class="debate-bar-topic-full">'+esc(d.topic)+'</div>'
    +(d.feedback?'<div class="debate-bar-feedback"><b>补充反馈：</b>'+esc(d.feedback)+'</div>':'')
    +'</div>';
  const nextTopic=bar.querySelector?.('.debate-bar-topic-full');
  if(nextTopic&&prevScroll)nextTopic.scrollTop=prevScroll;
  const sumBtn=bar.querySelector?.('.debate-bar-summary'),togBtn=bar.querySelector?.('#debateBarToggle');
  if(sumBtn)sumBtn.onclick=()=>setDebateBarOpen(!isDebateBarOpen());
  if(togBtn)togBtn.onclick=()=>setDebateBarOpen(!isDebateBarOpen());
  const finBtn=bar.querySelector?.('#debateBarFinish');if(finBtn)finBtn.onclick=requestDebateFinish;
}
function latestDebateSummaryMessage(){
  return Object.values(msgById||{}).filter(m=>m&&!m.recalled&&m.origin==='debate-summary').sort((a,b)=>Number(b.id)-Number(a.id))[0]||null;
}
function drawSideDebate(d){
  const card=document.getElementById('sideDebateCard');
  const box=document.getElementById('sideDebateBox');
  const statusEl=document.getElementById('sideDebateStatus');
  if(!card||!box)return;
  const finished=!!(S&&S.meeting===RID&&d&&d.topic&&!isDebateActive(d));
  if(!finished){
    lastSideDebateSig='';card.hidden=true;box.innerHTML='';if(statusEl)statusEl.textContent='';return;
  }
  const label=id=>(typeof agentMeta==='function'&&(agentMeta(id)||{}).label)||id;
  const summaryMsg=latestDebateSummaryMessage();
  const sig=JSON.stringify([RID,d.topic,d.status,d.completed_rounds,d.effective_rounds,d.min_rounds,d.max_rounds,d.min_effective_rounds,d.blind_first,d.moderator,d.feedback,d.participants,d.can_resume,d.checkpoint,d.last_error,!!S.archived,summaryMsg?summaryMsg.id:null]);
  card.hidden=false;
  if(sig===lastSideDebateSig)return;
  lastSideDebateSig=sig;
  const statusMap={completed:['is-done','已总结'],cancelled:['is-muted','已取消'],interrupted:['is-muted','已中断'],failed:['is-warn','未完成']};
  const [badgeCls,badgeText]=statusMap[d.status]||['is-muted',d.status||'已结束'];
  const roundText=debateRoundSummary(d);
  if(statusEl)statusEl.textContent=badgeText+' · '+roundText;
  const metaParts=debateMetaParts(d,label);
  const cpText=debateCheckpointText(d,label);
  const errText=d.last_error&&d.last_error.message?(d.last_error.ai?label(d.last_error.ai)+'：':'')+d.last_error.message:'';
  const resumable=canResumeDebate();
  const actions=[];
  if(summaryMsg)actions.push('<button type="button" id="sideDebateJumpSummary">定位到总结</button>');
  if(resumable)actions.push('<button type="button" id="sideDebateResume" class="pri">从断点恢复</button>');
  if(canContinueDebate())actions.push('<button type="button" id="sideDebateContinue"'+(resumable?'':' class="pri"')+'>继续论道</button>');
  box.innerHTML='<div class="side-debate-status-row"><span class="debate-bar-badge '+badgeCls+'">'+esc(badgeText)+'</span><span class="side-debate-rounds">'+esc(roundText)+'</span></div>'
    +'<div class="side-debate-meta">'+esc(metaParts.join(' ｜ '))+'</div>'
    +(cpText||errText?'<div class="side-debate-checkpoint">'+(cpText?'<div>'+esc(cpText)+'</div>':'')+(errText?'<div class="side-debate-error">'+esc(errText)+'</div>':'')+'</div>':'')
    +'<div class="side-debate-topic">'+esc(d.topic)+'</div>'
    +(d.feedback?'<div class="side-debate-feedback"><b>补充反馈：</b>'+esc(d.feedback)+'</div>':'')
    +(actions.length?'<div class="side-debate-actions">'+actions.join('')+'</div>':'');
  const jumpBtn=box.querySelector?.('#sideDebateJumpSummary');
  if(jumpBtn&&summaryMsg)jumpBtn.onclick=()=>{
    const node=feed.querySelector('.msg[data-id="'+summaryMsg.id+'"]');
    if(node){
      if(!document.body?.classList?.contains('meeting-side-docked')&&typeof setMeetingSide==='function')setMeetingSide(false);
      node.scrollIntoView({block:'center',behavior:'smooth'});
      node.classList.add('flash');
      setTimeout(()=>node.classList.remove('flash'),1200);
    }
  };
  const resumeBtn=box.querySelector?.('#sideDebateResume');
  if(resumeBtn)resumeBtn.onclick=openDebateResume;
  const contBtn=box.querySelector?.('#sideDebateContinue');
  if(contBtn)contBtn.onclick=openDebateContinue;
}
function drawDebate(){
  const d=S&&S.debate,active=isDebateActive(d);
  debateBtn.disabled=!(S&&S.meeting)||!!(active&&(d.finish_requested||d.status==='summarizing'));
  debateBtn.textContent=!active?'多AI论道':d.status==='summarizing'?'正在总结':d.finish_requested?'等待总结':'结束并总结';
  debateBtn.title=active?d.topic+' · '+debateRoundSummary(d):'多轮论道：让多位 AI 先各自独立表达观点，再交叉反驳并总结结论';
  debateBtn.classList.toggle('is-debating',!!active);
  drawDebateBar(d);
  drawSideDebate(d);
  let resumeBtn=document.getElementById('debateResumeBtn');
  let button=document.getElementById('debateContinueBtn');
  let message;
  const resumable=canResumeDebate();
  if(canContinueDebate()){
    message=Object.values(msgById).filter(m=>m&&!m.recalled).sort((a,b)=>Number(b.id)-Number(a.id)).find(m=>m.origin==='debate-summary'||m.origin==='debate'||
      (m.speaker==='系统'&&/^论道未完成/.test(m.text||'')));
  }
  const anchor=message&&feed.querySelector('.msg[data-id="'+message.id+'"]');
  if(!anchor){resumeBtn?.remove();button?.remove();return}
  if(resumable){
    if(!resumeBtn){
      resumeBtn=document.createElement('button');resumeBtn.type='button';resumeBtn.id='debateResumeBtn';
      resumeBtn.className='composer-chip debate-resume-chip';resumeBtn.textContent='从断点恢复';resumeBtn.onclick=openDebateResume;
    }
    resumeBtn.title='从中断位置继续「'+d.topic+'」，无需重新填写反馈';
    if(resumeBtn.parentElement!==anchor)anchor.appendChild(resumeBtn);
  }else{
    resumeBtn?.remove();
  }
  if(!button){
    button=document.createElement('button');button.type='button';button.id='debateContinueBtn';
    button.className='composer-chip';button.textContent='继续论道';button.onclick=openDebateContinue;
  }
  button.title='对「'+d.topic+'」补充反馈或新回答后继续论道';
  if(button.parentElement!==anchor)anchor.appendChild(button);
}
debateBtn.onclick=async()=>{
  const rid=RID;if(!S||S.meeting!==rid)return;
  const d=S.debate;
  if(d&&d.status==='running'){await requestDebateFinish();return;}
  const ids=(S.participants||[]).filter(id=>(agentMeta(id)||{}).kind!=='user'&&S.permissions?.[id]?.read&&S.permissions?.[id]?.post&&!S.ais?.[id]?.handed_off);
  const label=id=>(agentMeta(id)||{}).label||id;
  if(!ids.length){meetAlert('请先邀请能读消息和发言的 Agent。',{title:'无法开始论道'});return;}
  const debateCanBack=typeof hasModalBack==='function'&&hasModalBack();
  showModal((debateCanBack?'<div class="connection-heading"><button type="button" class="modal-back" id="debateBack">← 返回</button><h3>开始论道</h3></div>':'<h3>开始论道</h3>')+'<form id="debateForm"><label>议题<textarea name="topic" required placeholder="要讨论什么？"></textarea></label><div class="debate-rounds has-effective"><label>最少轮数<input name="minimum" type="number" min="0" step="1" value="0" required></label><label>最少有效轮数<input name="min_effective_rounds" type="number" min="0" step="1" value="" placeholder="留空不需要"></label><label>最多轮数<input name="maximum" type="number" min="0" step="1" value="3" placeholder="留空不限"></label></div><label class="contact-pick debate-blind-opt"><input type="checkbox" name="blind_first" checked>首轮独立盲发（互不可见，全员完成后一并公开）</label><p class="hint">开启首轮盲发时，第 1 轮各参辩 Agent 并行独立表态，全员完成后一并公开；第 2 轮起交叉反驳。「最少轮数」只是最低进行次数，「最少有效轮数」用于防止过早拟合后集体跳过，至少一人有实质发言才计 1 轮有效；两项门槛数值都不会告知 Agent，达标前系统会要求继续提出新反驳或边界点。两项门槛达成后才开放共识收尾，此后全员跳过会视为无异议。最多填 0 时直接总结，留空不限。</p><fieldset class="debate-agents"><legend>参辩成员</legend>'+ids.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'" checked>'+esc(label(id))+'</label>').join('')+'</fieldset><label>总结由谁负责<select name="moderator" required></select></label><p class="form-error" role="alert"></p><div class="btns"><button type="button" id="debateCancel">取消</button><button class="pri" type="submit">开始论道</button></div></form>');
  const debateBack=document.getElementById('debateBack');
  if(debateBack&&typeof popModalBack==='function')debateBack.onclick=popModalBack;
  const form=document.getElementById('debateForm'),moderator=form.elements.namedItem('moderator'),submit=form.querySelector('[type=submit]');
  if (!window.__debateDefs) {
    window.__debateDefs = 1;
    fetch('/api/settings/connection').then(r => r.json()).then(j => {
      const g = (j && j.global) || {};
      const minI = form.elements.namedItem('minimum'), maxI = form.elements.namedItem('maximum');
      if (minI && g.debate_min_rounds != null && minI.value === '0') minI.value = String(g.debate_min_rounds);
      if (maxI && g.debate_max_rounds != null && maxI.value === '3') maxI.value = Number(g.debate_max_rounds) === 0 ? '' : String(g.debate_max_rounds);
    }).catch(() => {});
  }
  const selected=()=>[...form.querySelectorAll('input[name=participant]:checked')].map(i=>i.value);
  const sync=()=>{
    const prev=moderator.value,participants=selected();
    moderator.innerHTML=participants.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
    if(participants.includes(prev))moderator.value=prev;
  };
  form.onchange=sync;sync();
  document.getElementById('debateCancel').onclick=hideModal;
  form.elements.namedItem('topic').focus();
  form.onsubmit=async e=>{
    e.preventDefault();if(rid!==RID||submit.disabled)return;
    const f=new FormData(form),max=f.get('maximum');submit.disabled=true;
    const blindEl=form.elements.namedItem&&form.elements.namedItem('blind_first');
    const minEffEl=form.elements.namedItem&&form.elements.namedItem('min_effective_rounds');
    const payload={topic:f.get('topic'),participants:selected(),min_rounds:Number(f.get('minimum')),max_rounds:max===''?null:Number(max),moderator:moderator.value};
    if(minEffEl){const raw=String(minEffEl.value??'').trim();payload.min_effective_rounds=raw===''?null:Number(raw);}
    if(blindEl)payload.blind_first=!!blindEl.checked;
    if(S.debate?.can_resume){
      const checkpoint=S.debate.resume_id;
      if(!await meetConfirm('上次论道还有断点。重新讨论将放弃断点，已完成的成员可能再次调用。',{title:'重新讨论？',confirmText:'放弃断点并重开'})||rid!==RID){submit.disabled=false;return}
      payload.replace_checkpoint=checkpoint;
    }
    const [ok,j]=await post(api('debate/start'),payload);
    submit.disabled=false;
    if(!ok){form.querySelector('.form-error').textContent=j.error||'启动失败';return}
    if(document.getElementById('debateForm')===form)hideModal();
    if(rid===RID){S.debate=j.debate;drawDebate();poll()}
  };
};
function openDebateResume(){
  const rid=RID;if(!canResumeDebate())return;
  const d=S.debate;
  const ids=(S.participants||[]).filter(id=>(agentMeta(id)||{}).kind!=='user'&&S.permissions?.[id]?.read&&S.permissions?.[id]?.post&&!S.ais?.[id]?.handed_off);
  const label=id=>(agentMeta(id)||{}).label||id;
  if(!ids.length){meetAlert('请先邀请能读消息和发言的 Agent。',{title:'无法恢复论道'});return;}
  const prevSet=new Set((d.participants||[]).filter(id=>ids.includes(id)));
  const failedSet=new Set((d.checkpoint&&Array.isArray(d.checkpoint.failed_agents))?d.checkpoint.failed_agents:[]);
  const checked=id=>prevSet.size?prevSet.has(id):true;
  const cpText=debateCheckpointText(d,label);
  const errText=d.last_error&&d.last_error.message?(d.last_error.ai?label(d.last_error.ai)+'：':'')+d.last_error.message:'';
  const isSummaryStage=d.checkpoint&&d.checkpoint.stage==='summarizing';
  showModal('<h3>从断点恢复论道</h3>'
    +'<p class="hint">原议题：'+esc(d.topic)+'（已完成 '+esc(d.completed_rounds)+' 轮'+(d.max_rounds!=null?'/'+esc(d.max_rounds)+' 轮':'')+'）</p>'
    +(cpText||errText?'<div class="side-debate-checkpoint">'+(cpText?'<div>'+esc(cpText)+'</div>':'')+(errText?'<div class="side-debate-error">上次失败：'+esc(errText)+'</div>':'')+'</div>':'')
    +'<form id="debateResumeForm">'
    +(d.candidates||[]).map(c=>'<label class="contact-pick"><input type="checkbox" name="adopt" value="'+Number(c.id)+'">采用 '+esc(label(c.agent))+' 已公开的补交发言 #'+Number(c.id)+'，跳过本轮重跑</label>').join('')
    +'<fieldset class="debate-agents"><legend>参辩成员（可取消勾选离线成员）</legend>'
    +ids.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'"'+(checked(id)?' checked':'')+'>'+esc(label(id))+(failedSet.has(id)?'<span class="debate-agent-tag">上次失败</span>':'')+'</label>').join('')
    +'</fieldset>'
    +'<label>总结由谁负责<select name="moderator" required></select></label>'
    +(isSummaryStage?'':'<label class="contact-pick debate-blind-opt"><input type="checkbox" name="finish_now">跳过剩余轮次，直接由主持人总结</label>')
    +'<p class="hint">已完成的本轮发言会自动保留，不会重复调用；如需剔除掉线成员，取消勾选即可。若仅剩 1 位在线成员，请勾选“直接由主持人总结”。</p>'
    +'<p class="form-error" role="alert"></p>'
    +'<div class="btns"><button type="button" id="debateResumeCancel">取消</button><button class="pri" type="submit">立即恢复</button></div>'
    +'</form>');
  const form=document.getElementById('debateResumeForm'),moderator=form.elements.namedItem('moderator'),submit=form.querySelector('[type=submit]');
  const selected=()=>[...form.querySelectorAll('input[name=participant]:checked')].map(i=>i.value);
  const sync=(prefer='')=>{
    const prev=prefer||moderator.value,participants=selected();
    moderator.innerHTML=participants.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
    if(participants.includes(prev))moderator.value=prev;
  };
  form.onchange=()=>sync();sync(d.moderator||'');
  document.getElementById('debateResumeCancel').onclick=hideModal;
  form.onsubmit=async e=>{
    e.preventDefault();if(rid!==RID||submit.disabled)return;
    submit.disabled=true;
    const finishEl=form.elements.namedItem&&form.elements.namedItem('finish_now');
    const payload={participants:selected(),moderator:moderator.value,finish_now:!!(finishEl&&finishEl.checked)};
    if(d.resume_id)payload.resume_id=d.resume_id;
    if(d.candidates?.length)payload.adopt=new FormData(form).getAll('adopt').map(Number);
    const [ok,j]=await post(api('debate/resume'),payload);
    submit.disabled=false;
    if(!ok){form.querySelector('.form-error').textContent=j.error||'恢复论道失败';return}
    if(document.getElementById('debateResumeForm')===form)hideModal();
    if(rid===RID){S.debate=j.debate;drawDebate();poll()}
  };
}
function openDebateContinue(){
  const rid=RID;if(!canContinueDebate())return;
  const d=S.debate;
  const ids=(S.participants||[]).filter(id=>(agentMeta(id)||{}).kind!=='user'&&S.permissions?.[id]?.read&&S.permissions?.[id]?.post&&!S.ais?.[id]?.handed_off);
  const label=id=>(agentMeta(id)||{}).label||id;
  if(!ids.length){meetAlert('请先邀请能读消息和发言的 Agent。',{title:'无法继续论道'});return;}
  const prevSet=new Set((d.participants||[]).filter(id=>ids.includes(id)));
  const checked=id=>prevSet.size?prevSet.has(id):true;
  showModal('<h3>继续论道</h3><p class="hint">原议题：'+esc(d.topic)+'（已辩 '+esc(d.completed_rounds)+' 轮'+(d.effective_rounds?'，有效 '+esc(d.effective_rounds)+' 轮':'')+'）</p><form id="debateContinueForm"><label>你的反馈或新回答<textarea name="feedback" required placeholder="对刚才的结论哪里不满意？写下你的新回答、补充条件或追问方向…"></textarea></label><div class="debate-rounds has-effective"><label>再辩最少轮数<input name="minimum" type="number" min="0" step="1" value="1" required></label><label>再辩最少有效轮数<input name="min_effective_rounds" type="number" min="0" step="1" value="" placeholder="留空不需要"></label><label>再辩最多轮数<input name="maximum" type="number" min="0" step="1" value="3" placeholder="留空不限"></label></div><label class="contact-pick debate-blind-opt"><input type="checkbox" name="blind_first" checked>再辩首轮独立盲发（全员完成后一并公开）</label><p class="hint">填写「再辩最少有效轮数」后，达标前禁止跳过，即使没有异议也须找反例或边界点补充；留空则按常规跳过。</p><fieldset class="debate-agents"><legend>参辩成员</legend>'+ids.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'"'+(checked(id)?' checked':'')+'>'+esc(label(id))+'</label>').join('')+'</fieldset><label>总结由谁负责<select name="moderator" required></select></label><p class="form-error" role="alert"></p><div class="btns"><button type="button" id="debateContinueCancel">取消</button><button class="pri" type="submit">继续论道</button></div></form>');
  const form=document.getElementById('debateContinueForm'),moderator=form.elements.namedItem('moderator'),submit=form.querySelector('[type=submit]');
  const selected=()=>[...form.querySelectorAll('input[name=participant]:checked')].map(i=>i.value);
  const sync=(prefer='')=>{
    const prev=prefer||moderator.value,participants=selected();
    moderator.innerHTML=participants.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
    if(participants.includes(prev))moderator.value=prev;
  };
  form.onchange=()=>sync();sync(d.moderator||'');
  document.getElementById('debateContinueCancel').onclick=hideModal;
  form.elements.namedItem('feedback').focus();
  form.onsubmit=async e=>{
    e.preventDefault();if(rid!==RID||submit.disabled)return;
    const f=new FormData(form),max=f.get('maximum');submit.disabled=true;
    const blindEl=form.elements.namedItem&&form.elements.namedItem('blind_first');
    const minEffEl=form.elements.namedItem&&form.elements.namedItem('min_effective_rounds');
    const payload={feedback:f.get('feedback'),participants:selected(),min_rounds:Number(f.get('minimum')),max_rounds:max===''?null:Number(max),moderator:moderator.value};
    if(minEffEl){const raw=String(minEffEl.value??'').trim();payload.min_effective_rounds=raw===''?null:Number(raw);}
    if(blindEl)payload.blind_first=!!blindEl.checked;
    if(d.can_resume){
      if(!await meetConfirm('追加新一轮会放弃旧断点。保留原有进度请选从断点恢复。',{title:'放弃断点？',confirmText:'继续追加'})||rid!==RID){submit.disabled=false;return}
      payload.replace_checkpoint=d.resume_id;
    }
    const [ok,j]=await post(api('debate/continue'),payload);
    submit.disabled=false;
    if(!ok){form.querySelector('.form-error').textContent=j.error||'继续论道失败';return}
    if(document.getElementById('debateContinueForm')===form)hideModal();
    if(rid===RID){S.debate=j.debate;drawDebate();poll()}
  };
};
function syncUndo(){
  const done=new Set((S&&S.steps_undone)||[]);
  document.querySelectorAll('.undo').forEach(b=>{const u=done.has(+b.dataset.step);b.disabled=u;b.textContent=u?'已撤回':'撤回这一步'});
}
async function undoStep(n){
  const [pok,pj]=await post(api('undo/preview'),{step:n});
  if(!pok){await meetAlert(pj.error||'失败',{title:'撤回失败'});await loadState();poll();return}
  const pl=pj.plan||{items:[],outside:[]};
  const lst=pl.items.map(i=>{const a=i.act==='删除'?'删除（这步新增的）':i.act==='还原'?'还原成改前':'撤不回，不动';return a+'  '+i.path}).join('\n');
  if(!await meetConfirm('撤回 '+pl.ai+' 的这一步？只动它自己记录里的这些文件：\n\n'+lst+(pl.outside.length?'\n\n项目外的文件撤不回：\n'+pl.outside.join('\n'):''),{title:'按步撤回',confirmText:'确认撤回',danger:true}))return;
  const [ok,j]=await post(api('undo'),{step:n});
  if(!ok)await meetAlert(j.error||'失败',{title:'撤回失败'});
  await loadState();poll();
}
let modeSwitching=false;
async function toggleMode(to=(S&&S.mode==='work')?'discuss':'work'){
  if(S?.mode===to)return true;
  if(modeSwitching)return false;
  modeSwitching=true;
  if(typeof syncComposerBar==='function')syncComposerBar();
  try{
    const [ok,j]=await post(api('mode'),{mode:to});
    if(ok){
      if(typeof discardPendingStates==='function')discardPendingStates();
      if(S){S.mode=to;drawState();}
    }else await meetAlert(j.error||'失败',{title:'切换模式失败'});
    await loadState();poll();
    return ok;
  }finally{
    modeSwitching=false;
    if(typeof syncComposerBar==='function')syncComposerBar();
  }
}
function openMoveRoom(room,projects){
  const destinations=projects.filter(p=>p.id!==room.project);
  const goBack=()=>typeof hasModalBack==='function'&&hasModalBack()?popModalBack():openList();
  showModal('<div class="connection-heading"><button type="button" class="modal-back" id="moveTopBack">← 返回</button><h3>移动会话</h3><button type="button" id="moveClose" aria-label="关闭">×</button></div><p class="hint">「'+esc(room.title)+'」的聊天记录、附件和工作目录会保留。</p><label>目标项目<select id="moveProject">'+destinations.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>').join('')+'</select></label><p id="moveError" role="alert"></p><div class="btns"><button type="button" id="moveBack">返回</button><button type="button" id="moveSave" class="pri">移动会话</button></div>');
  document.getElementById('moveClose').onclick=hideModal;
  document.getElementById('moveTopBack').onclick=goBack;
  document.getElementById('moveBack').onclick=goBack;
  document.getElementById('moveSave').onclick=async e=>{
    const button=e.currentTarget,project=document.getElementById('moveProject').value;
    button.disabled=true;
    const [ok,result]=await post('/api/rooms/move',{id:room.id,project});
    if(ok)await pollRooms();
    if(document.getElementById('moveSave')!==button)return;
    if(ok)return goBack();
    button.disabled=false;
    document.getElementById('moveError').textContent=result.error||'移动失败';
  };
}
async function openList(showTrash){
  const j=await (await fetch('/api/rooms',{cache:'no-store'})).json();
  const tj=await (await fetch('/api/trash',{cache:'no-store'})).json();
  const projects=j.projects||[],projectNames=new Map(projects.map(p=>[p.id,p.name]));
  const projectStats=new Map(projects.map(p=>{
    const owned=j.rooms.filter(room=>room.project===p.id);
    const busy=owned.filter(room=>(room.running||[]).length||room.queued).length;
    const inTrash=tj.trash.filter(room=>room.project===p.id).length;
    return [p.id,{count:owned.length,busy,inTrash}];
  }));
  const projectRows=projects.map(p=>{
    const st=projectStats.get(p.id)||{count:0,busy:0,inTrash:0};
    const isRemote=typeof agCat!=='undefined'&&agCat&&agCat.local_workspace===false;
    const folders=(p.workdirs||[p.workdir]).filter(Boolean);
    return '<div class="item project-item"><span class="tt">'+esc(p.name)+' <small>'+st.count+' 场会话'+(folders.length>1?' · '+folders.length+' 个目录':'')+(st.inTrash?' · 回收站 '+st.inTrash+' 场':'')+'</small></span><span class="acts">'+(isRemote?'':'<button type="button" data-project-edit="'+esc(p.id)+'">设置</button>')+'<button type="button" data-project-delete="'+esc(p.id)+'"'+(st.busy?' disabled':'')+'>删除项目</button></span></div>';
  }).join('');
  const rows=j.rooms.map(m=>{const cur=m.id===RID,b=roomBadge(m),projectName=projectNames.get(m.project),canMove=projects.some(p=>p.id!==m.project);return '<div class="item'+(m.archived?' arch':'')+'" data-id="'+esc(m.id)+'"><span class="tt">'+(b?'<span class="rl"><span class="b '+b[0]+'">'+esc(b[1])+'</span></span> ':'')+esc(m.title)+(projectName?' <small>· '+esc(projectName)+'</small>':' <small>· 独立会话</small>')+(cur?' <small>（这个标签页）</small>':'')+(m.archived?' <small>（已归档）</small>':'')+'</span><span class="acts"><small>'+esc(m.created.slice(5,16))+'</small>'+
    '<button type="button" class="rn">改名</button><button type="button" class="mv"'+(canMove?'':' disabled')+'>移动到项目</button><button type="button" class="ab" data-on="'+(m.archived?0:1)+'">'+(m.archived?'取消归档':'归档')+'</button><button type="button" class="db"'+((m.running||[]).length||m.queued?' disabled':'')+'>删除</button></span></div>'}).join('');
  const trows=tj.trash.map(m=>'<div class="item" data-id="'+esc(m.id)+'" data-title="'+esc(m.title)+'"><span class="tt">'+esc(m.title)+'</span><span class="acts"><button type="button" class="rb">恢复</button><button type="button" class="pb">彻底删除</button></span></div>').join('');
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const isTrashOpen=()=>document.getElementById('trashBox')?.style.display==='block';
  const pushListBack=()=>{if(typeof pushModalBack==='function'){const trash=isTrashOpen();pushModalBack(()=>openList(trash));}};
  showModal((canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="lBack">← 返回</button><h3>项目与会话管理</h3><button type="button" id="lHeaderClose" aria-label="关闭">×</button></div>':'<h3>项目与会话管理</h3>')+'<h4>项目</h4>'+(projectRows||'<p class="hint">还没有项目</p>')+
    (projectRows?'<p class="hint">删除项目会将该项目下的会话（含已归档）移入回收站，磁盘上的工作文件夹会保留。</p>':'')+
    '<h4>会话</h4>'+(rows||'<div class="hint">还没有会话</div>')+
    '<div class="btns" style="margin-top:10px"><button type="button" id="lTrash">回收站（'+tj.trash.length+'）</button><button type="button" id="lClose">关闭</button></div>'+
    '<div id="trashBox" style="display:'+(showTrash?'block':'none')+'"><h3 style="margin-top:14px">回收站</h3>'+(trows||'<div class="hint">空的</div>')+
    (tj.trash.length?'<div class="btns" style="margin-top:8px"><button type="button" id="lPurge">清空回收站</button></div>':'')+
    '<div class="hint">彻底删除会尝试清理各 Agent 的对应会话，仍被其他会议使用的会话会保留。</div></div>'+
    '<div class="hint" style="margin-top:12px">几场会议可以同时跑。想并排看：在会议上按 Ctrl 点（或鼠标中键）在新标签页打开。</div>');
  if(canBack&&document.getElementById('lBack'))document.getElementById('lBack').onclick=()=>popModalBack();
  if(document.getElementById('lHeaderClose'))document.getElementById('lHeaderClose').onclick=hideModal;
  document.getElementById('lClose').onclick=hideModal;
  document.getElementById('lTrash').onclick=()=>{const b=document.getElementById('trashBox');b.style.display=b.style.display==='none'?'block':'none'};
  const act=async(url,body)=>{const [ok,jj]=await post(url,body);if(!ok){await (typeof uiAlert==='function'?uiAlert(jj.error||'失败',{title:'操作失败'}):(alert(jj.error||'失败'),Promise.resolve()));return false}return true};
  const askConfirm=(m,o)=>typeof uiConfirm==='function'?uiConfirm(m,o):Promise.resolve(confirm(m));
  mbox.querySelectorAll('[data-project-edit]').forEach(button=>{
    button.onclick=()=>{
      const project=projects.find(p=>p.id===button.dataset.projectEdit);
      if(project&&typeof openProject==='function'){pushListBack();openProject(project);}
    };
  });
  mbox.querySelectorAll('[data-project-delete]').forEach(button=>{
    button.onclick=async()=>{
      const id=button.dataset.projectDelete,st=projectStats.get(id)||{count:0,busy:0,inTrash:0};
      const name=projectNames.get(id)||id;
      const msg=st.count?'删除项目「'+name+'」？项目下的 '+st.count+' 场会话（含已归档）会移入回收站，磁盘上的工作文件夹会保留。':'删除项目「'+name+'」？磁盘上的工作文件夹会保留。';
      if(!await askConfirm(msg,{title:'删除项目',confirmText:'删除项目',danger:true}))return;
      button.disabled=true;
      const [ok,res]=await post('/api/projects/delete',{id});
      if(!ok){await meetAlert((res&&res.error)||'失败',{title:'删除失败'});button.disabled=false;return}
      const trashed=new Set((res&&res.trashed_rooms)||[]);
      if(RID&&trashed.has(RID)){
        hideModal();roomViewGeneration++;RID=null;resetRoomView();
        const params=new URLSearchParams(location.search);params.delete('r');
        history.replaceState({},'',location.pathname+(params.size?'?'+params.toString():''));
        await pickRoom();
        return;
      }
      await pollRooms();if(button.isConnected)openList(showTrash);
    };
  });
  async function purge(button,id,title){
    if(!await askConfirm(id?'彻底删除「'+title+'」及对应的 Agent 会话？':'彻底删除回收站里的所有会话及对应的 Agent 会话？',{title:'彻底删除',confirmText:'彻底删除',danger:true}))return;
    const owner=document.getElementById('trashBox');owner.querySelectorAll('button').forEach(b=>b.disabled=true);
    button.textContent='正在清理…';
    const [ok,result]=await post('/api/trash/purge',id?{id}:{});
    pollRooms();
    if(document.getElementById('trashBox')!==owner)return;
    const rows=(result.cleanup||[]).map(x=>'<li><b>'+esc(x.room)+' · '+esc(x.ai)+'</b><p>'+esc(x.message)+'</p><code>'+esc(x.session)+'</code></li>').join('');
    showModal('<div class="connection-heading"><button type="button" class="modal-back" id="cleanupBack">← 返回</button><h3>回收站清理结果</h3><button type="button" id="cleanupClose" aria-label="关闭">×</button></div>'+(ok?'':'<p role="alert">'+esc(result.error||'清理失败')+'</p>')+(rows?'<ul class="cleanup-results">'+rows+'</ul>':'<p class="hint">没有需要报告的 Agent 会话。</p>')+'<div class="btns"><button class="pri" type="button" id="cleanupDone">返回回收站</button></div>');
    document.getElementById('cleanupClose').onclick=hideModal;
    document.getElementById('cleanupBack').onclick=()=>openList(true);
    document.getElementById('cleanupDone').onclick=()=>openList(true);
  }
  mbox.querySelectorAll('#trashBox .item').forEach(el=>{
    el.querySelector('.rb').onclick=async e=>{e.stopPropagation();if(await act('/api/trash/restore',{id:el.dataset.id})){pollRooms();openList(true)}};
    el.querySelector('.pb').onclick=e=>purge(e.currentTarget,el.dataset.id,el.dataset.title);
  });
  const pg=document.getElementById('lPurge');
  if(pg)pg.onclick=()=>purge(pg);
  mbox.querySelectorAll('.item[data-id]').forEach(el=>{
    if(el.closest('#trashBox'))return;
    const room=j.rooms.find(room=>room.id===el.dataset.id);
    el.querySelector('.rn').onclick=e=>{e.stopPropagation();pushListBack();openRename(room.id,room.title,openList)};
    el.querySelector('.mv').onclick=e=>{e.stopPropagation();pushListBack();openMoveRoom(room,projects)};
    el.querySelector('.ab').onclick=async e=>{e.stopPropagation();if(await act('/api/rooms/archive',{id:el.dataset.id,on:el.querySelector('.ab').dataset.on==='1'})){await loadState();pollRooms();openList()}};
    el.querySelector('.db').onclick=async e=>{e.stopPropagation();
      if(!await askConfirm('删除「'+el.querySelector('.tt').textContent+'」？（若无成员在终端运行，将同步清理 Agent 端对应会话）',{title:'删除会话',confirmText:'删除',danger:true}))return;
      if(await act('/api/rooms/delete',{id:el.dataset.id})){
        if(el.dataset.id===RID){hideModal();roomViewGeneration++;RID=null;resetRoomView();const params=new URLSearchParams(location.search);params.delete('r');history.replaceState({},'',location.pathname+(params.size?'?'+params.toString():''));await pickRoom()}
        else {await pollRooms();openList(true)}
      }};
    el.onclick=()=>{hideModal();setMeetingSide(false);switchRoom(el.dataset.id)};
  });
}
function openAi(a){
  const x=S&&S.ais&&S.ais[a];if(!x)return;
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const title=esc((CONTACTS.find(c=>c.id===a)||{}).label||a);
  let h=canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="aBack">← 返回</button><h3>'+title+'</h3><button type="button" id="aHeaderClose" aria-label="关闭">×</button></div>':'<h3>'+title+'</h3>';
  const mo=x.model||{models:[],efforts:[],model:'',effort:''};
  const aiBusy=!!(x.busy||(S&&((S.running||[]).includes(a)||(S.running||[]).includes('compact:'+a))));
  h+=modelSettingsMarkup(mo,aiBusy);
  h+=executionSettingsMarkup(a,(S.execution||{})[a],aiBusy);
  const spec=agentMeta(a)||{};
  const hasTerminal=['claude','codex'].includes(spec.driver)||x.handoff;
  if(hasTerminal){
    h+='<h3 style="margin-top:14px">会话与终端</h3>';
    if(!x.session)h+='<div class="hint">还没叫过它，先在会议里 @ 它一次。</div>';
    else h+='<div class="hint">'+(x.handed_off?'现在在终端里，网页里不会叫它。':'在会议里。')+'</div><code>'+esc(x.cmd||'')+'</code>';
    h+='<div class="btns"><button type="button" id="aClose">关闭</button>';
    if(x.session)h+='<button type="button" id="aCopy">复制命令</button>';
    h+='<button type="button" class="pri" id="aToggle"'+((!x.session||(!x.handed_off&&x.busy)||(!x.handoff&&!x.handed_off))?' disabled':'')+'>'+(x.handed_off?'收回':'交给终端')+'</button></div>';
    if(x.session&&!x.handed_off&&x.busy)h+='<div class="hint">它正在跑或排着队，说完才能交。</div>';
  }
  if(x.session)h+='<div class="btns"><button type="button" id="aReset"'+((aiBusy||x.handed_off)?' disabled':'')+'>重开 Agent 会话</button></div>';
  if(!hasTerminal)h+='<div class="btns" style="margin-top:14px"><button type="button" id="aClose">关闭</button></div>';
  showModal(h);
  bindModelSettings(a,mo,aiBusy);
  bindExecutionSettings(a,(S.execution||{})[a],aiBusy);
  if(canBack&&document.getElementById('aBack'))document.getElementById('aBack').onclick=()=>popModalBack();
  if(document.getElementById('aHeaderClose'))document.getElementById('aHeaderClose').onclick=hideModal;
  document.getElementById('aClose').onclick=hideModal;
  const reset=document.getElementById('aReset');if(reset)reset.onclick=async()=>{
    if(!await meetConfirm('下次 @ '+a+' 时开启新会话？此会话的聊天记录仍会保留。',{title:'重开 Agent 会话',confirmText:'确认重开'}))return;
    const rid=RID;reset.disabled=true;
    const [ok,j]=await post(api('session/reset'),{ai:a});
    if(rid!==RID)return;
    if(!ok){await meetAlert(j.error||'重开失败',{title:'重开失败'});reset.disabled=false;return}
    await loadState();poll();if(document.getElementById('aReset')===reset)openAi(a);
  };
  const c=document.getElementById('aCopy');if(c)c.onclick=()=>{copyText(x.cmd);c.textContent='已复制'};
  const t=document.getElementById('aToggle');if(t)t.onclick=async()=>{
    const [ok,j]=await post(api('handoff'),{ai:a,on:!x.handed_off});
    if(!ok){await meetAlert(j.error||'失败',{title:'操作失败'});return}
    await loadState();poll();openAi(a);
  };
}
document.getElementById('bList').onclick=()=>{document.body.classList.remove('nav-open');openList()};
const stopsEl=document.getElementById('stops');
function drawStops(){
  // 压缩停不了（也不该停），只在它真在回话或排着回话时出"停"
  const busy=((S&&S.participants)||[]).filter(a=>{const x=S&&S.ais&&S.ais[a];return S&&((S.running||[]).includes(a)||(x&&x.busy&&!x.compacting))});
  const each=!!(S&&S.stop_each);   // 旧版后端不认按人停，只给全停
  const want=(each?busy.map(a=>'停 '+a):[]).concat(busy.length>1||(!each&&busy.length)?['全停']:[]).join('|');
  if(stopsEl.dataset.k===want)return;stopsEl.dataset.k=want;
  stopsEl.innerHTML='';
  if(each)busy.forEach(a=>{const b=document.createElement('button');b.type='button';b.textContent='停 '+a;b.title='只打断 '+a+'，另一个不受影响';b.onclick=()=>stopAi(a);stopsEl.appendChild(b)});
  if(busy.length>1||(!each&&busy.length)){const b=document.createElement('button');b.type='button';b.textContent=each?'全停':'停';b.onclick=()=>stopAi('');stopsEl.appendChild(b)}
}
async function stopAi(a){
  const who=a||'会里的 AI';
  if(!await meetConfirm('强行打断 '+who+'？\n\n将清除排队并拒收迟到结果。执行端可能仍在运行或消耗额度。\n已经改了的文件不会自动还原，干活模式下可以按步骤撤回。',{title:'停止执行',confirmText:'强行打断',danger:true}))return;
  const [ok,j]=await post(api('stop'),a?{ai:a}:{});if(!ok)await meetAlert(j.error||'失败',{title:'停止失败'});poll();
}
document.getElementById('bWrap').onclick=async()=>{
  const targetId=wrapupTarget();
  const targetName=targetId?((agentMeta(targetId)||{}).label||targetId):'AI';
  if(!await meetConfirm(targetName+' 会把这场会话定下的结论写进工作文件夹里的文档（文件夹里有 wrapup 技能就照它做），然后 git 提交并推送。\n这一轮它有完整权限，不管现在是讨论还是干活模式。',{title:'整理并落盘',confirmText:'开始落盘'}))return;
  const [ok,j]=await post(api('wrapup'));if(!ok)await meetAlert(j.error||'失败',{title:'落盘失败'});setMeetingSide(false);poll();
};
document.getElementById('bAgents').onclick=()=>{setMeetingSide(false);openAgents()};
// ===== 正在改的文件（文件护栏）=====
const claimList=document.getElementById('claimList');
let claimSig='';
function drawClaims(){
  const cs=(S&&S.claims)||[];
  document.getElementById('claims').classList.toggle('on',true);
  const sig=JSON.stringify(cs);if(sig===claimSig)return;claimSig=sig;
  claimList.innerHTML=cs.length?cs.map(c=>{
    const nm=c.shown.replace(/[\\/]+$/,'').split(/[\\/]/).pop()||c.shown;
    const how=c.kind==='auto'?'这一轮在改':'占着'+(c.mins_left!=null?'，还剩约 '+c.mins_left+' 分钟':'')+(c.reason?'：'+c.reason:'');
    return '<li class="ai-'+esc(c.ai)+'"><span class="cf"><b>'+esc(nm)+(c.dir?'/':'')+'</b> · '+esc(c.who)+'<small>'+esc(how)+' · '+esc(c.shown)+'</small></span><button type="button" data-key="'+esc(c.key)+'" title="强行放开（AI 下次改它就不会被挡）">放开</button></li>';
  }).join(''):'<li style="color:var(--faint)">（没人占着文件。AI 改文件时会自动占住，说完就放开）</li>';
}
claimList.onclick=async e=>{
  const b=e.target.closest('button[data-key]');if(!b)return;
  if(!await meetConfirm('强行放开这个文件？\n\n占着它的 AI 可能还在改；放开后别的 AI 就能同时改它了。',{title:'放开文件锁',confirmText:'强行放开',danger:true}))return;
  const [ok,j]=await post('/api/claims/release',{key:b.dataset.key});if(!ok)await meetAlert(j.error||'失败',{title:'放开失败'});await loadState();
};
document.getElementById('cMine').onclick=()=>{
  const wd=(S&&S.workdir)||'';
  showModal('<h3>标记我正在改的文件</h3>'
    +'<p class="hint">占住后，AI 修改这些文件或目录会被自动挡下。每行填一个路径（支持相对当前工作目录或完整路径）。</p>'
    +'<form id="claimMineForm">'
    +'<label>文件或目录路径<textarea id="claimMinePaths" rows="4" required placeholder="'+(wd?'例如：src/app.py 或 '+esc(wd)+'/README.md':'填完整路径，多个用换行或分号隔开')+'"></textarea></label>'
    +'<label>占用时长（分钟，最多 240）<input id="claimMineMins" type="number" min="1" max="240" value="60" required></label>'
    +'<p class="form-error" id="claimMineError" role="alert"></p>'
    +'<div class="btns"><button type="button" id="claimMineCancel">取消</button><button type="submit" class="pri">占住文件</button></div>'
    +'</form>');
  const form=document.getElementById('claimMineForm'),pathsEl=document.getElementById('claimMinePaths'),minsEl=document.getElementById('claimMineMins'),errEl=document.getElementById('claimMineError'),submitBtn=form.querySelector('[type=submit]');
  document.getElementById('claimMineCancel').onclick=hideModal;
  pathsEl.focus();
  const resolveClaimPath=p=>{
    if(!wd)return p;
    if(/^(?:[A-Za-z]:[\\/]|\\\\|\/|~[\\/])/.test(p))return p;
    const sep=wd.includes('\\')?'\\':'/';
    return wd.replace(/[\\/]+$/,'')+sep+p.replace(/^[\\/]+/,'');
  };
  form.onsubmit=async e=>{
    e.preventDefault();if(submitBtn.disabled)return;
    const raw=pathsEl.value.split(/[;\n]+/).map(x=>x.trim()).filter(Boolean);
    if(!raw.length){errEl.textContent='请至少填写一个文件路径';return}
    const minutes=Math.min(240,Math.max(1,Number(minsEl.value)||60));
    submitBtn.disabled=true;errEl.textContent='';
    const [ok,j]=await post('/api/claims/mine',{paths:raw.map(resolveClaimPath),minutes});
    submitBtn.disabled=false;
    if(!ok){errEl.textContent=j.error||'占位失败';return}
    hideModal();
    if(j.blocked&&j.blocked.length)await meetAlert('这些现在被 AI 占着，没占上：\n'+j.blocked.map(x=>x.path+'（'+x.by+'）').join('\n'),{title:'部分文件被占用'});
    await loadState();
  };
};

// ===== 工具：这场会议里 MCP / 插件 / 技能开哪些 =====
async function loadTools(a,x){
  const onSaved=arguments.length>2?arguments[2]:null;
  const box=document.getElementById('toolsBox');if(!box)return;
  const rid=RID,url=api('tools'),current=()=>RID===rid&&document.getElementById('toolsBox')===box;
  let t;
  try{const r=await fetch(url+'?ai='+a,{cache:'no-store'});t=await r.json();if(!r.ok)throw 0}catch(e){if(current())box.innerHTML='<div class="hint">读不到工具清单</div>';return}
  if(!current())return;
  const li=(id,on,name,sub,tags,locked)=>'<li class="'+(locked?'lk':'')+'"><input type="checkbox" data-id="'+esc(id)+'"'+(on?' checked':'')+(locked?' disabled':'')+'><span class="tn">'+esc(name)+(tags||[]).map(g=>'<span class="tg">'+esc(g)+'</span>').join('')+(sub?'<small>'+esc(sub)+'</small>':'')+'</span></li>';
  const empty='<li class="empty">（没有）</li>';
  const pName=id=>id.replace(/@.*$/,'');
  box.innerHTML=
    '<div class="hint">只管这场会议的 '+a+'。会议室自己的 bridge（看目标、占文件、中途发进度）一直接着。</div>'+
    '<h4>MCP 服务（只在干活模式加载）</h4><ul class="tl" id="tMcp">'+(t.mcp.map(m=>li(m.name,m.on,m.name,m.source)).join('')||empty)+'</ul>'+
    '<h4>插件</h4><ul class="tl" id="tPlug">'+(t.plugins.map(p=>li(p.id,p.on,p.label||pName(p.id),p.label?'':p.id,[p.hooks?'带钩子':'',p.synced?'claude.ai 同步':'',p.global?'':'平时关着'].filter(Boolean))).join('')||empty)+'</ul>'+
    '<h4>技能</h4><ul class="tl" id="tSkill">'+(t.skills.map(k=>li(k.name,k.on,k.name,(k.locked?'插件带的，跟着插件开关 · ':k.source+' · ')+(k.desc||''),[],k.locked)).join('')||empty)+'</ul>'+
    '<div class="btns"><button type="button" id="tSave"'+(x.busy?' disabled':'')+'>保存工具设置</button></div>'+
    '<div class="hint">'+(x.busy?'它正在跑或排着队，说完才能改。':'带钩子的插件（比如 superpowers 开场会往会话里塞一大段说明）、从 claude.ai 同步来的插件，会议室里默认关。改了下一轮生效'+(a==='codex'?'（codex 的后台会重起一次）':'')+'。')+'</div>';
  const defOn=p=>(p.hooks||p.synced)?false:p.global;
  document.getElementById('tSave').onclick=async()=>{
    if(!current())return;
    const val=sel=>[...box.querySelectorAll(sel+' input[data-id]')];
    const mcp=val('#tMcp').filter(i=>i.checked).map(i=>i.dataset.id);
    const plugins={};
    val('#tPlug').forEach(i=>{const p=t.plugins.find(q=>q.id===i.dataset.id);if(!p)return;if(i.checked!==defOn(p)||p.set)plugins[p.id]=i.checked});
    const skills_off=val('#tSkill').filter(i=>!i.disabled&&!i.checked).map(i=>i.dataset.id);
    const [ok,j]=await post(url,{ai:a,tools:{mcp,plugins,skills_off}});
    if(!current())return;
    if(!ok){await meetAlert(j.error||'失败',{title:'保存失败'});return}
    if(typeof window!=='undefined'&&(window.AnYHarness||window.CojamHarness)&&typeof (window.AnYHarness||window.CojamHarness).invalidateRoomTools==='function'){
      (window.AnYHarness||window.CojamHarness).invalidateRoomTools(rid,a);
    }
    await loadState();
    if(typeof onSaved==='function')await onSaved();
    else openAi(a);
  };
}
drawQuick();

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    liveCards, attachAgentProgress, drawStatus, showAnn, closeEdit, boardPost, setMeetingSide, fmtK, ctxTitle, agentMeta, isAgent, agentColor, agentLetter, drawQuick, AG_DRV, drawState, openRename, exportRoomMarkdown, setDebateBarOpen, canContinueDebate, canResumeDebate, drawDebate, openDebateResume, openDebateContinue, syncUndo, undoStep, toggleMode, openList, openAi, stopAi, loadTools
  });
  Object.defineProperties(window, {
    lastRun: { configurable: true, get: () => lastRun, set: value => { lastRun = value; } },
    annVal: { configurable: true, get: () => annVal, set: value => { annVal = value; } },
    boardSig: { configurable: true, get: () => boardSig, set: value => { boardSig = value; } },
    agCat: { configurable: true, get: () => agCat, set: value => { agCat = value; } },
    modeSwitching: { configurable: true, get: () => modeSwitching, set: value => { modeSwitching = value; } },
  });
}
