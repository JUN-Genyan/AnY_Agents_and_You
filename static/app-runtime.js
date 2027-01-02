import { subscribe } from './app/events.js';
var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
let polling=null, roomViewGeneration=0, recallCount=0, lastStateSyncAt=0;   // 渲染时也保持单次轮询，切换会话后丢弃旧批次
// The only transition into a local or a remote room. RID is deliberately
// empty during remote access so a local command can never address that host.
const roomNavigation = {
  current:null,
  key(target){
    return 'any.read.'+JSON.stringify([target.scope,target.host,target.id]);
  },
  remember(){
    const target=this.current;
    if(!target?.ready)return;
    const position=feed.scrollHeight-feed.clientHeight-feed.scrollTop<60?-1:feed.scrollTop;
    try{sessionStorage.setItem(this.key(target),String(position))}catch{}
  },
  start(id,{host='',scope='',title='',retry=null}={}){
    this.remember();
    this.current?.controller.abort();
    ta.blur();
    const view=this.current={id,host,scope,title:title||id,ready:false,retry,
      generation:++roomViewGeneration,controller:new AbortController()};
    RID=host?null:id;
    discardPendingStates();
    resetRoomView();
    drawState();
    drawStatus();
    const popover=document.getElementById('composerPopover');
    if(popover)popover.hidden=true;
    document.getElementById('title').textContent=view.title;
    this.block(view);
    return view;
  },
  block(view,error=''){
    if(this.current!==view)return;
    view.ready=false;
    document.body.classList.add('room-opening');
    document.body.classList.remove('no-room');
    const status=document.getElementById('roomOpening');
    status.hidden=false;
    status.querySelector('span').textContent=error||tr('正在打开「'+view.title+'」…','Opening “'+view.title+'”…');
    const retry=document.getElementById('roomRetry');
    retry.hidden=!error;
    retry.onclick=()=>{if(this.current===view)(view.retry||(()=>switchRoom(view.id,true)))()};
    this.controls();
  },
  controls(){
    const view=this.current;
    if(!view)return;
    const disabled=!this.localReady(RID);
    const reason=coreLink.blocked
      ?tr('主机连接暂不可用或正在重连，请稍候','Host connection is busy or reconnecting')
      :(!view.ready?tr('会话正在加载，请稍候…','Session is still loading…')
        :view.host?tr('远端只读查看模式不可用','Unavailable in remote read-only view'):'');
    const defaultTitles={
      clip:tr('添加附件','Attach files'),
      sideToggleBtn:tr('会议详情与管理','Session details & inspector'),
      send:tr('发送','Send'),
    };
    for(const id of ['clip','file','sideToggleBtn']){
      const el=document.getElementById(id);
      if(!el)continue;
      el.disabled=disabled;
      if(defaultTitles[id])el.title=disabled&&reason?reason:defaultTitles[id];
    }
    if(!view.host){
      ta.disabled=!view.ready;
      const sendEl=document.getElementById('send');
      if(sendEl){
        sendEl.disabled=disabled;
        sendEl.title=disabled&&reason?reason:defaultTitles.send;
      }
    }
  },
  localReady(id){
    const view=this.current;
    return !coreLink.blocked&&!!id&&RID===id&&view?.id===id&&!view.host&&view.ready&&view.generation===roomViewGeneration&&S?.meeting===id;
  },
  finish(view){
    if(!view||this.current!==view||view.ready||view.generation!==roomViewGeneration)return;
    if(!view.host&&(S?.meeting!==view.id||curMeeting!==view.id))return;
    view.ready=true;
    document.body.classList.remove('room-opening','no-room');
    document.getElementById('roomOpening').hidden=true;
    this.controls();
    let position=-1;
    try{position=Number(sessionStorage.getItem(this.key(view))??-1)}catch{}
    feed.scrollTop=position<0?feed.scrollHeight:position;
    queueJump();
    if(!view.host){
      if(!view.uploadsResumed){view.uploadsResumed=true;resumeDraftUploads(view.id)}
      if(pendingComposerFocus?.id===view.id){
        if(document.activeElement===pendingComposerFocus.previous&&!ta.disabled)ta.focus({preventScroll:true});
        pendingComposerFocus=null;
      }
    }
  },
  fail(generation){
    const view=this.current;
    if(view&&!view.host&&view.generation===generation&&!view.ready){
      this.block(view,tr('无法打开「'+view.title+'」，请重试或选择其他会话。','Unable to open “'+view.title+'”. Retry or select a different session.'));
    }
  },
  signal(){
    const signal=this.current?.controller.signal;
    if(!signal||!AbortSignal.any||!AbortSignal.timeout)return signal;
    return AbortSignal.any([signal,AbortSignal.timeout(15000)]);
  },
  clear(){
    this.current?.controller.abort();
    this.current=null;
    document.body.classList.remove('room-opening');
    document.getElementById('roomOpening').hidden=true;
  }
};
addEventListener('pagehide',()=>roomNavigation.remember());
// Only a separate authenticated probe can mark the core unavailable. A lost
// stream falls back to polling. Errors on cloud, host or member calls stay local.
const coreLink={
  check:null,timer:0,misses:0,blocked:false,reason:'',lastCheck:0,
  message(reason){
    if(reason==='auth')return tr('访问凭证已失效，请重新连接设备。','Access expired. Connect this device again.');
    if(reason==='changed')return tr('主机工作区或版本已变更。请确认后重新打开。','The workspace or version changed. Confirm the host before reopening.');
    if(reason==='busy')return tr('主机响应较慢，正在重新核对连接。','The host is slow to respond. Checking the connection.');
    if(reason==='room')return tr('会话尚未更新，正在重试。','Session updates are delayed. Retrying.');
    return tr('暂时无法连接 AnY 核心，正在重试。','AnY core unavailable. Reconnecting.');
  },
  display(reason){
    this.reason=reason;
    const banner=document.getElementById('connBanner');
    banner.hidden=!reason;
    if(reason)document.getElementById('connBannerText').textContent=this.message(reason);
  },
  clear(){
    this.blocked=false;
    this.misses=0;
    clearTimeout(this.timer);
    this.timer=0;
    this.display('');
    roomNavigation.controls();
  },
  pause(reason){
    this.blocked=true;
    roomNavigation.controls();
    if(++this.misses>=2||['auth','changed'].includes(reason))this.display(reason);
    const delay=Math.min(12000,1200 * 2 ** Math.min(this.misses-1,4));
    clearTimeout(this.timer);
    this.timer=setTimeout(()=>{this.timer=0;this.verify()},delay);
  },
  verify(force=false,manual=false){
    if(this.check){
      if(!manual)return this.check;
      if(this.reconcileAbort){try{this.reconcileAbort.abort()}catch{}}
      return this.check.then(()=>{if(this.blocked)return this.verify(force,true)});
    }
    if(!force&&(this.timer||document.hidden||(!this.blocked&&Date.now()-this.lastCheck<700)))return;
    clearTimeout(this.timer);
    this.timer=0;
    this.lastCheck=Date.now();
    this.check=this.reconcile(force,manual).catch(()=>this.pause('busy')).finally(()=>{this.check=null;this.reconcileAbort=null});
    return this.check;
  },
  async reconcile(force,manual){
    let status=await window.probeAnYCore();
    if(manual&&['down','auth','busy'].includes(status)&&window.anyDesktop?.recoverCore){
      await Promise.race([
        Promise.resolve(window.anyDesktop.recoverCore()).catch(()=>{}),
        new Promise(resolve=>setTimeout(resolve,12000)),
      ]);
      status=await window.probeAnYCore();
    }
    if(status!=='ready'&&status!=='renewed')return this.pause(status);
    if(!force&&!this.blocked&&status==='ready')return;
    // Do not tear down the room. Retain the read cursor, draft, attachments,
    // scroll, and open panels. Nothing in this path dispatches a message.
    const view=roomNavigation.current;
    if(view&&!view.host){
      view.controller.abort();
      view.controller=new AbortController();
      this.reconcileAbort=view.controller;
      view.generation=++roomViewGeneration;
      discardPendingStates();
      const stateSeq=stateAppliedSeq;
      const watchdog=setTimeout(()=>{try{view.controller.abort()}catch{}},10000);
      try{
        await loadState();
        if(view===roomNavigation.current){
          if(stateAppliedSeq<=stateSeq)return this.pause('room');
          const synced=await poll();
          if(view===roomNavigation.current&&!synced)return this.pause('room');
        }
      }finally{
        clearTimeout(watchdog);
      }
    }
    this.clear();
    watchEvents();
    if(view?.host)void window.anyWorkspaceDir?.retryRemote?.();
    if(initialRoomLoadFailed&&!RID)void pickRoom();
    else void pollRooms();
  }
};
function syncConnectionBanner(failed){
  if(failed){void coreLink.verify();return}
  if(coreLink.blocked&&['busy','room','down'].includes(coreLink.reason)){
    coreLink.clear();
    return;
  }
  if(coreLink.blocked)void coreLink.verify(true);
}
const connRetryBtn=document.getElementById('connRetry');
if(connRetryBtn)connRetryBtn.onclick=async()=>{
  if(connRetryBtn.disabled)return;
  const origText=connRetryBtn.textContent;
  connRetryBtn.disabled=true;
  connRetryBtn.textContent=tr('正在重试…','Retrying…');
  try{
    await Promise.race([
      Promise.resolve(coreLink.verify(true,true)),
      new Promise(resolve=>setTimeout(resolve,18000)),
    ]);
  }finally{
    connRetryBtn.disabled=false;
    connRetryBtn.textContent=origText;
  }
};
const connDiag=document.getElementById('connDiag');
if(connDiag)connDiag.onclick=()=>{
  const code={auth:'C502',changed:'C503',busy:'C504',room:'C505'}[coreLink.reason]||'C501';
  const realtime=stream?.active?tr('已连接','Connected'):tr('正在通过轮询补读','Polling for updates');
  uiAlert(coreLink.message(coreLink.reason)+' ('+code+')\n'+tr('实时通道 · ','Live channel · ')+realtime+'\n'
    +tr('已保留草稿，未自动重发请求。','Drafts are preserved. Pending requests are not resent.'),
    {title:tr('连接诊断','Connection diagnostics')});
};
addEventListener('online',()=>coreLink.verify(true));
addEventListener('pageshow',event=>{if(event.persisted)void coreLink.verify(true)});
window.anyDesktop?.onStatus?.(status=>{
  if(status.phase==='ready'&&coreLink.blocked)void coreLink.verify(true);
  else if(status.phase==='error')void coreLink.verify();
});
async function poll(){
  if(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.())return;
  if(!RID||(polling&&polling.rid===RID&&polling.generation===roomViewGeneration))return;
  const rid=RID, generation=roomViewGeneration, request={rid,generation};polling=request;
  let needStateSync=false, hadError=false, polledMessages=[];
  try{
    if(!S)await loadState();if(!S||rid!==RID||generation!==roomViewGeneration)return;
    const r=await fetch(api('messages')+'?since='+since+'&live=1',{cache:'no-store',signal:globalThis.roomNavigation?.signal()});
    if(r.status===404){if(rid!==RID||generation!==roomViewGeneration)return;if(polling===request)polling=null;return roomGone()}
    if(r.ok===false||(typeof r.status==='number'&&r.status>=400))throw new Error('HTTP '+r.status);
    const j=await r.json();
    if(rid!==RID||generation!==roomViewGeneration)return;
    if(j.meeting!==rid||!Array.isArray(j.messages))throw Error('Unexpected room');
    if(typeof syncConnectionBanner==='function')syncConnectionBanner(false);
    if(j.meeting!==curMeeting){curMeeting=j.meeting;feed.innerHTML='';if(since!==0||j.messages.length<j.next){since=0;if(polling===request)polling=null;return poll()}}
    const atBottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<60;
    // An overlapping reconnect batch may repeat part of the previous window.
    // IDs are zero-based offsets. Keep the cursor monotonic in this room.
    const received=new Set();
    polledMessages=(j.messages||[]).filter(message=>{
      if(!Number.isSafeInteger(message.id))return true;
      if(message.id<since||received.has(message.id))return false;
      received.add(message.id);
      return true;
    });
    for(let i=0;i<polledMessages.length;i++){
      if(rid!==RID||generation!==roomViewGeneration)return;
      const message=polledMessages[i];
      if(typeof msgById==='undefined'||!msgById[message.id])add(message);
      if((i+1)%20===0&&i+1<polledMessages.length)await new Promise(resolve=>setTimeout(resolve,0));
    }
    const prevRecall=recallCount;
    if((j.recalled?.length||0)!==recallCount){recallCount=j.recalled?.length||0;applyMessageRecalls(j.recalled)}
    syncUndo();since=Math.max(since,j.next);
    if(polledMessages.length&&atBottom)feed.scrollTop=feed.scrollHeight;
    else if(polledMessages.length&&typeof syncScrollBottomPill==='function')syncScrollBottomPill(polledMessages.length);
    const prevRun=JSON.stringify(lastRun);
    lastRun={running:j.running||[],queued:j.queued||0};
    if(j.live&&S)S.live=j.live;
    if(j.messages.length||recallCount!==prevRecall||JSON.stringify(lastRun)!==prevRun||lastRun.running.length||lastRun.queued||Date.now()-lastStateSyncAt>=4500){
      needStateSync=true;
    }
    if(!document.hidden)markSeen(rid,j.next);
    globalThis.roomNavigation?.finish(globalThis.roomNavigation.current);
  }catch(e){
    hadError=true;
    if(rid===RID&&generation===roomViewGeneration){
      globalThis.roomNavigation?.fail(generation);
      if(typeof syncConnectionBanner==='function')syncConnectionBanner(true);
    }
  }
  finally{if(polling===request)polling=null}
  if(rid!==RID||generation!==roomViewGeneration||hadError)return;
  if(needStateSync)await loadState(polledMessages);
  if(rid===RID&&generation===roomViewGeneration){drawStatus();return true}
}
let pendingComposerFocus=null;
let stateRequestSeq=0, stateAppliedSeq=0;   // 并发的 /state 晚到的旧响应不能盖掉新状态
function discardPendingStates(){stateAppliedSeq=Math.max(stateAppliedSeq,stateRequestSeq)}
const notifiedApprovalIds=new Set();
let prevRunningSet=new Set();
function uiNotificationEnabled(key){
  try{
    const raw=localStorage.getItem('any_ui_preferences');
    const prefs=raw?JSON.parse(raw):{};
    return prefs[key]!==false;
  }catch(e){return true}
}
function dispatchDesktopAlert(detail){
  if(typeof dispatchEvent==='function'&&typeof CustomEvent==='function'){
    dispatchEvent(new CustomEvent('any:desktop-alert',{detail}));
  }
}
function checkDesktopAlerts(state,newMessages){
  if(!state||!RID)return;
  const unfocused=(typeof document!=='undefined')&&(document.hidden||(typeof document.hasFocus==='function'&&!document.hasFocus()));
  const label=id=>(typeof agentMeta==='function'?(agentMeta(id)||{}).label:null)||id;
  for(const [id,info] of Object.entries(state.ais||{})){
    const ap=info&&info.approval;
    if(ap&&ap.id&&!notifiedApprovalIds.has(ap.id)){
      notifiedApprovalIds.add(ap.id);
      if(unfocused&&uiNotificationEnabled('notifyApprovals')){
        dispatchDesktopAlert({
          title:tr('待确认工具操作（','Tool approval required (')+(ap.remaining?ap.remaining+tr('s 超时','s left'):(ap.timeout||90)+tr('s 超时','s timeout'))+tr('）',')'),
          body:label(id)+tr('：',': ')+(ap.title||tr('请求执行操作','Requested to run an action')),
          roomId:RID,
          urgent:true,
        });
      }
    }
  }
  const curRunning=new Set(state.running||[]);
  if(unfocused&&prevRunningSet.size){
    const finished=[...prevRunningSet].filter(id=>!curRunning.has(id)&&!id.startsWith('compact:'));
    if(finished.length){
      const failed=finished.find(id=>state.ais?.[id]?.failure!=null);
      if(failed&&uiNotificationEnabled('notifyFailures')){
        dispatchDesktopAlert({
          title:'AnY · '+(state.title||tr('会话','Session')),
          body:label(failed)+tr(' 执行失败，点击查看详情',' failed. Click to view details'),
          roomId:RID,
          urgent:true,
        });
      }else if(!failed&&uiNotificationEnabled('notifyCompleted')&&Array.isArray(newMessages)&&newMessages.some(m=>m&&m.speaker!=='你'&&m.speaker!=='系统')){
        dispatchDesktopAlert({
          title:'AnY · '+(state.title||tr('会话','Session')),
          body:finished.map(label).join(tr('、',', '))+tr(' 已完成回复',' finished replying'),
          roomId:RID,
          urgent:false,
        });
      }
    }
  }
  prevRunningSet=curRunning;
}
async function loadState(newMessages){
  if(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.())return;
  if(!RID)return;const generation=roomViewGeneration, seq=++stateRequestSeq;
  try{
    const r=await fetch(api('state'),{cache:'no-store',signal:globalThis.roomNavigation?.signal()});
    if(generation!==roomViewGeneration||seq<=stateAppliedSeq)return;
    if(r.status===404)return roomGone();
    if(r.ok===false||(typeof r.status==='number'&&r.status>=400))throw new Error('HTTP '+r.status);
    const j=await r.json();
    if(generation!==roomViewGeneration||seq<=stateAppliedSeq)return;
    if(!RID||j.meeting!==RID)throw Error('Unexpected room');
    stateAppliedSeq=seq;
    const prevLive=S&&S.live;
    if(prevLive&&j&&j.live){
      for(const [k,v] of Object.entries(j.live)){
        if(!v.answer&&prevLive[k]&&prevLive[k].answer)v.answer=prevLive[k].answer;
      }
    }
    lastStateSyncAt=Date.now();
    if(typeof syncConnectionBanner==='function')syncConnectionBanner(false);
    S=j;
    drawState();
    globalThis.roomNavigation?.controls();
    checkDesktopAlerts(j,newMessages);
  }catch(e){
    if(generation!==roomViewGeneration||seq<=stateAppliedSeq)return;
    globalThis.roomNavigation?.fail(generation);
    if(typeof syncConnectionBanner==='function')syncConnectionBanner(true);
  }
}
// ===== 几场会议：切换、列表、谁在跑、哪场在等你 =====
const roomList=document.getElementById('roomList');
let ROOMS=[];
// 一场会议的状态牌：在跑 > 有话对你说（AI @用户 了你还没看）> 有新消息
function roomBadge(m){
  if((m.running||[]).some(x=>!x.startsWith('compact:')))return ['run',(m.running.filter(x=>!x.startsWith('compact:')).join(tr('、',', ')))+tr(' 在想',' thinking')];
  if(m.id===RID)return null;
  const seen=seenMap()[m.id];
  if(seen==null)return null;   // 这台浏览器没看过的老会议：不标
  if(m.last_to_user>=seen)return ['you',tr('等你','Waiting')];
  if(m.count>seen)return ['',tr('新 ','New ')+(m.count-seen)];
  return null;
}
roomList.addEventListener('click',e=>{
  const a=e.target.closest('a[data-id]');if(!a)return;
  if(e.ctrlKey||e.metaKey||e.shiftKey||e.button)return;   // Ctrl 点 / 中键：新标签页里开
  e.preventDefault();switchRoom(a.dataset.id);
});
function resetRoomView(){
  if(!RID&&!globalThis.anyWorkspaceDir?.isRemoteActive())globalThis.roomNavigation?.clear();
  if(typeof watchEvents==='function')watchEvents();
  hideMenu();selectionTools.hidden=true;setMeetingSide(false);
  if(typeof closeComposerSlashMenu==='function')closeComposerSlashMenu();
  since=0;recallCount=0;curMeeting=undefined;S=null;feed.innerHTML='';
  for(const k in msgById)delete msgById[k];
  restoreDraft();lastRun={running:[],queued:0};prevRunningSet=new Set();
  if(typeof liveCards!=='undefined')liveCards.clear();
  annVal='';showAnn();boardSig='';closeEdit();
  if(typeof closeToc==='function')closeToc();
  if(vw.classList.contains('on')){if(ed?.dirty)saveImageEdit(ed);endEdit();vw.classList.remove('on')}
  document.getElementById('stops').dataset.k='';
}
function switchRoom(id,replace,focusComposer=false){
  if(!id)return;
  globalThis.anyWorkspaceDir?.leaveRemoteRoom();
  globalThis.setLocalTree?.(true);
  const navigation=globalThis.roomNavigation;
  pendingComposerFocus=focusComposer?{id,previous:document.activeElement}:null;
  if(navigation){
    if(!navigation.localReady(id))navigation.start(id,{title:ROOMS.find(m=>m.id===id)?.title});
  }else if(id!==RID){
    ta.blur();roomViewGeneration++;RID=id;resetRoomView();resumeDraftUploads(id);
  }else if(!S){restoreDraft();resumeDraftUploads(id)}
  const params=new URLSearchParams(location.search);
  params.set('r',id);
  const u='?'+params.toString();
  if(location.search!==u)(replace?history.replaceState:history.pushState).call(history,{r:id},'',u);
  post(api('open'),{});
  drawRooms();
  return poll();
}
addEventListener('popstate',event=>{
  if(event.state?.remote)return globalThis.anyWorkspaceDir?.restoreRemoteRoom(event.state.remote);
  const id=new URLSearchParams(location.search).get('r');
  if(id&&(id!==RID||!roomNavigation.localReady(id)))switchRoom(id,true);
  else if(!id&&globalThis.anyWorkspaceDir?.isRemoteActive())globalThis.anyWorkspaceDir.closeRemoteRoom();
});
addEventListener('pageshow',event=>{if(event.persisted&&RID)restoreDraft()});
let goneShown=false;
function roomGone(){
  if(goneShown)return;goneShown=true;
  showModal('<h3>'+tr('这场会议不在了','This session is gone')+'</h3><div class="hint">'+tr('已被删除或会议号无效。','Deleted or invalid session ID.')+'</div><div class="btns"><button type="button" id="gList" class="pri">'+tr('去会话管理','Back to Sessions')+'</button></div>');
  document.getElementById('gList').onclick=()=>{goneShown=false;hideModal();RID=null;resetRoomView();pickRoom()};
}
let initialRoomLoadFailed=false;
let pickingRoom=false;
async function pickRoom(){
  if(pickingRoom)return;
  pickingRoom=true;
  const j=await pollRooms();
  pickingRoom=false;
  if(RID||globalThis.anyWorkspaceDir?.isRemoteActive())return;
  initialRoomLoadFailed=!j;
  if(!j){
    if(document.getElementById('retryRooms'))return;
    drawState();
    feed.innerHTML='<div class="workspace-empty" role="status"><h2>'+tr('暂时无法读取项目和会话','Unable to load projects and sessions')+'</h2><p>'+tr('请确认电脑上的 AnY 还在运行，然后重试。','Make sure AnY is running on your computer, then retry.')+'</p><button type="button" id="retryRooms">'+tr('重新加载','Reload')+'</button></div>';
    document.getElementById('retryRooms').onclick=()=>globalThis.coreLink?coreLink.verify(true,true):location.reload();
    return;
  }
  const rooms=j.rooms||[];
  const id=(j.last&&rooms.some(m=>m.id===j.last)&&j.last)||((rooms.find(m=>!m.archived)||rooms[0]||{}).id);
  if(id)switchRoom(id,true);
  else {drawState();feed.innerHTML=''}
}
document.getElementById('rNew').onclick=()=>openNew(false);
if(typeof window!=='undefined'&&window.visualViewport){
  const viewport=window.visualViewport;
  const updateViewport=()=>{
    const mobile=innerWidth<850&&viewport.scale===1,root=document.documentElement;
    if(mobile){
      root.style.setProperty('--visible-height',Math.round(viewport.height)+'px');
      root.style.setProperty('--visible-offset',Math.round(viewport.offsetTop)+'px');
    }else{
      root.style.removeProperty('--visible-height');root.style.removeProperty('--visible-offset');
    }
    const field=document.activeElement;
    const typing=mobile&&field&&field.matches('textarea,input:not([type=checkbox]):not([type=radio]):not([type=file])');
    const compact=mobile&&(viewport.height<480||(typing&&innerHeight-viewport.height>100));
    document.body.classList.toggle('compact-input',!!compact);
  };
  viewport.addEventListener('resize',updateViewport);viewport.addEventListener('scroll',updateViewport);addEventListener('resize',updateViewport);
  document.addEventListener('focusin',updateViewport);
  document.addEventListener('focusout',()=>setTimeout(updateViewport,0));
  updateViewport();
}
let stream = null, refreshTimer = 0;
function watchEvents(){
  stream?.close();
  stream=null;
  clearTimeout(refreshTimer);
  refreshTimer=0;
  if(document.hidden || typeof subscribe !== 'function')return;
  const room=RID,generation=roomViewGeneration;
  let roomsChanged=false, stateChanged=false, messagesChanged=false;
  function invalidate(topic){
    if(room!==RID || generation!==roomViewGeneration||document.hidden)return;
    if(topic==='rooms')roomsChanged=true;
    else if(topic.endsWith(':state'))stateChanged=true;
    else messagesChanged=true;
    if(refreshTimer)return;
    refreshTimer=setTimeout(async()=>{
      refreshTimer=0;
      if(document.hidden || generation!==roomViewGeneration||room!==RID)return;
      if(roomsChanged){roomsChanged=false;pollRooms()}
      if(!room)return;
      if(stateChanged){stateChanged=false;loadState()}
      if(messagesChanged){
        if(polling){invalidate('messages');return}
        messagesChanged=false;
        await poll();
      }
    },100);
  }
  let first=true;
  stream=subscribe({room, notify(topic){
    if(first){first=false;invalidate('messages');invalidate(':state')}
    invalidate(topic);
  },fallback(){first=true;invalidate('rooms');invalidate('messages');void coreLink.verify()}});
}
if(document.addEventListener)document.addEventListener('visibilitychange',()=>{if(typeof watchEvents==='function')watchEvents();if(!document.hidden){if(RID){if(since)markSeen(RID,since);poll()}pollRooms()}});
setInterval(()=>{if(!document.hidden&&RID&&!stream?.active)poll()},1500);
setInterval(()=>{if(!document.hidden&&(!stream?.active||initialRoomLoadFailed)){if(initialRoomLoadFailed&&!RID)pickRoom();else pollRooms()}},3000);
// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    roomNavigation, coreLink, poll, discardPendingStates, loadState, roomList, roomBadge, resetRoomView, switchRoom, pickRoom
  });
  Object.defineProperties(window, {
    roomViewGeneration: { configurable: true, get: () => roomViewGeneration, set: value => { roomViewGeneration = value; } },
    ROOMS: { configurable: true, get: () => ROOMS, set: value => { ROOMS = value; } },
  });
}

pollContacts().catch(e=>console.error(e));
setInterval(()=>{if(!document.hidden)pollContacts().catch(()=>{})},10000);
// Reconcile transient in-memory status even when there was no message.
setInterval(()=>{if(!document.hidden&&stream?.active){if(RID)poll();pollRooms()}},15000);
addEventListener('pagehide',()=>stream?.close());
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&coreLink.blocked)void coreLink.verify(true)});
watchEvents();
if(RID)switchRoom(RID,true);
else if(typeof history!=='undefined'&&history.state?.remote){
  setTimeout(()=>globalThis.anyWorkspaceDir?.restoreRemoteRoom(history.state.remote),0);
}else pickRoom();
