var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
function executionSettingsMarkup(ai, owner, busy) {
  if (!owner || !['cli','desktop'].includes(owner.endpoint)) return '';
  return '<section id="executionSettings"><h3>'+tr('执行端','Execution Endpoint')+'</h3><p class="hint" id="executionCurrent">'+esc(owner.label)+'</p><p class="hint">'+tr('CLI 直连；桌面通过 MCP 待命。每条原生会话同时只由一个端接管，不随在线状态自动切换。','CLI connects directly; desktop stands by via MCP. Each native session is owned by one endpoint at a time and never switches automatically.')+'</p><p class="hint">'+tr('原生会话：','Native session: ')+'<code>'+esc(owner.native_session || tr('尚未建立','Not started yet'))+'</code></p><div id="executionControls"></div><p id="executionMessage" class="hint" role="status" aria-live="polite"></p><div id="executionInstruction"></div><button type="button" id="executionAgentSettings">'+tr('打开 Agent 配置','Open Agent Settings')+'</button></section>';
}
function bindExecutionSettings(ai, owner, busy) {
  const box=document.getElementById('executionSettings');if(!box)return;
  const room=RID,current=()=>RID===room && document.getElementById('executionSettings')===box;
  let state=owner,working=false,timer=null,controller=new AbortController();
  const message=text=>{if(current())box.querySelector('#executionMessage').textContent=text;};
  const render=()=>{
    if(!current())return;
    box.querySelector('#executionCurrent').textContent=state.label;
    const controls=box.querySelector('#executionControls');
    controls.innerHTML=state.phase!=='ready'?'<button id="executionCancel">'+tr('取消接管，保留原执行端','Cancel Handoff & Keep Current Endpoint')+'</button>'
      :state.handoff_supported?'<button id="executionSwitch"'+(busy?' disabled':'')+'>'+(state.endpoint==='cli'?tr('由桌面接管同一会话','Hand Off Session to Desktop'):tr('释放给 CLI','Release to CLI'))+'</button>'
      :'<p class="hint">'+tr('此 Agent 暂无已验证的原生会话共享适配，保留当前执行端。','No verified native session sharing adapter for this agent yet. Keeping the current endpoint.')+'</p>';
    const button=controls.querySelector('button');if(button)button.onclick=()=>change(state.phase==='ready'?'switch':'cancel');
  };
  const bindCopyFeedback=(btn,text)=>{
    if(!btn)return;
    const orig=btn.textContent;
    btn.onclick=async()=>{
      const ok=await copyText(text);
      btn.textContent=ok?tr('已复制','Copied'):tr('复制失败','Copy failed');
      setTimeout(()=>{if(btn.isConnected)btn.textContent=orig;},2000);
    };
  };
  const schedulePoll=()=>{
    clearTimeout(timer);timer=null;
    if(!current() || !state || state.phase==='ready')return;
    timer=setTimeout(poll,2000);
  };
  const change=async op=>{
    if(working || !current())return;working=true;message(tr('正在处理执行端交接…','Processing endpoint handoff…'));
    try{
      const [ok,result]=await post('/api/r/'+encodeURIComponent(room)+'/execution',{ai,version:state.version,op,endpoint:state.endpoint==='cli'?'desktop':'cli'});
      if(!current())return;if(!ok)throw Error(result.error || tr('无法切换执行端','Failed to switch endpoint'));
      state=result.execution;render();
      const instruction=box.querySelector('#executionInstruction');instruction.innerHTML='';
      if(result.instruction){
        instruction.innerHTML='<p class="hint">'+tr('先在桌面打开指定原生会话，再把这条指令发给桌面 Agent。原会话中的工具记录验证通过后自动完成接管。','Open the specified native session in your desktop app, then send this instruction to the desktop agent. Handoff completes automatically once verified.')+'</p><pre class="execution-prompt"></pre><button type="button" id="executionCopy">'+tr('复制桌面接管指令','Copy Desktop Handoff Prompt')+'</button>'+(result.native_command?'<button type="button" id="executionNativeCommand">'+tr('复制打开原生会话的命令','Copy Native Session Command')+'</button>':'');
        instruction.querySelector('pre').textContent=result.instruction;
        bindCopyFeedback(instruction.querySelector('#executionCopy'),result.instruction);
        bindCopyFeedback(instruction.querySelector('#executionNativeCommand'),result.native_command);
        message(tr('等待桌面从同一条原生会话确认接管，五分钟内有效。','Waiting for desktop confirmation from the same native session (valid for 5 minutes).'));
      }else message(state.phase==='ready'?tr('执行端已更新。','Execution endpoint updated.'):tr('等待桌面释放确认；离线超时后可取消并重新切换。','Waiting for desktop release confirmation; you can cancel and retry after timeout.'));
      await loadState();
      if(current() && state.phase==='ready')openAi(ai);
      else schedulePoll();
    }catch(error){message(error.message);}finally{working=false;}
  };
  box.querySelector('#executionAgentSettings').onclick=()=>{if(typeof pushModalBack==='function')pushModalBack(()=>openAi(ai));openAgentSettings(ai);};
  render();
  const poll=async()=>{
    if(!current() || !state || state.phase==='ready'){controller.abort();clearTimeout(timer);timer=null;return;}
    try{
      const response=await fetch('/api/r/'+encodeURIComponent(room)+'/state',{signal:controller.signal});
      const value=await response.json();if(!current())return;
      const next=(value.execution || {})[ai];
      if(next){const changed=next.version!==state.version;state=next;render();if(changed && state.phase==='ready'){box.querySelector('#executionInstruction').innerHTML='';message(tr('接管已完成：','Handoff complete: ')+state.label+tr('。','.'));await loadState();if(current())openAi(ai);return;}}
    }catch(error){if(current() && !controller.signal.aborted)message(tr('暂时无法刷新接管状态，请检查连接。','Unable to refresh handoff status. Check your connection.'));}
    schedulePoll();
  };
  schedulePoll();
}

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    executionSettingsMarkup, bindExecutionSettings
  });
}
