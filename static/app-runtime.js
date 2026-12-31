import { subscribe } from './app/events.js';
var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
let polling=null, roomViewGeneration=0, recallCount=0, connFailCount=0, lastStateSyncAt=0;   // 渲染时也保持单次轮询，切换会话后丢弃旧批次
let switchingRoom=false, prevRoomContext=null;
let activePollAbort=null, activeStateAbort=null;
const roomScrollPositions=new Map();
const connChannels={localCore:'ok', remoteHost:'idle', cloudAccount:'unknown', cloudRelay:'unknown', sse:'connecting'};
function saveRoomScroll(key){
  if(!key||!feed)return;
  const atBottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<48;
  roomScrollPositions.set(key,{top:feed.scrollTop,atBottom});
}
function restoreRoomScroll(key){
  if(!feed)return;
  const saved=key&&roomScrollPositions.get(key);
  if(saved&&!saved.atBottom&&saved.top>0){
    feed.scrollTop=Math.min(saved.top,Math.max(0,feed.scrollHeight-feed.clientHeight));
  }else{
    feed.scrollTop=feed.scrollHeight;
  }
}
function setRoomSwitchingUi(active,targetLabel){
  switchingRoom=!!active;
  document.body?.classList?.toggle('is-room-switching',switchingRoom);
  const sendBtn=document.getElementById('send');
  if(switchingRoom&&sendBtn)sendBtn.disabled=true;
  const banner=document.getElementById('roomSwitchBanner');
  if(banner){
    banner.hidden=!switchingRoom;
    if(switchingRoom)banner.textContent=targetLabel?tr('正在打开「','Opening "')+targetLabel+tr('」…','”…'):tr('正在切换会话…','Switching session…');
  }else if(switchingRoom){
    const stText=document.getElementById('stText');
    if(st&&stText){
      st.classList.add('on');
      stText.textContent=targetLabel?tr('正在打开「','Opening "')+targetLabel+tr('」…','”…'):tr('正在切换会话…','Switching session…');
    }
  }
}
function syncConnectionBanner(failed,detail){
  const banner=document.getElementById('connBanner');
  if(!banner)return;
  const textEl=banner.querySelector('span')||banner.firstElementChild;
  if(failed){
    connFailCount++;
    connChannels.localCore=connFailCount>=2?'offline':'degraded';
    if(connFailCount>=2){
      banner.hidden=false;
      if(textEl&&detail)textEl.textContent=detail;
      else if(textEl)textEl.textContent=tr('与本机 AnY 核心的连接暂时中断，历史消息与草稿已保留，正在自动重连…','Connection to local AnY core interrupted. History and drafts are preserved; reconnecting…');
    }
  }else{
    const wasDown=connFailCount>=2;
    connFailCount=0;
    connChannels.localCore='ok';
    banner.hidden=true;
    if(wasDown){
      if(typeof watchEvents==='function')watchEvents();
      if(RID&&!window.anyWorkspaceDir?.isRemoteActive?.()){
        loadState();
        poll();
      }
      pollRooms();
    }
  }
}
const connRetryBtn=document.getElementById('connRetry');
if(connRetryBtn)connRetryBtn.onclick=async()=>{
  connRetryBtn.disabled=true;
  try{
    if(typeof window.refreshOwnerToken==='function')await window.refreshOwnerToken().catch(()=>{});
    if(window.anyDesktop&&typeof window.anyDesktop.retry==='function'){
      await window.anyDesktop.retry().catch(()=>{});
    }
    if(typeof watchEvents==='function')watchEvents();
    if(RID&&!window.anyWorkspaceDir?.isRemoteActive?.()){
      await loadState();
      await poll();
    }
    await pollRooms();
  }finally{connRetryBtn.disabled=false;}
};
async function poll(){
  if(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.())return;
  if(!RID||(polling&&polling.rid===RID&&polling.generation===roomViewGeneration))return;
  const rid=RID, generation=roomViewGeneration;
  const ac=typeof AbortController==='function'?new AbortController():null;
  const signal=ac?ac.signal:undefined;
  const request={rid,generation,ac};
  if(typeof activePollAbort!=='undefined'&&activePollAbort){try{activePollAbort.abort()}catch(e){}}
  if(typeof activePollAbort!=='undefined')activePollAbort=ac;
  polling=request;
  let needStateSync=false, hadError=false, polledMessages=[];
  try{
    if(!S&&typeof loadState==='function')await loadState();
    if(rid!==RID||generation!==roomViewGeneration||signal?.aborted)return;
    const msgUrl=(typeof roomApi==='function'?roomApi(rid,'messages'):api('messages'))+'?since='+since+'&live=1';
    const r=await fetch(msgUrl,signal?{cache:'no-store',signal}:{cache:'no-store'});
    if(r.status===404){if(rid!==RID||generation!==roomViewGeneration)return;if(polling===request)polling=null;return roomGone()}
    if(r.ok===false||(typeof r.status==='number'&&r.status>=400))throw new Error('HTTP '+r.status);
    const j=await r.json();
    if(rid!==RID||generation!==roomViewGeneration||signal?.aborted)return;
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
    if(!S||j.messages.length||recallCount!==prevRecall||JSON.stringify(lastRun)!==prevRun||lastRun.running.length||lastRun.queued||Date.now()-lastStateSyncAt>=4500){
      needStateSync=true;
    }
    if(typeof document==='undefined'||!document.hidden)markSeen(rid,j.next);
    if(typeof switchingRoom!=='undefined'&&switchingRoom&&rid===RID&&generation===roomViewGeneration&&S&&S.meeting===rid){
      if(typeof setRoomSwitchingUi==='function')setRoomSwitchingUi(false);
      if(typeof restoreRoomScroll==='function')restoreRoomScroll('local:'+rid);
      if(typeof drawState==='function')drawState();
    }
  }catch(e){
    if(e?.name==='AbortError'||generation!==roomViewGeneration||rid!==RID)return;
    hadError=true;
    if(typeof syncConnectionBanner==='function')syncConnectionBanner(true);
    if(typeof switchingRoom!=='undefined'&&switchingRoom&&rid===RID&&generation===roomViewGeneration&&!S){
      if(typeof setRoomSwitchingUi==='function')setRoomSwitchingUi(false);
      if(typeof renderSwitchFailure==='function')renderSwitchFailure(rid,typeof prevRoomContext!=='undefined'?prevRoomContext:null);
    }
  }finally{
    if(polling===request)polling=null;
    if(typeof activePollAbort!=='undefined'&&activePollAbort===ac)activePollAbort=null;
  }
  if(rid!==RID||generation!==roomViewGeneration||hadError)return;
  if(needStateSync&&typeof loadState==='function')await loadState(polledMessages);
  if(rid===RID&&generation===roomViewGeneration&&typeof drawStatus==='function')drawStatus();
}
function renderSwitchFailure(targetRid,prevCtx){
  if(!feed)return;
  const canReturn=Boolean(prevCtx&&prevCtx.id&&prevCtx.id!==targetRid);
  feed.innerHTML='<div class="workspace-empty" role="alert"><h3>'+tr('暂时无法打开该会话','Unable to open this session')+'</h3><p>'+tr('请检查本机服务或网络连接后重试。原会话的草稿已安全保留。','Check the local service or network and retry. Drafts from your previous session are preserved.')+'</p><div class="btns"><button type="button" class="pri" id="switchRetryBtn">'+tr('重试打开','Retry')+'</button>'+(canReturn?'<button type="button" id="switchRollbackBtn">'+tr('返回上一个会话','Back to Previous Session')+'</button>':'')+'</div></div>';
  const retry=document.getElementById('switchRetryBtn');
  if(retry)retry.onclick=()=>switchRoom(targetRid,true,false,{forceReset:true});
  const back=document.getElementById('switchRollbackBtn');
  if(back&&canReturn)back.onclick=()=>switchRoom(prevCtx.id,true,false,{forceReset:true});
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
  if(!RID)return;
  const rid=RID, generation=roomViewGeneration, seq=++stateRequestSeq;
  if(typeof activeStateAbort!=='undefined'&&activeStateAbort){try{activeStateAbort.abort()}catch(e){}}
  const ac=typeof AbortController==='function'?new AbortController():null;
  const signal=ac?ac.signal:undefined;
  if(typeof activeStateAbort!=='undefined')activeStateAbort=ac;
  try{
    const stateUrl=typeof roomApi==='function'?roomApi(rid,'state'):api('state');
    const r=await fetch(stateUrl,signal?{cache:'no-store',signal}:{cache:'no-store'});
    if(rid!==RID||generation!==roomViewGeneration||seq<=stateAppliedSeq||signal?.aborted)return;
    if(r.status===404)return roomGone();
    if(r.ok===false||(typeof r.status==='number'&&r.status>=400))throw new Error('HTTP '+r.status);
    const j=await r.json();
    if(rid!==RID||generation!==roomViewGeneration||seq<=stateAppliedSeq||signal?.aborted)return;
    if(j.meeting&&j.meeting!==rid)return;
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
    if(j.meeting===RID&&typeof document!=='undefined')document.body?.classList?.remove('no-room');
    S=j;
    if(typeof switchingRoom!=='undefined'&&switchingRoom&&typeof setRoomSwitchingUi==='function')setRoomSwitchingUi(false);
    drawState();
    if(pendingComposerFocus&&pendingComposerFocus.id===j.meeting){
      const previous=pendingComposerFocus.previous;
      pendingComposerFocus=null;
      if(document.activeElement===previous&&!ta.disabled)ta.focus({preventScroll:true});
    }
    if(typeof checkDesktopAlerts==='function')checkDesktopAlerts(j,newMessages);
  }catch(e){
    if(e?.name==='AbortError'||generation!==roomViewGeneration||rid!==RID)return;
    if(typeof syncConnectionBanner==='function')syncConnectionBanner(true);
  }finally{
    if(typeof activeStateAbort!=='undefined'&&activeStateAbort===ac)activeStateAbort=null;
  }
}
// ===== 几场会议：切换、列表、谁在跑、哪场在等你 =====
const roomList=document.getElementById('roomList');
let ROOMS=[];
// 一场会议的状态牌：在跑 > 有话对你说（AI @用户 了你还没看）> 有新消息
function roomBadge(m){
  if((m.running||[]).some(x=>!x.startsWith('compact:')))return ['run',(m.running.filter(x=>!x.startsWith('compact:')).join(tr('、',', ')))+tr(' 在想',' thinking')];
  if(m.id===RID&&!(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.()))return null;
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
  const targetTitleHint=arguments.length?arguments[0]:'';
  if(typeof activePollAbort!=='undefined'&&activePollAbort){try{activePollAbort.abort()}catch(e){}activePollAbort=null}
  if(typeof activeStateAbort!=='undefined'&&activeStateAbort){try{activeStateAbort.abort()}catch(e){}activeStateAbort=null}
  if(typeof polling!=='undefined')polling=null;
  if(typeof discardPendingStates==='function')discardPendingStates();
  if(typeof watchEvents==='function')watchEvents();
  if(typeof hideMenu==='function')hideMenu();
  if(typeof selectionTools!=='undefined'&&selectionTools)selectionTools.hidden=true;
  if(typeof setMeetingSide==='function')setMeetingSide(false);
  if(typeof closeComposerSlashMenu==='function')closeComposerSlashMenu();
  if(typeof window!=='undefined'&&typeof window.AnYHarness?.closeComposerPopover==='function')window.AnYHarness.closeComposerPopover();
  const byId=id=>(typeof document!=='undefined'&&typeof document.getElementById==='function'?document.getElementById(id):null);
  const pop=byId('composerPopover');if(pop)pop.hidden=true;
  const rPop=byId('headerRosterPopover');if(rPop)rPop.hidden=true;
  since=0;recallCount=0;curMeeting=undefined;S=null;feed.innerHTML='';
  for(const k in msgById)delete msgById[k];
  if(typeof document!=='undefined')document.body?.classList?.remove('work');
  const titleNode=byId('title');
  if(titleNode)titleNode.textContent=targetTitleHint||tr('正在加载会话…','Loading session…');
  const modeTag=byId('modeTag');if(modeTag)modeTag.textContent='';
  const wdEl=byId('wd');if(wdEl)wdEl.textContent='';
  const qEl=byId('quick');if(qEl){qEl.innerHTML='';qEl.dataset.k=''}
  const debBar=byId('debateBar');if(debBar){debBar.hidden=true;debBar.innerHTML=''}
  const searchBar=byId('roomSearchBar');if(searchBar)searchBar.hidden=true;
  const scrollPill=byId('scrollBottomPill');if(scrollPill)scrollPill.hidden=true;
  if(typeof st!=='undefined'&&st)st.classList.remove('on');
  restoreDraft();lastRun={running:[],queued:0};
  if(typeof prevRunningSet!=='undefined')prevRunningSet=new Set();
  if(typeof liveCards!=='undefined')liveCards.clear();
  annVal='';showAnn();boardSig='';closeEdit();
  if(typeof window!=='undefined'&&typeof window.resetMeetingUiState==='function')window.resetMeetingUiState();
  if(typeof closeToc==='function')closeToc();
  if(typeof vw!=='undefined'&&vw&&vw.classList.contains('on')){if(ed?.dirty)saveImageEdit(ed);endEdit();vw.classList.remove('on')}
  const stopsNode=byId('stops');
  if(stopsNode){stopsNode.dataset.k='';stopsNode.innerHTML=''}
}
function switchRoom(id,replace,focusComposer=false){
  if(!id)return;
  const opts=arguments.length>3?arguments[3]:null;
  const wasRemote=Boolean(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.());
  if(wasRemote){
    window.anyWorkspaceDir.closeRemoteRoom({skipLocalSwitch:true});
  }else if(RID&&RID!==id){
    if(typeof saveRoomScroll==='function')saveRoomScroll('local:'+RID);
  }
  const forceReset=Boolean((opts&&opts.forceReset)||wasRemote);
  pendingComposerFocus=focusComposer?{id,previous:document.activeElement}:null;
  const roomMeta=(typeof ROOMS!=='undefined'&&Array.isArray(ROOMS))?ROOMS.find(r=>r.id===id):null;
  const titleHint=roomMeta?.title||'';
  if(id!==RID||forceReset){
    if(RID&&RID!==id&&typeof prevRoomContext!=='undefined')prevRoomContext={host:'local',id:RID};
    ta.blur();roomViewGeneration++;RID=id;
    resetRoomView(titleHint);
    if(typeof setRoomSwitchingUi==='function')setRoomSwitchingUi(true,titleHint);
    resumeDraftUploads(id);
  }else if(typeof S==='undefined'||!S){
    if(typeof setRoomSwitchingUi==='function')setRoomSwitchingUi(true,titleHint);
    restoreDraft();resumeDraftUploads(id);
  }
  const params=new URLSearchParams(location.search);
  params.set('r',id);
  const u='?'+params.toString();
  if(location.search!==u)(replace?history.replaceState:history.pushState).call(history,{r:id},'',u);
  post(typeof roomApi==='function'?roomApi(id,'open'):api('open'),{});
  drawRooms();
  const targetGen=roomViewGeneration;
  const done=poll();
  if(done&&typeof done.then==='function'){
    done.then(()=>{
      if(RID!==id||roomViewGeneration!==targetGen)return;
      if(typeof S!=='undefined'&&S&&S.meeting===id){
        if(typeof setRoomSwitchingUi==='function')setRoomSwitchingUi(false);
        if(typeof restoreRoomScroll==='function')restoreRoomScroll('local:'+id);
      }
      if(typeof queueJump==='function')queueJump();
    });
  }
}
addEventListener('popstate',()=>{
  const id=new URLSearchParams(location.search).get('r');
  if(id&&(id!==RID||(typeof window!=='undefined'&&window.anyWorkspaceDir?.isRemoteActive?.())))switchRoom(id,true);
});
addEventListener('pageshow',event=>{if(event.persisted)restoreDraft()});
let goneShown=false;
function roomGone(){
  if(goneShown)return;goneShown=true;
  if(typeof setRoomSwitchingUi==='function')setRoomSwitchingUi(false);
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
  else {drawState();if(typeof window!=='undefined'&&typeof window.renderBlankWelcome==='function')window.renderBlankWelcome();else feed.innerHTML=''}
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
    poll, discardPendingStates, loadState, roomList, roomBadge, resetRoomView, switchRoom, pickRoom,
    watchEvents, syncConnectionBanner, connChannels, saveRoomScroll, restoreRoomScroll,
    isRoomSwitching: () => switchingRoom,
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
