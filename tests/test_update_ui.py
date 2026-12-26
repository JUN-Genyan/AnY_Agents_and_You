from pathlib import Path
import shutil
import subprocess
import unittest


class UpdateUi(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_cancel_ignores_old_status_and_keeps_polling_on_failure(self):
        root = Path(__file__).resolve().parents[1]
        code = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={},timers=[];
function node(id){return elements[id]||={classList:{toggle(){}},insertAdjacentHTML(_,html){this.innerHTML+=html}}}
let resolveStatus,succeed=false;
const ctx=vm.createContext({document:{getElementById:node},esc:String,showModal(){},hideModal(){},
 setTimeout:(fn,ms)=>{if(ms===1000)timers.push(fn);return timers.length},clearTimeout(){},
 fetch:async url=>({ok:true,json:async()=>url.endsWith('/status')?new Promise(r=>{resolveStatus=r}):{state:'downloading'}}),
 post:async url=>{assert.equal(url,'/api/update/cancel');return succeed?[true,{state:'available'}]:[false,{error:'offline'}]}});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
 node('updateApp').onclick();
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(timers.length,1);
 await node('updateCancel').onclick();
 assert.equal(node('updateCancel').disabled,false);
 assert.equal(timers.length,2);
 const late=timers.pop()();
 await new Promise(resolve=>setImmediate(resolve));
 succeed=true;
 await node('updateCancel').onclick();
 resolveStatus({state:'downloading'});
 await late;
 assert.match(node('updateContent').innerHTML,/已取消下载/);
 assert.doesNotMatch(node('updateContent').innerHTML,/正在下载/);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(['node', '-e', code], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_desktop_requests_automatic_install_after_confirmation(self):
        root=Path(__file__).resolve().parents[1]
        code=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};function node(id){return elements[id]||=({innerHTML:'',disabled:false,classList:{toggle(){}},insertAdjacentHTML(){}})}
let request=null;const ctx=vm.createContext({document:{getElementById:node},esc:String,showModal(){},hideModal(){},confirm:()=>true,
 setTimeout:()=>1,clearTimeout(){},fetch:async()=>({ok:true,json:async()=>({state:'available',current:'2.6.4',latest:'2.6.5',can_install:true})}),
 post:async(url,body)=>{request={url,body};return [true,{state:'downloading'}]}});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{node('updateApp').onclick();await new Promise(r=>global.setTimeout(r,10));
 assert.match(node('updateContent').innerHTML,/下载并更新/);
 assert.ok(node('updateContent').innerHTML.includes('https://jun-genyan.github.io/AnY_Agents_and_You/download.html#desktop'));
 await node('updateDownload').onclick();
 assert.equal(request.url,'/api/update/download');assert.equal(request.body.auto_install,true)})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r=subprocess.run(['node','-e',code],cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_check_and_download_use_internal_api(self):
        root=Path(__file__).resolve().parents[1]
        code=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};function node(id){return elements[id]||=( {innerHTML:'',disabled:false,classList:{toggle(){}},insertAdjacentHTML(){}} )}
const calls=[],ctx=vm.createContext({document:{getElementById:node},esc:s=>String(s),showModal(){},hideModal(){},
 setTimeout:()=>1,clearTimeout(){},fetch:async url=>{calls.push(url);return {ok:true,json:async()=>({state:'available',current:'2.6.1',latest:'2.6.2',size:3,macos:true})}},
 post:async(url,body)=>{calls.push(url);assert.equal(body.auto_install,undefined);return [true,{state:'downloading',current:'2.6.1',size:3,downloaded:0}]}});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{node('updateApp').onclick();await new Promise(resolve=>global.setTimeout(resolve,10));
assert.match(node('updateContent').innerHTML,/2.6.2/);
assert.match(node('updateContent').innerHTML,/下载 macOS ZIP/);
await node('updateDownload').onclick();
assert.ok(calls.includes('/api/update/check'));assert.ok(calls.includes('/api/update/download'));})();
'''
        r=subprocess.run(['node','-e',code],cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_update_button_stays_hidden_until_update_is_available(self):
        root=Path(__file__).resolve().parents[1]
        code=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};
function node(id){
 return elements[id]||=({innerHTML:'',disabled:false,hidden:true,classes:new Set(),
  classList:{toggle(k,v){if(v)this.s.add(k);else this.s.delete(k)},contains(k){return this.s.has(k)},s:null},
  insertAdjacentHTML(){}});
}
const timers=[];
let reply={state:'current',current:'2.8.5',latest:'2.8.5'};
const updateNode=node('updateApp');
updateNode.classList.s=updateNode.classes;
const ctx=vm.createContext({document:{getElementById:node},esc:String,showModal(){},hideModal(){},
 setTimeout:(fn,ms)=>{timers.push([fn,ms]);return timers.length;},clearTimeout(){},
 fetch:async()=>({ok:true,json:async()=>reply}),post:async()=>[true,{}]});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
 assert.equal(updateNode.hidden,true);
 assert.equal(timers[0][1],5000);
 await timers[0][0]();
 assert.equal(updateNode.hidden,true);
 assert.equal(updateNode.classList.contains('has-update'),false);
 reply={state:'error',current:'2.8.5',error:'network'};
 await timers[1][0]();
 assert.equal(updateNode.hidden,true);
 reply={state:'available',current:'2.8.5',latest:'2.8.6',size:100};
 await timers[2][0]();
 assert.equal(updateNode.hidden,false);
 assert.equal(updateNode.classList.contains('has-update'),true);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r=subprocess.run(['node','-e',code],cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_modal_entry_is_exposed_and_shell_is_notified(self):
        root=Path(__file__).resolve().parents[1]
        code=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};function node(id){return elements[id]||=({innerHTML:'',disabled:false,hidden:true,classList:{toggle(){}},insertAdjacentHTML(){}})}
const reported=[];
const fakeWindow={anyDesktop:{reportUpdateState:state=>reported.push(state)}};
let shown=false;
const ctx=vm.createContext({document:{getElementById:node},esc:String,window:fakeWindow,
 showModal(){shown=true},hideModal(){shown=false},
 setTimeout:()=>1,clearTimeout(){},
 fetch:async()=>({ok:true,json:async()=>({state:'available',current:'2.8.5',latest:'2.8.6',size:100,can_install:true})}),
 post:async()=>[true,{}]});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
 assert.equal(typeof fakeWindow.anyUpdate,'object');
 assert.equal(typeof fakeWindow.anyUpdate.open,'function');
 fakeWindow.anyUpdate.open();
 assert.equal(shown,true);
 await new Promise(r=>setTimeout(r,10));
 assert.ok(reported.includes('available'),'shell should hear about the available update');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r=subprocess.run(['node','-e',code],cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_store_managed_update_ui_and_msix_data_migration(self):
        root=Path(__file__).resolve().parents[1]
        code=r'''
const fs=require('fs'),os=require('os'),path=require('path'),vm=require('vm'),assert=require('assert/strict');
const elements={};
function node(id){return elements[id]||=({innerHTML:'',disabled:false,hidden:true,classList:{toggle(){}},insertAdjacentHTML(){}})}
const ctx=vm.createContext({document:{getElementById:node},esc:String,showModal(){},hideModal(){},
 setTimeout:()=>1,clearTimeout(){},
 fetch:async()=>({ok:true,json:async()=>({state:'store_managed',current:'2.8.56',latest:'2.8.56',can_install:false,store_url:'https://apps.microsoft.com/detail/9NZST5K4R2LT'})}),
 post:async()=>[false,{}]});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
 node('updateApp').onclick();
 await new Promise(r=>global.setTimeout(r,10));
 assert.equal(node('updateApp').hidden,true);
 assert.match(node('updateContent').innerHTML,/Microsoft Store/);
 assert.ok(node('updateContent').innerHTML.includes('https://apps.microsoft.com/detail/9NZST5K4R2LT'));
 assert.equal(node('updateContent').innerHTML.includes('download.html#desktop'),false);

 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'any-msix-data-'));
 try{
  const Module=require('module');
  const origLoad=Module._load;
  Module._load=function(req,...rest){return req==='electron'?{}:origLoad.call(this,req,...rest)};
  const coreMod=require('./desktop_electron/core.cjs');
  Module._load=origLoad;
  const home=path.join(tmp,'home');
  const localApp=path.join(tmp,'local');
  const legacy=path.join(localApp,'Programs','AnY','data');
  fs.mkdirSync(path.join(legacy,'meetings'),{recursive:true});
  fs.writeFileSync(path.join(legacy,'devices.json'),'{"ok":true}');
  const migrated=coreMod.ensureMsixDataDir(home,localApp);
  assert.equal(migrated,path.join(home,'.any','data'));
  assert.equal(fs.readFileSync(path.join(migrated,'devices.json'),'utf8'),'{"ok":true}');
  assert.equal(fs.existsSync(path.join(legacy,'devices.json')),true);
 }finally{
  fs.rmSync(tmp,{recursive:true,force:true});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r=subprocess.run(['node','-e',code],cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_bundle_update_shows_lightweight_copy_and_hot_restart_state(self):
        root = Path(__file__).resolve().parents[1]
        code = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};
function node(id){return elements[id]||=({innerHTML:'',disabled:false,hidden:true,classList:{toggle(){}},insertAdjacentHTML(){}})}
const reported=[];
const fakeWindow={anyDesktop:{reportUpdateState:s=>reported.push(s)}};
let statusReply={state:'available',current:'2.9.0',latest:'2.9.1',size:2450120,can_install:true,update_mode:'bundle',hot_restart:true};
const ctx=vm.createContext({
  document:{getElementById:node},esc:String,window:fakeWindow,showModal(){},hideModal(){},confirm:()=>true,
  setTimeout:()=>1,clearTimeout(){},
  fetch:async()=>({ok:true,json:async()=>statusReply}),
  post:async(url,body)=>{
    assert.equal(url,'/api/update/download');
    assert.equal(body.auto_install,true);
    return [true,{state:'restarting',current:'2.9.0',latest:'2.9.1',update_mode:'bundle',hot_restart:true}];
  }
});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
  node('updateApp').onclick();
  await new Promise(r=>global.setTimeout(r,10));
  assert.match(node('updateContent').innerHTML,/轻量更新/);
  assert.match(node('updateContent').innerHTML,/2\.3 MB/);
  assert.match(node('updateContent').innerHTML,/无需重新安装/);
  await node('updateDownload').onclick();
  assert.ok(reported.includes('restarting'));
  assert.match(node('updateContent').innerHTML,/正在应用轻量更新并重启核心/);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r = subprocess.run(['node', '-e', code], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_portable_full_fallback_renders_portable_download_copy(self):
        root = Path(__file__).resolve().parents[1]
        code = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};
function node(id){return elements[id]||=({innerHTML:'',disabled:false,hidden:true,classList:{toggle(){}},insertAdjacentHTML(){}})}
const ctx=vm.createContext({
  document:{getElementById:node},esc:String,showModal(){},hideModal(){},confirm:()=>true,
  setTimeout:()=>1,clearTimeout(){},
  fetch:async()=>({ok:true,json:async()=>({state:'available',current:'2.9.0',latest:'3.0.0',size:14500000,can_install:true,update_mode:'full',portable_exe:true})}),
  post:async()=>[true,{}]
});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
  node('updateApp').onclick();
  await new Promise(r=>global.setTimeout(r,10));
  assert.match(node('updateContent').innerHTML,/便携版/);
  assert.match(node('updateContent').innerHTML,/下载并更新/);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r = subprocess.run(['node', '-e', code], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_browser_restarting_polls_and_reloads_when_core_returns(self):
        root = Path(__file__).resolve().parents[1]
        code = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};
function node(id){return elements[id]||=({innerHTML:'',textContent:'',disabled:false,hidden:true,classList:{toggle(){}},insertAdjacentHTML(){}})}
let reloaded=false;
let fetches=0;
const timers=[];
const ctx=vm.createContext({
  document:{getElementById:node},esc:String,showModal(){},hideModal(){},confirm:()=>true,
  location:{reload(){reloaded=true}},
  setTimeout:(fn,ms)=>{timers.push([fn,ms]);return timers.length;},clearTimeout(){},
  fetch:async(url)=>{
    fetches++;
    if(url==='/api/update/check'){
      return {ok:true,json:async()=>({state:'restarting',current:'2.9.0',latest:'2.9.1',update_mode:'bundle'})};
    }
    if(url==='/api/server/info'){
      if(fetches<3)throw Error('ECONNREFUSED');
      return {ok:true,json:async()=>({app:'AI Bridge',version:'2.9.1'})};
    }
    throw Error('unexpected '+url);
  },
  post:async()=>[true,{}]
});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
  node('updateApp').onclick();
  await new Promise(r=>global.setTimeout(r,10));
  const pollTimer=timers.find(t=>t[1]===1000);
  assert.ok(pollTimer,'should schedule poll on restarting');
  await pollTimer[0]();
  assert.equal(reloaded,false);
  const retryTimer=timers[timers.length-1];
  await retryTimer[0]();
  assert.equal(reloaded,true);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r = subprocess.run(['node', '-e', code], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_fast_bundle_shutdown_during_download_poll_transitions_to_restarting(self):
        root = Path(__file__).resolve().parents[1]
        code = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};
function node(id){return elements[id]||=({innerHTML:'',textContent:'',disabled:false,hidden:true,classList:{toggle(){}},insertAdjacentHTML(){}})}
const reported=[];
let reloaded=false;
const timers=[];
let phase='downloading';
const ctx=vm.createContext({
  document:{getElementById:node},esc:String,showModal(){},hideModal(){},confirm:()=>true,
  window:{anyDesktop:{reportUpdateState:s=>reported.push(s)}},
  location:{reload(){reloaded=true}},
  setTimeout:(fn,ms)=>{timers.push([fn,ms]);return timers.length;},clearTimeout(){},
  fetch:async(url)=>{
    if(url==='/api/update/check'){
      return {ok:true,json:async()=>({state:'available',current:'2.9.0',latest:'2.9.1',size:100,can_install:true,update_mode:'bundle',hot_restart:true})};
    }
    if(url==='/api/update/status'){
      throw Error('ECONNREFUSED');
    }
    throw Error('unexpected '+url);
  },
  post:async()=>{phase='downloading';return [true,{state:phase,current:'2.9.0',latest:'2.9.1',size:100,can_install:true,update_mode:'bundle',hot_restart:true}];}
});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
  node('updateApp').onclick();
  await new Promise(r=>global.setTimeout(r,10));
  await node('updateDownload').onclick();
  const pollTimer=timers[timers.length-1];
  await pollTimer[0]();
  assert.ok(reported.includes('restarting'));
  assert.equal(node('updateContent').textContent,'');
  assert.equal(reloaded,false);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r = subprocess.run(['node', '-e', code], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__': unittest.main()
