(function(){
  const meta=document.querySelector('meta[name=rt-token]');
  let token=meta?.content||'';
  const device=token.startsWith('dev_');
  if(device){
    try{localStorage.setItem('any_owner_device_token',token)}catch{}
    try{
      if(typeof indexedDB!=='undefined'){
        const req=indexedDB.open('any_auth_store',1);
        req.onupgradeneeded=()=>{const db=req.result;if(!db.objectStoreNames.contains('kv'))db.createObjectStore('kv')};
        req.onsuccess=()=>{try{req.result.transaction('kv','readwrite').objectStore('kv').put(token,'any_owner_device_token')}catch{}};
      }
    }catch{}
  }
  const raw=window.fetch;
  if(token)window.fetch=function(input,init={}){
    if(new URL(input.url||input,location.href||location.origin).origin!==location.origin)return raw.call(this,input,init);
    const headers=new Headers(init?.headers||input.headers||{});
    headers.set('X-RT-Token',token);
    return raw.call(this,input,{...init,headers,redirect:'error'});
  };
  // Only a loopback owner page can repeat its original bootstrap. Never turn
  // a revoked device into the host, follow redirects or replay a pending POST.
  const owner=document.querySelector('meta[name=rt-owner-context]')?.content;
  const revision=document.querySelector('meta[name=rt-api-rev]')?.content;
  const loopback=token&&!device&&owner&&['localhost','127.0.0.1'].includes(location.hostname);
  async function probe(){
    const options={redirect:'error',cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(6000)};
    const health=key=>raw.call(window,'/api/server/health',{...options,headers:key?{'X-RT-Token':key}:{}});
    const valid=async response=>{
      if(!response.ok)return false;
      const info=await response.json();
      return info.app==='AnY'&&(!token||String(info.api_revision)===revision);
    };
    try{
      const response=await health(token);
      if(response.ok)return await valid(response)?'ready':'changed';
      if(response.status!==403&&response.status!==401)return 'down';
      if(!loopback)return 'auth';
      const page=await raw.call(window,'/',options);
      if(!page.ok)return 'auth';
      const doc=new DOMParser().parseFromString(await page.text(),'text/html');
      const next=doc.querySelector('meta[name=rt-token]')?.content||'';
      if(!/^[A-Za-z0-9_-]{32}$/.test(next)||next.startsWith('dev_')||
         doc.querySelector('meta[name=rt-owner-context]')?.content!==owner||
         doc.querySelector('meta[name=rt-api-rev]')?.content!==revision)return 'changed';
      if(!await valid(await health(next)))return 'auth';
      meta.content=token=next;
      window.dispatchEvent(new Event('any:core-reauthorized'));
      return 'renewed';
    }catch(error){
      return error?.name==='TimeoutError'?'busy':'down';
    }
  }
  let active=null;
  window.probeAnYCore=()=>active||(active=probe().finally(()=>{active=null}));
})();
// Each owner tab registers separately. A short grace period permits reload and tab handoff.
function ownerTabId(search){
  try{
    const id=new URLSearchParams(search).get('owner_tab')||'';
    return /^[A-Za-z0-9_-]{16,80}$/.test(id)?id:'';
  }catch(e){return ''}
}
// crypto.randomUUID 只在 HTTPS 或 localhost 可用；局域网/Tailscale 的 http 地址需要降级。
function ownerInstance(){
  try{
    const id=crypto.randomUUID().replace(/-/g,'');
    if(/^[A-Za-z0-9_-]{16,80}$/.test(id))return id;
  }catch(e){}
  const bytes=new Uint8Array(16);
  try{crypto.getRandomValues(bytes)}catch(e){for(let i=0;i<16;i++)bytes[i]=Math.floor(Math.random()*256)}
  return Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
}
(function(){
  const desktop=ownerTabId(location.search);
  const desktopBridge=(typeof window!=='undefined')&&(window.anyDesktop||window.cojamDesktop);
  const nativeOwnedHeartbeat=Boolean((desktop&&new URLSearchParams(location.search).get('native_shell')==='1')||(desktopBridge&&desktopBridge.nativeHeartbeat)||(typeof window!=='undefined'&&(window.__ANY_NATIVE_HEARTBEAT__===true||window.__COJAM_NATIVE_HEARTBEAT__===true)));
  const instance=desktop||ownerInstance(), endpoint='/api/ui/session';
  let tab=desktop||instance;
  try{
    if(!desktop){
      const navigation=performance.getEntriesByType('navigation')[0];
      if(navigation&&navigation.type==='reload')tab=sessionStorage.getItem('any_owner_tab')||sessionStorage.getItem('cojam_owner_tab')||instance;
      sessionStorage.setItem('any_owner_tab',tab);
    }
  }catch(e){}
  let exiting=false,timer=0;
  const hasActiveJobs=()=>((typeof lastRun!=='undefined'&&(lastRun.running.length||lastRun.queued))||(typeof ROOMS!=='undefined'&&ROOMS.some(r=>(Array.isArray(r.running)?r.running.length:!!r.running)||r.queued)));
  const report=action=>fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({tab,action,instance}),keepalive:true}).catch(()=>{});
  if(!nativeOwnedHeartbeat){
    report('open');
    addEventListener('any:core-reauthorized',()=>{if(!exiting)report('open')});
    timer=setInterval(()=>{if(!exiting)report('ping')},30000);
    addEventListener('pageshow',event=>{if(event.persisted&&!exiting)report('open')});
    addEventListener('pagehide',()=>{if(!exiting)report('close')});
  }
  if(!desktop&&!nativeOwnedHeartbeat)addEventListener('beforeunload',event=>{if(!exiting&&hasActiveJobs()){event.preventDefault();event.returnValue=''}});
  const tr=(zh,en)=>typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh;
  const quitBtn=document.getElementById('quitApp');
  const isRemoteBrowser=!desktopBridge?.close&&typeof location!=='undefined'&&location.hostname&&!['localhost','127.0.0.1','[::1]','::1'].includes(location.hostname);
  if(quitBtn&&isRemoteBrowser)quitBtn.hidden=true;
  if(quitBtn)quitBtn.onclick=async()=>{
    if(typeof desktopBridge?.close==='function'){await desktopBridge.close();return}
    if(hasActiveJobs()&&!await uiConfirm(tr('还有任务正在运行或排队，退出会中断这些任务。确定退出 AnY 吗？','Tasks are still running or queued, and quitting will interrupt them. Quit AnY anyway?'),{title:tr('退出 AnY','Quit AnY'),confirmText:tr('退出 AnY','Quit AnY'),cancelText:tr('继续使用','Keep Running'),danger:true}))return;
    const [ok,j]=await post('/api/server/exit',{});
    if(!ok){await uiAlert(j.error||tr('退出失败','Failed to quit'),{title:tr('退出失败','Quit Failed')});return}
    exiting=true;if(timer)clearInterval(timer);
    document.body.innerHTML='<main class="closed-screen"><img src="/static/logo-collaboration.svg" width="60" height="60" alt=""><h1>'+tr('AnY 已退出','AnY has exited')+'</h1><p>'+tr('本机服务已停止。','Local service stopped.')+'</p><button id="closeExitedPage">'+tr('关闭页面','Close Page')+'</button></main>';
    document.getElementById('closeExitedPage').onclick=()=>window.close();
  };
})();
var tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):(typeof globalThis!=='undefined'&&typeof globalThis.anyTr==='function'?globalThis.anyTr(zh,en):zh));
const feed=document.getElementById('feed'),ta=document.getElementById('ta'),st=document.getElementById('status');
const touch=matchMedia('(pointer:coarse)').matches||('ontouchstart' in window);
let since=0,curMeeting=undefined,S=null;
const msgById={};
// 这个标签页开着的会议（会议号在地址栏 ?r=…；每个标签页可以开不同的会议）
let RID=new URLSearchParams(location.search).get('r')||null;
const api=a=>'/api/r/'+encodeURIComponent(RID||'-')+'/'+a;
if(navigator.serviceWorker&&navigator.serviceWorker.getRegistrations)navigator.serviceWorker.getRegistrations().then(rs=>rs.forEach(r=>r.unregister())).catch(()=>{});
if(window.caches&&caches.keys)caches.keys().then(ks=>ks.forEach(k=>{if(k.startsWith('ai-bridge-'))caches.delete(k)})).catch(()=>{});
// Keep trusted templates separate from plain user text.
const AnyDOM = (() => {
  const entities = Object.freeze({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'});
  function escape(value) { return String(value).replace(/[&<>"']/g, c => entities[c]); }
  function text(parent, value, detail = '') {
    parent.textContent = String(value);
    if (detail) {
      const suffix = document.createElement('span');
      suffix.className = 'wdn';
      suffix.textContent = '· ' + detail;
      parent.append(' ', suffix);
    }
  }
  function error(parent, message) {
    const alert = document.createElement('p');
    alert.className = 'ext-error';
    alert.setAttribute('role', 'alert');
    text(alert, message);
    parent.replaceChildren(alert);
  }
  function options(select, entries) {
    select.replaceChildren(...entries.map(([value, label]) => {
      const option = document.createElement('option');
      option.value = value;
      text(option, label);
      return option;
    }));
  }
  return Object.freeze({escape, text, error, options});
})();
function esc(s){return AnyDOM.escape(s)}
const modal=document.getElementById('modal'),mbox=document.getElementById('mbox');
let modalReturnFocus=null,modalBeforeClose=null,modalClosing=false;
const modalBackStack=[];
function setModalBeforeClose(fn){modalBeforeClose=typeof fn==='function'?fn:null}
function pushModalBack(restore){if(typeof restore==='function')modalBackStack.push(restore)}
function hasModalBack(){return modalBackStack.length>0}
function popModalBack(){modalBeforeClose=null;const restore=modalBackStack.pop();if(typeof restore==='function')return restore();return null}
function clearModalBack(){modalBackStack.length=0}
function showModal(html){modalBeforeClose=null;if(typeof stopAttachmentPreview==='function')stopAttachmentPreview();mbox.classList.remove('file-preview');if(!modal.classList.contains('show'))modalReturnFocus=document.activeElement;mbox.innerHTML=html;modal.classList.add('show');mbox.setAttribute('aria-label',(mbox.querySelector('h3')||mbox.querySelector('.eyebrow')||{textContent:tr('会话设置','Session Settings')}).textContent);mbox.focus({preventScroll:true});if(typeof connectionModalChanged==='function')connectionModalChanged()}
function hideModal(){modalBeforeClose=null;const shown=modal.classList.contains('show');clearModalBack();modal.classList.remove('show');if(typeof stopAttachmentPreview==='function')stopAttachmentPreview();if(typeof stopConnectionWizard==='function')stopConnectionWizard();if(shown&&modalReturnFocus&&modalReturnFocus.isConnected)modalReturnFocus.focus({preventScroll:true})}
async function requestCloseModal(){
  if(!modal.classList.contains('show')||modalClosing)return false;
  if(typeof modalBeforeClose==='function'){
    modalClosing=true;
    try{
      const allow=await modalBeforeClose();
      if(allow===false)return false;
    }finally{modalClosing=false}
  }
  hideModal();
  return true;
}
document.addEventListener('keydown',e=>{if(!modal.classList.contains('show'))return;if(e.key==='Escape'){e.preventDefault();requestCloseModal();return}if(e.key!=='Tab')return;const nodes=[...mbox.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href],[tabindex="0"]')].filter(n=>n.getClientRects().length);if(!nodes.length){e.preventDefault();mbox.focus();return}const first=nodes[0],last=nodes[nodes.length-1];if(e.shiftKey&&(document.activeElement===first||document.activeElement===mbox)){e.preventDefault();last.focus()}else if(!e.shiftKey&&(document.activeElement===last||document.activeElement===mbox)){e.preventDefault();first.focus()}});
let modalBackdropPress=null,modalBackdropClick=false;
modal.addEventListener('pointerdown',e=>{modalBackdropClick=false;modalBackdropPress=e.target===modal&&e.button===0&&e.isPrimary!==false?{id:e.pointerId,x:e.clientX,y:e.clientY,moved:false}:null});
modal.addEventListener('pointermove',e=>{if(modalBackdropPress&&e.pointerId===modalBackdropPress.id&&Math.hypot(e.clientX-modalBackdropPress.x,e.clientY-modalBackdropPress.y)>5)modalBackdropPress.moved=true});
modal.addEventListener('pointerup',e=>{const p=modalBackdropPress;modalBackdropClick=!!p&&e.pointerId===p.id&&e.target===modal&&!p.moved&&Math.hypot(e.clientX-p.x,e.clientY-p.y)<=5;modalBackdropPress=null});
modal.addEventListener('pointercancel',()=>{modalBackdropPress=null;modalBackdropClick=false});
modal.onclick=e=>{
  const backdrop=modalBackdropClick&&e.target===modal;
  modalBackdropClick=false;
  if(e.target.closest?.('button[data-modal-close]'))hideModal();
  else if(backdrop)requestCloseModal();
};
let uiDialogQueue=Promise.resolve();
function uiDialog(opts){
  const o=opts||{};
  if(typeof document==='undefined'||!document.body||typeof document.createElement!=='function'){
    if(o.kind==='prompt')return Promise.resolve(prompt(o.message||'',o.defaultValue||''));
    return Promise.resolve(o.kind==='confirm'?confirm(o.message||''):(alert(o.message||''),true));
  }
  const run=()=>new Promise(resolve=>{
    let root=document.getElementById('anyDialog');
    if(!root){
      root=document.createElement('div');
      root.id='anyDialog';
      root.setAttribute('role','alertdialog');
      root.setAttribute('aria-modal','true');
      root.setAttribute('aria-describedby','anyDialogMessage');
      root.hidden=true;
      root.innerHTML='<div class="any-dialog-box" tabindex="-1"><h3 class="any-dialog-title"></h3><p class="any-dialog-msg" id="anyDialogMessage"></p><div class="any-dialog-field"></div><div class="any-dialog-btns"></div></div>';
      document.body.appendChild(root);
    }
    let fieldEl=root.querySelector('.any-dialog-field');
    if(!fieldEl){
      fieldEl=document.createElement('div');
      fieldEl.className='any-dialog-field';
      root.querySelector('.any-dialog-msg')?.after(fieldEl);
    }
    const box=root.querySelector('.any-dialog-box');
    const titleEl=root.querySelector('.any-dialog-title');
    const msgEl=root.querySelector('.any-dialog-msg');
    const btnsEl=root.querySelector('.any-dialog-btns');
    const prevFocus=document.activeElement;
    const isConfirm=o.kind==='confirm';
    const isPrompt=o.kind==='prompt';
    const title=o.title||(isPrompt?tr('请输入','Input'):isConfirm?tr('请确认','Confirm'):tr('提示','Notice'));
    titleEl.textContent=title;
    root.setAttribute('aria-label',title);
    msgEl.textContent=String(o.message??'');
    fieldEl.innerHTML='';
    let inputEl=null;
    if(isPrompt){
      inputEl=document.createElement(o.multiline?'textarea':'input');
      inputEl.className='any-dialog-input'+(o.multiline?' multiline':'');
      if(!o.multiline)inputEl.type=o.inputType||'text';
      if(o.multiline)inputEl.rows=o.rows||3;
      inputEl.value=String(o.defaultValue??'');
      if(o.placeholder)inputEl.placeholder=o.placeholder;
      fieldEl.appendChild(inputEl);
    }
    btnsEl.innerHTML='';
    let done=false;
    const finish=val=>{
      if(done)return;
      done=true;
      document.removeEventListener('keydown',onKey,true);
      root.removeEventListener('click',onBackdrop);
      root.hidden=true;
      root.classList.remove('show');
      if(prevFocus&&prevFocus.isConnected&&typeof prevFocus.focus==='function'){
        prevFocus.focus({preventScroll:true});
      }
      resolve(val);
    };
    const cancelVal=isPrompt?null:false;
    const cancelBtn=(isConfirm||isPrompt)?document.createElement('button'):null;
    if(cancelBtn){
      cancelBtn.type='button';
      cancelBtn.className='any-dialog-btn';
      cancelBtn.textContent=o.cancelText||tr('取消','Cancel');
      cancelBtn.onclick=()=>finish(cancelVal);
      btnsEl.appendChild(cancelBtn);
    }
    const okBtn=document.createElement('button');
    okBtn.type='button';
    okBtn.className='any-dialog-btn '+(o.danger?'danger':'pri');
    okBtn.textContent=(isConfirm||isPrompt)?(o.confirmText||tr('确定','Confirm')):(o.okText||tr('知道了','OK'));
    okBtn.onclick=()=>finish(isPrompt?(inputEl?inputEl.value:''):true);
    btnsEl.appendChild(okBtn);
    const onKey=e=>{
      if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();finish(cancelVal);return}
      if(isPrompt&&e.key==='Enter'&&!e.isComposing&&(!o.multiline||e.ctrlKey||e.metaKey)){
        if(document.activeElement===inputEl){e.preventDefault();e.stopImmediatePropagation();finish(inputEl.value);return}
      }
      if(e.key==='Tab'){
        const focusables=[...box.querySelectorAll('input:not(:disabled),textarea:not(:disabled),button:not(:disabled)')];
        if(!focusables.length){e.preventDefault();box.focus();return}
        const first=focusables[0],last=focusables[focusables.length-1];
        if(e.shiftKey&&(document.activeElement===first||document.activeElement===box)){e.preventDefault();last.focus()}
        else if(!e.shiftKey&&(document.activeElement===last||document.activeElement===box)){e.preventDefault();first.focus()}
      }
    };
    const onBackdrop=e=>{if(e.target===root)finish(cancelVal)};
    document.addEventListener('keydown',onKey,true);
    root.addEventListener('click',onBackdrop);
    root.hidden=false;
    root.classList.add('show');
    const initial=inputEl||((isConfirm&&o.danger&&cancelBtn)?cancelBtn:okBtn);
    initial.focus({preventScroll:true});
    if(inputEl&&typeof inputEl.select==='function'&&!o.multiline)inputEl.select();
  });
  const next=uiDialogQueue.then(run,run);
  uiDialogQueue=next.then(()=>{},()=>{});
  return next;
}
function uiAlert(message,opts){return uiDialog({...(opts||{}),kind:'alert',message})}
function uiConfirm(message,opts){return uiDialog({...(opts||{}),kind:'confirm',message})}
function uiPrompt(message,opts){return uiDialog({...(opts||{}),kind:'prompt',message})}
if(typeof window!=='undefined'){window.uiAlert=uiAlert;window.uiConfirm=uiConfirm;window.uiPrompt=uiPrompt;window.setModalBeforeClose=setModalBeforeClose;window.requestCloseModal=requestCloseModal;}
function apiError(status){return status===404?tr('后台缺少这个功能，可能仍在运行旧版本。请退出旧后台并重新打开 AnY。','This feature is missing from the backend—an older version may still be running. Quit the old background process and reopen AnY.'):status===403?tr('页面的连接凭证已失效，请刷新页面后重试。','Session credentials have expired. Refresh the page and try again.'):status>=500?tr('后台处理失败，请查看应用日志并检查数据目录是否可写。','Backend request failed. Check the application logs and ensure the data directory is writable.'):tr('请求失败（HTTP ','Request failed (HTTP ')+status+tr('）',')')}
async function post(url,obj,signal){let r;try{r=await fetch(url,{signal,method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj||{})})}catch(e){return [false,{unconfirmed:true,error:tr('无法连接 AnY 后台，请确认应用正在运行。','Cannot connect to the AnY backend. Make sure the app is running.')}]}let j;try{j=await r.json()}catch(e){return [false,{unconfirmed:true,error:apiError(r.status)}]}if(!j||typeof j!=='object')return [false,{unconfirmed:true,error:apiError(r.status)}];if(!r.ok){if(r.status>=500)j.unconfirmed=true;const msg=typeof j.error==='string'?j.error:'';const stale=!msg||msg==='owner only'||msg==='origin not allowed'||msg.startsWith('这个接口只给网页上的用户用');j.error=r.status===403?(stale?apiError(403):msg):(msg||apiError(r.status));}return [r.ok,j]}
function fallbackCopy(t){
  const active=document.activeElement,selection=getSelection();
  const ranges=selection?Array.from({length:selection.rangeCount},(_,i)=>selection.getRangeAt(i).cloneRange()):[];
  const x=document.createElement('textarea');x.value=t;x.setAttribute('aria-label',tr('复制消息','Copy message'));
  x.style.cssText='position:fixed;top:0;left:-9999px';document.body.appendChild(x);x.select();
  let ok=false;try{ok=document.execCommand('copy')}catch(e){}finally{
    x.remove();if(active&&active.focus)active.focus({preventScroll:true});
    if(selection){selection.removeAllRanges();ranges.forEach(r=>selection.addRange(r))}
  }return ok;
}
async function copyText(t){
  if(navigator.clipboard&&window.isSecureContext){try{await navigator.clipboard.writeText(t);return true}catch(e){}}
  return fallbackCopy(t);
}
function seenMap(){try{return JSON.parse(localStorage.getItem('rt_seen')||'{}')}catch(e){return {}}}
function markSeen(rid,n){try{const m=seenMap();if(m[rid]!==n){m[rid]=n;localStorage.setItem('rt_seen',JSON.stringify(m))}}catch(e){}}

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    feed, ta, st, touch, msgById, api, AnyDOM, esc, modal, mbox, setModalBeforeClose, pushModalBack, hasModalBack, popModalBack, showModal, hideModal, requestCloseModal, uiAlert, uiConfirm, uiPrompt, apiError, post, copyText, seenMap, markSeen
  });
  Object.defineProperties(window, {
    since: { configurable: true, get: () => since, set: value => { since = value; } },
    curMeeting: { configurable: true, get: () => curMeeting, set: value => { curMeeting = value; } },
    S: { configurable: true, get: () => S, set: value => { S = value; } },
    RID: { configurable: true, get: () => RID, set: value => { RID = value; } },
  });
}
