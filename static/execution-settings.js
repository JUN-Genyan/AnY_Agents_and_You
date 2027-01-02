var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
function localizeExecLabel(label) {
  const enMap = {
    'CLI 直连': 'CLI Direct',
    'ACP 应用服务': 'ACP App Server',
    '桌面': 'Desktop App',
    '桌面 MCP': 'Desktop MCP',
    '外部成员': 'External Member',
    '成员连接端': 'Member Connector',
    'Harness 桥接': 'Harness Bridge',
    'HTTP 服务': 'HTTP Service',
  };
  const isEn = typeof window !== 'undefined' && typeof window.anyIsEn === 'function' && window.anyIsEn();
  return isEn ? (enMap[label] || label) : label;
}
function executionSettingsMarkup(ai, owner, busy) {
  if (!owner || !['cli','desktop'].includes(owner.endpoint)) return '';
  const adapterNote = owner.adapter
    ? '<p class="hint">'+tr('桌面适配器：','Desktop adapter: ')+'<code>'+esc(owner.adapter)+'</code>'+(owner.roundtrip ? ' · '+tr('已完成实测闭环','Roundtrip verified') : '')+'</p>'
    : '';
  return '<section id="executionSettings"><h3>'+tr('执行端','Execution Endpoint')+'</h3><p class="hint" id="executionCurrent">'+esc(localizeExecLabel(owner.label))+'</p>'+adapterNote+'<details class="connection-advanced"><summary>'+tr('原生会话标识','Native Session ID')+'</summary><p class="hint"><code>'+esc(owner.native_session || tr('尚未建立','Not started'))+'</code></p></details><p class="hint" id="executionStopNote" hidden></p><div id="executionControls"></div><p id="executionMessage" class="hint" role="status" aria-live="polite"></p><div id="executionInstruction"></div><button type="button" id="executionAgentSettings">'+tr('打开 AI 配置','Open AI Settings')+'</button></section>';
}
function bindExecutionSettings(ai, owner, busy) {
  const box=document.getElementById('executionSettings');if(!box)return;
  const room=RID,current=()=>RID===room && document.getElementById('executionSettings')===box;
  let state=owner,working=false,timer=null,controller=new AbortController();
  const message=text=>{if(current())box.querySelector('#executionMessage').textContent=text;};
  const updateStopNote=stopInfo=>{
    const node=box.querySelector('#executionStopNote');
    if(!node)return;
    if(!stopInfo){node.hidden=true;node.textContent='';return;}
    node.hidden=false;
    node.textContent=stopInfo.confirmed==='member'
      ? tr('最近取消：宿主已确认停止执行。','Last stop: host confirmed cancellation.')
      : tr('最近取消：已下发停止并拦截迟到回复（待宿主确认或宿主不支持硬中断）。','Last stop: stopped in AnY and late replies blocked (awaiting host ack or host lacks hard cancel).');
  };
  const render=()=>{
    if(!current())return;
    box.querySelector('#executionCurrent').textContent=localizeExecLabel(state.label);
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
      if(result.instruction || result.mod_command || result.opencode_command){
        let html='';
        if(result.mod_command){
          html+='<div class="execution-primary-adapter"><p class="hint">'+tr('推荐（零待命）：在已打开的 Claude Code / Claude Desktop（Code 标签页）对话中输入下方命令绑定，无需调用模型：','Recommended (zero-standby): run this command inside your open Claude Code / Claude Desktop (Code tab) chat with zero LLM turns:')+'</p><pre class="execution-mod-command"></pre><button type="button" id="executionModCommand">'+tr('复制 Claude Mod /any-bind 命令','Copy Claude Mod /any-bind Command')+'</button></div>';
        }
        if(result.opencode_command){
          html+='<div class="execution-primary-adapter"><p class="hint">'+tr('推荐（零待命）：在终端运行下方命令，通过 OpenCode 共享本地服务绑定已打开的桌面会话：','Recommended (zero-standby): run this command in a terminal to bind your open OpenCode Desktop session via the shared local server:')+'</p><pre class="execution-opencode-command"></pre><button type="button" id="executionOpencodeCommand">'+tr('复制 OpenCode 桌面绑定命令','Copy OpenCode Desktop Bind Command')+'</button></div>';
        }
        if(result.instruction){
          html+='<p class="hint">'+(result.mod_command || result.opencode_command
            ? tr('兼容方式（MCP 待命）：若未安装桌面适配器，也可在对应原生会话发送下方指令：','Fallback (MCP standby): if no desktop adapter is installed, send this instruction in the native session:')
            : tr('在桌面打开对应原生会话并发送下方指令完成接管。','Send this instruction in the matching desktop native session to complete handoff.'))+'</p><pre class="execution-prompt"></pre><button type="button" id="executionCopy">'+tr('复制桌面接管指令','Copy Desktop Handoff Prompt')+'</button>'+(result.native_command?'<button type="button" id="executionNativeCommand">'+tr('复制打开原生会话的命令','Copy Native Session Command')+'</button>':'');
        }
        instruction.innerHTML=html;
        if(result.mod_command){
          instruction.querySelector('.execution-mod-command').textContent=result.mod_command;
          bindCopyFeedback(instruction.querySelector('#executionModCommand'),result.mod_command);
        }
        if(result.opencode_command){
          instruction.querySelector('.execution-opencode-command').textContent=result.opencode_command;
          bindCopyFeedback(instruction.querySelector('#executionOpencodeCommand'),result.opencode_command);
        }
        if(result.instruction){
          instruction.querySelector('.execution-prompt').textContent=result.instruction;
          bindCopyFeedback(instruction.querySelector('#executionCopy'),result.instruction);
          bindCopyFeedback(instruction.querySelector('#executionNativeCommand'),result.native_command);
        }
        message(tr('等待桌面从同一条原生会话确认接管，五分钟内有效。','Waiting for desktop confirmation from the same native session (valid for 5 minutes).'));
      }else message(state.phase==='ready'?tr('执行端已更新。','Execution endpoint updated.'):tr('等待桌面释放确认；离线超时后可取消并重新切换。','Waiting for desktop release confirmation; you can cancel and retry after timeout.'));
      await loadState();
      if(current() && state.phase==='ready')openAi(ai);
      else schedulePoll();
    }catch(error){message(error.message);}finally{working=false;}
  };
  box.querySelector('#executionAgentSettings').onclick=()=>{if(typeof pushModalBack==='function')pushModalBack(()=>openAi(ai));openAgentSettings(ai);};
  if(typeof S !== 'undefined' && S && S.last_stop && S.last_stop[ai]) updateStopNote(S.last_stop[ai]);
  render();
  const poll=async()=>{
    if(!current() || !state || state.phase==='ready'){controller.abort();clearTimeout(timer);timer=null;return;}
    try{
      const response=await fetch('/api/r/'+encodeURIComponent(room)+'/state',{signal:controller.signal});
      const value=await response.json();if(!current())return;
      if(value.last_stop && value.last_stop[ai]) updateStopNote(value.last_stop[ai]);
      const next=(value.execution || {})[ai];
      if(next){const changed=next.version!==state.version;state=next;render();if(changed && state.phase==='ready'){box.querySelector('#executionInstruction').innerHTML='';message(tr('接管已完成：','Handoff complete: ')+localizeExecLabel(state.label)+tr('。','.'));await loadState();if(current())openAi(ai);return;}}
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
