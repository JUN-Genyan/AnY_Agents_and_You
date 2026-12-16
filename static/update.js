// The backend checks the fixed official manifest and downloads the installer.
(function(){
  const entry=document.getElementById('updateApp');
  if(!entry)return;
  const officialDownloads='https://lugen4570-hash.github.io/AnY_Agents_and_You/download.html#desktop';
  const VISIBLE_STATES=new Set(['available','downloading','downloaded','installing','restarting','installed']);
  let timer=null, bgTimer=null, latest=null;
  function formatSize(bytes){
    if(!bytes)return '';
    return bytes>=1048576?(bytes/1048576).toFixed(1)+' MB':Math.max(1,Math.round(bytes/1024))+' KB';
  }
  function syncEntry(data){
    const visible=!!(data && VISIBLE_STATES.has(data.state));
    entry.hidden=!visible;
    entry.classList.toggle('has-update',visible);
    // The desktop shell coordinates its own exit with the installer once installation begins.
    try{
      const shell=typeof window!=='undefined'&&window.anyDesktop;
      if(shell&&typeof shell.reportUpdateState==='function'&&data&&data.state)shell.reportUpdateState(data.state);
    }catch(e){}
  }
  syncEntry(null);
  async function get(path){const r=await fetch(path,{cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error||'更新请求失败');return data}
  function render(data){
    latest=data;
    syncEntry(data);
    const box=document.getElementById('updateContent');if(!box)return;
    let body='<p>当前版本：'+esc(data.current||'未知')+'</p>';
    if(data.state==='available'){
      const isBundle=data.update_mode==='bundle';
      const sizeText=formatSize(data.size);
      const label=isBundle?(data.can_install?'立即更新并重启核心':'下载增量更新')
        :data.macos_dmg?'下载 Mac 安装包'
        :(data.macos?'下载 macOS ZIP'
        :(data.can_install?'下载并更新':(data.portable_exe?'下载便携版程序':'下载安装程序')));
      const hint=isBundle?(data.hot_restart?'将仅下载变更组件并热重启本机核心，窗口与会话数据保持不变。':'将仅下载变更组件并在任务结束后重启本机核心，会话数据保持不变。')
        :data.macos_dmg?'退出 AnY，打开安装包，把新版拖到「应用程序」并选择替换。'
        :data.macos?'解压新版后运行「构建 AnY 桌面版.command」，退出 AnY 后替换 AnY.app。浏览器版可以直接从新目录启动。'
        :data.portable_exe?(data.can_install?'本次包含运行环境升级，将下载新版便携版并在任务结束后替换重启，会话数据会保留。':'本次包含运行环境升级，下载后请关闭 AnY 并手动替换当前便携版可执行文件。')
        :(data.can_install?'更新会在任务结束后关闭并重新打开 AnY，会话数据会保留。':'下载后请关闭 AnY，再手动运行安装程序。原来使用解压版时，请在安装向导中选择原来的程序文件夹，以继续使用其中的 data 数据。');
      const summary=isBundle
        ?('发现新版本 '+esc(data.latest)+'（轻量更新'+(sizeText?' · '+esc(sizeText):'')+'，无需重新安装）。')
        :data.portable_exe
        ?('发现新版本 '+esc(data.latest)+'（便携版完整更新'+(sizeText?' · '+esc(sizeText):'')+'）。')
        :('发现新版本 '+esc(data.latest)+'。');
      body+='<p>'+summary+'</p>'+(data.notes?'<p>'+esc(data.notes)+'</p>':'')+'<button id="updateDownload" class="pri">'+label+'</button><p class="hint">'+hint+'</p>';
    }
    else if(data.state==='downloading'){
      const pct=Math.floor((data.downloaded||0)*100/(data.size||1));
      const parts=[];
      if(data.size)parts.push(((data.downloaded||0)/1048576).toFixed(1)+' / '+(data.size/1048576).toFixed(1)+' MB');
      if(data.speed>0)parts.push(data.speed>=1048576?(data.speed/1048576).toFixed(1)+' MB/s':Math.round(data.speed/1024)+' KB/s');
      body+='<p>正在下载… '+pct+'%'+(parts.length?'（'+parts.join(' · ')+'）':'')+'</p><p><button type="button" id="updateCancel">取消下载</button></p>';
    }
    else if(data.state==='downloaded'){
      const isBundle=data.update_mode==='bundle';
      const next=isBundle&&data.can_install?'<button id="updateInstall" class="pri">应用更新并重启核心</button>'
        :data.macos_dmg?'<p>请退出 AnY，然后打开下载的文件，把 AnY 拖到「应用程序」并选择替换。</p>'
        :data.macos?'<p>请解压 ZIP。桌面版可双击其中的构建脚本，退出 AnY 后替换应用。</p>'
        :(data.can_install?'<button id="updateInstall" class="pri">安装并重新打开</button>':'<p>请关闭 AnY 后手动运行：</p>');
      const showFile=!isBundle&&typeof window.anyDesktop?.showDownloadedUpdate==='function'
        ? '<p><button id="updateReveal">在文件管理器中查看</button></p>' : '';
      body+='<p>下载完成，文件已校验。</p>'+(data.error?'<p role="alert">'+esc(data.error)+'</p>':'')+next+showFile+(data.path?'<p><code>'+esc(data.path)+'</code></p>':'');
    }
    else if(data.state==='restarting')body+='<p>正在应用轻量更新并重启核心，请稍候…</p>';
    else if(data.state==='installing')body+='<p>正在安装更新，AnY 将关闭并在安装完成后重新打开。</p>';
    else if(data.state==='installed')body+='<p>安装完成。如果 AnY 没有自动重新打开，请退出后重新打开。</p>';
    else if(data.state==='cli_only')body+='<p>当前由 AnY CLI 后台运行。CLI 更新已与桌面端分离，请在终端输入 <code>/update</code> 或运行 <code>any update</code>。</p>';
    else if(data.state==='store_managed'){
      const storeUrl=typeof data.store_url==='string'&&/^https:\/\//.test(data.store_url)?data.store_url:'https://apps.microsoft.com/detail/9NZST5K4R2LT';
      body+='<p>'+esc(data.message||'当前版本通过 Microsoft Store 安装，更新由 Microsoft Store 自动管理。')+'</p><p><a href="'+esc(storeUrl)+'" target="_blank" rel="noopener noreferrer">前往 Microsoft Store 查看</a></p>';
    }
    else if(data.state==='current')body+='<p>当前已是最新发布版本（'+esc(data.latest)+'）。</p>';
    else body+='<p role="alert">'+esc(data.error||'正在检查更新…')+'</p>';
    box.innerHTML=body+(data.state==='store_managed'?'':'<p><a href="'+officialDownloads+'" target="_blank" rel="noopener noreferrer">打开官网下载页</a></p>');
    const confirmMsg=data.update_mode==='bundle'
      ?'将应用轻量更新并重启本机核心，请确认当前没有运行中的任务。继续吗？'
      :'更新时会关闭并重新打开 AnY。请确认当前没有未完成的操作。继续吗？';
    const button=document.getElementById('updateDownload');
    if(button)button.onclick=async()=>{const ask=m=>typeof uiConfirm==='function'?uiConfirm(m,{title:'更新 AnY',confirmText:'继续更新'}):Promise.resolve(confirm(m));if(data.can_install&&!await ask(confirmMsg))return;button.disabled=true;try{const [ok,result]=await post('/api/update/download',data.can_install?{auto_install:true}:{});if(!ok)throw Error(result.error||'下载失败');render(result);poll()}catch(e){box.insertAdjacentHTML('beforeend','<p role="alert">'+esc(e.message)+'</p>');button.disabled=false}};
    const install=document.getElementById('updateInstall');
    if(install)install.onclick=async()=>{const ask=m=>typeof uiConfirm==='function'?uiConfirm(m,{title:'安装更新',confirmText:'安装并重启'}):Promise.resolve(confirm(m));if(!await ask(confirmMsg))return;install.disabled=true;try{const [ok,result]=await post('/api/update/install',{});if(!ok)throw Error(result.error||'安装失败');render(result)}catch(e){box.insertAdjacentHTML('beforeend','<p role="alert">'+esc(e.message)+'</p>');install.disabled=false}};
    const cancelBtn=document.getElementById('updateCancel');
    if(cancelBtn)cancelBtn.onclick=async()=>{cancelBtn.disabled=true;clearTimeout(timer);try{const [ok,result]=await post('/api/update/cancel',{});if(!ok)throw Error(result.error||'取消失败');render(result)}catch(e){box.insertAdjacentHTML('beforeend','<p role="alert">'+esc(e.message)+'</p>');cancelBtn.disabled=false}};
    const reveal=document.getElementById('updateReveal');
    if(reveal)reveal.onclick=async()=>{
      try{if(await window.anyDesktop.showDownloadedUpdate())return}catch{}
      box.insertAdjacentHTML('beforeend','<p role="alert">找不到已下载的安装包，请重新下载。</p>');
    };
    if(data.state==='downloading'||data.state==='installing'||data.state==='restarting')poll();
  }
  function poll(){
    clearTimeout(timer);
    let restartTries=0;
    async function step(){
      const inBrowserRestart=latest&&latest.state==='restarting'&&!(typeof window!=='undefined'&&window.anyDesktop);
      if(inBrowserRestart){
        try{
          const info=await get('/api/server/info');
          if(info&&info.app==='AI Bridge'){location.reload();return}
        }catch{}
        restartTries++;
        if(restartTries<30){timer=setTimeout(step,1000);return}
        const box=document.getElementById('updateContent');
        if(box)box.textContent='后台重启超时，请手动刷新页面或重新打开 AnY。';
        return;
      }
      try{
        render(await get('/api/update/status'));
      }catch(e){
        const fastBundleRestart=latest&&latest.state==='downloading'&&latest.update_mode==='bundle'&&latest.can_install;
        if(latest&&(latest.state==='restarting'||fastBundleRestart)){
          if(fastBundleRestart){
            latest=Object.assign({},latest,{state:'restarting'});
            syncEntry(latest);
          }
          if(!(typeof window!=='undefined'&&window.anyDesktop)){
            try{
              const info=await get('/api/server/info');
              if(info&&info.app==='AI Bridge'){location.reload();return}
            }catch{}
          }
          restartTries++;
          if(restartTries<30){timer=setTimeout(step,1000);return}
        }
        const box=document.getElementById('updateContent');
        if(box)box.textContent='无法获取下载状态，请检查后台是否运行。';
      }
    }
    timer=setTimeout(step,1000);
  }
  async function check(){try{render(await get('/api/update/check'))}catch(e){render({state:'error',current:latest&&latest.current,error:e.message})}}
  function scheduleBackgroundCheck(delay){clearTimeout(bgTimer);bgTimer=setTimeout(async()=>{let failed=false;try{const data=await get('/api/update/check');latest=data;syncEntry(data);}catch(e){failed=true}finally{scheduleBackgroundCheck(failed?900000:3600000);}},delay)}
  function openUpdateModal(){
    showModal('<h3>AnY 更新</h3><div id="updateContent" aria-live="polite"><p>正在检查更新…</p></div><div class="btns"><button id="updateRefresh">重新检查</button><button id="updateClose">关闭</button></div>');
    document.getElementById('updateClose').onclick=()=>{clearTimeout(timer);hideModal()};
    document.getElementById('updateRefresh').onclick=check;
    check();
  }
  entry.onclick=openUpdateModal;
  if(typeof window!=='undefined')window.anyUpdate={open:openUpdateModal};
  scheduleBackgroundCheck(5000);
})();
