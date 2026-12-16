"""Electron is the only shipping shell. Run the real preload against a fake IPC transport."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ElectronShell(unittest.TestCase):
    def test_preload_limits_ipc_to_main_frame_and_removes_listeners(self):
        subprocess.run(["node", "-e", """
const assert = require('node:assert/strict'), vm = require('node:vm');
const src = require('node:fs').readFileSync('desktop_electron/preload.cjs','utf8');
const ipcRenderer = new (require('node:events').EventEmitter)();
ipcRenderer.invoke = channel => channel;
const exposed = {};
const contextBridge = {exposeInMainWorld: (k,v) => exposed[k] = v};
function run(isMainFrame) {
  vm.runInNewContext(src,{process:{isMainFrame},require:()=>({contextBridge,ipcRenderer})});
}
run(false);
assert.deepEqual(exposed,{});
run(true);
const api = exposed.anyDesktop;
assert.equal(api.kind,'electron');
assert.equal(api.nativeHeartbeat,true);
assert.equal(api.chooseWorkdir(),'desktop:workdir');
assert.equal(api.chooseAgentFile(),'desktop:agent-file');
assert.equal(api.invoke,undefined);
const events=[];
const stop=api.onStatus(status=>events.push(status));
ipcRenderer.emit('desktop:status',{},'online');
stop();
ipcRenderer.emit('desktop:status',{},'offline');
assert.deepEqual(events,['online']);
"""], cwd=ROOT, check=True)

    def test_both_windows_isolate_renderer(self):
        src = (ROOT / "desktop_electron/main.cjs").read_text(encoding="utf-8")
        for token in ("sandbox: true", "contextIsolation: true", "nodeIntegration: false",
                      "setWindowOpenHandler", "will-navigate"):
            self.assertGreaterEqual(src.count(token), 2)

    def test_macos_builder_only_freezes_core(self):
        src = (ROOT / "packaging/build_macos.sh").read_text(encoding="utf-8")
        self.assertIn("--name AnYCore", src)
        self.assertNotIn("webview", src)


if __name__ == "__main__":
    unittest.main()
