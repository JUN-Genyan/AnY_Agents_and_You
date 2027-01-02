// Agent 进度放在消息流里，头像可展开公开的进度文本。
var tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):(typeof globalThis!=='undefined'&&typeof globalThis.anyTr==='function'?globalThis.anyTr(zh,en):zh));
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
  const sum=node.querySelector('summary');
  if(sum)sum.addEventListener('click',e=>{if(node.classList.contains('no-detail'))e.preventDefault();});
  const answerNode=document.createElement('div');answerNode.className='live-answer-preview';answerNode.style.setProperty('--c',agentColor(id));answerNode.hidden=true;
  answerNode.innerHTML='<div class="live-answer-head"><span class="live-answer-dot"></span><span>'+esc(name)+tr(' 正在回复…',' is replying…')+'</span></div><div class="live-answer-body"></div>';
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
  card.node.dataset.duration=message.duration?String(message.duration):'';
  card.text.textContent=message.progress||'';syncProgressDetail(card);
  card.label.textContent=message.duration?tr('已工作 ','Worked ')+fmtElapsed(message.duration):tr('过程','Steps');
  const who=[...element.children].find(child=>child.classList.contains('who'));
  if(who)who.after(card.node);else element.prepend(card.node);
}
function settleAgentProgress(ai){
  const card=liveCards.get(ai);if(!card)return;
  liveCards.delete(ai);
  card.node.classList.remove('is-running');
  if(card.answerNode)card.answerNode.remove();
  if(!card.text.textContent)card.node.remove();else{card.node.classList.add('is-done');card.label.textContent=card.startAt?tr('已工作 ','Worked ')+fmtElapsed((Date.now()-card.startAt)/1000):tr('过程','Steps')}
}
function executionLabel(entry){
  const stages={
    starting:tr('正在启动','Starting'),executing:tr('正在执行','Running'),
    approval:tr('等待用户授权','Waiting for approval'),finishing:tr('正在整理结果','Finalizing'),
    stopping:tr('正在请求停止','Requesting stop'),unknown:tr('执行端状态未知','Execution status unknown')
  };
  return stages[entry?.phase]||tr('等待执行端返回结果','Waiting for a result');
}
function tickAgentProgress(){
  for(const card of liveCards.values())if(card.startAt)card.label.textContent=card.stage+' · '+fmtElapsed((Date.now()-card.startAt)/1000);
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
    card.stage=executionLabel(entry);
    const activity=entry.activity?tr('最近活动 ','Last activity ')+new Date(entry.activity*1000).toLocaleTimeString():'';
    const changes=(entry.observed||[]).map(item=>item.name).join(', ');
    card.node.title=activity;
    card.node.dataset.phase=entry.phase||'waiting';
    const startAt=Date.now()-(Number(entry.secs)||0)*1000;
    if(!card.startAt||Math.abs(card.startAt-startAt)>3000)card.startAt=startAt;
    const text=[activity,entry.details||entry.text,changes?tr('已观察到改动 · ','Observed changes · ')+changes:''].filter(Boolean).join('\n');
    if(card.text.textContent!==text)card.text.textContent=text;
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
  const waitText=blind.pending.length?blind.pending.map(labelOf).join(tr('、',', ')):tr('其他成员','other members');
  for(const id of blind.done){
    let card=liveCards.get(id);
    if(!card){
      card=newAgentProgress(id);liveCards.set(id,card);feed.appendChild(card.node);feed.appendChild(card.answerNode);
    }
    card.node.classList.remove('is-running');card.node.classList.add('is-blind-done');
    card.startAt=0;
    if(card.answerNode)card.answerNode.hidden=true;
    card.label.textContent=tr('已完成首轮独立表态，等待 ','Finished blind round — waiting for ')+waitText+tr(' 完成后一并公开',' before revealing together');
    syncProgressDetail(card);
  }
  tickAgentProgress();
  if(liveCards.size&&!progressTicker)progressTicker=setInterval(tickAgentProgress,1000);
  if(atBottom&&visible.length)feed.scrollTop=feed.scrollHeight;
}
function fmtDur(s){return s<60?s+tr(' 秒','s'):s<3600?Math.floor(s/60)+tr(' 分钟','m'):Math.floor(s/3600)+tr(' 小时 ','h ')+Math.floor(s%3600/60)+tr(' 分','m')}
function drawStatus(){
  const lv=(S&&S.live)||{};
  const running=(S&&S.running)||lastRun.running;
  const rn=running.map(x=>x.startsWith('compact:')?x.slice(8)+tr(' 正在压缩',' compacting'):x==='compact'?tr('正在压缩','Compacting'):
    x+' · '+executionLabel(lv[x])+(lv[x]?.observed?.length?tr(' · 已检测到文件变更',' · File changes observed'):''));
  const blind=blindDebateState(running);
  const labelOf=x=>(typeof agentMeta==='function'?(agentMeta(x)||{}).label:null)||x;
  const blindNote=blind.active&&blind.done.length?(tr('已完成首轮独立表态：','Blind replies ready: ')+blind.done.map(labelOf).join(tr('、',', '))+tr('（等待全员完成后一并公开）',' (reveals once all finish)')):'';
  const stT=document.getElementById('stText');
  if(rn.length){st.classList.add('on');stT.textContent=rn.join(tr('，',', '))+'…'+(blindNote?' · '+blindNote:'')+(lastRun.queued?(tr(' · 排队 ',' · Queued: ')+lastRun.queued+tr(' 条','')):'')}
  else if(blindNote){st.classList.add('on');stT.textContent=blindNote+(lastRun.queued?(tr(' · 排队 ',' · Queued: ')+lastRun.queued+tr(' 条','')):'')}
  else if(lastRun.queued){st.classList.add('on');stT.textContent=tr('队列还有 ','Queued messages: ')+lastRun.queued+tr(' 条','')}
  else {st.classList.remove('on');stT.textContent=''}
  if(typeof pendingStops!=='undefined'&&pendingStops.has(RID)){
    st.classList.add('on');stT.textContent=tr('正在请求停止…','Requesting stop…');
  }
  drawLiveCards(running.filter(id=>!id.startsWith('compact')),lv);
}
// 公告
const annEl=document.getElementById('ann'),annText=document.getElementById('annText'),annEdit=document.getElementById('annEdit'),annTa=document.getElementById('annTa'),annBtn=document.getElementById('annBtn');
let annVal='';
function showAnn(){annText.textContent=annVal.trim()||tr('尚未设置目标','No session goal set')}
function loadAnn(){if(S&&annEdit.style.display!=='block'){annVal=S.announcement||'';showAnn()}}
annText.onclick=()=>annEl.classList.toggle('open');
annBtn.onclick=()=>{annTa.value=annVal;annEdit.style.display='block';annEl.classList.remove('open');annText.style.display='none';annBtn.style.display='none';annTa.focus()};
function closeEdit(){annEdit.style.display='none';annText.style.display='';annBtn.style.display=''}
document.getElementById('annCancel').onclick=closeEdit;
document.getElementById('annSave').onclick=async()=>{
  const view=globalThis.roomNavigation?.current;
  try{
    const r=await fetch(api('announcement'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:annTa.value})});
    if(view!==globalThis.roomNavigation?.current)return;
    if(!r.ok)throw 0;annVal=annTa.value;showAnn();closeEdit();poll();
  }catch(e){await meetAlert(tr('目标保存失败（可能超过 16KB）','Failed to save goal (may exceed 16 KB)'),{title:tr('保存失败','Save Failed')})}
};

// 看板
const boardList=document.getElementById('boardList'),boardBtn=document.getElementById('boardBtn'),bText=document.getElementById('bText');
let boardSig='';
boardBtn.onclick=()=>annEl.classList.toggle('open');
function drawBoard(){
  const items=(S&&S.board)||[];
  const todo=items.filter(i=>i.kind==='todo'&&!i.done).length;
  boardBtn.textContent=tr('看板','Board')+(items.length?' '+(todo?todo+tr(' 待办',' open'):items.length):'');
  const sig=JSON.stringify([tr('zh','en'),items]);if(sig===boardSig)return;boardSig=sig;
  const sections=[
    ['todo',tr('待办','Todos'),items.filter(i=>i.kind==='todo'&&!i.done)],
    ['note',tr('公告','Notes'),items.filter(i=>i.kind!=='todo')],
    ['done',tr('已完成','Completed'),items.filter(i=>i.kind==='todo'&&i.done)],
  ];
  boardList.innerHTML=items.length?sections.filter(([, , rows])=>rows.length).map(([key,label,rows])=>
    '<li class="board-section-heading" data-board-section="'+key+'"><strong>'+label+'</strong><span>'+rows.length+'</span></li>'+
    rows.sort((a,b)=>a.id-b.id).map(i=>'<li class="'+(i.done?'done':'')+'" data-id="'+i.id+'">'+
      (i.kind==='todo'?'<input type="checkbox" aria-label="'+esc(tr('标记待办 #','Toggle todo #'))+i.id+'"'+(i.done?' checked':'')+'>':'<span class="pin" aria-hidden="true">›</span>')+
      '<span class="bt">#'+i.id+' '+esc(i.text)+'<small>'+esc(i.by)+'</small></span><button type="button" class="bx" title="'+esc(tr('删掉','Delete'))+'">&times;</button></li>').join('')
  ).join('')
    :'<li class="empty">'+tr('暂无条目','Empty')+'</li>';
}
async function boardPost(o){const [ok,j]=await post(api('board'),o);if(!ok)await meetAlert(j.error||tr('失败','Action failed'),{title:tr('操作失败','Action Failed')});await loadState();poll()}
boardList.onclick=async e=>{
  const li=e.target.closest('li[data-id]');if(!li)return;const id=+li.dataset.id;
  if(e.target.matches('input[type=checkbox]'))boardPost({op:e.target.checked?'done':'undone',id});
  else if(e.target.closest('.bx')&&await meetConfirm(tr('删掉看板条目 #','Delete board item #')+id+tr('？','?'),{title:tr('删除看板条目','Delete Board Item'),confirmText:tr('删除','Delete'),danger:true}))boardPost({op:'del',id});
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
function syncMeetingSideLayout(e){
  const open=meetingSide.classList.contains('on'),wasDocked=document.body.classList.contains('meeting-side-docked');
  if(e&&wasDocked&&open&&!wideMeetingSide?.matches){setMeetingSide(false);return;}
  const docked=open&&meetingSidePinned&&wideMeetingSide?.matches;
  document.body.classList.toggle('meeting-side-docked',!!docked);
  meetingSideBg.classList.toggle('on',open&&!docked);
  meetingSide.setAttribute('role',docked?'complementary':'dialog');
  if(docked)meetingSide.removeAttribute('aria-modal');else meetingSide.setAttribute('aria-modal','true');
  if(meetingSidePin){
    meetingSidePin.setAttribute('aria-pressed',String(meetingSidePinned));
    meetingSidePin.textContent=meetingSidePinned?tr('取消固定','Unpin'):tr('固定','Pin');
  }
}
wideMeetingSide?.addEventListener?.('change',syncMeetingSideLayout);
if(meetingSidePin)meetingSidePin.onclick=()=>{meetingSidePinned=!meetingSidePinned;try{localStorage.setItem('any_side_pinned',meetingSidePinned?'1':'0')}catch(e){}syncMeetingSideLayout()};
function setMeetingSide(open){
  const wasOpen=meetingSide.classList.contains('on');
  if(open)document.body.classList.remove('nav-open');
  meetingSide.classList.toggle('on',open);syncMeetingSideLayout();
  meetingSide.inert=!open;meetingToolsButton.setAttribute('aria-expanded',String(open));
  const more=document.getElementById('sideMore');
  if(more)more.open=false;
  if(open){drawMeetingDetails();document.getElementById('sideX').focus();}
  else if(wasOpen)meetingToolsButton.focus();
}
meetingToolsButton.onclick=()=>setMeetingSide(!meetingSide.classList.contains('on'));
document.getElementById('sideX').onclick=()=>setMeetingSide(false);
meetingSideBg.onclick=()=>setMeetingSide(false);
meetingSide.querySelectorAll('.card').forEach(card=>{
  const heading=card.querySelector('h4'),button=document.createElement('button');
  const getLabel=()=>heading.querySelector('.ct').textContent;
  const initiallyClosed=card.classList.contains('shut');
  button.type='button';button.className='card-fold';button.textContent='⌄';button.setAttribute('aria-label',(initiallyClosed?tr('展开','Expand '):tr('收起','Collapse '))+getLabel());button.setAttribute('aria-expanded',String(!initiallyClosed));
  button.onclick=()=>{const closed=card.classList.toggle('shut');button.setAttribute('aria-expanded',String(!closed));button.setAttribute('aria-label',(closed?tr('展开','Expand '):tr('收起','Collapse '))+getLabel())};
  heading.appendChild(button);
});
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
function fmtK(n){return n<1000?String(n):n>=1e6?(n/1e6).toFixed(n%1e6?1:0)+'M':Math.round(n/1000)+'k'}
function ctxTitle(x){
  const tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  const c=x&&x.ctx;
  if(!c||(!c.used&&!(c.ratio>0)))return tr('上下文：暂无数据','Context: no data yet');
  if(c.used&&c.window){
    const pct=Math.round(c.used*100/c.window);
    const tag=c.window_source==='reference'?tr('参考上限 · 估算占比 ','Reference limit · estimated '):c.window_source==='custom'?tr('自定义上限 · 估算占比 ','Custom limit · '):c.window_source==='reported'?tr('执行端实测 · ','Reported · '):'';
    return tr('上下文：','Context: ')+fmtK(c.used)+' / '+fmtK(c.window)+' tokens'+tr('（',' (')+tag+pct+'% · '+c.time+tr('）',')');
  }
  if(c.ratio>0){
    const pct=Math.min(100,Math.round(c.ratio*100));
    return tr('上下文：','Context: ')+pct+'%'+tr('（',' (')+c.time+tr(' 那轮结束时）',')');
  }
  return tr('上下文：已用 ','Context: ')+fmtK(c.used)+tr(' tokens · 上限未知（',' tokens · limit unknown (')+c.time+tr(' 那轮结束时）',')');
}
// ===== 参会者（不止 claude / codex）：颜色、首字母、胶囊 =====
function agentMeta(id){return ((S&&S.agents)||CONTACTS||[]).find(a=>a.id===id)||null}
function isAgent(id){return !!(id&&id!=='你'&&id!=='系统')}
function agentColor(id){const a=agentMeta(id);return (a&&a.color)||'#888'}
function agentLetter(id){const a=agentMeta(id);return (a&&a.letter)||(id||'?').slice(0,1).toUpperCase()}

const quickEl=document.getElementById('quick');
const pickMention=document.getElementById('pickMention');
function toggleMentions(show){
  pickMention?.setAttribute?.('aria-expanded',String(show));
  quickEl?.classList?.toggle('show-mentions',show);
}
if(pickMention)pickMention.onclick=()=>toggleMentions(pickMention.getAttribute('aria-expanded')!=='true');
function drawQuick(){          // 输入框上面那排 @：跟着这场会议的参会者走
  if(!quickEl)return;
  const ids=(S&&S.participants)||[];
  const key=tr('zh','en')+':'+ids.join(',');
  if(quickEl.dataset.k===key)return;
  quickEl.dataset.k=key;
  toggleMentions(false);
  quickEl.innerHTML=[...ids,'用户'].map(id=>{const contact=CONTACTS.find(a=>a.id===id),label=id==='用户'?tr('用户','user'):(contact&&contact.label||id);return '<button type="button" data-ins="@'+esc(id)+' " data-mention="'+esc(id)+'" aria-pressed="false" title="@'+esc(id==='用户'?tr('用户','user'):id)+'">@'+esc(label)+'</button>'}).join('');
  quickEl.querySelectorAll('button').forEach(b=>b.onclick=()=>{
    toggleMentions(false);
    const t=document.getElementById('ta');if(!t)return;
    t.value=(window.AnYHarness||window.CojamHarness).composerMention(t.value,S,b.dataset.mention).text;
    t.dispatchEvent(new Event('input',{bubbles:true}));t.focus();
  });
}
const AG_DRV={cli:'命令行程序',acp:'ACP 常驻协议',http:'网页服务',bridge:'桥接 Harness 服务',external:'在它自己的界面里',claude:'Claude Code 命令行',codex:'Codex 原生会话'};
function driverLabel(drv){
  const en={cli:'CLI Program',acp:'ACP Protocol',http:'HTTP Service',bridge:'Bridge Harness Service',external:'External / Desktop App',claude:'Claude Code CLI',codex:'Codex Service'};
  return AG_DRV[drv]?tr(AG_DRV[drv],en[drv]||drv):drv;
}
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
  AnyDOM.text(titleEl, has ? S.title : tr('会议室','Session'), other ? wdName : '');
  titleEl.title=wd;
  document.getElementById('wd').textContent=has?'📁 '+wd:'';
  drawRooms();
  drawQuick();
  const wrapBtn=document.getElementById('bWrap');
  const wrapId=wrapupTarget();
  const wrapAi=wrapId&&S&&S.ais&&S.ais[wrapId];
  const wrapLabel=wrapId?((agentMeta(wrapId)||{}).label||wrapId):'';
  wrapBtn.disabled=!has||!wrapAi||wrapAi.handed_off||wrapAi.busy;
  if(!has)wrapBtn.title=tr('请先打开一个会话','Open a session first');
  else if(!wrapAi)wrapBtn.title=tr('需开启 AI 干活权限','Requires AI Work permission');
  else if(wrapAi.handed_off)wrapBtn.title=wrapLabel+tr(' 当前在终端里，请先收回后再落盘',' is in terminal — return it before wrapping up');
  else if(wrapAi.busy)wrapBtn.title=wrapLabel+tr(' 正在处理中，请稍候再落盘',' is busy — wait for it to finish');
  else wrapBtn.title=tr('由 ','Wrap up and save conclusions with ')+wrapLabel+tr(' 整理本场结论并落盘','');
  const work=!!(has&&S.mode==='work');
  document.body.classList.toggle('work',work);
  document.getElementById('bRename').disabled=!has;
  const contBtn=document.getElementById('bContinue');
  if(contBtn)contBtn.disabled=!has;
  drawRoomLineage();
  drawContextAlert();
  drawDebate();
  syncUndo();
  loadAnn();
  drawBoard();
  drawStops();
  const receipt=document.getElementById('stopReceipt');
  if(receipt){
    receipt.textContent=Object.entries(S?.last_stop||{}).map(([member,row])=>member+' · '+(
      row.confirmed==='member'?tr('执行端已确认停止','Stop confirmed by member'):
      row.confirmed==='local'?tr('已确认本地进程退出','Local process exited'):
      tr('已停止接收结果，执行端是否结束尚未确认。','Results discarded. Execution may continue.'))).join(' · ');
    receipt.hidden=!receipt.textContent;
  }
  drawClaims();
  drawMeetingDetails();
  globalThis.roomNavigation?.controls();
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
    +'<button type="button" data-copy-path="'+esc(targetPath)+'">'+tr('复制路径','Copy Path')+'</button>'
    +(hasDesktop?'<button type="button" data-open-path="'+esc(targetPath)+'">'+(isDir?tr('打开目录','Open Folder'):tr('定位文件','Reveal File'))+'</button>':'')
    +(hasDesktop&&isDir&&typeof window.anyDesktop.openTerminal==='function'?'<button type="button" data-open-terminal="'+esc(targetPath)+'">'+tr('终端打开','Open Terminal')+'</button>':'')
    +'</div>';
}
function observedFiles(state){
  const history=[...(state.observations||[])].reverse();
  for(const [member,row] of Object.entries(state.live||{})){
    if(row.observed?.length)history.unshift({member,items:row.observed,running:true});
  }
  if(!history.length)return '';
  const actions={added:tr('新增','Added'),modified:tr('修改','Modified'),removed:tr('删除','Removed')};
  return '<div class="observed-files"><p class="hint">'+tr('只观察目录顶层的时间和大小。未核验内容或归属，不能据此撤回。','Top-level metadata only. Content and attribution unverified. These observations cannot be undone.')+'</p>'
    +history.map(row=>'<details'+(row===history[0]?' open':'')+'><summary>'+esc(row.member)+' · '+
      (row.running?tr('执行中','Running'):tr('观察记录','Observed'))+' ('+row.items.length+')</summary>'+
      row.items.map(file=>'<div class="detail-path">'+esc(actions[file.change])+' · '+esc(file.name)+
        (file.mtime?' · '+esc(new Date(file.mtime*1000).toLocaleString()):'')+'</div>'+
        (file.change!=='removed'&&!/[\\/]/.test(file.name)?pathActionsHtml(joinWorkdirPath(state.workdir,file.name),false):'')).join('')+'</details>').join('')+'</div>';
}
globalThis.observedFiles=observedFiles;
function drawMeetingDetails(){
  const state=S||{},empty=text=>'<p class="hint">'+esc(text)+'</p>';
  const label=id=>(agentMeta(id)||{}).label||id;
  const put=(id,html)=>{const el=document.getElementById(id);if(el&&el.innerHTML!==html)el.innerHTML=html};
  const git=state.git;
  put('envBox',state.workdir?'<p class="detail-path">'+esc(state.workdir)+'</p>'+pathActionsHtml(state.workdir,true)+'<p class="hint">'+(git?tr('分支 ','Branch ')+esc(git.branch)+' · '+esc(git.changed)+tr(' 处未提交改动',' uncommitted change(s)')+(git.track?' · '+esc(git.track):''):tr('此工作目录未提供 Git 状态','Git status unavailable for this folder'))+'</p>':empty(tr('尚未选择会议工作目录。','No working folder selected yet.')));
  const steps=(state.steps||[]).filter(step=>!step.undone&&step.files&&step.files.length);
  const files=steps.slice(-8).reverse().map(step=>'<div class="detail-agent"><b>'+esc(label(step.ai))+tr(' · 第 ',' · Step ')+esc(step.seq)+tr(' 步','')+'</b>'+step.files.map(file=>{const full=joinWorkdirPath(state.workdir,file.path);return '<div class="detail-file-row"><p class="detail-path">'+esc(file.st)+' · '+esc(file.path)+'</p>'+pathActionsHtml(full||file.path,false)+'</div>'}).join('')+'</div>').join('');
  const observations=observedFiles(state);
  put('outBox',observations+files||empty(tr('暂无文件改动','No file changes yet')));
  document.getElementById('outN').textContent=steps.length?steps.length+tr(' 步',' step(s)'):'';
  document.getElementById('claimN').textContent=(state.claims||[]).length||'';
  if(typeof drawSideAgentsPane==='function')drawSideAgentsPane();
}
meetingSide?.addEventListener?.('click',async e=>{
  const copyBtn=e.target.closest?.('[data-copy-path]');
  if(copyBtn){
    const val=copyBtn.dataset.copyPath;
    try{await navigator.clipboard?.writeText?.(val);const old=copyBtn.textContent;copyBtn.textContent=tr('已复制','Copied');setTimeout(()=>{if(copyBtn.isConnected)copyBtn.textContent=old},1400);}catch{}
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
  showModal((canBack?'<div class="connection-heading"><button type="button" class="modal-back" id="renameBack">'+tr('← 返回','← Back')+'</button><h3>'+tr('修改会话名称','Rename Session')+'</h3><button type="button" id="renameClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>':'<h3>'+tr('修改会话名称','Rename Session')+'</h3>')+'<form id="renameForm"><label>'+tr('会话名称','Session Name')+'<input id="renameTitle" maxlength="60" required></label><p class="form-error" role="alert"></p><div class="btns"><button type="button" id="renameCancel">'+tr('取消','Cancel')+'</button><button class="pri" type="submit">'+tr('保存','Save')+'</button></div></form>');
  const form=document.getElementById('renameForm'),input=document.getElementById('renameTitle'),submit=form.querySelector('[type=submit]');
  input.value=title;input.focus();input.select();
  if(canBack&&document.getElementById('renameBack'))document.getElementById('renameBack').onclick=()=>popModalBack();
  if(document.getElementById('renameClose'))document.getElementById('renameClose').onclick=hideModal;
  document.getElementById('renameCancel').onclick=finish;
  form.onsubmit=async e=>{
    e.preventDefault();if(submit.disabled)return;submit.disabled=true;
    const [ok,j]=await post('/api/r/'+encodeURIComponent(rid)+'/rename',{title:input.value});
    submit.disabled=false;
    if(!ok){form.querySelector('.form-error').textContent=j.error||tr('保存失败','Save failed');return}
    if(document.getElementById('renameForm')!==form)return pollRooms();
    if(rid===RID)await loadState();await pollRooms();
    if(canBack)popModalBack();
    else{hideModal();if(after!==loadState)await after();}
  };
}
document.getElementById('bRename').onclick=()=>{if(S&&S.meeting===RID)openRename(RID,S.title)};
const _bContinueEl=document.getElementById('bContinue');
if(_bContinueEl)_bContinueEl.onclick=()=>{if(S&&S.meeting===RID)openContinueRoomModal()};
const _ctxAlertDismissed=new Set();
function drawRoomLineage(){
  const box=document.getElementById('roomLineage');
  if(!box)return;
  if(!S||S.meeting!==RID){box.hidden=true;box.innerHTML='';return;}
  const lin=S.lineage,children=Array.isArray(S.children)?S.children:[];
  const bits=[];
  if(lin&&lin.parent_id){
    bits.push('<button type="button" data-jump-room="'+esc(lin.parent_id)+'" title="'+esc(tr('返回原会话','Go to parent session'))+'">↖ '+tr('续接自 ','From ')+esc(lin.parent_title||lin.parent_id)+'</button>');
  }
  if(children.length){
    const latest=children[children.length-1];
    bits.push('<button type="button" data-jump-room="'+esc(latest.id)+'" title="'+esc(tr('跳转到最新续接会话','Jump to latest continuation'))+'">↳ '+tr('续接分支 (','Continuations (')+children.length+tr(')：',') ')+esc(latest.title||latest.id)+'</button>');
  }
  box.innerHTML=bits.join('');
  box.hidden=!bits.length;
  box.querySelectorAll('[data-jump-room]').forEach(btn=>{
    btn.onclick=()=>{if(typeof switchRoom==='function')switchRoom(btn.dataset.jumpRoom,false,true);};
  });
}
function drawContextAlert(){
  const bar=document.getElementById('contextAlertBar');
  if(!bar)return;
  const alert=S&&S.meeting===RID?S.context_alert:null;
  if(!alert||!alert.recommended||_ctxAlertDismissed.has(RID)){
    bar.hidden=true;bar.innerHTML='';return;
  }
  const names=(alert.agents||[]).map(a=>{
    const label=(agentMeta(a.id)||{}).label||a.id;
    const pct=a.ratio?Math.round(a.ratio*100)+'%':'';
    return pct?label+' ('+pct+')':label;
  }).join(tr('、',', '));
  bar.innerHTML='<span>'+tr('上下文接近上限（'+names+'），建议续接新会话以保持两端同步与响应速度。','Context near limit ('+names+'). Continue in a new session to stay fast and synced.')+'</span>'
    +'<span class="context-alert-actions"><button type="button" class="pri" id="ctxContinueBtn">'+tr('续接新会话','Continue in New Session')+'</button>'
    +'<button type="button" id="ctxDismissBtn">'+tr('稍后','Later')+'</button></span>';
  bar.hidden=false;
  const cBtn=document.getElementById('ctxContinueBtn');
  if(cBtn)cBtn.onclick=openContinueRoomModal;
  const dBtn=document.getElementById('ctxDismissBtn');
  if(dBtn)dBtn.onclick=()=>{_ctxAlertDismissed.add(RID);bar.hidden=true;};
}
async function openContinueRoomModal(){
  const rid=RID;if(!S||S.meeting!==rid)return;
  const [ok,prev]=await post(api('continue/preview'),{});
  if(!ok||rid!==RID){await meetAlert((prev&&prev.error)||tr('无法生成交接摘要','Failed to prepare handoff summary'));return;}
  const label=id=>(agentMeta(id)||{}).label||id;
  const allIds=(S.agents||[]).filter(a=>a.enabled!==false).map(a=>a.id);
  const chosenSet=new Set(prev.participants||[]);
  showModal('<h3>'+tr('续接新会话（新建独立分支）','Continue in New Session')+'</h3>'
    +'<p class="hint">'+tr('将创建全新独立会话，所有成员建立全新 1:1 原生会话，避免上下文过长，且不影响原会话记录。','Creates a fresh independent session with new 1:1 native sessions for each Harness, avoiding context overflow without altering the original session.')+'</p>'
    +'<form id="continueRoomForm">'
    +'<label>'+tr('新会话名称','New Session Title')+'<input name="title" type="text" maxlength="60" required value="'+esc(prev.suggested_title||'')+'"></label>'
    +'<label>'+tr('交接摘要（可编辑，将作为新会话首条背景交给所有成员）','Handoff Summary (editable, shared with all members in the new session)')+'<textarea name="summary" rows="8" required>'+esc(prev.summary||'')+'</textarea></label>'
    +'<fieldset class="debate-agents"><legend>'+tr('参与成员','Participants')+'</legend>'
    +allIds.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'"'+(chosenSet.has(id)?' checked':'')+'>'+esc(label(id))+'</label>').join('')
    +'</fieldset>'
    +'<label class="contact-pick"><input type="checkbox" name="copy_todos" checked>'+tr('复制未完成待办与公告到新会话看板','Copy open to-dos and notes to the new board')+'</label>'
    +'<label class="contact-pick"><input type="checkbox" name="archive_parent">'+tr('创建后自动归档原会话','Archive original session after creating')+'</label>'
    +'<p class="form-error" role="alert"></p>'
    +'<div class="btns"><button type="button" id="continueRoomCancel">'+tr('取消','Cancel')+'</button><button type="submit" class="pri">'+tr('创建并进入新会话','Create & Open')+'</button></div>'
    +'</form>');
  const form=document.getElementById('continueRoomForm'),submit=form.querySelector('[type=submit]');
  document.getElementById('continueRoomCancel').onclick=hideModal;
  form.onsubmit=async e=>{
    e.preventDefault();if(rid!==RID||submit.disabled)return;
    submit.disabled=true;
    const participants=[...form.querySelectorAll('input[name=participant]:checked')].map(i=>i.value);
    const payload={
      title:String(form.elements.namedItem('title').value||'').trim(),
      summary:String(form.elements.namedItem('summary').value||'').trim(),
      participants,
      copy_todos:!!form.elements.namedItem('copy_todos').checked,
      archive_parent:!!form.elements.namedItem('archive_parent').checked,
    };
    const [ok2,j]=await post(api('continue'),payload);
    submit.disabled=false;
    if(!ok2){form.querySelector('.form-error').textContent=j.error||tr('创建续接会话失败','Failed to create continuation session');return;}
    hideModal();
    if(typeof switchRoom==='function')switchRoom(j.id,false,true);
    if(typeof pollRooms==='function')pollRooms();
  };
}
const _rImportBtn=document.getElementById('rImport');
if(_rImportBtn)_rImportBtn.onclick=()=>openImportSessionModal();
async function openImportSessionModal(){
  const res=await fetch('/api/sessions/import/providers',{headers:typeof authHeaders==='function'?authHeaders():{}}).then(r=>r.json()).catch(()=>({}));
  const providers=Array.isArray(res.providers)?res.providers:[];
  const label=id=>(agentMeta(id)||{}).label||id;
  const allIds=(S&&Array.isArray(S.agents)?S.agents:(typeof CONTACTS!=='undefined'?CONTACTS:[])).filter(a=>a&&a.enabled!==false).map(a=>a.id);
  const tierLabel=t=>t===1?tr('原生支持','Native'):t===2?tr('CLI / 协议','CLI / Bridge'):tr('MCP / 粘贴','MCP / Paste');
  const firstNative=providers.find(p=>p.supports_direct)||providers[0];
  showModal('<div class="connection-heading"><h3>'+tr('导入对话记录','Import Session')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'
    +'<p class="hint">'+tr('把其他 AI 工具的聊天记录导入为新的 AnY 会话。','Bring a conversation from another AI tool into a new AnY session.')+'</p>'
    +'<form id="importSessionForm">'
    +'<label>'+tr('来源工具','Source Tool')+'<select name="agent">'
    +providers.map(p=>'<option value="'+esc(p.id)+'"'+(firstNative&&p.id===firstNative.id?' selected':'')+'>'+esc(p.label||p.id)+' · '+esc(tierLabel(p.tier))+'</option>').join('')
    +'<option value="__paste__">'+tr('手动粘贴对话记录','Paste Conversation Transcript')+'</option>'
    +'</select></label>'
    +'<p id="importCapNote" class="hint" style="margin:2px 0 6px"></p>'
    +'<div id="importNativePane">'
    +'<div class="import-mode-row">'
    +'<label class="import-mode-opt" id="importModeDirectWrap"><span><input type="radio" name="import_mode" value="direct" checked> <b>'+tr('直接迁移','Move Here')+'</b></span><small>'+tr('两端保持同步；删除此会话时会同步清理原记录。','Stays synced; deleting this session also removes the original.')+'</small></label>'
    +'<label class="import-mode-opt" id="importModeForkWrap"><span><input type="radio" name="import_mode" value="fork"> <b>'+tr('复制一份','Copy (Keep Original)')+'</b></span><small>'+tr('原记录保持不变，在 AnY 中新建独立副本。','Leaves the original untouched and creates an independent copy.')+'</small></label>'
    +'</div>'
    +'<div style="display:flex;justify-content:space-between;align-items:center;margin:4px 0"><span class="hint" style="margin:0">'+tr('从列表选择已有会话，或粘贴会话 ID','Pick a local session below or paste its ID')+'</span><button type="button" id="importRefreshBtn">'+tr('刷新列表','Refresh')+'</button></div>'
    +'<div id="importSessionList" class="import-session-list"><div class="hint">'+tr('加载中…','Loading…')+'</div></div>'
    +'<label style="margin-top:6px">'+tr('原会话 ID','Session ID')+'<input name="session_id" type="text" placeholder="'+esc(tr('点击上方列表自动填入，或手动粘贴 ID','Click above or paste session ID'))+'"></label>'
    +'</div>'
    +'<div id="importPastePane" hidden>'
    +'<label>'+tr('粘贴对话内容','Paste Transcript')+'<textarea name="pasted_text" rows="5" placeholder="'+esc(tr('粘贴聊天记录（支持纯文本、Markdown 或 JSON）…','Paste chat history (plain text, Markdown, or JSON)…'))+'"></textarea></label>'
    +'<details class="connection-advanced"><summary>'+tr('开发者方式：从 Windsurf / Trae 通过 MCP 导入','Developer tip: Import via MCP (Windsurf / Trae)')+'</summary><p class="hint">'+tr('在已接入 AnY MCP 的应用内直接说「用 import_to_any 把当前对话导入到 AnY」。','In an MCP-connected app, ask it to run the AnY tool `import_to_any`.')+'</p></details>'
    +'</div>'
    +'<label>'+tr('会话名称（可选）','Session Title (optional)')+'<input name="title" type="text" maxlength="60" placeholder="'+esc(tr('默认使用原会话标题','Defaults to original title'))+'"></label>'
    +'<label>'+tr('工作目录（可选）','Working Folder (optional)')+'<input name="workdir" type="text" placeholder="'+esc(tr('留空自动沿用原目录','Auto-detected if left blank'))+'"></label>'
    +'<fieldset class="debate-agents"><legend>'+tr('参与本会话的 AI 成员','AI Members in Session')+'</legend>'
    +allIds.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'" checked>'+esc(label(id))+'</label>').join('')
    +'</fieldset>'
    +'<p class="form-error" role="alert"></p>'
    +'<div class="creation-actions"><div class="btns"><button type="button" id="importCancelBtn">'+tr('取消','Cancel')+'</button><button type="submit" class="pri" id="importSubmitBtn">'+tr('导入并打开','Import & Open')+'</button></div></div>'
    +'</form>');
  const form=document.getElementById('importSessionForm');
  const agentSel=form.elements.namedItem('agent');
  const sidInput=form.elements.namedItem('session_id');
  const titleInput=form.elements.namedItem('title');
  const wdInput=form.elements.namedItem('workdir');
  const nativePane=document.getElementById('importNativePane');
  const pastePane=document.getElementById('importPastePane');
  const listBox=document.getElementById('importSessionList');
  const capNote=document.getElementById('importCapNote');
  const forkWrap=document.getElementById('importModeForkWrap');
  const forkRadio=form.querySelector('input[name=import_mode][value=fork]');
  const directRadio=form.querySelector('input[name=import_mode][value=direct]');
  const errEl=form.querySelector('.form-error');
  const submitBtn=document.getElementById('importSubmitBtn');
  document.getElementById('importCancelBtn').onclick=hideModal;

  const providerMap=new Map(providers.map(p=>[p.id,p]));
  async function loadList(){
    const aid=agentSel.value;
    errEl.textContent='';
    if(aid==='__paste__'){
      nativePane.hidden=true;pastePane.hidden=false;
      capNote.textContent=tr('将粘贴的历史对话导入为全新 AnY 会话，不关联外部原生会话。','Imports pasted transcript into a fresh AnY room without touching external storage.');
      return;
    }
    nativePane.hidden=false;pastePane.hidden=true;
    const cap=providerMap.get(aid)||{};
    capNote.textContent=cap.note||'';
    const canFork=!!cap.supports_fork;
    if(forkRadio){forkRadio.disabled=!canFork;if(!canFork&&forkRadio.checked&&directRadio)directRadio.checked=true;}
    if(forkWrap)forkWrap.classList.toggle('disabled',!canFork);
    if(!cap.list_sessions){
      listBox.innerHTML='<div class="hint">'+tr('该 Harness 暂不支持自动扫描列表；如支持续接，请在下方手动粘贴 session_id，或切换上方「手动粘贴」。','Auto-listing unavailable for this Harness; paste session_id below or switch to Manual Paste.')+'</div>';
      return;
    }
    listBox.innerHTML='<div class="hint">'+tr('正在读取本机原生会话…','Loading native sessions…')+'</div>';
    const [ok,j]=await post('/api/sessions/import/list',{agent:aid,limit:40});
    if(!ok){listBox.innerHTML='<div class="hint">'+esc((j&&j.error)||tr('读取失败','Failed to list'))+'</div>';return;}
    const items=Array.isArray(j.sessions)?j.sessions:[];
    if(!items.length){listBox.innerHTML='<div class="hint">'+tr('未发现可导入的本机原生会话。','No local native sessions found.')+'</div>';return;}
    listBox.innerHTML='';
    for(const item of items){
      const btn=document.createElement('button');
      btn.type='button';btn.className='import-session-item';
      const badges=(item.already_bound_room?'<span class="import-badge warn">'+tr('已绑定 AnY','Bound in AnY')+'</span>':'')
        +(item.active_lock?'<span class="import-badge warn">'+tr('桌面占用中','Locked in host')+'</span>':'');
      btn.innerHTML='<div><b>'+esc(item.title||item.session_id)+'</b>'+badges+'</div>'
        +'<div class="import-sub">'+esc(item.session_id)+(item.updated?' · '+esc(item.updated):'')+(item.workdir?' · '+esc(item.workdir):'')+'</div>';
      btn.onclick=()=>{
        listBox.querySelectorAll('.import-session-item').forEach(el=>el.classList.toggle('active',el===btn));
        sidInput.value=item.session_id;
        if(!titleInput.value.trim()&&item.title)titleInput.value=item.title;
        if(item.workdir)wdInput.value=item.workdir;
        if(item.already_bound_room&&canFork&&forkRadio)forkRadio.checked=true;
      };
      listBox.appendChild(btn);
    }
  }
  agentSel.onchange=()=>{sidInput.value='';loadList();};
  document.getElementById('importRefreshBtn').onclick=loadList;
  loadList();

  form.onsubmit=async e=>{
    e.preventDefault();if(submitBtn.disabled)return;
    submitBtn.disabled=true;errEl.textContent='';
    const aid=agentSel.value;
    const isPaste=aid==='__paste__';
    const participants=[...form.querySelectorAll('input[name=participant]:checked')].map(i=>i.value);
    const payload=isPaste?{
      mode:'paste',
      pasted_text:String(form.elements.namedItem('pasted_text').value||''),
      title:titleInput.value.trim(),
      workdir:wdInput.value.trim(),
      participants,
    }:{
      agent:aid,
      session_id:sidInput.value.trim(),
      mode:(form.querySelector('input[name=import_mode]:checked')?.value||'direct'),
      title:titleInput.value.trim(),
      workdir:wdInput.value.trim(),
      participants,
    };
    const [ok,j]=await post('/api/sessions/import',payload);
    submitBtn.disabled=false;
    if(!ok){errEl.textContent=(j&&j.error)||tr('导入失败','Import failed');return;}
    hideModal();
    if(typeof switchRoom==='function')switchRoom(j.id,false,true);
    if(typeof pollRooms==='function')pollRooms();
  };
}

function exportRoomMarkdown(){
  if(!S||!S.meeting)return;
  const msgs=Object.values(msgById||{}).filter(m=>m&&!m.recalled).sort((a,b)=>Number(a.id)-Number(b.id));
  const lines=['# '+(S.title||S.meeting),''];
  if(S.announcement&&S.announcement.trim()){
    lines.push(tr('> 目标：','> Goal: ')+S.announcement.trim().replace(/\n+/g,' '),'');
  }
  if(S.workdir)lines.push(tr('- 工作目录：`','- Workspace: `')+S.workdir+'`');
  lines.push(tr('- 导出时间：','- Exported: ')+new Date().toLocaleString(),'','---','');
  for(const m of msgs){
    const label=(typeof agentMeta==='function'?(agentMeta(m.speaker)||{}).label:null)||(m.speaker==='你'?tr('你','You'):m.speaker);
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
  expBtn.type='button';expBtn.id='bExportMd';expBtn.textContent=tr('导出 MD','Export MD');expBtn.title=tr('将本场会话记录导出为 Markdown 文件','Export session transcript as Markdown');
  expBtn.onclick=exportRoomMarkdown;
  const items=document.getElementById('sideMoreItems');
  (items||sideActionsBar).appendChild(expBtn);
  if(items){
    items.addEventListener('click',e=>{
      if(e.target.closest('button'))document.getElementById('sideMore').open=false;
    });
    for(const [shortcut,target] of [['sideReply','replyTargets'],['sideExt','composerExtBtn'],['sideModel','composerModelBtn']]){
      document.getElementById(shortcut).onclick=()=>{
        const control=document.getElementById(target);
        if(control&&!control.hidden&&!control.disabled){setMeetingSide(false);control.click()}
      };
    }
  }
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
    fold.setAttribute('aria-label',(open?tr('收起','Collapse '):tr('展开','Expand '))+tr('论道记录','Debate Record'));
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
    bits.push(tr('断点：总结阶段','Checkpoint: Summarizing')+(d.moderator?(tr('（主持人 ',' (Chair: ')+label(d.moderator)+tr('）',')')):''));
  }else{
    const roundNo=(Number(cp.round)||0)+1;
    bits.push(tr('断点：第 ','Checkpoint: Round ')+roundNo+tr(' 轮','')+(cp.stage==='blind'?tr('（独立盲发）',' (Blind)'):''));
    if(Array.isArray(cp.done)&&cp.done.length)bits.push(tr('已完成 ','Done: ')+cp.done.map(label).join(tr('、',', ')));
  }
  if(Array.isArray(cp.failed_agents)&&cp.failed_agents.length)bits.push(tr('未完成 ','Incomplete: ')+cp.failed_agents.map(label).join(tr('、',', ')));
  return bits.join(' · ');
}
async function requestDebateFinish(){
  const rid=RID;if(!S||S.meeting!==rid)return;
  debateBtn.disabled=true;
  const barFin=document.getElementById('debateBarFinish');
  if(barFin)barFin.disabled=true;
  const [ok,j]=await post(api('debate/finish'),{});
  if(rid!==RID)return;
  if(!ok){await meetAlert(j.error||tr('操作失败','Action failed'),{title:tr('操作失败','Action Failed')});drawDebate();return}
  S.debate=j.debate;drawDebate();poll();
}
function debateRoundSummary(d){
  if(!d)return '';
  const done=Number(d.completed_rounds)||0, eff=Number(d.effective_rounds)||0;
  const minEff=d.min_effective_rounds, max=d.max_rounds, base=Number(d.phase_start_round)||0;
  const current=done+(d.status==='running'?1:0);
  const phase=base>0&&base<=done?base:0;
  const historical=phase?tr('历史 ','Previous ')+phase+tr(' 轮 · 本次 ',' rounds · Current '):'';
  const target=max==null?'':current<=max?'/'+(max-phase):tr('（原上限 ',' (original limit ')+(max-phase)+tr('）',')');
  const head=historical+(d.status==='summarizing'?tr('总结中 · ','Summarizing · '):d.status==='running'?tr('第 ','Round '):'')
    +(current-phase)+target+tr(' 轮',' round(s)');
  if(minEff!=null)return head+tr(' · 有效 ',' · Effective ')+eff+(eff>minEff?tr(' 轮 · 最低 ',' rounds · minimum '):'/')+minEff+tr(' 轮','');
  if(eff>0&&eff!==done)return head+tr(' · 有效 ',' · Effective ')+eff+tr(' 轮','');
  return head;
}
function debateMetaParts(d,label){
  const metaParts=[];
  if(Array.isArray(d.participants)&&d.participants.length)metaParts.push(tr('参辩：','Members: ')+d.participants.map(label).join(tr('、',', ')));
  if(d.moderator)metaParts.push(tr('总结：','Chair: ')+label(d.moderator));
  if(d.closer&&d.closer!=='consensus'){
    const closerLabel=d.closer==='user'?tr('仅用户手动','Manual / Max rounds'):label(d.closer);
    metaParts.push(tr('截至：','Closer: ')+closerLabel);
  }
  const roundBits=[tr('已完成 ','Completed: ')+(Number(d.completed_rounds)||0)+tr(' 轮','')];
  if(d.min_effective_rounds!=null)roundBits.push(tr('有效 ','Effective: ')+(Number(d.effective_rounds)||0)+tr(' 轮 · 最低 ',' rounds · minimum ')+d.min_effective_rounds+tr(' 轮',''));
  else if(d.effective_rounds)roundBits.push(tr('有效 ','Effective: ')+d.effective_rounds+tr(' 轮',''));
  roundBits.push(tr('最少 ','Min: ')+(Number(d.min_rounds)||0)+tr(' 轮',''));
  if(d.max_rounds!=null)roundBits.push(tr('最多 ','Max: ')+d.max_rounds+tr(' 轮',''));
  metaParts.push(roundBits.join(' · '));
  metaParts.push(tr('首轮盲发：','Blind R1: ')+(d.blind_first===false?tr('关','Off'):tr('开','On')));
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
  const sig=JSON.stringify([tr('zh','en'),RID,open,d.topic,d.status,d.completed_rounds,d.effective_rounds,d.min_rounds,d.max_rounds,d.min_effective_rounds,d.blind_first,d.finish_requested,d.moderator,d.feedback,d.participants,blindDone,blindPending,retrying,!!S.archived]);
  if(sig===lastDebateBarSig)return;
  const prevTopic=bar.querySelector?.('.debate-bar-topic-full');
  const prevScroll=prevTopic?prevTopic.scrollTop:0;
  lastDebateBarSig=sig;
  const statusMap={running:['is-running',tr('论道中','Debating')],summarizing:['is-running',tr('总结中','Summarizing')]};
  const [badgeCls,badgeText]=statusMap[d.status]||['is-muted',d.status||tr('论道','Debate')];
  const firstLine=(String(d.topic).trim().split(/\r?\n/)[0]||'').trim();
  const roundText=debateRoundSummary(d);
  const blindText=blindDone.length?(tr(' · 已完成 ',' · Done: ')+blindDone.map(label).join(tr('、',', '))+tr('（等 ',' (waiting for ')+(blindPending.length?blindPending.map(label).join(tr('、',', ')):tr('其他成员','others'))+tr('）',')')):'';
  const retryText=retrying.length?(tr(' · 自动重试 ',' · Retrying: ')+retrying.map(r=>label(r.ai)+' ('+r.attempt+'/'+r.max_retries+')').join(tr('、',', '))):'';
  const acts=[];
  if(d.status==='running')acts.push('<button type="button" id="debateBarFinish" class="debate-bar-act"'+(d.finish_requested?' disabled':'')+'>'+(d.finish_requested?tr('等待总结','Finishing…'):tr('结束并总结','Finish & Summarize'))+'</button>');
  acts.push('<button type="button" id="debateBarToggle" class="debate-bar-toggle" aria-expanded="'+(open?'true':'false')+'">'+(open?tr('收起','Collapse'):tr('展开','Expand'))+'<svg class="debate-bar-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>');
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
    +(d.feedback?'<div class="debate-bar-feedback"><b>'+tr('补充反馈：','Feedback: ')+'</b>'+esc(d.feedback)+'</div>':'')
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
  const sig=JSON.stringify([tr('zh','en'),RID,d.topic,d.status,d.completed_rounds,d.effective_rounds,d.min_rounds,d.max_rounds,d.min_effective_rounds,d.blind_first,d.moderator,d.feedback,d.participants,d.can_resume,d.checkpoint,d.last_error,!!S.archived,summaryMsg?summaryMsg.id:null]);
  card.hidden=false;
  if(sig===lastSideDebateSig)return;
  lastSideDebateSig=sig;
  const statusMap={completed:['is-done',tr('已总结','Summarized')],cancelled:['is-muted',tr('已取消','Cancelled')],interrupted:['is-muted',tr('已中断','Interrupted')],failed:['is-warn',tr('未完成','Incomplete')]};
  const [badgeCls,badgeText]=statusMap[d.status]||['is-muted',d.status||tr('已结束','Ended')];
  const roundText=debateRoundSummary(d);
  if(statusEl)statusEl.textContent=badgeText+' · '+roundText;
  const metaParts=debateMetaParts(d,label);
  const cpText=debateCheckpointText(d,label);
  const errText=d.last_error&&d.last_error.message?(d.last_error.ai?label(d.last_error.ai)+tr('：',': '):'')+d.last_error.message:'';
  const resumable=canResumeDebate();
  const actions=[];
  if(summaryMsg)actions.push('<button type="button" id="sideDebateJumpSummary">'+tr('定位到总结','Jump to Summary')+'</button>');
  if(resumable)actions.push('<button type="button" id="sideDebateResume" class="pri">'+tr('从断点恢复','Resume from Checkpoint')+'</button>');
  if(canContinueDebate())actions.push('<button type="button" id="sideDebateContinue"'+(resumable?'':' class="pri"')+'>'+tr('继续论道','Continue Debate')+'</button>');
  box.innerHTML='<div class="side-debate-status-row"><span class="debate-bar-badge '+badgeCls+'">'+esc(badgeText)+'</span><span class="side-debate-rounds">'+esc(roundText)+'</span></div>'
    +'<div class="side-debate-meta">'+esc(metaParts.join(' ｜ '))+'</div>'
    +(cpText||errText?'<div class="side-debate-checkpoint">'+(cpText?'<div>'+esc(cpText)+'</div>':'')+(errText?'<div class="side-debate-error">'+esc(errText)+'</div>':'')+'</div>':'')
    +'<div class="side-debate-topic">'+esc(d.topic)+'</div>'
    +(d.feedback?'<div class="side-debate-feedback"><b>'+tr('补充反馈：','Feedback: ')+'</b>'+esc(d.feedback)+'</div>':'')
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
  debateBtn.textContent=!active?tr('多AI论道','Debate'):d.status==='summarizing'?tr('正在总结','Summarizing'):d.finish_requested?tr('等待总结','Finishing…'):tr('结束并总结','Finish & Summarize');
  debateBtn.title=active?d.topic+' · '+debateRoundSummary(d):tr('多 AI 论道','Multi-AI Debate');
  debateBtn.classList.toggle('is-debating',!!active);
  drawDebateBar(d);
  drawSideDebate(d);
  if(typeof syncDebateProposals==='function')syncDebateProposals();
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
      resumeBtn.className='composer-chip debate-resume-chip';resumeBtn.onclick=openDebateResume;
    }
    resumeBtn.textContent=tr('从断点恢复','Resume from Checkpoint');
    resumeBtn.title=tr('从断点继续','Resume from checkpoint');
    if(resumeBtn.parentElement!==anchor)anchor.appendChild(resumeBtn);
  }else{
    resumeBtn?.remove();
  }
  if(!button){
    button=document.createElement('button');button.type='button';button.id='debateContinueBtn';
    button.className='composer-chip';button.onclick=openDebateContinue;
  }
  button.textContent=tr('继续论道','Continue Debate');
  button.title=tr('对「','Continue debating "')+d.topic+tr('」补充反馈或新回答后继续论道','" with follow-up feedback');
  if(button.parentElement!==anchor)anchor.appendChild(button);
}
debateBtn.onclick=async()=>{
  const rid=RID;if(!S||S.meeting!==rid)return;
  const d=S.debate;
  if(d&&d.status==='running'){await requestDebateFinish();return;}
  const ids=(S.participants||[]).filter(id=>(agentMeta(id)||{}).kind!=='user'&&S.permissions?.[id]?.read&&S.permissions?.[id]?.post&&!S.ais?.[id]?.handed_off);
  const label=id=>(agentMeta(id)||{}).label||id;
  if(!ids.length){meetAlert(tr('请先邀请能读消息和发言的 Agent。','Invite at least one Agent with read and post permissions first.'),{title:tr('无法开始论道','Cannot Start Debate')});return;}
  const isOfflineAi=id=>{
    const m=S.members?.[id],ex=S.execution?.[id];
    return !!((m&&(m.transport==='desktop'||m.transport==='member')&&m.automatic===false)||(ex&&ex.online===false));
  };
  const onlineIds=ids.filter(id=>!isOfflineAi(id));
  const defaultChecked=id=>onlineIds.length?onlineIds.includes(id):true;
  const debateCanBack=typeof hasModalBack==='function'&&hasModalBack();
  showModal('<div class="connection-heading">'+(debateCanBack?'<button type="button" class="modal-back" id="debateBack">'+tr('← 返回','← Back')+'</button>':'')+'<h3>'+tr('开始多 AI 论道','Start Multi-AI Debate')+(typeof helpTip==='function'?helpTip('debate'):'')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'
    +'<p class="hint">'+tr('让多位 AI 先各自给出看法，再互相补充并由总结人输出结论。','Each AI shares its view independently, then reviews the others before summarizing a conclusion.')+'</p>'
    +'<form id="debateForm"><label>'+tr('讨论议题','Topic')+'<textarea name="topic" required placeholder="'+esc(tr('输入想讨论的问题或方案…','What should the AIs discuss?'))+'"></textarea></label>'
    +'<fieldset class="debate-agents"><legend>'+tr('参与的 AI','Participants')+'</legend>'+ids.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'"'+(defaultChecked(id)?' checked':'')+'>'+esc(label(id))+(isOfflineAi(id)?'<span class="debate-agent-tag">'+tr('已断联','Offline')+'</span>':'')+'</label>').join('')+'</fieldset>'
    +'<p class="hint" id="debateOfflineWarn" style="color:var(--warning);margin:4px 0 8px" hidden></p>'
    +'<label>'+tr('最终总结人','Summarizer')+'<select name="moderator" required></select></label>'
    +'<details class="connection-advanced"><summary>'+tr('高级选项（轮数与首轮盲答）','Advanced Options (Rounds & Blind Round 1)')+'</summary>'
    +'<div class="debate-rounds has-effective"><label>'+tr('最少轮数','Min Rounds')+'<input name="minimum" type="number" min="0" step="1" value="0" required></label><label>'+tr('最少有效轮数','Min Effective Rounds')+'<input name="min_effective_rounds" type="number" min="0" step="1" value="" placeholder="'+esc(tr('可选','Optional'))+'"></label><label>'+tr('最多轮数','Max Rounds')+'<input name="maximum" type="number" min="0" step="1" value="3" placeholder="'+esc(tr('留空不限','Unlimited'))+'"></label></div>'
    +'<label class="contact-pick debate-blind-opt"><input type="checkbox" name="blind_first" checked>'+tr('首轮互相不可见（防从众）','Hide answers from each other in Round 1')+'</label>'
    +'<label>'+tr('结束条件','Concluded By')+'<select name="closer"></select></label>'
    +'</details>'
    +'<p class="form-error" role="alert"></p><div class="btns"><button type="button" id="debateCancel">'+tr('取消','Cancel')+'</button><button class="pri" type="submit">'+tr('开始论道','Start Debate')+'</button></div></form>');
  const debateBack=document.getElementById('debateBack');
  if(debateBack&&typeof popModalBack==='function')debateBack.onclick=popModalBack;
  const form=document.getElementById('debateForm'),moderator=form.elements.namedItem('moderator'),closerEl=form.elements.namedItem('closer'),submit=form.querySelector('[type=submit]');
  const offlineWarn=document.getElementById('debateOfflineWarn');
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
    const prev=moderator.value,prevCloser=closerEl?closerEl.value:'consensus',participants=selected();
    const pickedOffline=participants.filter(isOfflineAi);
    if(offlineWarn){
      offlineWarn.hidden=!pickedOffline.length;
      if(pickedOffline.length)offlineWarn.textContent=tr('注意：已勾选离线成员（','Note: offline member(s) selected (')+pickedOffline.map(label).join(', ')+tr('），启动后可能无法回复。','). They may not respond until reconnected.');
    }
    moderator.innerHTML=participants.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+(isOfflineAi(id)?tr('（已断联）',' (Offline)'):'')+'</option>').join('');
    if(participants.includes(prev))moderator.value=prev;
    if(closerEl){
      closerEl.innerHTML='<option value="consensus">'+tr('全员共识（默认）','Consensus (default)')+'</option>'
        +'<option value="user">'+tr('仅用户手动 / 达上限','Manual / Max rounds')+'</option>'
        +participants.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
      if(prevCloser==='consensus'||prevCloser==='user'||participants.includes(prevCloser))closerEl.value=prevCloser;
    }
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
    if(closerEl)payload.closer=closerEl.value||'consensus';
    if(minEffEl){const raw=String(minEffEl.value??'').trim();payload.min_effective_rounds=raw===''?null:Number(raw);}
    if(blindEl)payload.blind_first=!!blindEl.checked;
    if(S.debate?.can_resume){
      const checkpoint=S.debate.resume_id;
      if(!await meetConfirm(tr('上次论道还有断点。重新讨论将放弃断点，已完成的成员可能再次调用。','The previous debate has a saved checkpoint. Starting a new debate will discard it.'),{title:tr('重新讨论？','Start Fresh Debate?'),confirmText:tr('放弃断点并重开','Discard Checkpoint & Start')})||rid!==RID){submit.disabled=false;return}
      payload.replace_checkpoint=checkpoint;
    }
    const [ok,j]=await post(api('debate/start'),payload);
    submit.disabled=false;
    if(!ok){form.querySelector('.form-error').textContent=j.error||tr('启动失败','Failed to start debate');return}
    if(document.getElementById('debateForm')===form)hideModal();
    if(rid===RID){S.debate=j.debate;drawDebate();poll()}
  };
};
function openDebateResume(){
  const rid=RID;if(!canResumeDebate())return;
  const d=S.debate;
  const ids=(S.participants||[]).filter(id=>(agentMeta(id)||{}).kind!=='user'&&S.permissions?.[id]?.read&&S.permissions?.[id]?.post&&!S.ais?.[id]?.handed_off);
  const label=id=>(agentMeta(id)||{}).label||id;
  if(!ids.length){meetAlert(tr('请先邀请能读消息和发言的 Agent。','Invite at least one Agent with read and post permissions first.'),{title:tr('无法恢复论道','Cannot Resume Debate')});return;}
  const prevSet=new Set((d.participants||[]).filter(id=>ids.includes(id)));
  const failedSet=new Set((d.checkpoint&&Array.isArray(d.checkpoint.failed_agents))?d.checkpoint.failed_agents:[]);
  const checked=id=>prevSet.size?prevSet.has(id):true;
  const cpText=debateCheckpointText(d,label);
  const errText=d.last_error&&d.last_error.message?(d.last_error.ai?label(d.last_error.ai)+tr('：',': '):'')+d.last_error.message:'';
  const isSummaryStage=d.checkpoint&&d.checkpoint.stage==='summarizing';
  showModal('<h3>'+tr('从断点恢复论道','Resume Debate from Checkpoint')+'</h3>'
    +'<p class="hint">'+tr('原议题：','Topic: ')+esc(d.topic)+tr('（已完成 ',' (Completed: ')+esc(d.completed_rounds)+tr(' 轮','')+(d.max_rounds!=null?'/'+esc(d.max_rounds)+tr(' 轮',''):'')+tr('）',')')+'</p>'
    +(cpText||errText?'<div class="side-debate-checkpoint">'+(cpText?'<div>'+esc(cpText)+'</div>':'')+(errText?'<div class="side-debate-error">'+tr('上次失败：','Last error: ')+esc(errText)+'</div>':'')+'</div>':'')
    +'<form id="debateResumeForm">'
    +(d.candidates||[]).map(c=>'<label class="contact-pick"><input type="checkbox" name="adopt" value="'+Number(c.id)+'">'+tr('采用 ','Adopt ')+esc(label(c.agent))+tr(' 已公开的补交发言 #','’s posted reply #')+Number(c.id)+tr('，跳过本轮重跑',' and skip re-running this round')+'</label>').join('')
    +'<fieldset class="debate-agents"><legend>'+tr('参辩成员','Participants')+'</legend>'
    +ids.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'"'+(checked(id)?' checked':'')+'>'+esc(label(id))+(failedSet.has(id)?'<span class="debate-agent-tag">'+tr('上次失败','Failed')+'</span>':'')+'</label>').join('')
    +'</fieldset>'
    +'<label>'+tr('总结由谁负责','Summarizer (Chair)')+'<select name="moderator" required></select></label>'
    +(isSummaryStage?'':'<label class="contact-pick debate-blind-opt"><input type="checkbox" name="finish_now">'+tr('跳过剩余轮次，直接总结','Skip remaining rounds and summarize now')+'</label>')
    +'<p class="hint">'+tr('本轮已完成发言会自动保留。','Completed replies in this round are preserved.')+'</p>'
    +'<p class="form-error" role="alert"></p>'
    +'<div class="btns"><button type="button" id="debateResumeCancel">'+tr('取消','Cancel')+'</button><button class="pri" type="submit">'+tr('立即恢复','Resume Now')+'</button></div>'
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
    if(!ok){form.querySelector('.form-error').textContent=j.error||tr('恢复论道失败','Failed to resume debate');return}
    if(document.getElementById('debateResumeForm')===form)hideModal();
    if(rid===RID){S.debate=j.debate;drawDebate();poll()}
  };
}
function openDebateContinue(){
  const rid=RID;if(!canContinueDebate())return;
  const d=S.debate;
  const ids=(S.participants||[]).filter(id=>(agentMeta(id)||{}).kind!=='user'&&S.permissions?.[id]?.read&&S.permissions?.[id]?.post&&!S.ais?.[id]?.handed_off);
  const label=id=>(agentMeta(id)||{}).label||id;
  if(!ids.length){meetAlert(tr('请先邀请能读消息和发言的 Agent。','Invite at least one Agent with read and post permissions first.'),{title:tr('无法继续论道','Cannot Continue Debate')});return;}
  const prevSet=new Set((d.participants||[]).filter(id=>ids.includes(id)));
  const checked=id=>prevSet.size?prevSet.has(id):true;
  showModal('<h3>'+tr('继续论道','Continue Debate')+(typeof helpTip==='function'?helpTip('debate'):'')+'</h3><p class="hint">'+tr('原议题：','Topic: ')+esc(d.topic)+tr('（已辩 ',' (Completed: ')+esc(d.completed_rounds)+tr(' 轮','')+(d.effective_rounds?(tr('，有效 ',', Effective: ')+esc(d.effective_rounds)+tr(' 轮','')):'')+tr('）',')')+'</p><form id="debateContinueForm"><label>'+tr('补充反馈或追问','Feedback or Follow-Up')+'<textarea name="feedback" required placeholder="'+esc(tr('输入补充条件或追问…','Add constraints or follow-up questions…'))+'"></textarea></label><div class="debate-rounds has-effective"><label>'+tr('再辩最少轮数','Min New Rounds')+'<input name="minimum" type="number" min="0" step="1" value="1" required></label><label>'+tr('再辩最少有效轮数','Min Effective Rounds')+'<input name="min_effective_rounds" type="number" min="0" step="1" value="" placeholder="'+esc(tr('可选','Optional'))+'"></label><label>'+tr('再辩最多轮数','Max New Rounds')+'<input name="maximum" type="number" min="0" step="1" value="3" placeholder="'+esc(tr('留空不限','Unlimited'))+'"></label></div><label class="contact-pick debate-blind-opt"><input type="checkbox" name="blind_first" checked>'+tr('再辩首轮独立盲发','Blind first follow-up round')+'</label><fieldset class="debate-agents"><legend>'+tr('参辩成员','Participants')+'</legend>'+ids.map(id=>'<label class="contact-pick"><input type="checkbox" name="participant" value="'+esc(id)+'"'+(checked(id)?' checked':'')+'>'+esc(label(id))+'</label>').join('')+'</fieldset><div class="debate-roles-row"><label>'+tr('总结由谁负责','Summarizer (Chair)')+'<select name="moderator" required></select></label><label>'+tr('由谁截至','Concluded By')+'<select name="closer"></select></label></div><p class="form-error" role="alert"></p><div class="btns"><button type="button" id="debateContinueCancel">'+tr('取消','Cancel')+'</button><button class="pri" type="submit">'+tr('继续论道','Continue Debate')+'</button></div></form>');
  const form=document.getElementById('debateContinueForm'),moderator=form.elements.namedItem('moderator'),closerEl=form.elements.namedItem('closer'),submit=form.querySelector('[type=submit]');
  const selected=()=>[...form.querySelectorAll('input[name=participant]:checked')].map(i=>i.value);
  const sync=(prefer='',preferCloser='')=>{
    const prev=prefer||moderator.value,prevCloser=preferCloser||(closerEl?closerEl.value:'consensus'),participants=selected();
    moderator.innerHTML=participants.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
    if(participants.includes(prev))moderator.value=prev;
    if(closerEl){
      closerEl.innerHTML='<option value="consensus">'+tr('全员共识（默认）','Consensus (default)')+'</option>'
        +'<option value="user">'+tr('仅用户手动 / 达上限','Manual / Max rounds')+'</option>'
        +participants.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
      if(prevCloser==='consensus'||prevCloser==='user'||participants.includes(prevCloser))closerEl.value=prevCloser;
    }
  };
  form.onchange=()=>sync();sync(d.moderator||'',d.closer||'consensus');
  document.getElementById('debateContinueCancel').onclick=hideModal;
  form.elements.namedItem('feedback').focus();
  form.onsubmit=async e=>{
    e.preventDefault();if(rid!==RID||submit.disabled)return;
    const f=new FormData(form),max=f.get('maximum');submit.disabled=true;
    const blindEl=form.elements.namedItem&&form.elements.namedItem('blind_first');
    const minEffEl=form.elements.namedItem&&form.elements.namedItem('min_effective_rounds');
    const payload={feedback:f.get('feedback'),participants:selected(),min_rounds:Number(f.get('minimum')),max_rounds:max===''?null:Number(max),moderator:moderator.value};
    if(closerEl)payload.closer=closerEl.value||'consensus';
    if(minEffEl){const raw=String(minEffEl.value??'').trim();payload.min_effective_rounds=raw===''?null:Number(raw);}
    if(blindEl)payload.blind_first=!!blindEl.checked;
    if(d.can_resume){
      if(!await meetConfirm(tr('追加新一轮会放弃旧断点。保留原有进度请选从断点恢复。','Starting a follow-up round discards the old checkpoint. Use "Resume from Checkpoint" to keep previous progress.'),{title:tr('放弃断点？','Discard Checkpoint?'),confirmText:tr('继续追加','Continue Anyway')})||rid!==RID){submit.disabled=false;return}
      payload.replace_checkpoint=d.resume_id;
    }
    const [ok,j]=await post(api('debate/continue'),payload);
    submit.disabled=false;
    if(!ok){form.querySelector('.form-error').textContent=j.error||tr('继续论道失败','Failed to continue debate');return}
    if(document.getElementById('debateContinueForm')===form)hideModal();
    if(rid===RID){S.debate=j.debate;drawDebate();poll()}
  };
}
function debateProposalStatus(mid){
  const entry=S&&S.debate_proposals&&S.debate_proposals[String(mid)];
  return entry||{status:'pending'};
}
function attachDebateProposal(m,el){
  if(!el||!m||!m.debate_proposal||m.recalled)return;
  const old=el.querySelector('.debate-proposal-card');
  if(old)old.remove();
  const card=document.createElement('div');
  card.className='debate-proposal-card';
  card.dataset.proposalId=String(m.id);
  el.appendChild(card);
  renderDebateProposalCard(card,m);
}
function renderDebateProposalCard(card,m){
  const prop=m&&m.debate_proposal;
  if(!card||!prop)return;
  const rid=RID;
  const st=debateProposalStatus(m.id);
  const status=st.status||'pending';
  const sig=JSON.stringify([status,st.error||'',S?.debate?.status||'',(S?.participants||[]),resolveLang?.(getLangPref?.())||'zh']);
  if(card.dataset.sig===sig&&status!=='pending')return;
  if(card.dataset.sig===sig&&card.querySelector('form'))return;
  card.dataset.sig=sig;
  card.classList.toggle('is-resolved',status!=='pending');
  if(status==='started'){
    card.innerHTML='<span>✦ '+tr('已按此提案发起论道：','Debate started from proposal: ')+esc(prop.topic||'')+'</span><button type="button" class="debate-event-open">'+tr('查看论道','View Debate')+'</button>';
    const btn=card.querySelector('.debate-event-open');
    if(btn)btn.onclick=()=>setDebateBarOpen(true);
    return;
  }
  if(status==='dismissed'){
    card.innerHTML='<span>'+tr('已忽略论道提案：','Dismissed debate proposal: ')+esc(prop.topic||'')+'</span>';
    return;
  }
  const ids=(S?.participants||[]).filter(id=>(agentMeta(id)||{}).kind!=='user'&&S?.permissions?.[id]?.read&&S?.permissions?.[id]?.post&&!S?.ais?.[id]?.handed_off);
  const label=id=>(agentMeta(id)||{}).label||id;
  const chosenSet=new Set((Array.isArray(prop.participants)&&prop.participants.length?prop.participants:ids).filter(id=>ids.includes(id)));
  const finalIds=chosenSet.size?ids.filter(id=>chosenSet.has(id)):ids;
  const initMin=Number.isInteger(prop.min_rounds)?prop.min_rounds:0;
  const initEff=prop.min_effective_rounds==null?'':String(prop.min_effective_rounds);
  const initMax=prop.max_rounds==null?'':String(prop.max_rounds);
  const presets=[
    {id:'fast',label:tr('快速 2轮','Quick 2r'),min:0,eff:'',max:'2'},
    {id:'std',label:tr('标准 3轮·有效≥1','Standard 3r·eff≥1'),min:0,eff:'1',max:'3'},
    {id:'deep',label:tr('深挖 5轮·有效≥2','Deep 5r·eff≥2'),min:1,eff:'2',max:'5'},
  ];
  const activePreset=presets.find(p=>String(p.min)===String(initMin)&&p.eff===initEff&&p.max===initMax)?.id||'custom';
  card.innerHTML='<form class="debate-proposal-form">'
    +'<div class="debate-proposal-head">'
    +'<span class="debate-proposal-title">✦ '+tr('论道提案 · 确认后直接开辩','Debate Proposal · Review & Start')+'</span>'
    +'<div class="debate-proposal-presets">'
    +presets.map(p=>'<button type="button" data-preset="'+p.id+'" class="'+(activePreset===p.id?'active':'')+'">'+esc(p.label)+'</button>').join('')
    +'<button type="button" data-preset="custom" class="'+(activePreset==='custom'?'active':'')+'">'+tr('自定义','Custom')+'</button>'
    +'</div></div>'
    +(prop.reason?'<div class="hint" style="margin:0">'+esc(prop.reason)+'</div>':'')
    +'<label class="debate-proposal-field"><span>'+tr('议题','Topic')+'</span><input type="text" name="topic" required value="'+esc(prop.topic||'')+'"></label>'
    +'<div class="debate-proposal-grid" data-rounds-box'+(activePreset!=='custom'?' hidden':'')+'>'
    +'<label class="debate-proposal-field"><span>'+tr('最少轮数','Min Rounds')+'</span><input type="number" name="min_rounds" min="0" step="1" value="'+esc(String(initMin))+'"></label>'
    +'<label class="debate-proposal-field"><span>'+tr('最少有效轮','Min Effective')+'</span><input type="number" name="min_effective_rounds" min="0" step="1" placeholder="'+esc(tr('可选','Optional'))+'" value="'+esc(initEff)+'"></label>'
    +'<label class="debate-proposal-field"><span>'+tr('最多轮数','Max Rounds')+'</span><input type="number" name="max_rounds" min="0" step="1" placeholder="'+esc(tr('留空不限','Unlimited'))+'" value="'+esc(initMax)+'"></label>'
    +'</div>'
    +'<div class="debate-proposal-members">'
    +ids.map(id=>'<label><input type="checkbox" name="participant" value="'+esc(id)+'"'+(finalIds.includes(id)?' checked':'')+'>'+esc(label(id))+'</label>').join('')
    +'<label style="border-style:dashed"><input type="checkbox" name="blind_first"'+(prop.blind_first===false?'':' checked')+'>'+tr('首轮盲发','Blind R1')+'</label>'
    +'</div>'
    +'<div class="debate-roles-row">'
    +'<label class="debate-proposal-field"><span>'+tr('主持人 / 总结','Chair')+'</span><select name="moderator"></select></label>'
    +'<label class="debate-proposal-field"><span>'+tr('由谁截至','Concluded By')+'</span><select name="closer"></select></label>'
    +'</div>'
    +'<p class="debate-proposal-error" role="alert"'+(st.error?'':' hidden')+'>'+esc(st.error||'')+'</p>'
    +'<div class="debate-proposal-actions">'
    +'<button type="button" data-proposal-dismiss>'+tr('忽略','Dismiss')+'</button>'
    +'<button type="submit" class="pri" data-proposal-start>'+tr('立即开始论道','Start Debate Now')+'</button>'
    +'</div></form>';
  const form=card.querySelector('form');
  const modSel=form.elements.namedItem('moderator');
  const closerSel=form.elements.namedItem('closer');
  const roundsBox=form.querySelector('[data-rounds-box]');
  const errEl=form.querySelector('.debate-proposal-error');
  const getSelected=()=>[...form.querySelectorAll('input[name=participant]:checked')].map(i=>i.value);
  const syncRoles=(preferMod='',preferCloser='')=>{
    const curMod=preferMod||modSel.value,curCloser=preferCloser||closerSel.value,parts=getSelected();
    modSel.innerHTML=parts.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
    if(parts.includes(curMod))modSel.value=curMod;
    closerSel.innerHTML='<option value="consensus">'+tr('全员共识（默认）','Consensus (default)')+'</option>'
      +'<option value="user">'+tr('仅用户手动 / 达上限','Manual / Max rounds')+'</option>'
      +parts.map(id=>'<option value="'+esc(id)+'">'+esc(label(id))+'</option>').join('');
    if(curCloser==='consensus'||curCloser==='user'||parts.includes(curCloser))closerSel.value=curCloser;
  };
  syncRoles(prop.moderator||'',prop.closer||'consensus');
  form.addEventListener('change',e=>{if(e.target&&e.target.name==='participant')syncRoles();});
  form.querySelectorAll('[data-preset]').forEach(btn=>{
    btn.onclick=()=>{
      const pid=btn.dataset.preset;
      form.querySelectorAll('[data-preset]').forEach(b=>b.classList.toggle('active',b===btn));
      const found=presets.find(p=>p.id===pid);
      if(found){
        form.elements.namedItem('min_rounds').value=String(found.min);
        form.elements.namedItem('min_effective_rounds').value=found.eff;
        form.elements.namedItem('max_rounds').value=found.max;
        if(roundsBox)roundsBox.hidden=true;
      }else if(roundsBox){
        roundsBox.hidden=false;
      }
    };
  });
  const dismissBtn=form.querySelector('[data-proposal-dismiss]');
  const startBtn=form.querySelector('[data-proposal-start]');
  if(dismissBtn)dismissBtn.onclick=async()=>{
    if(rid!==RID)return;
    dismissBtn.disabled=true;
    const [ok,j]=await post(api('debate/proposal/dismiss'),{message_id:m.id});
    dismissBtn.disabled=false;
    if(!ok){errEl.textContent=j.error||tr('操作失败','Action failed');errEl.hidden=false;return;}
    S.debate_proposals=S.debate_proposals||{};
    S.debate_proposals[String(m.id)]={status:'dismissed'};
    renderDebateProposalCard(card,m);
  };
  form.onsubmit=async e=>{
    e.preventDefault();if(rid!==RID||startBtn.disabled)return;
    startBtn.disabled=true;errEl.hidden=true;
    const maxRaw=String(form.elements.namedItem('max_rounds').value||'').trim();
    const effRaw=String(form.elements.namedItem('min_effective_rounds').value||'').trim();
    const payload={
      topic:String(form.elements.namedItem('topic').value||'').trim(),
      participants:getSelected(),
      moderator:modSel.value,
      closer:closerSel.value||'consensus',
      min_rounds:Number(form.elements.namedItem('min_rounds').value||0),
      max_rounds:maxRaw===''?null:Number(maxRaw),
      min_effective_rounds:effRaw===''?null:Number(effRaw),
      blind_first:!!form.elements.namedItem('blind_first').checked,
      proposal_message_id:m.id,
    };
    if(S.debate?.can_resume){
      const cp=S.debate.resume_id;
      if(!await meetConfirm(tr('上次论道还有断点。按此提案开辩将放弃旧断点。','The previous debate has a saved checkpoint. Starting will discard it.'),{title:tr('放弃断点并开辩？','Discard Checkpoint & Start?'),confirmText:tr('放弃断点并开始','Discard & Start')})||rid!==RID){startBtn.disabled=false;return;}
      payload.replace_checkpoint=cp;
    }
    const [ok,j]=await post(api('debate/start'),payload);
    startBtn.disabled=false;
    if(!ok){errEl.textContent=j.error||tr('启动论道失败','Failed to start debate');errEl.hidden=false;return;}
    if(rid===RID){
      S.debate=j.debate;
      S.debate_proposals=S.debate_proposals||{};
      S.debate_proposals[String(m.id)]={status:'started'};
      drawDebate();poll();
    }
  };
}
function syncDebateProposals(){
  if(typeof feed==='undefined'||!feed||typeof feed.querySelectorAll!=='function')return;
  feed.querySelectorAll('.debate-proposal-card[data-proposal-id]').forEach(card=>{
    const id=Number(card.dataset.proposalId);
    const m=typeof msgById!=='undefined'?msgById[id]:null;
    if(m&&m.debate_proposal)renderDebateProposalCard(card,m);
  });
}
function drawDebateTriggerHint(plan){
  const requests=document.getElementById('relayRequests');
  if(!requests||typeof requests.querySelector!=='function')return;
  const old=requests.querySelector('.debate-trigger-hint');
  if(old)old.remove();
  if(plan&&plan.debate_trigger&&plan.debate_trigger.orchestrator){
    const span=document.createElement('span');
    span.className='debate-trigger-hint';
    const name=(agentMeta(plan.debate_trigger.orchestrator)||{}).label||plan.debate_trigger.orchestrator;
    span.textContent=tr('✦ 论道统筹：将先由 @'+name+' 整理提案（点击「回复设置」可改选）','✦ Debate trigger: @'+name+' will draft a proposal first (click Reply Settings to change)');
    requests.append(span);
  }
  requests.hidden=!requests.childElementCount;
};
function syncUndo(){
  const done=new Set((S&&S.steps_undone)||[]);
  document.querySelectorAll('.undo').forEach(b=>{const u=done.has(+b.dataset.step);b.disabled=u;b.textContent=u?tr('已撤回','Undone'):tr('撤回这一步','Undo Step')});
}
async function undoStep(n){
  const [pok,pj]=await post(api('undo/preview'),{step:n});
  if(!pok){await meetAlert(pj.error||tr('失败','Undo failed'),{title:tr('撤回失败','Undo Failed')});await loadState();poll();return}
  const pl=pj.plan||{items:[],outside:[]};
  const lst=pl.items.map(i=>{const a=i.act==='删除'?tr('删除（这步新增的）','Delete (added in this step)'):i.act==='还原'?tr('还原成改前','Restore previous version'):tr('撤不回，不动','Cannot undo (unchanged)');return a+'  '+i.path}).join('\n');
  if(!await meetConfirm(tr('撤回 ','Undo ')+pl.ai+tr(' 的这一步？只动它自己记录里的这些文件：\n\n','’s edit step? Only these tracked files will be changed:\n\n')+lst+(pl.outside.length?(tr('\n\n项目外的文件撤不回：\n','\n\nFiles outside the project cannot be undone:\n')+pl.outside.join('\n')):''),{title:tr('按步撤回','Undo Edit Step'),confirmText:tr('确认撤回','Undo Step'),danger:true}))return;
  const [ok,j]=await post(api('undo'),{step:n});
  if(!ok)await meetAlert(j.error||tr('失败','Undo failed'),{title:tr('撤回失败','Undo Failed')});
  await loadState();poll();
}
let modeSwitching=false;
async function toggleMode(to=(S&&S.mode==='work')?'discuss':'work'){
  const view=globalThis.roomNavigation?.current;
  if(!S||globalThis.roomNavigation?.localReady(RID)===false)return false;
  if(S?.mode===to)return true;
  if(modeSwitching)return false;
  modeSwitching=true;
  if(typeof syncComposerBar==='function')syncComposerBar();
  try{
    const [ok,j]=await post(api('mode'),{mode:to});
    if(view!==globalThis.roomNavigation?.current)return false;
    if(ok){
      if(typeof discardPendingStates==='function')discardPendingStates();
      if(S){S.mode=to;drawState();}
    }else await meetAlert(j.error||tr('失败','Failed to switch mode'),{title:tr('切换模式失败','Mode Switch Failed')});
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
  showModal('<div class="connection-heading"><button type="button" class="modal-back" id="moveTopBack">'+tr('← 返回','← Back')+'</button><h3>'+tr('移动会话','Move Session')+'</h3><button type="button" id="moveClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div><label>'+tr('目标项目','Target Project')+'<select id="moveProject">'+destinations.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>').join('')+'</select></label><p id="moveError" role="alert"></p><div class="btns"><button type="button" id="moveBack">'+tr('返回','Back')+'</button><button type="button" id="moveSave" class="pri">'+tr('移动会话','Move Session')+'</button></div>');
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
    document.getElementById('moveError').textContent=result.error||tr('移动失败','Move failed');
  };
}
async function openList(showTrash){
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  let j,tj;
  try{
    const opts={cache:'no-store'};
    if(typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function')opts.signal=AbortSignal.timeout(12000);
    const [r1,r2]=await Promise.all([fetch('/api/rooms',opts),fetch('/api/trash',opts)]);
    j=await r1.json();
    tj=await r2.json();
    if(!j||!Array.isArray(j.rooms))throw Error(tr('无法读取会话列表','Unable to load sessions'));
    if(!tj||!Array.isArray(tj.trash))tj={trash:[]};
  }catch(e){
    showModal('<div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="lErrBack">'+tr('← 返回','← Back')+'</button>':'')+'<h3>'+tr('项目与会话管理','Projects & Sessions')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'
      +'<p class="hint" role="alert">'+esc(tr('暂时无法读取项目与会话列表，请检查主机连接后重试。','Unable to load projects & sessions. Check your host connection and retry.'))+'</p>'
      +'<div class="btns"><button type="button" class="pri" id="lErrRetry">'+tr('重试','Retry')+'</button><button type="button" data-modal-close>'+tr('关闭','Close')+'</button></div>');
    if(canBack&&document.getElementById('lErrBack'))document.getElementById('lErrBack').onclick=()=>popModalBack();
    if(document.getElementById('lErrRetry'))document.getElementById('lErrRetry').onclick=()=>openList(showTrash);
    return;
  }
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
    return '<div class="item project-item"><span class="tt">'+esc(p.name)+' <small>'+st.count+tr(' 场会话',' session(s)')+(folders.length>1?' · '+folders.length+tr(' 个目录',' folders'):'')+(st.inTrash?tr(' · 回收站 ',' · Trash: ')+st.inTrash+tr(' 场',''):'')+'</small></span><span class="acts">'+(isRemote?'':'<button type="button" data-project-edit="'+esc(p.id)+'">'+tr('设置','Settings')+'</button>')+'<button type="button" data-project-delete="'+esc(p.id)+'"'+(st.busy?' disabled':'')+'>'+tr('删除项目','Delete Project')+'</button></span></div>';
  }).join('');
  const rows=j.rooms.map(m=>{const cur=m.id===RID,b=roomBadge(m),projectName=projectNames.get(m.project),canMove=projects.some(p=>p.id!==m.project);return '<div class="item'+(m.archived?' arch':'')+'" data-id="'+esc(m.id)+'"><span class="tt">'+(b?'<span class="rl"><span class="b '+b[0]+'">'+esc(b[1])+'</span></span> ':'')+esc(m.title)+(projectName?' <small>· '+esc(projectName)+'</small>':' <small>· '+tr('独立会话','Standalone')+'</small>')+(cur?' <small>'+tr('（这个标签页）','(this tab)')+'</small>':'')+(m.archived?' <small>'+tr('（已归档）','(archived)')+'</small>':'')+'</span><span class="acts"><small>'+esc(m.created.slice(5,16))+'</small>'+
    '<button type="button" class="rn">'+tr('改名','Rename')+'</button><button type="button" class="mv"'+(canMove?'':' disabled')+'>'+tr('移动到项目','Move')+'</button><button type="button" class="ab" data-on="'+(m.archived?0:1)+'">'+(m.archived?tr('取消归档','Unarchive'):tr('归档','Archive'))+'</button><button type="button" class="db"'+((m.running||[]).length||m.queued?' disabled':'')+'>'+tr('删除','Delete')+'</button></span></div>'}).join('');
  const trows=tj.trash.map(m=>'<div class="item" data-id="'+esc(m.id)+'" data-title="'+esc(m.title)+'"><span class="tt">'+esc(m.title)+'</span><span class="acts"><button type="button" class="rb">'+tr('恢复','Restore')+'</button><button type="button" class="pb">'+tr('彻底删除','Purge')+'</button></span></div>').join('');
  const isTrashOpen=()=>document.getElementById('trashBox')?.style.display==='block';
  const pushListBack=()=>{if(typeof pushModalBack==='function'){const trash=isTrashOpen();pushModalBack(()=>openList(trash));}};
  showModal('<div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="lBack">'+tr('← 返回','← Back')+'</button>':'')+'<h3>'+tr('项目与会话管理','Projects & Sessions')+'</h3><button type="button" id="lHeaderClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div><h4>'+tr('项目','Projects')+'</h4>'+(projectRows||'<p class="hint">'+tr('暂无项目','No projects')+'</p>')+
    '<h4>'+tr('会话','Sessions')+'</h4>'+(rows||'<div class="hint">'+tr('暂无会话','No sessions')+'</div>')+
    '<div class="btns" style="margin-top:10px"><button type="button" id="lTrash">'+tr('回收站（','Trash (')+tj.trash.length+tr('）',')')+'</button><button type="button" id="lClose">'+tr('关闭','Close')+'</button></div>'+
    '<div id="trashBox" style="display:'+(showTrash?'block':'none')+'"><h3 style="margin-top:14px">'+tr('回收站','Trash')+'</h3>'+(trows||'<div class="hint">'+tr('空','Empty')+'</div>')+
    (tj.trash.length?'<div class="btns" style="margin-top:8px"><button type="button" id="lPurge">'+tr('清空回收站','Empty Trash')+'</button></div>':'')+
    '</div>');
  if(canBack&&document.getElementById('lBack'))document.getElementById('lBack').onclick=()=>popModalBack();
  if(document.getElementById('lHeaderClose'))document.getElementById('lHeaderClose').onclick=hideModal;
  document.getElementById('lClose').onclick=hideModal;
  document.getElementById('lTrash').onclick=()=>{const b=document.getElementById('trashBox');b.style.display=b.style.display==='none'?'block':'none'};
  const act=async(url,body)=>{const [ok,jj]=await post(url,body);if(!ok){await (typeof uiAlert==='function'?uiAlert(jj.error||tr('失败','Action failed'),{title:tr('操作失败','Action Failed')}):(alert(jj.error||tr('失败','Action failed')),Promise.resolve()));return false}return true};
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
      const msg=st.count?tr('删除项目「','Delete project "')+name+tr('」？项目下的 ','"? Its ')+st.count+tr(' 场会话（含已归档）会移入回收站，磁盘上的工作文件夹会保留。',' session(s) will move to Trash; your folder on disk stays untouched.'):tr('删除项目「','Delete project "')+name+tr('」？磁盘上的工作文件夹会保留。','"? Your folder on disk stays untouched.');
      if(!await askConfirm(msg,{title:tr('删除项目','Delete Project'),confirmText:tr('删除项目','Delete Project'),danger:true}))return;
      button.disabled=true;
      const [ok,res]=await post('/api/projects/delete',{id});
      if(!ok){await meetAlert((res&&res.error)||tr('失败','Delete failed'),{title:tr('删除失败','Delete Failed')});button.disabled=false;return}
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
    if(!await askConfirm(id?tr('彻底删除「','Permanently delete "')+title+tr('」及对应的 Agent 会话？','" and its linked Agent sessions?'):tr('彻底删除回收站里的所有会话及对应的 Agent 会话？','Permanently delete all sessions in Trash and their linked Agent sessions?'),{title:tr('彻底删除','Purge Permanently'),confirmText:tr('彻底删除','Purge'),danger:true}))return;
    const owner=document.getElementById('trashBox');owner.querySelectorAll('button').forEach(b=>b.disabled=true);
    button.textContent=tr('正在清理…','Purging…');
    const [ok,result]=await post('/api/trash/purge',id?{id}:{});
    pollRooms();
    if(document.getElementById('trashBox')!==owner)return;
    const rows=(result.cleanup||[]).map(x=>'<li><b>'+esc(x.room)+' · '+esc(x.ai)+'</b><p>'+esc(x.message)+'</p><code>'+esc(x.session)+'</code></li>').join('');
    showModal('<div class="connection-heading"><button type="button" class="modal-back" id="cleanupBack">'+tr('← 返回','← Back')+'</button><h3>'+tr('回收站清理结果','Trash Cleanup Results')+'</h3><button type="button" id="cleanupClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'+(ok?'':'<p role="alert">'+esc(result.error||tr('清理失败','Cleanup failed'))+'</p>')+(rows?'<ul class="cleanup-results">'+rows+'</ul>':'<p class="hint">'+tr('没有需要报告的 Agent 会话。','No Agent sessions to report.')+'</p>')+'<div class="btns"><button class="pri" type="button" id="cleanupDone">'+tr('返回回收站','Back to Trash')+'</button></div>');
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
      if(!await askConfirm(tr('删除「','Delete "')+el.querySelector('.tt').textContent+tr('」？（若无成员在终端运行，将同步清理 Agent 端对应会话）','"? (Linked Agent sessions will also be cleaned up if none are active in terminal.)'),{title:tr('删除会话','Delete Session'),confirmText:tr('删除','Delete'),danger:true}))return;
      if(await act('/api/rooms/delete',{id:el.dataset.id})){
        if(el.dataset.id===RID){hideModal();roomViewGeneration++;RID=null;resetRoomView();const params=new URLSearchParams(location.search);params.delete('r');history.replaceState({},'',location.pathname+(params.size?'?'+params.toString():''));await pickRoom()}
        else {await pollRooms();openList(true)}
      }};
    el.onclick=()=>{hideModal();setMeetingSide(false);switchRoom(el.dataset.id)};
  });
}
function openAi(a){
  const tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  const x=S&&S.ais&&S.ais[a];if(!x)return;
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const title=esc((CONTACTS.find(c=>c.id===a)||{}).label||a);
  let h='<div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="aBack">'+tr('← 返回','← Back')+'</button>':'')+'<h3>'+title+'</h3><button type="button" id="aHeaderClose" aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>';
  const mo=x.model||{models:[],efforts:[],model:'',effort:''};
  const aiBusy=!!(x.busy||(S&&((S.running||[]).includes(a)||(S.running||[]).includes('compact:'+a))));
  h+=modelSettingsMarkup(mo,aiBusy);
  h+=executionSettingsMarkup(a,(S.execution||{})[a],aiBusy);
  const spec=agentMeta(a)||{};
  const hasTerminal=['claude','codex'].includes(spec.driver)||x.handoff;
  if(hasTerminal){
    h+='<details class="connection-advanced" style="margin-top:14px"><summary>'+tr('开发者选项：终端接管与会话命令','Developer: Terminal Handoff & CLI Command')+'</summary>';
    if(!x.session)h+='<div class="hint">'+tr('尚未建立会话','No session yet')+'</div>';
    else h+='<div class="hint">'+(x.handed_off?tr('已交接给终端','Handed off to terminal'):tr('在当前会话中','Active in session'))+'</div><code>'+esc(x.cmd||'')+'</code>';
    h+='<div class="btns" style="justify-content:flex-start;margin-top:8px">';
    if(x.session)h+='<button type="button" id="aCopy">'+tr('复制命令','Copy Command')+'</button>';
    h+='<button type="button" id="aToggle"'+((!x.session||(!x.handed_off&&x.busy)||(!x.handoff&&!x.handed_off))?' disabled':'')+'>'+(x.handed_off?tr('收回','Return to Session'):tr('交给终端','Hand Off to Terminal'))+'</button></div>';
    if(x.session&&!x.handed_off&&x.busy)h+='<div class="hint">'+tr('运行中，结束后可交接','Busy — wait to hand off')+'</div>';
    h+='</details>';
  }
  h+='<div class="btns" style="margin-top:14px">'+(x.session?'<button type="button" id="aReset"'+((aiBusy||x.handed_off)?' disabled':'')+'>'+tr('重开会话上下文','Reset Context')+'</button>':'')+'<button type="button" id="aClose">'+tr('关闭','Close')+'</button></div>';
  showModal(h);
  bindModelSettings(a,mo,aiBusy);
  bindExecutionSettings(a,(S.execution||{})[a],aiBusy);
  if(canBack&&document.getElementById('aBack'))document.getElementById('aBack').onclick=()=>popModalBack();
  if(document.getElementById('aHeaderClose'))document.getElementById('aHeaderClose').onclick=hideModal;
  document.getElementById('aClose').onclick=hideModal;
  const reset=document.getElementById('aReset');if(reset)reset.onclick=async()=>{
    if(!await meetConfirm(tr('下次 @ ','Start a fresh session next time you @')+a+tr(' 时开启新会话？此会话的聊天记录仍会保留。','? Chat history in this room will be kept.'),{title:tr('重开 Agent 会话','Reset Agent Session'),confirmText:tr('确认重开','Reset')}))return;
    const rid=RID;reset.disabled=true;
    const [ok,j]=await post(api('session/reset'),{ai:a});
    if(rid!==RID)return;
    if(!ok){await meetAlert(j.error||tr('重开失败','Reset failed'),{title:tr('重开失败','Reset Failed')});reset.disabled=false;return}
    await loadState();poll();if(document.getElementById('aReset')===reset)openAi(a);
  };
  const c=document.getElementById('aCopy');if(c)c.onclick=()=>{copyText(x.cmd);c.textContent=tr('已复制','Copied')};
  const t=document.getElementById('aToggle');if(t)t.onclick=async()=>{
    const [ok,j]=await post(api('handoff'),{ai:a,on:!x.handed_off});
    if(!ok){await meetAlert(j.error||tr('失败','Action failed'),{title:tr('操作失败','Action Failed')});return}
    await loadState();poll();openAi(a);
  };
}
document.getElementById('bList').onclick=()=>{document.body.classList.remove('nav-open');openList()};
const pendingStops=new Set();
const stopsEl=document.getElementById('stops');
function drawStops(){
  // 压缩停不了（也不该停），只在它真在回话或排着回话时出"停"
  const busy=((S&&S.participants)||[]).filter(a=>{const x=S&&S.ais&&S.ais[a];return S&&((S.running||[]).includes(a)||(x&&x.busy&&!x.compacting))});
  const each=!!(S&&S.stop_each);   // 旧版后端不认按人停，只给全停
  const stopPrefix=tr('停 ','Stop ');
  const stopAll=tr('全停','Stop All');
  const want=String(pendingStops.has(RID))+tr('zh','en')+':'+(each?busy.map(a=>stopPrefix+a):[]).concat(busy.length>1||(!each&&busy.length)?[stopAll]:[]).join('|');
  if(stopsEl.dataset.k===want)return;stopsEl.dataset.k=want;
  stopsEl.innerHTML='';
  if(each)busy.forEach(a=>{const b=document.createElement('button');b.type='button';b.textContent=stopPrefix+a;b.title=stopPrefix+a;b.onclick=()=>stopAi(a);stopsEl.appendChild(b)});
  if(busy.length>1||(!each&&busy.length)){const b=document.createElement('button');b.type='button';b.textContent=each?stopAll:tr('停','Stop');b.onclick=()=>stopAi('');stopsEl.appendChild(b)}
  if(pendingStops.has(RID))for(const button of stopsEl.querySelectorAll('button'))button.disabled=true;
}
async function stopAi(a){
  const rid=RID,view=globalThis.roomNavigation?.current;
  if(!rid||pendingStops.has(rid))return;
  const turns=Object.fromEntries((S?.participants||[]).filter(id=>(!a||id===a)&&
    (S.running?.includes(id)||S.ais?.[id]?.busy)).map(id=>[id,S.live?.[id]?.turn||'queued']));
  const who=a||tr('会里的 AI','running AIs');
  if(!await meetConfirm(tr('强行打断 ','Force stop ')+who+tr('？\n\n将清除排队并拒收迟到结果。执行端可能仍在运行或消耗额度。\n已经改了的文件不会自动还原，干活模式下可以按步骤撤回。','?\n\nQueued turns will be cleared and late replies discarded. The endpoint may still finish in the background.\nModified files are not reverted automatically; use Step Undo in Work mode.'),{title:tr('停止执行','Stop Execution'),confirmText:tr('强行打断','Force Stop'),danger:true}))return;
  if(rid!==RID||view!==globalThis.roomNavigation?.current||pendingStops.has(rid))return;
  pendingStops.add(rid);
  for(const button of stopsEl.querySelectorAll('button'))button.disabled=true;
  drawStatus();
  try{
    const [ok,j]=await post(api('stop'),{ai:a,turns},AbortSignal.timeout(9000));
    if(rid!==RID||view!==globalThis.roomNavigation?.current)return;
    if(!ok)await meetAlert(j.unconfirmed?tr('尚未收到停止回执，请核对任务状态后重试。','No stop receipt yet. Check status before retrying.'):j.error,
      {title:tr('未确认停止','Stop unconfirmed')});
  }finally{
    pendingStops.delete(rid);
    if(rid===RID&&view===globalThis.roomNavigation?.current){
      stopsEl.dataset.k='';
      await loadState();
      await poll();
      drawStops();drawStatus();
    }
  }
}
document.getElementById('bWrap').onclick=async()=>{
  const view=globalThis.roomNavigation?.current;
  const targetId=wrapupTarget();
  const targetName=targetId?((agentMeta(targetId)||{}).label||targetId):'AI';
  if(!await meetConfirm(targetName+tr(' 会把这场会话定下的结论写进工作文件夹里的文档（文件夹里有 wrapup 技能就照它做），然后 git 提交并推送。\n这一轮它有完整权限，不管现在是讨论还是干活模式。',' will write this session’s conclusions into project docs (using your wrapup skill if present), then commit and push.\nIt runs with full permissions for this turn regardless of Discuss/Work mode.'),{title:tr('整理并落盘','Wrap Up Session'),confirmText:tr('开始落盘','Start Wrap Up')}))return;
  if(view!==globalThis.roomNavigation?.current)return;
  const [ok,j]=await post(api('wrapup'));if(!ok)await meetAlert(j.error||tr('失败','Wrap up failed'),{title:tr('落盘失败','Wrap Up Failed')});setMeetingSide(false);poll();
};
document.getElementById('bAgents').onclick=()=>{setMeetingSide(false);openAgents()};
// ===== 正在改的文件（文件护栏）=====
const claimList=document.getElementById('claimList');
let claimSig='';
function drawClaims(){
  const cs=(S&&S.claims)||[];
  document.getElementById('claims').classList.toggle('on',true);
  const sig=JSON.stringify([tr('zh','en'),cs]);if(sig===claimSig)return;claimSig=sig;
  claimList.innerHTML=cs.length?cs.map(c=>{
    const nm=c.shown.replace(/[\\/]+$/,'').split(/[\\/]/).pop()||c.shown;
    const how=c.kind==='auto'?tr('这一轮在改','Editing this turn'):tr('占着','Locked')+(c.mins_left!=null?(tr('，还剩约 ',', ~')+c.mins_left+tr(' 分钟','m left')):'')+(c.reason?(tr('：',': ')+c.reason):'');
    return '<li class="ai-'+esc(c.ai)+'"><span class="cf"><b>'+esc(nm)+(c.dir?'/':'')+'</b> · '+esc(c.who)+'<small>'+esc(how)+' · '+esc(c.shown)+'</small></span><button type="button" data-key="'+esc(c.key)+'" title="'+esc(tr('放开锁','Release lock'))+'">'+tr('放开','Release')+'</button></li>';
  }).join(''):'<li style="color:var(--faint)">'+tr('暂无文件占用','No active locks')+'</li>';
}
claimList.onclick=async e=>{
  const b=e.target.closest('button[data-key]');if(!b)return;
  if(!await meetConfirm(tr('强行放开这个文件？\n\n占着它的 AI 可能还在改；放开后别的 AI 就能同时改它了。','Force release this file lock?\n\nThe current owner may still be editing it; releasing lets other AIs edit it concurrently.'),{title:tr('放开文件锁','Release File Lock'),confirmText:tr('强行放开','Force Release'),danger:true}))return;
  const [ok,j]=await post('/api/claims/release',{key:b.dataset.key});if(!ok)await meetAlert(j.error||tr('失败','Release failed'),{title:tr('放开失败','Release Failed')});await loadState();
};
document.getElementById('cMine').onclick=()=>{
  const wd=(S&&S.workdir)||'';
  showModal('<h3>'+tr('标记我正在改的文件','Lock Files I’m Editing')+(typeof helpTip==='function'?helpTip('file-guard'):'')+'</h3>'
    +'<form id="claimMineForm">'
    +'<label>'+tr('文件或目录路径','File or Folder Paths')+'<textarea id="claimMinePaths" rows="4" required placeholder="'+(wd?tr('每行一个路径，如 src/app.py','One path per line, e.g. src/app.py'):tr('每行一个完整路径','One full path per line'))+'"></textarea></label>'
    +'<label>'+tr('占用时长（分钟）','Lock Duration (minutes)')+'<input id="claimMineMins" type="number" min="1" max="240" value="60" required></label>'
    +'<p class="form-error" id="claimMineError" role="alert"></p>'
    +'<div class="btns"><button type="button" id="claimMineCancel">'+tr('取消','Cancel')+'</button><button type="submit" class="pri">'+tr('占住文件','Lock Files')+'</button></div>'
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
    if(!raw.length){errEl.textContent=tr('请至少填写一个文件路径','Enter at least one file path');return}
    const minutes=Math.min(240,Math.max(1,Number(minsEl.value)||60));
    submitBtn.disabled=true;errEl.textContent='';
    const [ok,j]=await post('/api/claims/mine',{paths:raw.map(resolveClaimPath),minutes});
    submitBtn.disabled=false;
    if(!ok){errEl.textContent=j.error||tr('占位失败','Lock failed');return}
    hideModal();
    if(j.blocked&&j.blocked.length)await meetAlert(tr('这些现在被 AI 占着，没占上：\n','Already locked by an AI:\n')+j.blocked.map(x=>x.path+tr('（',' (')+x.by+tr('）',')')).join('\n'),{title:tr('部分文件被占用','Some Files Locked')});
    await loadState();
  };
};

// ===== 工具：这场会议里 MCP / 插件 / 技能开哪些 =====
async function loadTools(a,x){
  const onSaved=arguments.length>2?arguments[2]:null;
  const box=document.getElementById('toolsBox');if(!box)return;
  const rid=RID,url=api('tools'),current=()=>RID===rid&&document.getElementById('toolsBox')===box;
  let t;
  try{const r=await fetch(url+'?ai='+a,{cache:'no-store'});t=await r.json();if(!r.ok)throw 0}catch(e){if(current())box.innerHTML='<div class="hint">'+tr('读不到工具清单','Failed to load tools list')+'</div>';return}
  if(!current())return;
  const li=(id,on,name,sub,tags,locked)=>'<li class="'+(locked?'lk':'')+'"><input type="checkbox" data-id="'+esc(id)+'"'+(on?' checked':'')+(locked?' disabled':'')+'><span class="tn">'+esc(name)+(tags||[]).map(g=>'<span class="tg">'+esc(g)+'</span>').join('')+(sub?'<small>'+esc(sub)+'</small>':'')+'</span></li>';
  const empty='<li class="empty">'+tr('（没有）','(None)')+'</li>';
  const pName=id=>id.replace(/@.*$/,'');
  box.innerHTML=
    '<div class="hint">'+tr('仅作用于本会话的 ','Session scope: ')+esc(a)+(typeof helpTip==='function'?helpTip('models-skills'):'')+'</div>'+
    '<h4>'+tr('MCP 服务','MCP Servers')+' <small style="font-weight:400;color:var(--mut)">'+tr('干活模式加载','Work mode')+'</small></h4><ul class="tl" id="tMcp">'+(t.mcp.map(m=>li(m.name,m.on,m.name,m.source)).join('')||empty)+'</ul>'+
    '<h4>'+tr('插件','Plugins')+'</h4><ul class="tl" id="tPlug">'+(t.plugins.map(p=>li(p.id,p.on,p.label||pName(p.id),p.label?'':p.id,[p.hooks?tr('带钩子','hooks'):'',p.synced?tr('claude.ai 同步','synced'):'',p.global?'':tr('平时关着','off globally')].filter(Boolean))).join('')||empty)+'</ul>'+
    '<h4>'+tr('技能','Skills')+'</h4><ul class="tl" id="tSkill">'+(t.skills.map(k=>li(k.name,k.on,k.name,(k.locked?tr('随插件 · ','Bundled · '):k.source+' · ')+(k.desc||''),[],k.locked)).join('')||empty)+'</ul>'+
    '<div class="btns"><button type="button" id="tSave"'+(x.busy?' disabled':'')+'>'+tr('保存工具设置','Save Tool Settings')+'</button></div>'+
    (x.busy?'<div class="hint">'+tr('运行中，结束后可修改','Busy — wait to modify')+'</div>':'<div class="hint">'+tr('保存后下轮生效','Applies next turn')+'</div>');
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
    if(!ok){await meetAlert(j.error||tr('失败','Save failed'),{title:tr('保存失败','Save Failed')});return}
    if(typeof window!=='undefined'&&(window.AnYHarness||window.CojamHarness)&&typeof (window.AnYHarness||window.CojamHarness).invalidateRoomTools==='function'){
      (window.AnYHarness||window.CojamHarness).invalidateRoomTools(rid,a);
    }
    await loadState();
    if(typeof onSaved==='function')await onSaved();
    else openAi(a);
  };
}
drawQuick();
if(typeof window!=='undefined'&&typeof window.addEventListener==='function'){
  window.addEventListener('any:lang-changed',()=>{
    const expBtn=document.getElementById('bExportMd');
    if(expBtn){expBtn.textContent=tr('导出 MD','Export MD');expBtn.title=tr('将本场会话记录导出为 Markdown 文件','Export session transcript as Markdown');}
    syncMeetingSideLayout();
    drawState();
  });
}

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    liveCards, attachAgentProgress, drawStatus, showAnn, closeEdit, boardPost, setMeetingSide, fmtK, ctxTitle, agentMeta, isAgent, agentColor, agentLetter, drawQuick, AG_DRV, driverLabel, drawState, openRename, exportRoomMarkdown, setDebateBarOpen, canContinueDebate, canResumeDebate, drawDebate, openDebateResume, openDebateContinue, syncUndo, undoStep, toggleMode, openList, openAi, stopAi, loadTools
  });
  Object.defineProperties(window, {
    lastRun: { configurable: true, get: () => lastRun, set: value => { lastRun = value; } },
    annVal: { configurable: true, get: () => annVal, set: value => { annVal = value; } },
    boardSig: { configurable: true, get: () => boardSig, set: value => { boardSig = value; } },
    agCat: { configurable: true, get: () => agCat, set: value => { agCat = value; } },
    modeSwitching: { configurable: true, get: () => modeSwitching, set: value => { modeSwitching = value; } },
  });
}
