// The backend checks the fixed official manifest and downloads the installer.
(function(){
  const tr=(zh,en)=>(typeof window!=='undefined'&&typeof window.anyTr==='function'?window.anyTr(zh,en):zh);
  const entry=document.getElementById('updateApp');
  if(!entry)return;
  const officialDownloads='https://jun-genyan.github.io/AnY_Agents_and_You/download.html#desktop';
  const VISIBLE_STATES=new Set(['available','downloading','downloaded','installing','restarting','installed']);
  let timer=null, bgTimer=null, latest=null, pollRevision=0;
  function stopPoll(){clearTimeout(timer);return ++pollRevision}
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
  async function get(path){const r=await fetch(path,{cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error||tr('更新请求失败','Update request failed'));return data}
  function render(data){
    latest=data;
    syncEntry(data);
    const box=document.getElementById('updateContent');if(!box)return;
    let body='<p>'+tr('当前版本：','Current version: ')+esc(data.current||tr('未知','Unknown'))+'</p>';
    if(data.state==='available'){
      const isBundle=data.update_mode==='bundle';
      const sizeText=formatSize(data.size);
      const label=isBundle?(data.can_install?tr('立即更新并重启核心','Update & Restart Core'):tr('下载增量更新','Download Delta Update'))
        :data.macos_dmg?tr('下载 Mac 安装包','Download Mac Installer')
        :(data.macos?tr('下载 macOS ZIP','Download macOS ZIP')
        :(data.can_install?tr('下载并更新','Download & Update'):(data.portable_exe?tr('下载便携版程序','Download Portable Build'):tr('下载安装程序','Download Installer'))));
      const hint=isBundle?(data.hot_restart?tr('将仅下载变更组件并热重启本机核心，窗口与会话数据保持不变。','Only changed components will be downloaded and the local core will hot-restart. Your window and session data remain intact.'):tr('将仅下载变更组件并在任务结束后重启本机核心，会话数据保持不变。','Only changed components will be downloaded and the local core will restart after active tasks finish. Your session data remains intact.'))
        :data.macos_dmg?tr('退出 AnY，打开安装包，把新版拖到「应用程序」并选择替换。','Quit AnY, open the DMG, drag the new version into Applications, and choose Replace.')
        :data.macos?tr('解压新版后运行「构建 AnY 桌面版.command」，退出 AnY 后替换 AnY.app。浏览器版可以直接从新目录启动。','Unzip the new build, run "Build AnY Desktop.command", quit AnY, and replace AnY.app. The browser edition can be launched directly from the new folder.')
        :data.portable_exe?(data.can_install?tr('本次包含运行环境升级，将下载新版便携版并在任务结束后替换重启，会话数据会保留。','This update includes a runtime upgrade. The new portable build will be downloaded, replaced, and restarted after active tasks finish. Your session data will be preserved.'):tr('本次包含运行环境升级，下载后请关闭 AnY 并手动替换当前便携版可执行文件。','This update includes a runtime upgrade. After downloading, quit AnY and manually replace the current portable executable.'))
        :(data.can_install?tr('更新会在任务结束后关闭并重新打开 AnY，会话数据会保留。','AnY will close and reopen once active tasks finish. Your session data will be preserved.'):tr('下载后请关闭 AnY，再手动运行安装程序。原来使用解压版时，请在安装向导中选择原来的程序文件夹，以继续使用其中的 data 数据。','After downloading, quit AnY and run the installer manually. If you previously used an unpacked archive, select the same folder in the installer to keep your data directory.'));
      const summary=isBundle
        ?(tr('发现新版本 ','New version available: ')+esc(data.latest)+tr('（轻量更新',' (delta update')+(sizeText?' · '+esc(sizeText):'')+tr('，无需重新安装）。',', no reinstall required).'))
        :data.portable_exe
        ?(tr('发现新版本 ','New version available: ')+esc(data.latest)+tr('（便携版完整更新',' (full portable update')+(sizeText?' · '+esc(sizeText):'')+tr('）。',').'))
        :(tr('发现新版本 ','New version available: ')+esc(data.latest)+tr('。','.'));
      body+='<p>'+summary+'</p>'+(data.notes?'<p>'+esc(data.notes)+'</p>':'')+'<button id="updateDownload" class="pri">'+label+'</button><p class="hint">'+hint+'</p>';
    }
    else if(data.state==='downloading'){
      const isDelta=!!(data.delta_used&&data.delta_download_size>0);
      const total=isDelta?data.delta_download_size:(data.size||1);
      const pct=Math.min(100,Math.floor((data.downloaded||0)*100/(total||1)));
      const parts=[];
      if(isDelta){
        parts.push(((data.downloaded||0)/1048576).toFixed(1)+' / '+(data.delta_download_size/1048576).toFixed(1)+' MB');
        if(data.delta_reused>0)parts.push(tr('已复用本地 ','Reused local ')+(data.delta_reused/1048576).toFixed(1)+' MB');
      }else if(data.size){
        parts.push(((data.downloaded||0)/1048576).toFixed(1)+' / '+(data.size/1048576).toFixed(1)+' MB');
      }
      if(data.speed>0)parts.push(data.speed>=1048576?(data.speed/1048576).toFixed(1)+' MB/s':Math.round(data.speed/1024)+' KB/s');
      const label=isDelta?tr('正在差分下载… ','Downloading delta… '):tr('正在下载… ','Downloading… ');
      body+='<p>'+label+pct+'%'+(parts.length?(tr('（',' (')+parts.join(' · ')+tr('）',')')):'')+'</p><p><button type="button" id="updateCancel">'+tr('取消下载','Cancel Download')+'</button></p>';
    }
    else if(data.state==='downloaded'){
      const isBundle=data.update_mode==='bundle';
      const next=isBundle&&data.can_install?'<button id="updateInstall" class="pri">'+tr('应用更新并重启核心','Apply Update & Restart Core')+'</button>'
        :data.macos_dmg?'<p>'+tr('请退出 AnY，然后打开下载的文件，把 AnY 拖到「应用程序」并选择替换。','Quit AnY, open the downloaded file, drag AnY into Applications, and choose Replace.')+'</p>'
        :data.macos?'<p>'+tr('请解压 ZIP。桌面版可双击其中的构建脚本，退出 AnY 后替换应用。','Unzip the archive. For the desktop app, double-click the build script inside, quit AnY, and replace the app.')+'</p>'
        :(data.can_install?'<button id="updateInstall" class="pri">'+tr('安装并重新打开','Install & Reopen')+'</button>':'<p>'+tr('请关闭 AnY 后手动运行：','Quit AnY and run manually:')+'</p>');
      const showFile=!isBundle&&typeof window.anyDesktop?.showDownloadedUpdate==='function'
        ? '<p><button id="updateReveal">'+tr('在文件管理器中查看','Show in File Manager')+'</button></p>' : '';
      body+='<p>'+tr('下载完成，文件已校验。','Download complete and verified.')+'</p>'+(data.error?'<p role="alert">'+esc(data.error)+'</p>':'')+next+showFile+(data.path?'<p><code>'+esc(data.path)+'</code></p>':'');
    }
    else if(data.state==='restarting')body+='<p>'+tr('正在应用轻量更新并重启核心，请稍候…','Applying delta update and restarting core, please wait…')+'</p>';
    else if(data.state==='installing')body+='<p>'+tr('正在安装更新，AnY 将关闭并在安装完成后重新打开。','Installing update. AnY will close and reopen automatically once finished.')+'</p>';
    else if(data.state==='installed')body+='<p>'+tr('安装完成。如果 AnY 没有自动重新打开，请退出后重新打开。','Installation complete. If AnY does not reopen automatically, quit and launch it again.')+'</p>';
    else if(data.state==='cli_only')body+='<p>'+tr('当前由 AnY CLI 后台运行。CLI 更新已与桌面端分离，请在终端输入 <code>/update</code> 或运行 <code>any update</code>。','Running under the AnY CLI daemon. CLI updates are managed separately — enter <code>/update</code> in the CLI or run <code>any update</code>.')+'</p>';
    else if(data.state==='store_managed'){
      const storeUrl=typeof data.store_url==='string'&&/^https:\/\//.test(data.store_url)?data.store_url:'https://apps.microsoft.com/detail/9NZST5K4R2LT';
      body+='<p>'+esc(data.message||tr('当前版本通过 Microsoft Store 安装，更新由 Microsoft Store 自动管理。','This build was installed via Microsoft Store; updates are managed automatically by the Store.'))+'</p><p><a href="'+esc(storeUrl)+'" target="_blank" rel="noopener noreferrer">'+tr('前往 Microsoft Store 查看','View in Microsoft Store')+'</a></p>';
    }
    else if(data.state==='current')body+='<p>'+tr('当前已是最新发布版本（','You are on the latest release (')+esc(data.latest)+tr('）。',').')+'</p>';
    else body+='<p role="alert">'+esc(data.error||tr('正在检查更新…','Checking for updates…'))+'</p>';
    box.innerHTML=body+(data.state==='store_managed'?'':'<p><a href="'+officialDownloads+'" target="_blank" rel="noopener noreferrer">'+tr('打开官网下载页','Open Official Downloads Page')+'</a></p>');
    const confirmMsg=data.update_mode==='bundle'
      ?tr('将应用轻量更新并重启本机核心，请确认当前没有运行中的任务。继续吗？','Apply the delta update and restart the local core? Make sure no tasks are currently running.')
      :tr('更新时会关闭并重新打开 AnY。请确认当前没有未完成的操作。继续吗？','AnY will close and reopen during the update. Make sure no work is in progress. Continue?');
    const button=document.getElementById('updateDownload');
    if(button)button.onclick=async()=>{const ask=m=>typeof uiConfirm==='function'?uiConfirm(m,{title:tr('更新 AnY','Update AnY'),confirmText:tr('继续更新','Continue Update')}):Promise.resolve(confirm(m));if(data.can_install&&!await ask(confirmMsg))return;button.disabled=true;try{const [ok,result]=await post('/api/update/download',data.can_install?{auto_install:true}:{});if(!ok)throw Error(result.error||tr('下载失败','Download failed'));render(result);poll()}catch(e){box.insertAdjacentHTML('beforeend','<p role="alert">'+esc(e.message)+'</p>');button.disabled=false}};
    const install=document.getElementById('updateInstall');
    if(install)install.onclick=async()=>{const ask=m=>typeof uiConfirm==='function'?uiConfirm(m,{title:tr('安装更新','Install Update'),confirmText:tr('安装并重启','Install & Restart')}):Promise.resolve(confirm(m));if(!await ask(confirmMsg))return;install.disabled=true;try{const [ok,result]=await post('/api/update/install',{});if(!ok)throw Error(result.error||tr('安装失败','Installation failed'));render(result)}catch(e){box.insertAdjacentHTML('beforeend','<p role="alert">'+esc(e.message)+'</p>');install.disabled=false}};
    const cancelBtn=document.getElementById('updateCancel');
    if(cancelBtn)cancelBtn.onclick=async()=>{
      const rev=stopPoll();
      cancelBtn.disabled=true;
      try{
        const [ok,result]=await post('/api/update/cancel',{});
        if(rev!==pollRevision)return;
        if(!ok)throw Error(result.error||tr('取消失败','Cancel failed'));
        render(result);
        if(result.state==='available'){
          box.insertAdjacentHTML('afterbegin','<p role="status">'+tr('已取消下载。','Download cancelled.')+'</p>');
        }
      }catch(e){
        if(rev!==pollRevision)return;
        box.insertAdjacentHTML('beforeend','<p role="alert">'+esc(e.message)+'</p>');
        cancelBtn.disabled=false;
        poll();
      }
    };
    const reveal=document.getElementById('updateReveal');
    if(reveal)reveal.onclick=async()=>{
      try{if(await window.anyDesktop.showDownloadedUpdate())return}catch{}
      box.insertAdjacentHTML('beforeend','<p role="alert">'+tr('找不到已下载的安装包，请重新下载。','Downloaded installer not found. Please download again.')+'</p>');
    };
    if(data.state==='downloading'||data.state==='installing'||data.state==='restarting')poll();
  }
  function poll(){
    const rev=stopPoll();
    let restartTries=0;
    async function step(){
      if(rev!==pollRevision)return;
      const inBrowserRestart=latest&&latest.state==='restarting'&&!(typeof window!=='undefined'&&window.anyDesktop);
      if(inBrowserRestart){
        try{
          const info=await get('/api/server/info');
          if(info&&info.app==='AI Bridge'){location.reload();return}
        }catch{}
        restartTries++;
        if(restartTries<30){timer=setTimeout(step,1000);return}
        const box=document.getElementById('updateContent');
        if(box)box.textContent=tr('后台重启超时，请手动刷新页面或重新打开 AnY。','Backend restart timed out. Please refresh the page or reopen AnY manually.');
        return;
      }
      try{
        const result=await get('/api/update/status');
        if(rev===pollRevision)render(result);
      }catch(e){
        if(rev!==pollRevision)return;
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
        if(box)box.textContent=tr('无法获取下载状态，请检查后台是否运行。','Unable to fetch download status. Check that the backend is running.');
      }
    }
    timer=setTimeout(step,1000);
  }
  async function check(){
    const rev=stopPoll();
    try{
      const result=await get('/api/update/check');
      if(rev===pollRevision)render(result);
    }catch(e){if(rev===pollRevision)render({state:'error',current:latest&&latest.current,error:e.message})}
  }
  function scheduleBackgroundCheck(delay){clearTimeout(bgTimer);bgTimer=setTimeout(async()=>{let failed=false;try{const data=await get('/api/update/check');latest=data;syncEntry(data);}catch(e){failed=true}finally{scheduleBackgroundCheck(failed?900000:3600000);}},delay)}
  function openUpdateModal(){
    showModal('<h3>'+tr('AnY 更新','AnY Updates')+'</h3><div id="updateContent" aria-live="polite"><p>'+tr('正在检查更新…','Checking for updates…')+'</p></div><div class="btns"><button id="updateRefresh">'+tr('重新检查','Check Again')+'</button><button id="updateClose">'+tr('关闭','Close')+'</button></div>');
    document.getElementById('updateClose').onclick=()=>{stopPoll();hideModal()};
    document.getElementById('updateRefresh').onclick=check;
    check();
  }
  entry.onclick=openUpdateModal;
  if(typeof window!=='undefined')window.anyUpdate={open:openUpdateModal};
  scheduleBackgroundCheck(5000);
})();
