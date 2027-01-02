var tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):(typeof globalThis!=='undefined'&&typeof globalThis.anyTr==='function'?globalThis.anyTr(zh,en):zh));
function highlightCode(code,lang){
  const safe=esc(code);
  if(!lang||lang.length>24)return safe;
  const kw=/\b(async|await|break|case|catch|class|const|continue|def|default|elif|else|enum|export|extends|false|finally|fn|for|from|func|function|if|impl|import|in|interface|let|match|new|null|None|package|pass|private|pub|public|raise|return|self|static|struct|switch|this|throw|true|True|False|try|type|typeof|var|void|while|with|yield)\b/g;
  const out=[];
  let idx=0;
  const tok=/(\/\/[^\n]*|#[^\n]*|\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)/g;
  let m;
  while((m=tok.exec(safe))){
    if(m.index>idx){
      const plain=safe.slice(idx,m.index);
      out.push(plain.replace(kw,'<span class="tok-kw">$1</span>').replace(/\b(\d+(?:\.\d+)?)\b/g,'<span class="tok-num">$1</span>'));
    }
    const seg=m[0];
    const isComment=seg.startsWith('//')||seg.startsWith('#')||seg.startsWith('/*');
    out.push('<span class="'+(isComment?'tok-com':'tok-str')+'">'+seg+'</span>');
    idx=tok.lastIndex;
  }
  if(idx<safe.length){
    const tail=safe.slice(idx);
    out.push(tail.replace(kw,'<span class="tok-kw">$1</span>').replace(/\b(\d+(?:\.\d+)?)\b/g,'<span class="tok-num">$1</span>'));
  }
  return out.join('');
}
function renderMath(tex,display){
  if(typeof katex==='undefined'||!katex||typeof katex.renderToString!=='function')return null;
  try{return katex.renderToString(tex,{displayMode:!!display,throwOnError:true,strict:'ignore'})}
  catch(e){return null}
}
// 展示公式只认行首的 \[…\] 或 $$…$$，避免把正文/行内代码里的写法误判成公式；
// 渲染失败或 katex 未加载时保留原文，由后续转义按普通文字显示。
function extractDisplayMath(s,out){
  return s.replace(/(^|\n)[ \t]{0,3}(?:\\\[([\s\S]+?)\\\]|\$\$([\s\S]+?)\$\$)[ \t]*\r?(?=\n|$)/g,(m,br,a,b)=>{
    const html=renderMath(((a!=null)?a:b).trim(),true);
    if(html==null)return m;
    out.push(html);
    return br+'\u0002'+(out.length-1)+'\u0002';
  });
}
function renderInlineMath(m,tex,keep){
  const html=renderMath(tex,false);
  return html==null?m:keep(html);
}
function render(t,md,files=[]){
  const parts=t.split('```');let h='';const dmath=[];
  parts.forEach((p,i)=>{
    if(i%2){
      const nl=p.indexOf('\n');
      const rawLang=nl>=0?p.slice(0,nl).trim().split(/\s+/)[0]:'';
      const lang=/^[a-zA-Z0-9_+#.-]{1,24}$/.test(rawLang)?rawLang:'';
      const body=nl>=0?p.slice(nl+1):p;
      h+='<pre'+(lang?' data-lang="'+esc(lang)+'"':'')+'>'+(lang?'<span class="code-lang">'+esc(lang)+'</span>':'')+'<code>'+highlightCode(body,lang)+'</code></pre>';
    }
    else h+=md?mdBlock(extractDisplayMath(p.replace(/\r\n?/g,'\n').replace(/[\u0000\u0002]/g,''),dmath),files):esc(p);
  });
  return dmath.length?h.replace(/\u0002(\d+)\u0002/g,(_,n)=>dmath[+n]||''):h;
}
// 简易 markdown：先转义再套标签，只出现下面写死的几种标签；链接只认 http(s)
function mdInline(s,files=[]){
  const hold=[];
  const keep=h=>{hold.push(h);return '\u0000'+(hold.length-1)+'\u0000'};
  s=s.replace(/`([^`\n]+)`/g,(_,c)=>keep('<code>'+esc(c)+'</code>'));
  // Only link attachments delivered with this message. A path in prose is never a read grant.
  const fileLink=(label,path)=>{
    let decoded=path;
    try{decoded=decodeURIComponent(path)}catch{}
    const remote=globalThis.document?.body?.classList?.contains('is-remote-workspace');
    const file=!remote&&files?.find(a=>a.url?.startsWith('/files/')&&(a.url===path||a.path===decoded||'file://'+a.path===path));
    const name=esc(file?.name||decoded.split(/[\\/]/).pop()||label);
    if(file)return keep('<a class="file inline-file" href="'+esc(file.url)+'" data-name="'+name+'">'+name+' · '+esc(file.kind||'')+' · '+tr('会话主机 · 打开','Session host · Open')+'</a>');
    return keep('<span class="inline-file unavailable">'+name+' · '+(remote?tr('该文件位于另一台设备，当前没有访问权限。','No access to this file on the other device.'):tr('未共享，请发送附件','Not shared. Attach this file to share it.'))+'</span>');
  };
  s=s.replace(/!?\[([^\]\n]*)\]\(((?:file:\/\/|\/(?!\/)|[A-Za-z]:[\\/])[^)\n\u0000]*)\)/gi,(_,label,path)=>fileLink(label,path));
  s=s.replace(/\bfile:\/\/[^\s<>"\u0000，。]+/gi,path=>fileLink('',path));
  // 行内公式紧跟在行内代码之后提取，代码 span 里的写法保持字面；
  // $…$ 套用 pandoc 式严格规则（首尾非空白、收尾 $ 后不接数字），降低金额误判。
  s=s.replace(/\\\((.+?)\\\)/g,(m,tex)=>renderInlineMath(m,tex,keep));
  s=s.replace(/(^|.)\$([^\s$](?:[^$\n]*[^\s$])?)\$(?!\d)/g,(m,pre,tex)=>{
    if(pre==='\\'||pre==='$')return m;
    const html=renderMath(tex,false);
    return html==null?m:pre+keep(html);
  });
  const restore=text=>text.replace(/\u0000(\d+)\u0000/g,(_,n)=>hold[+n]||'');
  s=s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)\u0000]+)\)/g,(_,tx,u)=>keep('<a href="'+esc(u)+'" target="_blank" rel="noopener">'+restore(esc(tx))+'</a>'));
  s=s.replace(/(^|[^"\w\u0000])(https?:\/\/[^\s<>\u0000]+?)([.,;:!?)）。，；：！？]*(?:\s|$))/g,(_,a,u,z)=>a+keep('<a href="'+esc(u)+'" target="_blank" rel="noopener">'+esc(u)+'</a>')+z);
  s=esc(s);
  s=s.replace(/\*\*([^*\n]+?)\*\*/g,'<strong>$1</strong>').replace(/~~([^~\n]+?)~~/g,'<del>$1</del>');
  s=s.replace(/(^|[^*\w])\*([^*\s][^*\n]*?)\*(?![*\w])/g,'$1<em>$2</em>');
  return restore(s);
}
function mdBlock(t,files=[]){
  const inline=s=>mdInline(s,files);
  const L=t.replace(/\r/g,'').split('\n');let h='',i=0;const para=[];
  const flush=()=>{if(para.length){h+='<p>'+para.map(inline).join('<br>')+'</p>';para.length=0}};
  const cells=r=>r.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(c=>c.trim());
  const isRow=l=>/^\s*\|.*\|\s*$/.test(l);
  const isSep=l=>/^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l)&&l.indexOf('-')>=0;
  const LI=/^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
  while(i<L.length){
    const l=L[i];let m;
    if(!l.trim()){flush();i++;continue}
    if(/^\u0002\d+\u0002$/.test(l)){flush();h+=l;i++;continue}
    if(m=l.match(/^(#{1,6})\s+(.*)$/)){flush();const n=Math.min(m[1].length+2,6);h+='<h'+n+'>'+inline(m[2])+'</h'+n+'>';i++;continue}
    if(/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)){flush();h+='<hr>';i++;continue}
    if(/^\s*>/.test(l)){flush();const q=[];while(i<L.length&&/^\s*>/.test(L[i])){q.push(L[i].replace(/^\s*>\s?/,''));i++}h+='<blockquote>'+mdBlock(q.join('\n'),files)+'</blockquote>';continue}
    if(isRow(l)&&i+1<L.length&&isSep(L[i+1])){
      flush();const hd=cells(l);i+=2;let b='';
      while(i<L.length&&isRow(L[i])){b+='<tr>'+cells(L[i]).map(c=>'<td>'+inline(c)+'</td>').join('')+'</tr>';i++}
      h+='<div class="tbl"><table><thead><tr>'+hd.map(c=>'<th>'+inline(c)+'</th>').join('')+'</tr></thead><tbody>'+b+'</tbody></table></div>';continue;
    }
    if(m=l.match(LI)){
      flush();const items=[];
      while(i<L.length){
        const x=L[i].match(LI);
        if(x){items.push({ind:x[1].replace(/\t/g,'    ').length,ol:/\d/.test(x[2]),text:x[3]});i++}
        else if(L[i].trim()&&/^\s+/.test(L[i])&&items.length){items[items.length-1].text+='\n'+L[i].trim();i++}
        else if(!L[i].trim()&&i+1<L.length&&LI.test(L[i+1])){i++}
        else break;
      }
      let o='';const st=[];
      for(const it of items){
        while(st.length&&it.ind<st[st.length-1].ind)o+='</li></'+st.pop().tag+'>';
        const top=st[st.length-1];
        const tag=it.ol?'ol':'ul';
        if(!top||it.ind>top.ind){o+='<'+tag+'><li>';st.push({ind:it.ind,tag})}
        else if(top.tag!==tag){o+='</li></'+top.tag+'><'+tag+'><li>';top.tag=tag}   // 同级换了类型（无序 → 有序）另起一个列表
        else o+='</li><li>';
        o+=it.text.split('\n').map(inline).join('<br>');
      }
      while(st.length)o+='</li></'+st.pop().tag+'>';
      h+=o;continue;
    }
    para.push(l);i++;
  }
  flush();return h;
}
function fmtSize(n){return n>1048576?(n/1048576).toFixed(1)+' MB':Math.max(1,Math.round(n/1024))+' KB'}
function attHtml(list){
  if(!list||!list.length)return '';
  return '<div class="atts">'+list.map(a=>{
    const u=esc(a.url||''),n=esc(a.name);
    if(a.kind==='image')return '<a class="img" href="'+u+'" data-name="'+n+'" target="_blank" rel="noopener"><img src="'+u+'" alt="'+n+'" loading="lazy"></a>';
    if(a.kind==='audio')return '<audio controls preload="none" src="'+u+'"></audio>';
    return '<span class="file-actions"><a class="file" href="'+u+'" data-name="'+n+'" title="'+esc(tr('预览文件','Preview file'))+'">'+n+' · '+fmtSize(a.size)+'</a><a class="file-download" href="'+u+'" download="'+n+'" aria-label="'+esc(tr('下载 ','Download '))+n+'">'+tr('下载','Download')+'</a></span>';
  }).join('')+'</div>';
}
function localizeSystemMessageText(text){
  if(typeof window==='undefined'||typeof window.anyIsEn!=='function'||!window.anyIsEn())return text;
  const s=String(text||'');
  const mOffline=s.match(/^(@?[^\s：:]+)[：:]执行端离线或尚未开启自动响应。消息已保留，可稍后点名补发或改派。$/);
  if(mOffline)return mOffline[1]+': Endpoint is offline or auto-reply is disabled. Your message was saved—mention them again later or reassign.';
  const mNoWork=s.match(/^(@?[^\s：:]+)[：:]已关闭干活权限/);
  if(mNoWork)return mNoWork[1]+': Work permission is disabled for this member in this session.';
  return s;
}
function add(m,existing){
  const d=existing||document.createElement('div');
  const speaker=agentMeta(m.speaker);
  const cls=m.speaker==='你'?'me':isAgent(m.speaker)?(speaker?.kind==='user'?'human':'ai'):'sys';
  d.className='msg '+cls+(m.to_user?' touser':'')+(m.step!=null?' step':'');
  if(cls==='ai')d.style.setProperty('--c',agentColor(m.speaker));
  else d.style.removeProperty('--c');
  if(cls==='ai'||cls==='human')d.dataset.l=agentLetter(m.speaker);
  const tag=(m.branch_name?'<span class="tag">'+esc(m.branch_name)+'</span>':'')+
    (m.origin==='debate-summary'?'<span class="tag debate-summary">'+tr('论道总结','Debate Summary')+'</span>':m.to_user?'<span class="tag">'+tr('→ 用户','→ You')+'</span>':'');
  const share=canShareRoomResult(m)?'<button type="button" class="share-result">'+tr('确认分享','Share')+'</button>':'';
  const actions=m.recalled?'':'<span class="message-actions"><button type="button" class="mc" title="'+esc(tr('复制','Copy'))+'">'+tr('复制','Copy')+'</button><button type="button" class="rp" title="'+esc(tr('引用','Quote'))+'">'+tr('引用','Quote')+'</button>'+(cls==='me'?'<button type="button" class="recall">'+tr('撤回','Recall')+'</button>':'')+share+'</span>';
  const srcTag=m.source_device&&m.source_device.label?'<span class="speaker-kind">'+tr('来自 ','From ')+esc(m.source_device.label)+'</span>':'';
  const displaySpeaker=speaker?.label||(m.speaker==='你'?tr('你','You'):m.speaker);
  const who=cls==='sys'?'':'<div class="who"><span class="nm">'+esc(displaySpeaker)+'</span>'+(cls==='ai'?'<span class="speaker-kind">AI</span>':cls==='human'?'<span class="speaker-kind">'+tr('成员','Member')+'</span>':'')+srcTag+'<span class="tm">'+esc(m.time)+'</span>'+tag+actions+'</div>';
  const replySpeaker=m.reply_to?(m.reply_to.speaker==='你'?tr('你','You'):m.reply_to.speaker):'';
  const q=m.reply_to?'<div class="qt" data-to="'+m.reply_to.id+'">'+esc(replySpeaker)+tr('：',': ')+(m.reply_to.part?tr('“','"')+esc(m.reply_to.text)+tr('”','"'):esc(m.reply_to.text))+'</div>':'';
  d.dataset.id=m.id;msgById[m.id]=m;
  const md=cls==='ai'||cls==='human'||cls==='me';
  const locSys=txt=>(typeof localizeSystemMessageText==='function'?localizeSystemMessageText(txt):txt);
  const rawText=(cls==='sys'?(m.text_en?tr(m.text,m.text_en):locSys(m.text)):m.text)||'';
  if(cls==='sys'&&m.text){
    d.dataset.textZh=m.text;
    d.dataset.textEn=m.text_en||locSys(m.text);
  }
  const isDebateSummary=m.origin==='debate-summary'&&!m.recalled;
  const debateMatch=cls==='sys'?rawText.match(/^(开始论道：|继续论道：|恢复论道：)([\s\S]*)$/):null;
  if(debateMatch){
    const lead=debateMatch[1]==='继续论道：'?tr('继续了论道','Continued debate'):debateMatch[1]==='恢复论道：'?tr('恢复了论道','Resumed debate'):tr('开始了论道','Started debate');
    const firstLine=(debateMatch[2].trim().split(/\r?\n/)[0]||'').trim();
    const snippet=firstLine.length>42?firstLine.slice(0,42)+'…':firstLine;
    d.classList.add('debate-event');
    d.innerHTML='<div class="body"><span class="debate-event-label">'+esc(lead)+'</span>'
      +(snippet?'<span class="debate-event-snippet">'+esc(snippet)+'</span>':'')
      +'<button type="button" class="debate-event-open">'+tr('查看议题','View Topic')+'</button></div>';
    const openBtn=d.querySelector('.debate-event-open');
    if(openBtn)openBtn.onclick=()=>{if(typeof setDebateBarOpen==='function')setDebateBarOpen(true);};
  }else if(isDebateSummary){
    d.className='msg ai debate-summary-card'+(m.step!=null?' step':'');
    const modName=speaker?.label||m.speaker;
    d.innerHTML='<div class="debate-summary-banner">'
      +'<div class="debate-summary-title">'
      +'<span class="debate-summary-emblem" aria-hidden="true">✦</span>'
      +'<span class="debate-summary-heading">'+tr('论道总结','Debate Summary')+'</span>'
      +'<span class="debate-summary-by">'+tr('由 ','Synthesized by ')+esc(modName)+tr(' 综合结论','')+'</span>'
      +'</div>'
      +'<div class="debate-summary-meta">'
      +'<span class="tm">'+esc(m.time)+'</span>'
      +'<button type="button" class="debate-summary-topic-btn" title="'+esc(tr('查看论道议题与轮次记录','View debate topic and rounds'))+'">'+tr('查看议题','View Topic')+'</button>'
      +actions
      +'</div></div>'
      +q+(rawText?'<div class="body md debate-summary-body">'+render(rawText,true,m.attachments)+'</div>':'')
      +attHtml(m.attachments)
      +(m.step!=null?'<button type="button" class="undo" data-step="'+m.step+'">'+tr('撤回这一步','Undo Step')+'</button>':'');
    const topicBtn=d.querySelector('.debate-summary-topic-btn');
    if(topicBtn)topicBtn.onclick=()=>{if(typeof setDebateBarOpen==='function')setDebateBarOpen(true);};
  }else{
    if(cls==='sys'&&(rawText.length>90||rawText.includes('\n')))d.classList.add('is-multiline');
    d.innerHTML=who+q+(rawText?'<div class="body'+(md?' md':'')+'">'+render(rawText,md,m.attachments)+'</div>':'')+attHtml(m.attachments)+(m.step!=null?'<button type="button" class="undo" data-step="'+m.step+'">'+tr('撤回这一步','Undo Step')+'</button>':'');
  }
  if(typeof attachAgentProgress==='function')attachAgentProgress(m,d);
  if(typeof attachRoomFeedback==='function')attachRoomFeedback(m,d);
  if(typeof attachDebateProposal==='function')attachDebateProposal(m,d);
  if(cls==='sys'&&!debateMatch&&!m.recalled)attachSystemNoteActions(m,d);
  if(!existing)feed.appendChild(d);
  const ub=d.querySelector('.undo');if(ub)ub.onclick=()=>undoStep(m.step);
  d.querySelectorAll('.message-actions button').forEach(b=>b.onmousedown=e=>e.preventDefault());
  const rb=d.querySelector('.rp');if(rb)rb.onclick=()=>{const selected=selIn();setQuote(m,selected&&selected.id===m.id?selected.text:'')};
  const cb=d.querySelector('.mc');if(cb)cb.onclick=()=>copyMessageText(m.text||'');
  const rc=d.querySelector('.recall');if(rc)rc.onclick=()=>recallMessage(m.id);
  const sr=d.querySelector('.share-result');if(sr)sr.onclick=()=>openRoomResultShare(m);
  const qb=d.querySelector('.qt');if(qb)qb.onclick=()=>{const o=feed.querySelector('.msg[data-id="'+qb.dataset.to+'"]');if(o){o.scrollIntoView({block:'center',behavior:'smooth'});o.classList.add('flash');setTimeout(()=>o.classList.remove('flash'),1200)}};
}
function findKnownAgentId(rawId){
  const id=String(rawId||'').replace(/^@/,'').trim();
  if(!id)return '';
  const list=[...((typeof S!=='undefined'&&Array.isArray(S?.agents))?S.agents:[]),...((typeof CONTACTS!=='undefined'&&Array.isArray(CONTACTS))?CONTACTS:[])];
  const hit=list.find(a=>a&&a.id===id&&a.kind!=='user');
  if(hit)return hit.id;
  const byLabel=list.find(a=>a&&a.label===id&&a.kind!=='user');
  return byLabel?byLabel.id:'';
}
function openSystemConfigJump(kind,targetId){
  if(kind==='routing'){if(typeof editRouting==='function')editRouting();return;}
  if(kind==='agent'){
    if(targetId&&typeof openAgentSettings==='function'){openAgentSettings(targetId);return;}
    if(typeof openAppSettings==='function'){openAppSettings('agents');return;}
  }
  if(kind==='members'){if(typeof openAgents==='function')openAgents();return;}
  if(kind==='devices'){
    if(typeof openAppSettings==='function'){openAppSettings('personal','access');return;}
    if(typeof startConnectionWizard==='function'){startConnectionWizard('','mydevice');return;}
  }
  if(kind==='debate'){if(typeof setDebateBarOpen==='function')setDebateBarOpen(true);return;}
}
function renderInlineRelayActions(d,caller,target){
  const body=d.querySelector('.body');
  if(!body)return;
  body.querySelector('.sys-actions')?.remove();
  const pending=(typeof S!=='undefined'&&Array.isArray(S?.relay_requests))
    ? S.relay_requests.find(r=>r&&r.caller===caller&&r.target===target)
    : null;
  const wrap=document.createElement('span');
  wrap.className='sys-actions';
  if(pending){
    const rid=RID;
    const approveBtn=document.createElement('button');
    approveBtn.type='button';
    approveBtn.className='sys-action-btn is-primary';
    approveBtn.textContent=tr('允许本次接力','Allow Relay');
    approveBtn.onclick=async()=>{
      if(rid!==RID)return;
      approveBtn.disabled=true;
      const [ok,j]=await post(api('dispatch/approve'),pending);
      if(!ok){
        approveBtn.disabled=false;
        if(typeof uiAlert==='function')await uiAlert(j.error||tr('接力失败','Relay failed'));
      }
      poll();
    };
    wrap.append(approveBtn);
  }
  if(typeof editRouting==='function'&&typeof S!=='undefined'&&S?.reply_policy){
    const cfgBtn=document.createElement('button');
    cfgBtn.type='button';
    cfgBtn.className='sys-action-btn';
    cfgBtn.textContent=tr('回复设置','Reply Settings');
    cfgBtn.onclick=()=>openSystemConfigJump('routing');
    wrap.append(cfgBtn);
  }
  if(wrap.childElementCount){
    d.classList.add('has-sys-actions');
    body.append(wrap);
  }
}
function attachSystemNoteActions(m,d){
  const body=d.querySelector('.body');
  if(!body)return;
  const text=String(m.text||'').trim();
  if(!text)return;
  const relayMatch=text.match(/^([^\s：:]+)\s+希望邀请\s+([^\s，。,]+)\s+补充/);
  if(relayMatch){
    d.dataset.sysAction='relay';
    d.dataset.sysCaller=relayMatch[1];
    d.dataset.sysTarget=relayMatch[2];
    renderInlineRelayActions(d,relayMatch[1],relayMatch[2]);
    return;
  }
  const actions=[];
  if(/已达到自动接力上限|未自动唤醒成员/.test(text)){
    actions.push({label:tr('回复设置','Reply Settings'),kind:'routing'});
  }
  const agentOfflineMatch=text.match(/^@?([^\s：:]+)\s*[：:]\s*.*(?:执行端离线|尚未开启自动响应|尚未接入|待命|未在线|离线|不可用|远程干活权限|干活权限)/)
    || text.match(/^([^\s：:]+)\s+(?:正在交接执行端|已切换执行端)/);
  if(agentOfflineMatch){
    const agentId=findKnownAgentId(agentOfflineMatch[1]);
    if(agentId||typeof openAppSettings==='function'){
      actions.push({label:tr('去配置','Configure'),kind:'agent',targetId:agentId,primary:true});
    }
    if(/干活权限/.test(text)){
      actions.push({label:tr('成员权限','Permissions'),kind:'members'});
    }
  }else if(/所选成员不在这场会议里|已关闭干活权限/.test(text)){
    actions.push({label:tr('管理成员','Manage Members'),kind:'members'});
  }
  if(/这台设备尚未获准在本会话派活/.test(text)){
    const isLocal=typeof agCat==='undefined'||agCat?.local_workspace!==false;
    if(isLocal)actions.push({label:tr('设备授权','Authorize Device'),kind:'devices',primary:true});
  }
  if(/论道未完成（已保留断点）/.test(text)){
    actions.push({label:tr('查看论道','Open Debate'),kind:'debate'});
  }
  if(!actions.length)return;
  const wrap=document.createElement('span');
  wrap.className='sys-actions';
  for(const act of actions){
    const btn=document.createElement('button');
    btn.type='button';
    btn.className='sys-action-btn'+(act.primary?' is-primary':'');
    btn.textContent=act.label;
    btn.onclick=()=>openSystemConfigJump(act.kind,act.targetId);
    wrap.append(btn);
  }
  d.classList.add('has-sys-actions');
  body.append(wrap);
}
function syncInlineSystemActions(){
  if(typeof feed==='undefined'||!feed)return;
  feed.querySelectorAll('.msg.sys[data-sys-action="relay"]').forEach(el=>{
    renderInlineRelayActions(el,el.dataset.sysCaller||'',el.dataset.sysTarget||'');
  });
}
function roomShareRecipients(){
  if(typeof S==='undefined'||!S||typeof agCat==='undefined'||agCat?.local_workspace===false)return [];
  return (S.agents||[]).filter(a=>a.kind==='user'&&(S.participants||[]).includes(a.id)&&S.permissions?.[a.id]?.read);
}
function canShareRoomResult(m){
  return !m.recalled&&m.speaker!=='系统'&&m.origin!=='shared-result'&&!!(m.text||m.attachments?.length)&&roomShareRecipients().length>0;
}
function openRoomResultShare(m){
  const rid=RID;
  const recipients=roomShareRecipients().map(a=>'<label><input type="checkbox" data-share-user="'+esc(a.id)+'">'+esc(a.label||a.id)+'</label>').join('');
  const files=(m.attachments||[]).map((a,i)=>'<label><input type="checkbox" data-share-file="'+i+'">'+esc(a.name)+'</label>').join('');
  const text=m.text?'<label><input type="checkbox" id="shareResultText">'+tr('分享下方正文','Share message text below')+'</label><details><summary>'+tr('查看正文','Preview text')+'</summary><pre class="message-text">'+esc(m.text)+'</pre></details>':'';
  showModal('<h3>'+tr('确认分享给外部成员','Share with External Members')+'</h3><div class="perm-grid">'+recipients+'</div>'+text+'<div class="perm-grid">'+files+'</div><div class="btns"><button id="cancelResultShare">'+tr('取消','Cancel')+'</button><button class="pri" id="submitResultShare">'+tr('确认分享','Share')+'</button></div>');
  document.getElementById('cancelResultShare').onclick=hideModal;
  document.getElementById('submitResultShare').onclick=async e=>{
    if(rid!==RID)return;
    const button=e.currentTarget;
    const recipients=[...mbox.querySelectorAll('[data-share-user]:checked')].map(i=>i.dataset.shareUser);
    const attachments=[...mbox.querySelectorAll('[data-share-file]:checked')].map(i=>Number(i.dataset.shareFile));
    const share_text=!!document.getElementById('shareResultText')?.checked;
    if(!recipients.length||(!share_text&&!attachments.length))return typeof uiAlert==='function'?await uiAlert(tr('请选择接收人，以及要分享的正文或附件。','Select at least one recipient and either message text or an attachment.'),{title:tr('无法分享','Cannot Share')}):alert(tr('请选择接收人，以及要分享的正文或附件。','Select at least one recipient and either message text or an attachment.'));
    button.disabled=true;
    try{
      const [ok,result]=await post('/api/r/'+encodeURIComponent(rid)+'/contact/share',{id:m.id,recipients,attachments,share_text});
      if(!ok)return typeof uiAlert==='function'?await uiAlert(result.error||tr('分享失败','Share failed'),{title:tr('分享失败','Share Failed')}):alert(result.error||tr('分享失败','Share failed'));
      if(rid===RID){hideModal();await poll();}
    }finally{button.disabled=false;}
  };
}
function applyMessageRecalls(ids){
  if(!ids?.length)return;
  const recalled=new Set(ids);
  if(quote&&recalled.has(quote.id))setQuote(null);
  const recalledText=tr('消息已撤回','Message recalled');
  for(const m of Object.values(msgById)){
    if(recalled.has(m.id)&&!m.recalled){
      add({id:m.id,speaker:m.speaker,time:m.time,text:recalledText,recalled:true},feed.querySelector('.msg[data-id="'+m.id+'"]'));
    }else if(m.reply_to&&recalled.has(m.reply_to.id)){
      m.reply_to={id:m.reply_to.id,speaker:m.reply_to.speaker,text:recalledText};
      const q=feed.querySelector('.msg[data-id="'+m.id+'"] .qt');
      const sp=m.reply_to.speaker==='你'?tr('你','You'):m.reply_to.speaker;
      if(q)q.textContent=sp+tr('：',': ')+recalledText;
    }
  }
  hideMenu();
}
function restoreRecalledDraft(rid,recalled){
  if(!rid||!recalled)return;
  const draft=getDraft(rid);
  const text=typeof recalled.text==='string'?recalled.text:'';
  if(text)draft.text=draft.text?text+'\n'+draft.text:text;
  for(const att of (recalled.attachments||[])){
    if(att&&att.path&&!draft.attachments.some(item=>item&&item.path===att.path)){
      draft.attachments.push({...att});
    }
  }
  const rt=recalled.reply_to;
  if(!draft.quote&&rt&&rt.id!=null&&rt.text!=='消息已撤回'&&rt.text!=='Message recalled'){
    const known=rid===RID?msgById[rt.id]:null;
    if(!known||!known.recalled){
      const partText=rt.part&&typeof rt.text==='string'?rt.text:'';
      const qText=typeof rt.text==='string'?rt.text:'';
      const sp=(rt.speaker==='你'?tr('你','You'):rt.speaker)||'';
      draft.quote={
        id:rt.id,
        speaker:rt.speaker||'',
        part:partText,
        label:partText?tr('回复 '+sp+' 这段：“'+partText+'”','Quoting '+sp+': "'+partText+'"'):tr('回复 '+sp+'：'+qText,'Replying to '+sp+': '+qText),
      };
    }
  }
  persistDraft(rid,draft);
  if(rid===RID){
    restoreDraft();
    if(typeof syncComposerBar==='function')syncComposerBar();
    if(typeof ta.focus==='function')ta.focus();
    if(typeof ta.setSelectionRange==='function')ta.setSelectionRange(ta.value.length,ta.value.length);
  }
}
const recallingMessages=new Set();
async function recallMessage(id){
  const rid=RID;
  if(!rid)return;
  const key=rid+':'+id;
  const cached=msgById[id];
  if(cached?.recalled||recallingMessages.has(key))return;
  const url=api('recall');
  recallingMessages.add(key);
  try{
    const message=tr('撤回此消息并退回输入框？将取消其触发的任务与关联回复。','Recall this message back to the composer? Linked tasks and replies will be cancelled.');
    const confirmed=typeof uiConfirm==='function'
      ? await uiConfirm(message,{title:tr('撤回消息','Recall Message'),confirmText:tr('撤回消息','Recall'),danger:true})
      : confirm(message);
    if(!confirmed||rid!==RID)return;
    const orig=cached?{text:cached.text||'',attachments:Array.isArray(cached.attachments)?cached.attachments:[],reply_to:cached.reply_to||null}:null;
    const [ok,j]=await post(url,{id});
    if(ok)restoreRecalledDraft(rid,j.draft||orig);
    if(rid!==RID)return;
    if(ok){applyMessageRecalls(j.recalled||[id]);if(j.stop_error)(typeof uiAlert==='function'?await uiAlert(j.stop_error,{title:tr('撤回提示','Recall Notice')}):alert(j.stop_error));poll()}else (typeof uiAlert==='function'?await uiAlert(j.error||tr('撤回失败','Recall failed'),{title:tr('撤回失败','Recall Failed')}):alert(j.error||tr('撤回失败','Recall failed')));
  }finally{recallingMessages.delete(key)}
}
let attachmentPreviewController=null;
function stopAttachmentPreview(){
  if(attachmentPreviewController)attachmentPreviewController.abort();
  attachmentPreviewController=null;
  const frame=mbox.querySelector('iframe.attachment-frame');if(frame)frame.remove();
}
async function attachmentHtml(text,file,controller){
  const doc=new DOMParser().parseFromString(text,'text/html'),base=doc.createElement('base'),directory=new URL('.',file);
  base.href=directory.href;doc.head.prepend(base);
  // Sandboxed HTML has no owner cookies. Fetch its sibling assets here, without
  // giving the document access to the meeting's origin or authentication token.
  let total=0;
  for(const node of doc.querySelectorAll('img[src],script[src],link[rel~="stylesheet"][href],audio[src],video[src],source[src]')){
    const attr=node.hasAttribute('src')?'src':'href',value=node.getAttribute(attr);
    if(!value||/^(data:|blob:|#)/i.test(value))continue;
    const resource=new URL(value,directory),decoded=decodeURIComponent(resource.pathname);
    if(resource.origin!==file.origin||!resource.pathname.startsWith(directory.pathname)||decoded.includes('\\')||decoded.split('/').some(p=>p==='..'||p==='.'))continue;
    const response=await fetch(resource.href,{signal:controller.signal});if(!response.ok)continue;
    if(Number(response.headers.get('Content-Length'))+total>8*1024*1024)throw Error(tr('页面引用的附件超过 8 MB，请下载后打开。','Referenced assets exceed 8 MB. Download to view.'));
    const blob=await response.blob();total+=blob.size;
    if(total>8*1024*1024)throw Error(tr('页面引用的附件超过 8 MB，请下载后打开。','Referenced assets exceed 8 MB. Download to view.'));
    if(controller.signal.aborted)throw new DOMException('Preview closed','AbortError');
    const url=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error(tr('附件资源读取失败。','Failed to read attachment asset.')));reader.readAsDataURL(blob)});
    if(controller.signal.aborted)throw new DOMException('Preview closed','AbortError');
    node.setAttribute(attr,url);
  }
  return '<!doctype html>'+doc.documentElement.outerHTML;
}
function attachmentPreviewType(name){
  const ext=(String(name).split('.').pop()||'').toLowerCase();
  if(['html','htm'].includes(ext))return 'html';
  if(ext==='pdf')return 'pdf';
  if(['txt','md','markdown','json','csv','tsv','log','yaml','yml','xml','svg','css','js','ts','py','sh','toml','ini','sql'].includes(ext))return 'text';
  return '';
}
async function openAttachment(url,name){
  const file=new URL(url,location.origin);
  if(file.origin!==location.origin||!file.pathname.startsWith('/files/')){if(typeof uiAlert==='function')await uiAlert(tr('附件地址无效，请刷新会话后重试。','Invalid attachment URL. Refresh the session and retry.'),{title:tr('附件无效','Invalid Attachment')});else alert(tr('附件地址无效，请刷新会话后重试。','Invalid attachment URL. Refresh the session and retry.'));return}
  showModal('<div class="attachment-heading"><h3>'+esc(name)+'</h3><div><a class="attachment-download" href="'+esc(file.href)+'" download="'+esc(name)+'">'+tr('下载','Download')+'</a><button type="button" data-modal-close>'+tr('关闭','Close')+'</button></div></div><p id="attachmentStatus" class="hint" role="status">'+tr('正在打开文件…','Opening file…')+'</p><div id="attachmentContent"></div>');
  mbox.classList.add('file-preview');
  const content=document.getElementById('attachmentContent'),status=document.getElementById('attachmentStatus');
  const type=attachmentPreviewType(name),controller=new AbortController();attachmentPreviewController=controller;
  if(!type){status.textContent=tr('此格式暂不支持内嵌预览，请下载后用系统应用打开。','Inline preview is not supported for this file format. Download to open locally.');return}
  try{
    if(type==='pdf'){
      const frame=document.createElement('iframe');frame.className='attachment-frame';frame.title=name;frame.src=file.href;
      content.appendChild(frame);status.textContent=tr('PDF 预览','PDF preview');return;
    }
    const response=await fetch(file.href,{signal:controller.signal,cache:'no-store'});
    if(!response.ok)throw Error(response.status===403?tr('当前没有访问此文件的权限。','No access to this file.'):response.status===404?tr('文件不存在或已被移除。','File not found or was removed.'):apiError(response.status));
    const max=4*1024*1024;
    if(Number(response.headers.get('Content-Length'))>max)throw Error(tr('文件超过 4 MB，请下载后打开。','File exceeds 4 MB. Download to view.'));
    const blob=await response.blob();if(blob.size>max)throw Error(tr('文件超过 4 MB，请下载后打开。','File exceeds 4 MB. Download to view.'));
    const text=await blob.text();
    if(controller.signal.aborted||attachmentPreviewController!==controller)return;
    if(type==='html'){
      const html=await attachmentHtml(text,file,controller);
      if(controller.signal.aborted||attachmentPreviewController!==controller)return;
      const frame=document.createElement('iframe');frame.className='attachment-frame';frame.title=name;
      frame.setAttribute('sandbox','allow-scripts');frame.setAttribute('referrerpolicy','no-referrer');
      frame.srcdoc=html;
      content.appendChild(frame);status.textContent=tr('HTML 预览','HTML preview');
    }else{
      const pre=document.createElement('pre');pre.className='attachment-text';pre.textContent=text;content.appendChild(pre);status.textContent=tr('文本预览','Text preview');
    }
  }catch(error){if(!controller.signal.aborted&&attachmentPreviewController===controller)status.textContent=tr('无法预览：','Preview unavailable: ')+error.message}
}
feed.addEventListener('click',e=>{
  const a=e.target.closest('.atts a.file, a.inline-file');
  if(!a||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button)return;
  e.preventDefault();openAttachment(a.getAttribute('href'),a.dataset.name||a.textContent);
});
// 附件
let pend=[];
const drafts=new Map(), uploads=new Map(), sendingRooms=new Set();
const draftKey=rid=>'any.draft.'+rid;
let uploadStore;
const activeUploads=new Set(), uploadTransfers=new Map(), uploadRows=new Map();
function draftUploadStore(){
  if(!uploadStore)uploadStore=new Promise((resolve,reject)=>{
    const request=indexedDB.open('any-draft-uploads',1);
    request.onupgradeneeded=()=>request.result.createObjectStore('uploads',{keyPath:'id'}).createIndex('room','rid');
    request.onsuccess=()=>resolve(request.result);
    request.onerror=()=>reject(request.error);
  });
  return uploadStore;
}
async function draftUploadTransaction(mode,operation){
  const db=await draftUploadStore();
  return new Promise((resolve,reject)=>{
    const tx=db.transaction('uploads',mode),request=operation(tx.objectStore('uploads'));
    tx.oncomplete=()=>resolve(request.result);
    tx.onabort=()=>reject(tx.error);
  });
}
async function resumeDraftUploads(rid){
  try{
    const records=await draftUploadTransaction('readonly',s=>s.index('room').getAll(rid));
    await Promise.all(records.map(record=>{
      if(activeUploads.has(record.id)||uploadRows.has(record.id))return;
      const attachments=getDraft(rid).attachments;
      const replace=record.replacePath&&attachments.find(a=>a.path===record.replacePath);
      if(attachments.some(a=>a.uploadId===record.id)||(record.replacePath&&!replace)){
        return draftUploadTransaction('readwrite',s=>s.delete(record.id));
      }
      if(record.failed){
        uploadRows.set(record.id,{record,replace});
        if(rid===RID)drawPend();
        return;
      }
      return upload(record.file,rid,replace,record.edit,record);
    }));
  }catch(e){}
}
function getDraft(rid){
  if(!drafts.has(rid)){
    let saved;
    try{saved=JSON.parse(sessionStorage.getItem(draftKey(rid))||localStorage.getItem(draftKey(rid)))}catch(e){}
    drafts.set(rid,saved&&Array.isArray(saved.attachments)?saved:{text:'',attachments:[],quote:null});
    if(saved)persistDraft(rid,drafts.get(rid));
  }
  return drafts.get(rid);
}
function persistDraft(rid,draft){
  if(!rid)return;
  try{
    if(draft.text||draft.attachments.length||draft.quote)localStorage.setItem(draftKey(rid),JSON.stringify(draft));
    else localStorage.removeItem(draftKey(rid));
    sessionStorage.removeItem(draftKey(rid));
  }catch(e){try{sessionStorage.setItem(draftKey(rid),JSON.stringify(draft))}catch(e){}}
}
function saveDraft(){
  if(!RID||globalThis.roomNavigation?.localReady(RID)===false)return;
  const draft=getDraft(RID);
  Object.assign(draft,{text:ta.value,attachments:pend,quote});persistDraft(RID,draft);
}
function restoreDraft(){
  const draft=RID?getDraft(RID):{text:'',attachments:[],quote:null};
  if(ta.value!==draft.text)ta.value=draft.text;
  pend=draft.attachments;quote=draft.quote;
  renderQuote();resizeComposer();drawPend();
}
const pendEl=document.getElementById('pend'),fileEl=document.getElementById('file');
let filePickerRoom=null;
function drawPend(){
  const rows=[...uploadRows.values()].filter(row=>row.record.rid===RID&&!row.cancelled);
  const uploading=uploads.get(RID)||rows.length;
  pendEl.innerHTML='';pendEl.style.display=(pend.length||uploading)?'flex':'none';
  pend.forEach((a,i)=>{
    const c=document.createElement('div');c.className='chip';
    c.innerHTML=(a.kind==='image'?'<button type="button" class="chip-image" aria-label="'+esc(tr('查看或编辑 ','View or annotate ')+a.name)+'"><img src="'+esc(a.url)+'" alt=""></button><span>'+esc(a.name)+'</span>':'<button class="chip-open" type="button" title="'+esc(tr('预览文件','Preview file'))+'">'+esc(a.name)+'</button>')+'<button class="x" type="button" aria-label="'+esc(tr('移除 ','Remove ')+a.name)+'">&times;</button>';
    const info=document.createElement('small');
    info.textContent=fmtSize(a.size)+' · '+tr('待发送','Ready to send');
    c.insertBefore(info,c.lastChild);
    c.querySelector('.x').onclick=()=>{pend.splice(i,1);saveDraft();drawPend()};
    const fileButton=c.querySelector('.chip-open');if(fileButton)fileButton.onclick=()=>openAttachment(a.url,a.name);
    const im=c.querySelector('.chip-image');
    if(im)im.onclick=()=>{const ims=pend.filter(p=>p.kind==='image').map(p=>({url:p.url,name:p.name,attachment:p}));openViewer(ims,ims.findIndex(p=>p.attachment===a))};
    pendEl.appendChild(c);
  });
  for(const row of rows){
    const {record,replace}=row;
    const c=document.createElement('div');c.className='chip transfer';
    const info=document.createElement('span');
    info.textContent=record.fileName+' · '+fmtSize(record.file.size)+' · '+(record.failed
      ? (record.failed===403?tr('无权上传','Permission denied'):tr('上传失败','Upload failed'))
      : (row.xhr?tr('上传中','Uploading'):tr('已选择','Selected')));
    info.title=info.textContent+' · '+record.file.type;
    c.appendChild(info);
    if(record.failed&&!row.retrying){
      const retry=document.createElement('button');retry.type='button';
      retry.textContent=tr('重试','Retry');
      retry.onclick=()=>{
        if(retry.disabled||record.rid!==RID||globalThis.roomNavigation?.localReady(RID)===false)return;
        retry.disabled=true;row.retrying=true;
        upload(record.file,RID,replace,record.edit,record);
      };
      c.appendChild(retry);
    }else{
      row.progress=document.createElement('progress');
      row.progress.setAttribute('aria-label',record.fileName);
      row.progress.max=record.file.size;row.progress.value=row.loaded||0;
      c.appendChild(row.progress);
    }
    const cancel=document.createElement('button');cancel.type='button';
    cancel.textContent=record.failed?tr('移除','Remove'):tr('取消上传','Cancel upload');
    cancel.onclick=()=>{
      row.cancelled=true;row.xhr?.abort();
      uploadRows.delete(record.id);
      draftUploadTransaction('readwrite',s=>s.delete(record.id)).catch(()=>{});
      drawPend();
    };
    c.appendChild(cancel);pendEl.appendChild(c);
  }
}
async function upload(f,rid=RID,replace=null,edit=null,saved=null){
  if(!rid||!f||globalThis.roomNavigation?.localReady(rid)===false)return false;
  uploads.set(rid,(uploads.get(rid)||0)+1);
  try{
    if(rid===RID)drawPend();
    return await transferUpload(f,rid,replace,edit,saved);
  }finally{
    const count=uploads.get(rid)-1;if(count)uploads.set(rid,count);else uploads.delete(rid);
    if(rid===RID)drawPend();
  }
}
async function uploadFiles(files,rid){
  if(!rid||globalThis.roomNavigation?.localReady(rid)===false)return files.map(()=>false);
  const count=getDraft(rid).attachments.length+(uploads.get(rid)||0)
    +[...uploadRows.values()].filter(row=>row.record.rid===rid && row.record.failed && !row.replace).length;
  if(count+files.length>10){
    const message=tr('每条消息最多 10 个附件。已有 '+count+' 个，本次选择的 '+files.length+' 个未添加。草稿已保留，请分批发送。',
      'Up to 10 files per message. You already have '+count+'. None of the '+files.length+' new files were added. Your draft was kept. Send in batches.');
    if(typeof uiAlert==='function')await uiAlert(message,{title:tr('附件过多','Too Many Attachments')});else alert(message);
    return files.map(()=>false);
  }
  return Promise.all(files.map(f=>upload(f,rid)));
}
async function transferUpload(f,rid,replace,edit,saved){
  const retryRow=saved&&uploadRows.get(saved.id);
  const readFileBytes=async file=>{
    if(typeof file.arrayBuffer==='function')return await file.arrayBuffer();
    if(typeof FileReader==='function'){
      return await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result);
        reader.onerror=()=>reject(reader.error||new Error(tr('读取文件失败','Failed to read file')));
        reader.readAsArrayBuffer(file);
      });
    }
    return null;
  };
  const uploadName=file=>{
    if(file&&file.name)return file.name;
    const mime=(file&&file.type)||'';
    const sub=(mime.split('/')[1]||'bin').split(';')[0].replace('jpeg','jpg').replace(/[^a-z0-9._-]/gi,'')||'bin';
    const t=new Date(),stamp=[t.getHours(),t.getMinutes(),t.getSeconds()].map(n=>String(n).padStart(2,'0')).join('');
    return 'upload_'+stamp+'.'+sub;
  };
  const safeUploadStoreOp=async(mode,op)=>{
    let timer;
    try{
      return await Promise.race([
        draftUploadTransaction(mode,op),
        new Promise(resolve=>{timer=setTimeout(()=>resolve(null),300)}),
      ]);
    }catch(e){return null}
    finally{if(timer)clearTimeout(timer)}
  };
  const name=(saved&&saved.fileName)||uploadName(f);
  if(typeof f.size==='number'&&f.size>25*1024*1024){if(rid===RID){if(typeof uiAlert==='function')await uiAlert(tr('附件必须大于 0 字节且不超过 25 MB：','Attachment must be non-empty and under 25 MB: ')+name,{title:tr('附件超出限制','File Too Large')});else alert(tr('附件必须大于 0 字节且不超过 25 MB：','Attachment must be non-empty and under 25 MB: ')+name);}return false}
  let bytes=null;
  try{bytes=await readFileBytes(f)}catch(e){if(rid===RID){if(typeof uiAlert==='function')await uiAlert(tr('无法读取文件：','Unable to read file: ')+name+'\n'+((e&&e.message)||e),{title:tr('无法读取文件','File Read Error')});else alert(tr('无法读取文件：','Unable to read file: ')+name+'\n'+((e&&e.message)||e));}return false}
  const byteSize=bytes?bytes.byteLength:(typeof f.size==='number'?f.size:0);
  if(!byteSize||byteSize>25*1024*1024){if(rid===RID){if(typeof uiAlert==='function')await uiAlert(tr('附件必须大于 0 字节且不超过 25 MB：','Attachment must be non-empty and under 25 MB: ')+name,{title:tr('附件超出限制','File Too Large')});else alert(tr('附件必须大于 0 字节且不超过 25 MB：','Attachment must be non-empty and under 25 MB: ')+name);}return false}
  const storedFile=(bytes&&typeof Blob==='function')?new Blob([bytes],{type:(f&&f.type)||'application/octet-stream'}):f;
  const uid=(typeof crypto!=='undefined'&&crypto.getRandomValues)?crypto.getRandomValues(new Uint32Array(4)).join('-'):(Date.now()+'-'+Math.random().toString(16).slice(2));
  const record=saved||{id:uid,rid,file:storedFile,fileName:name,replacePath:replace?.path,edit};
  if(retryRow?.cancelled)return false;
  const row={record,replace};
  delete record.failed;
  uploadRows.set(record.id,row);
  const previous=uploadTransfers.get(rid);
  let release;
  const transfer=new Promise(resolve=>{release=resolve});
  uploadTransfers.set(rid,transfer);
  activeUploads.add(record.id);
  try{
    if(rid===RID)drawPend();
    if(!saved)await safeUploadStoreOp('readwrite',s=>s.put(record));
    await previous;
    if(row.cancelled)return false;
    const headers={'Content-Type':(f&&f.type)||'application/octet-stream'};
    const url='/api/r/'+encodeURIComponent(rid)+'/upload?name='+encodeURIComponent(name);
    // The owner page restricts HTTP connections to this origin. Never take a URL from a draft.
    const r=typeof XMLHttpRequest==='undefined'
      ?await fetch(url,{method:'POST',headers,body:bytes||f})
      :await new Promise((resolve,reject)=>{
        const x=row.xhr=new XMLHttpRequest();
        x.open('POST',url);
        x.timeout=120000;
        x.setRequestHeader('Content-Type',headers['Content-Type']);
        const token=document.querySelector('meta[name=rt-token]')?.content;
        if(token)x.setRequestHeader('X-RT-Token',token);
        x.upload.onprogress=e=>{row.loaded=e.loaded;if(row.progress)row.progress.value=e.loaded};
        x.onload=()=>resolve({ok:x.status===200,status:x.status,text:async()=>x.responseText});
        x.onabort=x.onerror=x.ontimeout=()=>reject(new Error('transfer'));
        if(rid===RID)drawPend();
        x.send(bytes||f);
      });
    if(row.cancelled)return false;
    row.status=r.status;
    let j={};
    if(typeof r.text==='function'){
      const raw=await r.text();
      try{j=raw?JSON.parse(raw):{}}catch(err){if(!r.ok)throw new Error('HTTP '+r.status);throw new Error(tr('服务器返回格式异常','Unexpected server response'))}
    }else{
      j=await r.json();
    }
    if(!r.ok||!j.path)throw new Error("transfer");
    const draft=getDraft(rid),attachments=draft.attachments;
    const at=attachments.indexOf(replace);
    if(edit)j.edit=edit;
    j.uploadId=record.id;
    if(globalThis.roomNavigation)j.roomId=rid;
    if(!replace)attachments.push(j);else if(at>=0)attachments.splice(at,1,j);
    persistDraft(rid,draft);
    await safeUploadStoreOp('readwrite',s=>s.delete(record.id));
    return !replace||at>=0;
  }catch(e){
    if(!row.cancelled){
      record.failed=row.status||true;
      await safeUploadStoreOp('readwrite',s=>s.put(record));
      if(typeof XMLHttpRequest==='undefined'&&rid===RID)alert(tr('上传失败','Upload failed')+(row.status?' HTTP '+row.status:''));
    }
    return false;
  }finally{
    if(!record.failed)uploadRows.delete(record.id);
    release();if(uploadTransfers.get(rid)===transfer)uploadTransfers.delete(rid);
    activeUploads.delete(record.id);
  }
}
document.getElementById('clip').onclick=()=>{
  if(!RID||globalThis.roomNavigation?.localReady(RID)===false)return;
  filePickerRoom={id:RID,view:globalThis.roomNavigation?.current};fileEl.click();
};
// 粘贴：剪贴板里有图片 / 文件就当附件传；同时有文字时文字照常粘
ta.addEventListener('paste',e=>{
  const cd=e.clipboardData;if(!cd)return;
  const fs=[...cd.items].filter(i=>i.kind==='file').map(i=>i.getAsFile()).filter(Boolean);
  if(!fs.length)return;
  if(!cd.getData('text/plain'))e.preventDefault();
  const t=new Date(),stamp=[t.getHours(),t.getMinutes(),t.getSeconds()].map(n=>String(n).padStart(2,'0')).join('');
  const rid=RID;
  uploadFiles(fs.map((file,i)=>{let f=file;
    if(!f.name||/^image\.\w+$/i.test(f.name)){const ext=(f.type.split('/')[1]||'png').replace('jpeg','jpg');f=new File([f],tr('粘贴_','paste_')+stamp+(fs.length>1?'_'+(i+1):'')+'.'+ext,{type:f.type})}
    return f}),rid);
});
// 拖文件到页面上也行
let dragN=0;
document.addEventListener('dragenter',e=>{if([...(e.dataTransfer||{}).types||[]].includes('Files')){dragN++;document.body.classList.add('drag')}});
document.addEventListener('dragleave',()=>{if(dragN&&!--dragN)document.body.classList.remove('drag')});
document.addEventListener('dragover',e=>{if([...(e.dataTransfer||{}).types||[]].includes('Files'))e.preventDefault()});
document.addEventListener('drop',async e=>{
  if(!e.dataTransfer||!e.dataTransfer.files.length)return;
  e.preventDefault();dragN=0;document.body.classList.remove('drag');
  const files=[...e.dataTransfer.files];
  const rid=RID;
  if(!rid){
    if(typeof dispatchEvent==='function'&&typeof CustomEvent==='function'){
      dispatchEvent(new CustomEvent('any:upload-result',{detail:{total:files.length,succeeded:0,failed:0,noRoom:true}}));
    }
    return;
  }
  const results=await uploadFiles(files,rid);
  const succeeded=results.filter(Boolean).length;
  const failed=results.length-succeeded;
  if(typeof dispatchEvent==='function'&&typeof CustomEvent==='function'){
    dispatchEvent(new CustomEvent('any:upload-result',{detail:{total:results.length,succeeded,failed,noRoom:false}}));
  }
});
// 引用回复
let quote=null;
const quoteEl=document.getElementById('quote');
function renderQuote(){
  quoteEl.classList.toggle('on',!!quote);
  refreshRouting();
  if(quote)quoteEl.querySelector('.qtx').textContent=quote.label||(tr('回复 ','Replying to ')+(quote.speaker==='你'?tr('你','You'):quote.speaker));
}
function setQuote(m,part){
  if(!m){quote=null;renderQuote();saveDraft();return}
  if(m.recalled)return;
  part=(part||'').replace(/\s+/g,' ').trim();
  const t=(m.text||'').replace(/\*\*|__|~~|`+/g,'').replace(/^\s*(#+|[-*>])\s+/gm,'').replace(/\s+/g,' ').trim()||((m.attachments||[]).length?tr('（附件）','(Attachment)'):'');
  const sp=m.speaker==='你'?tr('你','You'):m.speaker;
  quote={id:m.id,speaker:m.speaker,part,label:part?tr('回复 '+sp+' 这段：“'+part+'”','Quoting '+sp+': "'+part+'"'):tr('回复 '+sp+'：'+t,'Replying to '+sp+': '+t)};
  renderQuote();saveDraft();ta.focus();
}
document.getElementById('quoteX').onclick=()=>setQuote(null);
// 选中的文字落在哪条消息里
function selIn(){
  const sel=getSelection();if(!sel||sel.isCollapsed||!sel.rangeCount)return null;
  const text=sel.toString().trim();if(!text)return null;
  const a=sel.getRangeAt(0).commonAncestorContainer;
  const el=(a.nodeType===1?a:a.parentElement).closest('.msg[data-id]');
  if(!el)return null;
  return {id:+el.dataset.id,text};
}
const cmenu=document.getElementById('cmenu');
cmenu.setAttribute('role','menu');cmenu.setAttribute('aria-label',tr('消息操作','Message actions'));
const selectionTools=document.createElement('div');
selectionTools.id='selectionTools';selectionTools.hidden=true;
selectionTools.setAttribute('role','group');
function syncSelectionToolsI18n(){
  cmenu.setAttribute('aria-label',tr('消息操作','Message actions'));
  selectionTools.setAttribute('aria-label',tr('选中文字操作','Selected text actions'));
  selectionTools.innerHTML='<button type="button" data-selection="copy">'+tr('复制选中','Copy Selection')+'</button><button type="button" data-selection="quote">'+tr('引用选中','Quote Selection')+'</button>';
}
syncSelectionToolsI18n();
if(typeof window!=='undefined'&&typeof window.addEventListener==='function'){
  window.addEventListener('any:lang-changed',()=>{
    syncSelectionToolsI18n();refreshRouting();syncScrollBottomPill(0);
    feed.querySelectorAll('.msg.me .who .nm').forEach(el=>{el.textContent=tr('你','You')});
    feed.querySelectorAll('.msg .message-actions .mc').forEach(el=>{el.textContent=el.title=tr('复制','Copy')});
    feed.querySelectorAll('.msg .message-actions .rp').forEach(el=>{el.textContent=el.title=tr('引用','Quote')});
    feed.querySelectorAll('.msg .message-actions .recall').forEach(el=>{el.textContent=tr('撤回','Recall')});
    feed.querySelectorAll('.msg .message-actions .share-result').forEach(el=>{el.textContent=tr('确认分享','Share')});
    feed.querySelectorAll('.msg.touser .who .tag:not(.debate-summary)').forEach(el=>{if(el.textContent==='→ 用户'||el.textContent==='→ You')el.textContent=tr('→ 用户','→ You')});
    feed.querySelectorAll('.msg .agent-progress.is-done').forEach(card=>{
      const lbl=card.querySelector('.progress-label');
      if(!lbl)return;
      const dur=Number(card.dataset.duration||0);
      lbl.textContent=dur&&typeof fmtElapsed==='function'?tr('已工作 ','Worked ')+fmtElapsed(dur):tr('过程','Steps');
    });
    feed.querySelectorAll('.sys[data-text-zh]').forEach(node=>{
      const m=msgById[+node.dataset.id];
      const body=node.querySelector('.body');
      if(body){
        const enText=m&&m.text_en?m.text_en:localizeSystemMessageText(node.dataset.textZh);
        body.textContent=tr(node.dataset.textZh,enText);
        if(m&&!m.recalled)attachSystemNoteActions(m,node);
      }
    });
  });
}
document.body.appendChild(selectionTools);
const copyNotice=document.createElement('div');copyNotice.id='copyNotice';copyNotice.setAttribute('role','status');document.body.appendChild(copyNotice);
let copyNoticeTimer;
async function copyMessageText(text){
  const ok=await copyText(text);
  copyNotice.textContent=ok?tr('已复制','Copied'):tr('复制失败，请选中文字后按 Ctrl/Cmd+C','Copy failed — select text and press Ctrl/Cmd+C');
  copyNotice.classList.add('on');clearTimeout(copyNoticeTimer);
  copyNoticeTimer=setTimeout(()=>copyNotice.classList.remove('on'),2500);
}
function placeMessageTools(element,x,y){
  const w=element.offsetWidth,h=element.offsetHeight;
  element.style.left=Math.max(8,Math.min(x,innerWidth-w-8))+'px';
  element.style.top=Math.max(8,Math.min(y,innerHeight-h-8))+'px';
}
function hideMenu(){cmenu.classList.remove('on')}
function updateSelectionTools(){
  const selected=selIn();
  if(!selected||!msgById[selected.id]||msgById[selected.id].recalled||cmenu.classList.contains('on')){selectionTools.hidden=true;return}
  const rect=getSelection().getRangeAt(0).getBoundingClientRect(),bounds=feed.getBoundingClientRect();
  if(rect.bottom<bounds.top||rect.top>bounds.bottom){selectionTools.hidden=true;return}
  selectionTools.hidden=false;
  placeMessageTools(selectionTools,rect.left,Math.max(bounds.top+8,rect.top-selectionTools.offsetHeight-8));
}
document.addEventListener('selectionchange',updateSelectionTools);
selectionTools.onmousedown=e=>e.preventDefault();
selectionTools.onclick=e=>{
  const button=e.target.closest('[data-selection]'),selected=selIn();if(!button||!selected)return;
  if(button.dataset.selection==='copy')copyMessageText(selected.text);
  else {setQuote(msgById[selected.id],selected.text);getSelection().removeAllRanges();selectionTools.hidden=true;}
};
feed.addEventListener('contextmenu',e=>{
  const el=e.target.closest('.msg[data-id]');if(!el)return;
  const m=msgById[+el.dataset.id];if(!m)return;
  if(m.recalled)return;
  const x=selIn(),part=x&&x.id===m.id?x.text:'';
  const codePre=e.target.closest('pre');
  const codeText=codePre?(codePre.querySelector('code')?.textContent??[...codePre.childNodes].filter(n=>!n.classList?.contains('any-code-copy-btn')).map(n=>n.textContent).join('')):'';
  e.preventDefault();selectionTools.hidden=true;
  const items=[];
  if(part){items.push([tr('复制选中文字','Copy Selection'),()=>copyMessageText(part)]);items.push([tr('引用选中片段','Quote Selection'),()=>setQuote(m,part)])}
  if(codeText)items.push([tr('复制代码块','Copy Code Block'),()=>copyMessageText(codeText)]);
  items.push([tr('复制整条消息','Copy Message'),()=>copyMessageText(m.text||'')]);
  if(m.speaker==='你'||isAgent(m.speaker))items.push([tr('引用整条消息','Quote Message'),()=>setQuote(m)]);
  if(canShareRoomResult(m))items.push([tr('确认分享给外部成员','Share with External Members'),()=>openRoomResultShare(m)]);
  if(m.speaker==='你'){items.push(['---']);items.push([tr('撤回消息','Recall Message'),()=>recallMessage(m.id),'danger'])}
  cmenu.setAttribute?.('aria-label',tr('消息操作','Message actions'));
  cmenu.innerHTML='';
  items.forEach(([t,f,cls])=>{
    if(t==='---'){const sep=document.createElement('div');sep.className='cm-sep';cmenu.appendChild(sep);return}
    const b=document.createElement('button');b.type='button';b.setAttribute('role','menuitem');
    if(cls)b.className=cls;
    b.textContent=t;b.onclick=()=>{hideMenu();f()};cmenu.appendChild(b);
  });
  cmenu.classList.add('on');placeMessageTools(cmenu,e.clientX,e.clientY);
  if(e.button===0)cmenu.querySelector('button')?.focus();
});
cmenu.onmousedown=e=>e.preventDefault();
document.addEventListener('mousedown',e=>{if(!cmenu.contains(e.target))hideMenu()});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){hideMenu();selectionTools.hidden=true;return}
  if(cmenu.classList.contains('on')&&(e.key==='ArrowDown'||e.key==='ArrowUp')){
    const buttons=[...cmenu.querySelectorAll('button:not(:disabled)')];
    if(!buttons.length)return;
    e.preventDefault();
    const cur=buttons.indexOf(document.activeElement);
    const next=cur===-1?(e.key==='ArrowDown'?0:buttons.length-1):(cur+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length;
    buttons[next].focus();
  }
});
feed.addEventListener('scroll',()=>{hideMenu();updateSelectionTools()});
addEventListener('resize',()=>{hideMenu();updateSelectionTools()});
fileEl.onchange=()=>{const fs=[...fileEl.files],picker=filePickerRoom;filePickerRoom=null;fileEl.value='';if(!picker||picker.view===globalThis.roomNavigation?.current)uploadFiles(fs,picker?.id||RID)};
let routeTimer,routeKey='',routePlan=null;
function routingApprovals(){
  return Object.values(S.ais||{}).map(a=>a.approval?.id).filter(Boolean);
}
function routingKey(){
  if(!RID||!S||(S.meeting&&S.meeting!==RID))return null;
  return JSON.stringify([RID,ta.value.trim(),quote?.id,getDraft(RID).targets,S.reply_policy,S.semantic_routing?.revision,S.preview_rev,S.task_branches,S.mode,S.task_waits,routingApprovals(),S.debate?.status,S.participants,S.execution&&Object.values(S.execution).map(e=>[e.endpoint,e.version,e.online])]);
}
// Send only known mentions and exact, allowlisted replies. Keep unfinished prose on this device.
function previewMentions(){
  const known=new Set([...(S.agents||[]).map(a=>a.id),...(S.participants||[]),'用户','user']);
  const text=ta.value.replace(/^[ \t]*(```|~~~)[^\n]*\n[\s\S]*?^[ \t]*\1[ \t]*$/gm,' ').replace(/(`+)([^\n]*?)\1/g,' ');
  const tokens=text.match(/(?<![A-Za-z0-9._%+-])@(?:用户|[A-Za-z0-9_]+(?:[-.][A-Za-z0-9_]+)*)(?![A-Za-z0-9_]|[-/.][A-Za-z0-9_])/gi)||[];
  const mentions=tokens.filter(t=>known.has(t.slice(1).toLowerCase())).join(' ');
  const short=ta.value.trim().match(/^(?:(@[^\s]+)\s+)?(可以|好的|同意|确认|继续|测试通过了?|测试失败了?)[。！!]*$/);
  if(short&&(S.task_waits?.length||routingApprovals().length)&&(short[1]||'')===mentions)return (mentions+' '+short[2]).trim();
  const rawTrim=ta.value.trim();
  if(mentions&&!S.debate?.status?.match?.(/^(running|summarizing)$/)&&!/(?:什么是|什么叫|怎么用|如何用|怎么开启|介绍一下|解释一下|上次|之前|刚才那场)\s*论道/i.test(rawTrim)&&(/(?:发起|开启|开始|进行|组织|主持|安排|准备|来一场|来场|搞一场|开一场|开展|就|针对|围绕)[^\n]{0,80}(?:论道|辩论)|(?:论道|辩论)(?:一下|吧|议题|开始|启动)|(?:\bstart\b|\brun\b|\borganize\b|\bopen\b)\s+(?:a\s+)?debate\b/i.test(rawTrim))){
    return (mentions+' 发起论道').trim();
  }
  return mentions;
}
async function getPlan(key){
  const view=globalThis.roomNavigation?.current;
  if(!key||key!==routingKey())return null;
  const [ok,p]=await post(api('dispatch/preview'),{text:previewMentions(),reply_to:quote?.id,targets:getDraft(RID).targets});
  if(!RID||key!==routingKey()||view!==globalThis.roomNavigation?.current)return null;
  if(!ok)throw new Error(p.error||tr('暂时无法预览','Preview unavailable'));
  routeKey=key;routePlan=p;
  if(typeof drawDebateTriggerHint==='function')drawDebateTriggerHint(p);
  if(p.refresh_after_ms)setTimeout(()=>{
    if(routePlan===p&&RID&&key===routingKey()){routePlan=null;refreshRouting()}
  },p.refresh_after_ms);
  return p;
}
function refreshRouting(){
  const button=document.getElementById('replyTargets'),requests=document.getElementById('relayRequests');
  if(!button||!requests||typeof S==='undefined')return;
  button.hidden=!RID||!S?.reply_policy||S.meeting!==RID;
  const shortcut=document.getElementById('sideReply');
  if(shortcut)shortcut.disabled=button.hidden;
  requests.hidden=true;
  if(button.hidden){clearTimeout(routeTimer);routeKey="";routePlan=null;return}
  requests.replaceChildren();
  const rid=RID,targets=getDraft(rid).targets;
  const hasAI=S.participants?.some(a=>S.members?.[a]?.transport!=='human');
  button.textContent=hasAI===false?tr('仅记录 · 暂无 AI 回复','Log Only · No AI'):targets===undefined?tr('回复设置','Reply Settings'):targets.length?tr('本条已指定回复','Custom Recipients'):tr('本条仅记录','Log Only');
  button.onclick=editRouting;
  for(const req of S.takeovers||[]){
    const b=document.createElement('button');
    b.type='button';b.className='composer-chip';
    b.textContent=req.lead+tr(' 未完成 #',' did not finish #')+req.source+tr(' · 让本机 ',' · Let local ')+req.target+tr(' 接替',' take over');
    b.onclick=async()=>{
      if(rid!==RID)return;
      b.disabled=true;
      const [ok,j]=await post(api('dispatch/takeover'),req);
      if(!ok)await uiAlert(j.error||tr('接替失败','Takeover failed'));
      poll();
    };
    requests.append(b);
  }
  for(const req of S.relay_requests||[]){
    const b=document.createElement('button');
    b.type='button';b.className='composer-chip';
    b.textContent=req.caller+tr(' 邀请 ',' invites ')+req.target+tr(' · 允许本次接力',' · Allow Relay');
    b.onclick=async()=>{
      if(rid!==RID)return;
      b.disabled=true;
      const [ok,j]=await post(api('dispatch/approve'),req);
      if(!ok)await uiAlert(j.error||tr('接力失败','Relay failed'));
      poll();
    };
    requests.append(b);
  }
  requests.hidden=!requests.childElementCount;
  syncInlineSystemActions();
  const key=routingKey();
  if(key===routeKey&&routePlan)return;
  clearTimeout(routeTimer);
  routeTimer=setTimeout(()=>{if(RID&&key===routingKey())getPlan(key).catch(()=>{})},180);
}
function semanticSettings(profile,ids,label){
  if(!profile)return '';
  const stats=profile.stats;
  const topicEn={ui:'UI & Interaction',backend:'Backend & Data',test:'Testing & QA',release:'Build & Release',docs:'Docs & Copy',design:'Visual Design'};
  const topicLabel=(topic,name)=>tr(name,topicEn[topic]||name);
  return '<details><summary>'+tr('本地话题选人','Local Topic Routing')+'</summary>'+
    '<p class="hint">'+tr('仅在自由群聊讨论时按话题本地推荐，不调用外部模型。','Local topic suggestions for Discuss mode in Free Chat.')+'</p>'+
    '<label>'+tr('选人方式','Routing Mode')+'<select name="semanticMode">'+[['off',tr('关闭','Off')],['shadow',tr('仅对比已发送的消息','Shadow (compare sent messages only)')],['suggest',tr('发送前可查看建议','Suggest before sending')]].map(([value,name])=>
      '<option value="'+value+'" '+(profile.mode===value?'selected':'')+'>'+name+'</option>').join('')+'</select></label>'+
    Object.entries(profile.topics).map(([topic,name])=>'<label>'+esc(topicLabel(topic,name))+'<select name="topic-'+esc(topic)+'"><option value="">'+tr('不指定','Unassigned')+'</option>'+
      ids.map(a=>'<option value="'+esc(a)+'" '+(profile.owners[topic]===a?'selected':'')+'>'+label(a)+'</option>').join('')+'</select></label>').join('')+
    '<p class="hint">'+tr('已对比 ','Evaluated: ')+stats.evaluated+tr(' 条，有建议 ',' · Suggested: ')+stats.suggested+tr(' 条，与手选一致 ',' · Matched manual: ')+stats.agreed+'/'+stats.manual+tr(' 条。','.')+'</p>'+
    '<button type="button" id="saveSemantic">'+tr('保存话题分工','Save Topic Owners')+'</button></details>';
}
async function suggestRecipients(form,key){
  const button=form.querySelector('#suggestRecipients'),note=form.querySelector('#semanticNote');
  if(!button||key!==routingKey()||pend.length||quote||getDraft(RID).targets!==undefined)return;
  const boxes=Array.from(form.querySelectorAll('input[name=target]'));
  const changed=()=>boxes.some(b=>b.checked!==b.defaultChecked);
  if(changed()){note.textContent=tr('已手动勾选，保留你的选择。','Manual selection detected — keeping your choices.');return}
  button.disabled=true;
  try{
    const [ok,p]=await post(api('dispatch/preview'),{text:ta.value.trim(),suggest:true});
    if(!form.isConnected)return;
    if(changed()){note.textContent=tr('已手动勾选，保留你的选择。','Manual selection detected — keeping your choices.');return}
    if(key!==routingKey()||pend.length||quote||getDraft(RID).targets!==undefined||
       ok&&(p.preview_rev!==S.preview_rev||p.branch_rev!==(S.task_branches?.revision||0)||
           p.suggestion&&p.suggestion.revision!==S.semantic_routing.revision)){
      note.textContent=tr('草稿或房间已变化，请重新打开接收者设置。','Draft or session changed — reopen Reply Settings.');return;
    }
    if(!ok)throw new Error(p.error||tr('暂时无法提供建议','Unable to suggest recipients right now'));
    const s=p.suggestion;
    if(!s?.target||!p.targets.includes(s.target)){
      note.textContent=tr('没有明确人选，保留原选择。','No clear match — keeping current selection.');return;
    }
    if(!boxes.some(b=>b.value===s.target))return;
    for(const b of boxes)b.checked=b.value===s.target;
    note.textContent=s.topic+tr(' · 建议只叫 ',' · Suggested: ')+s.target;
  }catch(e){note.textContent=e.message}
  finally{button.disabled=false}
}
async function editRouting(){
  const rid=RID,key=routingKey();
  let p;
  try{p=key===routeKey?routePlan:await getPlan(key)}catch(e){await uiAlert(e.message);return}
  if(!p||rid!==RID)return;
  const ids=S.participants.filter(a=>S.members?.[a]?.transport!=='human');
  if(!ids.length){
    showModal('<form id="routingForm"><h3>'+tr('当前会话没有 AI','No AI in This Session')+'</h3><p class="hint">'+tr('暂无 AI 成员，消息仍会保存。','No AI members yet; messages are still saved.')+'</p><div class="btns"><button type="button" id="closeRouting">'+tr('返回','Back')+'</button><button type="button" id="manageReplyMembers" class="pri">'+tr('成员与权限','Members & Permissions')+'</button></div></form>');
    document.getElementById('closeRouting').onclick=hideModal;
    document.getElementById('manageReplyMembers').onclick=()=>{
      hideModal();if(RID===rid)document.getElementById('bAgents').click();
    };
    return;
  }
  const label=a=>{
    const name=(typeof agentMeta==='function'&&agentMeta(a)?.label)||a;
    return esc(name)+(S.execution?.[a]?.endpoint==='member'?tr(' · 外部成员',' · External'):'');
  };
  const profile=S.semantic_routing;
  const suggest=profile?.mode==='suggest'&&p.policy.mode==='free'&&S.mode==='discuss'&&
    !quote&&!pend.length&&getDraft(RID).targets===undefined&&ta.value.trim()&&p.targets.length>1;
  showModal('<form id="routingForm"><div class="connection-heading"><h3>'+tr('本条消息由谁回复','Who Replies to This Message')+(typeof helpTip==='function'?helpTip('reply-routing'):'')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'+
    '<p class="hint">'+tr('仅覆盖本条消息；全不选则仅记录。','Overrides this message only; uncheck all to log only.')+'</p>'+
    (p.wait_hint?'<p class="hint">'+esc(p.wait_hint)+'</p>':p.backup?'<p class="hint">'+tr('主答离线，已预选替补 ','Lead offline; preselected backup ')+label(p.backup)+'</p>':'')+
    '<div class="perm-grid">'+ids.map(a=>
    '<label class="contact-pick"><input type="checkbox" name="target" value="'+esc(a)+'" '+(p.targets.includes(a)?'checked':'')+'>'+label(a)+'</label>').join('')+
    '</div>'+
    (suggest?'<button type="button" id="suggestRecipients">'+tr('按话题建议人选','Suggest by Topic')+'</button><p class="hint" id="semanticNote" role="status"></p>':'')+
    '<div class="btns"><button type="button" id="openReplyPolicy">'+tr('会话默认规则','Session Defaults')+'</button><button type="button" id="resetRouting">'+tr('按会话规则选人','Use Session Rule')+'</button><button class="pri">'+tr('应用本次选择','Apply for This Message')+'</button></div></form>');
  const form=document.getElementById('routingForm');
  if(suggest)document.getElementById('suggestRecipients').onclick=()=>suggestRecipients(form,key);
  const apply=targets=>{
    if(rid!==RID)return;
    getDraft(rid).targets=targets;saveDraft();hideModal();refreshRouting();
  };
  form.onsubmit=e=>{
    e.preventDefault();
    if(key!==routingKey()){hideModal();refreshRouting();uiAlert(tr('草稿或房间已变化，请重新确认回复成员。','Draft or session changed — please reconfirm recipients.'));return}
    apply(new FormData(form).getAll('target'));
  };
  document.getElementById('resetRouting').onclick=()=>apply(undefined);
  document.getElementById('openReplyPolicy').onclick=()=>{if(rid===RID)editReplyPolicy(rid)};
}
function editReplyPolicy(rid){
  const policy=S.reply_policy,profile=S.semantic_routing;
  const ids=S.participants.filter(a=>S.members?.[a]?.transport!=='human'&&S.execution?.[a]?.endpoint!=='member');
  const label=a=>esc((typeof agentMeta==='function'&&agentMeta(a)?.label)||a);
  const backups=ids.filter(a=>S.execution?.[a]?.endpoint==='cli');
  showModal('<form id="replyPolicyForm"><div class="connection-heading"><h3>'+tr('会话默认回复规则','Session Default Reply Policy')+(typeof helpTip==='function'?helpTip('reply-routing'):'')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'+
    '<p class="hint">'+tr('未 @ 点名时的默认路由。','Default routing when no one is @mentioned.')+'</p>'+
    '<label>'+tr('默认回复方式','Default Mode')+'<select name="mode"><option value="free">'+tr('自由群聊','Free Chat')+'</option><option value="lead">'+tr('主答协作','Lead Mode')+'</option><option value="named">'+tr('严格点名','Mention Only')+'</option></select></label>'+
    '<label>'+tr('主答','Lead AI')+'<select name="lead">'+ids.filter(a=>S.execution?.[a]?.endpoint!=='member').map(a=>'<option value="'+esc(a)+'">'+label(a)+'</option>').join('')+'</select></label>'+
    '<label>'+tr('自动接力上限（0 为关闭）','Max Auto-Relays (0 = off)')+'<input type="number" name="limit" required min="0" max="12" value="'+Number(policy.limit)+'"></label>'+
    '<details class="connection-advanced"><summary>'+tr('高级：替补、话题分工与任务分支','Advanced: Backups, Topic Routing & Branches')+'</summary>'+
    '<details><summary>'+tr('讨论时允许本机替补','Allow Local Backups in Discuss Mode')+'</summary><p class="hint">'+tr('仅主答离线时按序启用。','Used in order when Lead AI is offline.')+'</p>'+
    [0,1,2].map(i=>'<label>'+tr('替补 ','Backup ')+(i+1)+'<select name="backup"><option value="">'+tr('无','None')+'</option>'+backups.map(a=>'<option value="'+esc(a)+'" '+(policy.backups?.[i]===a?'selected':'')+'>'+label(a)+'</option>').join('')+'</select></label>').join('')+'</details>'+
    semanticSettings(profile,ids,label)+
    (S.task_branches?'<div style="margin-top:10px"><button type="button" id="manageTasks">'+tr('任务分支与复核','Task Branches & Checks')+'</button></div>':'')+
    '</details>'+
    '<div class="btns"><button type="button" id="backToReplyTargets">'+tr('返回本条设置','Back to Message Settings')+'</button><button class="pri">'+tr('保存默认规则','Save Default Policy')+'</button></div></form>');
  const form=document.getElementById('replyPolicyForm');
  if(profile)document.getElementById('saveSemantic').onclick=async()=>{
    if(rid!==RID)return;
    const mode=form.elements.semanticMode.value,owners={};
    for(const topic of Object.keys(profile.topics)){
      const ai=form.elements['topic-'+topic].value;
      if(ai&&mode!=='off')owners[topic]=ai;
    }
    const [ok,j]=await post(api('dispatch/semantic'),{mode,owners,revision:profile.revision});
    if(!ok){await uiAlert(j.error);return}
    if(rid===RID){S.semantic_routing=j;hideModal();refreshRouting();poll()}
  };
  form.elements.mode.value=policy.mode;
  if(S.task_branches)document.getElementById('manageTasks').onclick=()=>{if(rid===RID)editTasks(rid)};
  if(policy.lead)form.elements.lead.value=policy.lead;
  document.getElementById('backToReplyTargets').onclick=()=>{if(rid===RID)editRouting()};
  form.onsubmit=async e=>{
    e.preventDefault();
    if(rid!==RID)return;
    const mode=form.elements.mode.value;
    const backups=mode==='lead'?new FormData(form).getAll('backup').filter(Boolean):[];
    const [ok,j]=await post(api('dispatch/settings'),{mode,lead:form.elements.lead.value,backups,limit:Number(form.elements.limit.value)});
    if(!ok){await uiAlert(j.error);return}
    if(rid===RID){S.reply_policy=j;hideModal();refreshRouting();poll()}
  };
}
function editTasks(rid){
  const {active,revision,items}=S.task_branches;
  const mainLabel=tr('主线','Main');
  const choices=[{id:'',name:mainLabel},...items];
  const title=choices.find(b=>b.id===active)?.name||mainLabel;
  showModal('<form id="taskForm"><div class="connection-heading"><h3>'+tr('当前任务 · ','Current Task · ')+esc(title)+(typeof helpTip==='function'?helpTip('task-branch'):'')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭','Close'))+'">×</button></div>'+
    '<p class="hint">'+tr('分支仅对本机成员隔离，聊天与看板共享。','Isolated branch for local members; chat & board shared.')+'</p>'+
    (items.length?'<label>'+tr('切换到','Switch To')+'<select name="target">'+choices.filter(b=>b.id!==active).map(b=>'<option value="'+esc(b.id)+'">'+esc(b.name)+'</option>').join('')+'</select></label><button type="button" data-task="switch">'+tr('切换任务','Switch Task')+'</button>':'')+
    '<label>'+tr('新任务名称','New Task Name')+'<input name="taskName" maxlength="60"></label><button type="button" data-task="create">'+tr('创建并切换','Create & Switch')+'</button>'+
    (active?'<label>'+tr('向主线公开的结论','Conclusion to Post to Main')+'<textarea name="conclusion" maxlength="2000"></textarea></label><button type="button" data-task="merge">'+tr('合并并关闭分支','Merge & Close Branch')+'</button>':'')+
    '<h3>'+tr('本机增量复核','Local Incremental Verification')+'</h3><p class="hint">'+tr('比对声明文件与环境，不执行命令。','Compares declared files & environment without running commands.')+'</p>'+
    '<label>'+tr('复核项名称','Check Name')+'<input name="checkName" maxlength="80"></label><label>'+tr('测试命令、工具版本和构建参数','Test command, tool versions & build flags')+'<input name="environment" maxlength="2048"></label>'+
    '<label>'+tr('相关文件','Related files')+'<textarea name="files" placeholder="'+esc(tr('每行一个相对路径','One relative path per line'))+'"></textarea></label>'+
    '<div class="btns"><button type="button" data-check="list">'+tr('查看基准','View Baselines')+'</button><button type="button" data-check="record">'+tr('确认通过并登记','Record Pass')+'</button><button type="button" data-check="compare">'+tr('比对当前条件','Compare Now')+'</button></div>'+
    '<pre role="status"></pre><div class="btns"><button type="button" data-modal-close>'+tr('关闭','Close')+'</button></div></form>');
  const form=document.getElementById('taskForm'),result=form.querySelector('pre');
  form.onsubmit=e=>e.preventDefault();
  form.onclick=async e=>{
    const b=e.target.closest('button'),op=b?.dataset.task||b?.dataset.check;
    if(!op||rid!==RID)return;
    const fields=Object.fromEntries(new FormData(form));
    const branch=!!b.dataset.task;
    const body=branch?{op,active,revision,target:fields.target,name:fields.taskName,conclusion:fields.conclusion}:
      {op,branch_id:active,name:fields.checkName.trim(),environment:fields.environment,confirmed:op==='record',files:fields.files.split(/\r?\n/).map(f=>f.trim()).filter(Boolean)};
    b.disabled=true;
    try{
      const [ok,j]=await post(api(branch?'dispatch/branch':'dispatch/check'),body);
      if(rid!==RID||!form.isConnected)return;
      if(!ok){result.textContent=j.error||tr('操作失败','Action failed');return}
      if(branch){
        S.task_branches=j;delete getDraft(rid).targets;saveDraft();hideModal();refreshRouting();poll();
      }else result.textContent=j.message||j.items.map(x=>x.name+(x.status==='recheck'?tr(' · 待复核\n',' · Needs recheck\n'):tr(' · 曾验证通过\n',' · Verified\n'))+x.files.join('\n')).join('\n\n')||tr('当前任务尚无基准','No verification baselines recorded yet');
    }catch(err){result.textContent=err.message}finally{b.disabled=false}
  };
}
ta.addEventListener('input',refreshRouting);
async function send(){
  const rid=RID,original=ta.value,view=globalThis.roomNavigation?.current;
  const current=()=>rid===RID&&view===globalThis.roomNavigation?.current&&globalThis.roomNavigation?.localReady(rid)!==false;
  if(!current()||globalThis.modeSwitching)return;
  const mode=typeof S!=='undefined'?S?.mode:null;
  const dispatch=typeof S!=='undefined'?S?.can_dispatch:null;
  const revisionAtStart=typeof S!=='undefined'?S?.preview_rev:null;
  let unconfirmed=false;
  const harness=typeof window!=='undefined'&&(window.AnYHarness||window.CojamHarness);
  let text=original.trim();
  if(!rid||sendingRooms.has(rid))return;
  if(typeof uploadRows!=='undefined'&&[...uploadRows.values()].some(r=>r.record.rid===rid&&r.record.failed)){
    await uiAlert(tr('有附件上传失败，请重试或移除后再发送。','Retry or remove failed uploads before sending.'));return;
  }
  if(uploads.get(rid)){if(typeof uiAlert==='function')await uiAlert(tr('附件还在上传，稍等一下','Attachments are still uploading — please wait a moment.'),{title:tr('正在上传附件','Uploading Attachments')});else alert(tr('附件还在上传，稍等一下','Attachments are still uploading — please wait a moment.'));return}
  if(!text&&!pend.length)return;
  const atts=pend.slice(),qm=quote;
  const escapedSlash=text.startsWith('//');
  if(escapedSlash){
    text=text.slice(1);
  }else if(!atts.length&&typeof harness?.handleComposerSlashCommand==='function'){
    const slashResult=await harness.handleComposerSlashCommand(text);
    if(!current())return;
    if(slashResult&&slashResult.handled){
      if(slashResult.clear){
        const draft=getDraft(rid);
        if(draft.text===original)draft.text='';
        if(draft.quote===qm)draft.quote=null;
        persistDraft(rid,draft);
        if(rid===RID)restoreDraft();
      }
      return;
    }
  }
  if(!current()||sendingRooms.has(rid)||original!==ta.value)return;
  saveDraft();sendingRooms.add(rid);
  try{
    if(atts.some(a=>a.roomId&&a.roomId!==rid))throw Error(tr('附件属于其他会话，请重新添加。','Attachment belongs to a different session. Attach it again.'));
    const body={text,attachments:atts.map(a=>({path:a.path,kind:a.kind}))};
    if(view)Object.assign(body,{expected_room:rid,expected_mode:mode,expected_dispatch:dispatch,preview_rev:revisionAtStart});
    if(typeof S!=='undefined'&&S?.task_branches?.revision){
      body.branch_id=S.task_branches.active;body.branch_rev=S.task_branches.revision;
    }
    if(qm){body.reply_to=qm.id;if(qm.part)body.reply_part=qm.part}
    const pending=getDraft(rid);
    // A lost HTTP response can outlive a one-shot wait. Retry the original
    // scoped request so its receipt wins before any new routing decision.
    const prior=pending.sendAttempt;
    const waitInput=JSON.stringify([body,pending.targets]);
    let revision;
    if(prior?.waitInput===waitInput){
      Object.assign(body,JSON.parse(prior.payload));
      revision=prior.revision;
    }else if(typeof S!=='undefined'&&S?.reply_policy&&(!/^\/compact(?:\s|$)/i.test(text)||pending.targets!==undefined)){
      const key=routingKey();
      const plan=key===routeKey?routePlan:await getPlan(key);
      if(!plan||!current()||original!==ta.value)return;
      if((plan.branch_id||'')!==(body.branch_id||'')||(plan.branch_rev||0)!==(body.branch_rev||0))throw new Error(tr('当前任务已变化，请刷新后确认再发送','Current task branch changed — refresh and confirm before sending'));
      if(plan.wait_hint)throw new Error(plan.wait_hint);
      body.targets=plan.targets;body.relay_targets=plan.relay;revision=plan.preview_rev;
      if(plan.wait_message_id!==undefined)body.wait_message_id=plan.wait_message_id;
      body.auto_preview=pending.targets===undefined;
    }
    if(!current()||ta.value!==original||quote!==qm||pend.length!==atts.length||pend.some((a,i)=>a!==atts[i]))return;
    if(view&&(globalThis.modeSwitching||S.mode!==mode||S.can_dispatch!==dispatch||S.preview_rev!==revisionAtStart||
        (body.targets||[]).some(id=>!S.participants.includes(id)))){
      throw Error(tr('会话模式、成员或权限已变化，请重新确认。','Mode, members or permissions changed. Check before sending.'));
    }
    const payload=JSON.stringify(body);
    if(pending.sendAttempt?.payload!==payload){
      const id=globalThis.crypto?.randomUUID?.()||Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
      pending.sendAttempt={payload,id,uiLang:tr('zh','en')};
      if(body.wait_message_id!=null||body.branch_rev||body.auto_preview&&S?.reply_policy?.backups?.length){
        pending.sendAttempt.waitInput=waitInput;
        pending.sendAttempt.revision=revision;
      }
      persistDraft(rid,pending);
    }
    body.request_id=pending.sendAttempt.id;
    // Keep the language with the original attempt across retries.
    body.ui_lang=pending.sendAttempt.uiLang||tr('zh','en');
    if(revision!==undefined)body.preview_rev=revision;
    const r=await fetch(api(body.targets?'dispatch/send':'send'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
      .catch(error=>{unconfirmed=error.name==='TypeError'||error.name==='AbortError';throw error});
    if(!r.ok){
      if(r.status===409){
        delete pending.sendAttempt;persistDraft(rid,pending);
        if(current()){routeKey='';routePlan=null;refreshRouting();globalThis.loadState?.()}
      }
      const failure=await r.json();
      if(failure.code==='too_many_attachments')throw new Error(tr('每条消息最多 10 个附件，请分批发送。','Send up to 10 attachments per message.'));
      if(failure.code==='invalid_attachment')throw new Error(tr('附件已不可用，请移除后重新添加。','An attachment is unavailable. Remove it and attach it again.'));
      throw new Error(failure.error||tr('发送失败','Send failed'));
    }
    delete pending.sendAttempt;
    delete pending.targets;
    if(current())saveDraft();
    const draft=getDraft(rid);
    if(draft.text===original)draft.text='';
    draft.attachments=draft.attachments.filter(a=>!atts.includes(a));
    if(draft.quote===qm)draft.quote=null;
    persistDraft(rid,draft);
    if(current()){restoreDraft();poll();setTimeout(()=>{if(current())feed.scrollTop=feed.scrollHeight},100)}
  }catch(e){
    if(current()){
      const title=unconfirmed?tr('发送结果未确认','Delivery Unconfirmed'):tr('发送失败','Send Failed');
      const message=unconfirmed?tr('未收到服务器确认。草稿已保留，请先核对聊天记录，若未送达可原样重试。','No confirmation was received. Your draft was kept. Check the chat, then retry unchanged if the message is missing.'):e.message||tr('草稿已保留','Your draft was kept.');
      if(typeof uiAlert==='function')await uiAlert(message,{title});else alert(message);
    }
  }
  finally{sendingRooms.delete(rid)}
}
document.getElementById('send').onclick=send;
ta.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!touch&&!e.isComposing){e.preventDefault();send()}});
function resizeComposer(){ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,140)+'px'}
ta.addEventListener('input',()=>{resizeComposer();saveDraft()});
// 跳到我的发言：点 = 上一条 / 下一条"你"说的话，长按 = 到顶 / 到底
const jumpEl=document.getElementById('jump'),jUp=document.getElementById('jUp'),jDn=document.getElementById('jDn');
function feedTop(){return feed.getBoundingClientRect().top+12}
function myMsgs(){return [...feed.querySelectorAll('.msg.me')]}
function prevMine(){const t=feedTop()-4;return myMsgs().filter(e=>e.getBoundingClientRect().top<t).pop()}
function nextMine(){const t=feedTop()+4;return myMsgs().find(e=>e.getBoundingClientRect().top>t)}
function atEnd(){return feed.scrollHeight-feed.scrollTop-feed.clientHeight<4}
// 平滑滚动；页面在后台等情况下动画不走，就直接跳过去
function scrollFeed(top){
  const from=feed.scrollTop;top=Math.max(0,Math.min(top,feed.scrollHeight-feed.clientHeight));
  feed.scrollTo({top,behavior:'smooth'});
  setTimeout(()=>{if(Math.abs(feed.scrollTop-from)<1&&Math.abs(top-from)>1)feed.scrollTop=top},400);
}
function goTo(el){
  scrollFeed(feed.scrollTop+el.getBoundingClientRect().top-feedTop());
  el.classList.remove('flash');void el.offsetWidth;el.classList.add('flash');setTimeout(()=>el.classList.remove('flash'),1200);
}
function syncJump(){
  const scrollable=feed.scrollHeight>feed.clientHeight+20;
  jumpEl.classList.toggle('on',scrollable);
  if(!scrollable)return;
  // 两边都在：位置跟着聊天区右边、输入区（和状态行）上面
  const fr=feed.getBoundingClientRect();
  jumpEl.style.right=Math.max(8,innerWidth-fr.right+16)+'px';
  jumpEl.style.bottom=Math.max(8,innerHeight-fr.bottom+12)+'px';
  jUp.classList.toggle('dim',!prevMine()&&feed.scrollTop<4);
  jDn.classList.toggle('dim',atEnd());
}
function holdable(btn,onTap,onHold){
  let timer=null,held=false;
  const clear=()=>{clearTimeout(timer);timer=null};
  btn.addEventListener('pointerdown',e=>{if(e.button)return;held=false;clear();timer=setTimeout(()=>{held=true;timer=null;onHold();if(navigator.vibrate)navigator.vibrate(15)},500)});
  ['pointerup','pointerleave','pointercancel'].forEach(t=>btn.addEventListener(t,clear));
  btn.addEventListener('click',e=>{if(held){held=false;e.preventDefault();return}onTap()});
  btn.addEventListener('contextmenu',e=>e.preventDefault());   // 手机长按别弹菜单
}
holdable(jUp,()=>{const el=prevMine();if(el)goTo(el);else scrollFeed(0)},()=>scrollFeed(0));
holdable(jDn,()=>{const el=nextMine();if(el)goTo(el);else scrollFeed(feed.scrollHeight)},()=>scrollFeed(feed.scrollHeight));
let jumpRaf=0;
const queueJump=()=>{if(!jumpRaf)jumpRaf=requestAnimationFrame(()=>{jumpRaf=0;syncJump()})};
feed.addEventListener('scroll',queueJump);addEventListener('resize',queueJump);
if(window.ResizeObserver){const ro=new ResizeObserver(queueJump);ro.observe(feed);ro.observe(document.querySelector('footer'))}
setInterval(queueJump,1500);
// 我的发言目录：列出"你"说过的每一句，点一下跳过去
const tocEl=document.getElementById('toc'),tocList=document.getElementById('tocList'),tocQ=document.getElementById('tocQ');
const narrow=()=>innerWidth<=700;
function tocLine(m){
  const t=(m.text||'').replace(/```[\s\S]*?(```|$)/g,' '+tr('[代码]','[code]')+' ').replace(/\s+/g,' ').trim();
  const n=(m.attachments||[]).length;
  return (t||'')+(n?(t?' ':'')+'📎'+n:'')||tr('（空）','(empty)');
}
function curMine(){const mid=feedTop()+feed.clientHeight/3;return myMsgs().filter(e=>e.getBoundingClientRect().top<=mid).pop()}
function drawToc(){
  const q=tocQ.value.trim().toLowerCase(),cur=curMine();
  const els=myMsgs();
  document.getElementById('tocN').textContent=els.length+tr(' 条',' msg(s)');
  tocList.innerHTML='';
  let curLi=null;
  els.forEach((el,i)=>{
    const m=msgById[+el.dataset.id];if(!m)return;
    const line=tocLine(m);
    if(q&&line.toLowerCase().indexOf(q)<0)return;
    const li=document.createElement('li');
    li.innerHTML='<span class="t">'+esc((m.time||'').slice(0,5)||'#'+(i+1))+'</span><span class="x">'+esc(line)+'</span>';
    li.title=(m.text||'').slice(0,400);
    if(el===cur){li.classList.add('cur');curLi=li}
    li.onclick=()=>{goTo(el);if(narrow())closeToc();else{tocList.querySelectorAll('.cur').forEach(x=>x.classList.remove('cur'));li.classList.add('cur')}};
    tocList.appendChild(li);
  });
  if(!tocList.children.length){const li=document.createElement('li');li.className='empty';li.textContent=q?tr('没搜到','No matches'):tr('你还没发过言','You haven’t sent any messages yet');tocList.appendChild(li)}
  if(curLi)curLi.scrollIntoView({block:'center'});
}
function placeToc(){
  if(narrow()){tocEl.style.left=tocEl.style.right=tocEl.style.bottom='';return}
  const r=jumpEl.getBoundingClientRect();
  tocEl.style.right=(innerWidth-r.left+8)+'px';
  tocEl.style.bottom=(innerHeight-r.bottom)+'px';
  tocEl.style.left='auto';
}
function openToc(){tocQ.value='';tocEl.classList.add('on');placeToc();drawToc();if(!touch)tocQ.focus()}
function closeToc(){tocEl.classList.remove('on')}
document.getElementById('jToc').onclick=()=>tocEl.classList.contains('on')?closeToc():openToc();
document.getElementById('tocX').onclick=closeToc;
tocQ.addEventListener('input',drawToc);
document.addEventListener('pointerdown',e=>{if(tocEl.classList.contains('on')&&!tocEl.contains(e.target)&&!e.target.closest('#jToc'))closeToc()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&tocEl.classList.contains('on'))closeToc()});
addEventListener('resize',()=>{if(tocEl.classList.contains('on'))placeToc()});

// D16: 会话内全文搜索（Ctrl/Cmd+F）+ 向上翻看时的「回到底部 / 新消息」浮条
let roomSearchMatches=[], roomSearchIdx=-1;
function ensureRoomSearchBar(){
  let bar=document.getElementById('roomSearchBar');
  if(bar)return bar;
  bar=document.createElement('div');
  bar.id='roomSearchBar';
  bar.className='room-search-bar';
  bar.hidden=true;
  bar.innerHTML='<input id="roomSearchInput" type="search" placeholder="'+esc(tr('搜索本会话全部消息…','Search all messages in this session…'))+'" aria-label="'+esc(tr('搜索本会话消息','Search session messages'))+'"><span id="roomSearchCount" class="room-search-count"></span><button type="button" id="roomSearchPrev" title="'+esc(tr('上一条 (Shift+Enter)','Previous (Shift+Enter)'))+'">↑</button><button type="button" id="roomSearchNext" title="'+esc(tr('下一条 (Enter)','Next (Enter)'))+'">↓</button><button type="button" id="roomSearchClose" aria-label="'+esc(tr('关闭搜索','Close search'))+'">×</button>';
  feed?.parentNode?.insertBefore(bar,feed);
  const inp=bar.querySelector('#roomSearchInput');
  const cnt=bar.querySelector('#roomSearchCount');
  const runSearch=(jump)=>{
    const q=inp.value.trim().toLowerCase();
    roomSearchMatches=[];roomSearchIdx=-1;
    if(!q){cnt.textContent='';return}
    const nodes=[...feed.querySelectorAll('.msg[data-id]')];
    for(const el of nodes){
      const m=msgById[+el.dataset.id];
      if(!m||m.recalled)continue;
      const hay=((m.speaker||'')+' '+(m.text||'')).toLowerCase();
      if(hay.includes(q))roomSearchMatches.push(el);
    }
    if(!roomSearchMatches.length){cnt.textContent=tr('0 条','0 matches');return}
    roomSearchIdx=roomSearchMatches.length-1;
    cnt.textContent=(roomSearchIdx+1)+' / '+roomSearchMatches.length;
    if(jump)goTo(roomSearchMatches[roomSearchIdx]);
  };
  const step=delta=>{
    if(!roomSearchMatches.length)return;
    roomSearchIdx=(roomSearchIdx+delta+roomSearchMatches.length)%roomSearchMatches.length;
    cnt.textContent=(roomSearchIdx+1)+' / '+roomSearchMatches.length;
    goTo(roomSearchMatches[roomSearchIdx]);
  };
  inp.addEventListener('input',()=>runSearch(true));
  inp.addEventListener('keydown',e=>{
    if(e.key==='Escape'){e.preventDefault();bar.hidden=true;ta?.focus()}
    else if(e.key==='Enter'){e.preventDefault();step(e.shiftKey?-1:1)}
  });
  bar.querySelector('#roomSearchPrev').onclick=()=>step(-1);
  bar.querySelector('#roomSearchNext').onclick=()=>step(1);
  bar.querySelector('#roomSearchClose').onclick=()=>{bar.hidden=true;ta?.focus()};
  return bar;
}
function openRoomSearch(){
  if(!RID)return;
  const bar=ensureRoomSearchBar();
  bar.hidden=false;
  const inp=bar.querySelector('#roomSearchInput');
  inp.focus();inp.select();
}

let unseenBelowCount=0;
function ensureScrollBottomPill(){
  let pill=document.getElementById('scrollBottomPill');
  if(pill)return pill;
  pill=document.createElement('button');
  pill.type='button';
  pill.id='scrollBottomPill';
  pill.className='scroll-bottom-pill';
  pill.hidden=true;
  pill.onclick=()=>{
    unseenBelowCount=0;
    scrollFeed(feed.scrollHeight);
    pill.hidden=true;
  };
  const footer=document.querySelector('footer');
  if(footer&&footer.parentNode)footer.parentNode.insertBefore(pill,footer);
  return pill;
}
function syncScrollBottomPill(addedCount=0){
  if(!feed)return;
  const pill=ensureScrollBottomPill();
  const dist=feed.scrollHeight-feed.scrollTop-feed.clientHeight;
  if(dist<120){
    unseenBelowCount=0;
    pill.hidden=true;
    return;
  }
  if(addedCount>0)unseenBelowCount+=addedCount;
  pill.textContent=unseenBelowCount>0?(tr('↓ 有 ','↓ ')+unseenBelowCount+tr(' 条新消息',' new message(s)')):tr('↓ 回到底部','↓ Back to bottom');
  pill.hidden=false;
}
feed?.addEventListener?.('scroll',()=>syncScrollBottomPill(0));

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    refreshRouting, resizeComposer, render, add, applyMessageRecalls, stopAttachmentPreview, resumeDraftUploads, saveDraft, restoreDraft, upload, selectionTools, placeMessageTools, hideMenu, send, queueJump, openToc, closeToc, openRoomSearch, syncScrollBottomPill
  });
}
