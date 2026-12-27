import { subscribe } from './app/events.js';
var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
let polling=null, roomViewGeneration=0, recallCount=0, connFailCount=0, lastStateSyncAt=0;   // 渲染时也保持单次轮询，切换会话后丢弃旧批次
function syncConnectionBanner(failed){
  const banner=document.getElementById('connBanner');
  if(!banner)return;
  if(failed){
    connFailCount++;
    if(connFailCount>=2)banner.hidden=false;
  }else{
    const wasDown=connFailCount>=2;
    connFailCount=0;
    banner.hidden=true;
    if(wasDown&&RID)loadState();
  }
}
const connRetryBtn=document.getElementById('connRetry');
if(connRetryBtn)connRetryBtn.onclick=async()=>{
  connRetryBtn.disabled=true;
  try{if(RID){await loadState();await poll();}await pollRooms();}
  finally{connRetryBtn.disabled=false;}
};
async function poll(){
  if(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.())return;
  if(!RID||(polling&&polling.rid===RID&&polling.generation===roomViewGeneration))return;
  const rid=RID, generation=roomViewGeneration, request={rid,generation};polling=request;
  let needStateSync=false, hadError=false, polledMessages=[];
  try{
    if(!S)await loadState();if(rid!==RID||generation!==roomViewGeneration)return;
    const r=await fetch(api('messages')+'?since='+since+'&live=1',{cache:'no-store'});
    if(r.status===404){if(rid!==RID||generation!==roomViewGeneration)return;if(polling===request)polling=null;return roomGone()}
    if(r.ok===false||(typeof r.status==='number'&&r.status>=400))throw new Error('HTTP '+r.status);
    const j=await r.json();
    if(rid!==RID||generation!==roomViewGeneration)return;
    if(typeof syncConnectionBanner==='function')syncConnectionBanner(false);
    if(j.meeting!==curMeeting){curMeeting=j.meeting;feed.innerHTML='';if(since!==0||j.messages.length<j.next){since=0;if(polling===request)polling=null;return poll()}}
    const atBottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<60;
    polledMessages=j.messages||[];
    for(let i=0;i<j.messages.length;i++){
      if(rid!==RID||generation!==roomViewGeneration)return;
      add(j.messages[i]);
      if((i+1)%20===0&&i+1<j.messages.length)await new Promise(resolve=>setTimeout(resolve,0));
    }
    const prevRecall=recallCount;
    if((j.recalled?.length||0)!==recallCount){recallCount=j.recalled?.length||0;applyMessageRecalls(j.recalled)}
    syncUndo();since=j.next;
    if(j.messages.length&&atBottom)feed.scrollTop=feed.scrollHeight;
    else if(j.messages.length&&typeof syncScrollBottomPill==='function')syncScrollBottomPill(j.messages.length);
    const prevRun=JSON.stringify(lastRun);
    lastRun={running:j.running||[],queued:j.queued||0};
    if(j.live&&S)S.live=j.live;
    if(j.messages.length||recallCount!==prevRecall||JSON.stringify(lastRun)!==prevRun||lastRun.running.length||lastRun.queued||Date.now()-lastStateSyncAt>=4500){
      needStateSync=true;
    }
    if(!document.hidden)markSeen(rid,j.next);
  }catch(e){hadError=true;if(typeof syncConnectionBanner==='function')syncConnectionBanner(true);}
  finally{if(polling===request)polling=null}
  if(rid!==RID||hadError)return;
  if(needStateSync)await loadState(polledMessages);
  drawStatus();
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
    const r=await fetch(api('state'),{cache:'no-store'});
    if(generation!==roomViewGeneration||seq<=stateAppliedSeq)return;
    if(r.status===404)return roomGone();
    if(r.ok===false||(typeof r.status==='number'&&r.status>=400))throw new Error('HTTP '+r.status);
    const j=await r.json();
    if(generation!==roomViewGeneration||seq<=stateAppliedSeq)return;
    stateAppliedSeq=seq;
    const prevLive=S&&S.live;
    if(prevLive&&j&&j.live){
      for(const [k,v] of Object.entries(j.live)){
        if(!v.answer&&prevLive[k]&&prevLive[k].answer)v.answer=prevLive[k].answer;
      }
    }
    lastStateSyncAt=Date.now();
    if(typeof syncConnectionBanner==='function')syncConnectionBanner(false);
    // The empty feed may not mutate, so reveal the composer before focusing it.
    if(j.meeting===RID)document.body?.classList.remove('no-room');
    S=j;drawState();
    if(pendingComposerFocus&&pendingComposerFocus.id===j.meeting){
      const previous=pendingComposerFocus.previous;
      pendingComposerFocus=null;
      if(document.activeElement===previous&&!ta.disabled)ta.focus({preventScroll:true});
    }
    checkDesktopAlerts(j,newMessages);
  }catch(e){if(typeof syncConnectionBanner==='function')syncConnectionBanner(true);}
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
  pendingComposerFocus=focusComposer?{id,previous:document.activeElement}:null;
  if(id!==RID){
    ta.blur();roomViewGeneration++;RID=id;resetRoomView();resumeDraftUploads(id);
  }else if(!S){restoreDraft();resumeDraftUploads(id)}
  const params=new URLSearchParams(location.search);
  params.set('r',id);
  const u='?'+params.toString();
  if(location.search!==u)(replace?history.replaceState:history.pushState).call(history,{r:id},'',u);
  post(api('open'),{});
  drawRooms();
  poll().then(()=>{
    if(RID!==id)return;
    feed.scrollTop=feed.scrollHeight;queueJump();
  });
}
addEventListener('popstate',()=>{
  const id=new URLSearchParams(location.search).get('r');
  if(id&&id!==RID)switchRoom(id,true);
});
addEventListener('pageshow',event=>{if(event.persisted)restoreDraft()});
let goneShown=false;
function roomGone(){
  if(goneShown)return;goneShown=true;
  showModal('<h3>'+tr('这场会议不在了','This session is gone')+'</h3><div class="hint">'+tr('它被删了（移进了回收站），或者会议号不对。','It was deleted (moved to trash), or the session ID is invalid.')+'</div><div class="btns"><button type="button" id="gList" class="pri">'+tr('去会话管理','Back to Sessions')+'</button></div>');
  document.getElementById('gList').onclick=()=>{goneShown=false;hideModal();RID=null;resetRoomView();pickRoom()};
}
let initialRoomLoadFailed=false;
let pickingRoom=false;
async function pickRoom(){
  if(pickingRoom)return;
  pickingRoom=true;
  const j=await pollRooms();
  pickingRoom=false;
  if(RID)return;
  initialRoomLoadFailed=!j;
  if(!j){
    if(document.getElementById('retryRooms'))return;
    drawState();
    feed.innerHTML='<div class="workspace-empty" role="status"><h2>'+tr('暂时无法读取项目和会话','Unable to load projects and sessions')+'</h2><p>'+tr('请确认电脑上的 AnY 还在运行，然后重试。','Make sure AnY is running on your computer, then retry.')+'</p><button type="button" id="retryRooms">'+tr('重新加载','Reload')+'</button></div>';
    document.getElementById('retryRooms').onclick=()=>location.reload();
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
  const room=RID;
  let roomsChanged=false, stateChanged=false, messagesChanged=false;
  function invalidate(topic){
    if(room!==RID || document.hidden)return;
    if(topic==='rooms')roomsChanged=true;
    else if(topic.endsWith(':state'))stateChanged=true;
    else messagesChanged=true;
    if(refreshTimer)return;
    refreshTimer=setTimeout(async()=>{
      refreshTimer=0;
      if(document.hidden || room!==RID)return;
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
  },fallback(){first=true;invalidate('rooms');invalidate('messages')}});
}
if(document.addEventListener)document.addEventListener('visibilitychange',()=>{if(typeof watchEvents==='function')watchEvents();if(!document.hidden){if(RID){if(since)markSeen(RID,since);poll()}pollRooms()}});
setInterval(()=>{if(!document.hidden&&RID&&!stream?.active)poll()},1500);
setInterval(()=>{if(!document.hidden&&(!stream?.active||initialRoomLoadFailed)){if(initialRoomLoadFailed&&!RID)pickRoom();else pollRooms()}},3000);
// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    poll, discardPendingStates, loadState, roomList, roomBadge, resetRoomView, switchRoom, pickRoom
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
addEventListener('pageshow',event=>{if(event.persisted)watchEvents()});
watchEvents();
if(RID)switchRoom(RID,true);else pickRoom();
