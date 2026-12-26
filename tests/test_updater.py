import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import threading
import sys
import unittest
from unittest.mock import patch

import test_contacts_access as support
from bridge import updater
from bridge.pal import _win32


class Updates(unittest.TestCase):
    def test_cancel_during_verification_cannot_install_or_overwrite_retry(self):
        for retry in (False, True):
            with self.subTest(retry=retry):
                self._verify_cancel_race(retry)

    def _verify_cancel_race(self, retry):
        reached = threading.Event()
        resume = threading.Event()
        retry_ready = threading.Event()
        workers = []
        real_hash = updater._hash_file

        def delayed_hash(path):
            digest = real_hash(path)
            workers.append(threading.current_thread())
            if len(workers) == 1:
                reached.set()
                if not resume.wait(5):
                    raise TimeoutError()
            else:
                retry_ready.set()
            return digest

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(updater, 'STATE', {'state': 'available'}), \
                patch.object(updater, 'RELEASE', updater.parse_manifest(self.manifest())), \
                patch.object(updater, '_CANCEL_EVENT', threading.Event()), \
                patch.object(updater, '_open', side_effect=lambda *_: io.BytesIO(b'installer')), \
                patch.object(updater, '_hash_file', side_effect=delayed_hash), \
                patch.object(updater, 'can_install', return_value=True), \
                patch.object(updater, 'start_install') as launch:
            try:
                updater.start_download(folder, auto_install=True)
                self.assertTrue(reached.wait(5))
                tracker = updater._ProgressTracker(100, updater._CANCEL_EVENT)
                self.assertEqual(updater.cancel_download()['state'], 'available')
                if retry:
                    updater.start_download(folder, auto_install=False)
                    self.assertTrue(retry_ready.wait(5))
                    workers[-1].join(5)
                before = updater.status()
                with self.assertRaises(updater._DownloadCancelled):
                    tracker.add(30, force=True)
            finally:
                resume.set()
                for worker in workers:
                    worker.join(5)
            self.assertTrue(all(not worker.is_alive() for worker in workers))
            self.assertEqual(updater.status(), before)
            self.assertEqual(before['state'], 'downloaded' if retry else 'available')
            self.assertEqual(len(list(Path(folder).iterdir())), int(retry))
            launch.assert_not_called()

    def test_cancel_during_bundle_check_leaves_no_generation(self):
        data = self._make_bundle_zip(version='99.0.0', runtime_abi=updater.RUNTIME_ABI)
        release = dict(self.manifest(data), update_mode='bundle', bundle_runtime_abi=updater.RUNTIME_ABI)
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(updater, 'STATE', {'state': 'downloading'}), \
                patch.object(updater, 'RELEASE', release), \
                patch.object(updater, '_CANCEL_EVENT', cancel), \
                patch.object(updater, '_open', return_value=io.BytesIO(data)), \
                patch.object(updater.bridge_boot, 'verify_generation', side_effect=lambda *_: updater.cancel_download()), \
                patch.object(updater, 'start_install') as launch:
            updater._download(release, folder, auto_install=True, cancel=cancel)
            self.assertEqual(updater.status()['state'], 'available')
            self.assertEqual(list(Path(folder).iterdir()), [])
            launch.assert_not_called()

    def test_macos_uses_separate_manifest_and_downloads_verified_zip(self):
        archive = 'AnY-99.0.0-macOS-Python.zip'
        manifest = self.manifest(b'macos archive')
        manifest['url'] = updater.DOWNLOAD_ROOT + archive
        with self.assertRaises(ValueError):
            updater.parse_manifest(manifest)
        with self.assertRaises(ValueError):
            updater.parse_manifest(self.manifest(), macos=True)
        with patch.object(updater.sys, 'platform', 'darwin'), \
             patch.object(updater, 'STATE', {'state': 'idle'}), patch.object(updater, 'RELEASE', None), \
             patch.object(updater, '_open', side_effect=[io.BytesIO(json.dumps(manifest).encode()), io.BytesIO(b'macos archive')]) as request, \
             tempfile.TemporaryDirectory() as tmp:
            result = updater.check()
            self.assertEqual(result['state'], 'available')
            self.assertTrue(result['macos'])
            self.assertFalse(result['can_install'])
            request.assert_called_once_with(updater.MACOS_MANIFEST)
            updater._download(updater.RELEASE, tmp)
            self.assertEqual(updater.status()['state'], 'downloaded')
            self.assertEqual(Path(tmp, archive).read_bytes(), b'macos archive')

    def test_packaged_mac_downloads_its_architecture_dmg(self):
        payload = b'macos disk image'
        with patch.object(updater.sys, 'platform', 'darwin'), \
             patch.object(updater.sys, 'frozen', True, create=True):
            for arch in ('arm64', 'x86_64'):
                with self.subTest(arch=arch), tempfile.TemporaryDirectory() as tmp:
                    manifest = dict(self.manifest(payload), url=updater.DOWNLOAD_ROOT + f'AnY-macOS-{arch}.dmg')
                    other_arch = 'x86_64' if arch == 'arm64' else 'arm64'
                    with self.assertRaises(ValueError):
                        updater.parse_manifest(manifest, macos=True, macos_arch=other_arch)
                    with patch.object(updater.platform, 'machine', return_value=arch), \
                         patch.object(updater, 'STATE', {'state': 'idle'}), patch.object(updater, 'RELEASE', None), \
                         patch.object(updater, '_open', side_effect=[
                             io.BytesIO(json.dumps(manifest).encode()), io.BytesIO(payload)
                         ]) as request:
                        self.assertTrue(updater.check()['macos_dmg'])
                        request.assert_called_once_with(updater.MACOS_MANIFEST.replace('.json', f'-{arch}.json'))
                        updater._download(updater.RELEASE, tmp)
                        self.assertEqual(updater.status()['state'], 'downloaded')
                        self.assertEqual(Path(tmp, f'AnY-99.0.0-macOS-{arch}.dmg').read_bytes(), payload)

    def manifest(self, payload=b'installer'):
        return {'app':'AnY', 'version':'99.0.0',
                'url':'https://jun-genyan.github.io/AnY_Agents_and_You/downloads/AnY-Setup-99.0.0.exe',
                'sha256':hashlib.sha256(payload).hexdigest(), 'size':len(payload)}

    def test_rejects_untrusted_urls_and_bad_manifest(self):
        for url in ['http://jun-genyan.github.io/AnY_Agents_and_You/downloads/AnY-Setup-99.0.0.exe',
                    'https://evil.test/AnY/downloads/AnY-Setup-99.0.0.exe',
                    'https://jun-genyan.github.io/Cojam/downloads/AnY-Setup-99.0.0.exe',
                    'https://jun-genyan.github.io/AnY_Agents_and_You/downloads/../AnY-Setup-99.0.0.exe',
                    'https://jun-genyan.github.io/AnY_Agents_and_You/downloads/AnY-Setup-99.0.0.exe?x=y']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                updater.parse_manifest(dict(self.manifest(),url=url))
        with self.assertRaises(ValueError):
            updater.parse_manifest(dict(self.manifest(), sha256='bad'))

    def test_electron_sized_installers_remain_bounded(self):
        package = dict(self.manifest(), size=150 * 1024 * 1024)
        self.assertEqual(updater.parse_manifest(package)['size'], package['size'])
        with self.assertRaises(ValueError):
            updater.parse_manifest(dict(package, size=updater.MAX_INSTALLER + 1))

    def test_new_account_is_the_only_trusted_update_origin(self):
        self.assertEqual(updater.MANIFEST, 'https://jun-genyan.github.io/AnY_Agents_and_You/update.json')
        self.assertEqual(updater.DOWNLOAD_ROOT, 'https://jun-genyan.github.io/AnY_Agents_and_You/downloads/')
        self.assertEqual(updater.parse_manifest(self.manifest())['url'], self.manifest()['url'])

    def test_generated_manifest_matches_the_trusted_account(self):
        script = Path(__file__).resolve().parents[1] / 'packaging' / 'make_update_manifest.py'
        spec = importlib.util.spec_from_file_location('any_manifest_generator', script)
        self.assertIsNotNone(spec)
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'dist').mkdir()
            (root / 'website').mkdir()
            (root / 'pyproject.toml').write_text('[project]\nversion = "99.0.0"\n', encoding='utf-8')
            (root / 'dist' / 'AnY-Setup-99.0.0.exe').write_bytes(b'installer')
            with patch.object(generator, 'ROOT', root), patch.object(sys, 'argv', ['make_update_manifest.py']):
                generator.main()
            import json
            generated = json.loads((root / 'website' / 'update.json').read_text(encoding='utf-8'))
            self.assertEqual(updater.parse_manifest(generated)['url'], self.manifest()['url'])
            self.assertEqual(generated['sha256'], self.manifest()['sha256'])

    def test_verified_download_never_runs_and_never_overwrites(self):
        release=updater.parse_manifest(self.manifest())
        with tempfile.TemporaryDirectory() as tmp:
            old=Path(tmp,'AnY-Setup-99.0.0.exe');old.write_bytes(b'old')
            with patch.object(updater,'_open',return_value=io.BytesIO(b'installer')):
                updater._download(release,tmp)
            result=updater.status()
            self.assertEqual(result['state'],'downloaded')
            self.assertEqual(old.read_bytes(),b'old')
            self.assertEqual(Path(result['path']).read_bytes(),b'installer')
            self.assertFalse(list(Path(tmp).glob('*.tmp')))

    def test_delayed_check_cannot_restart_an_active_download(self):
        manifest = self.manifest()
        checking, release_check, download_started = (threading.Event() for _ in range(3))
        result = []

        def delayed_response(url):
            checking.set()
            if not release_check.wait(5):
                raise TimeoutError()
            return io.BytesIO(json.dumps(manifest).encode())

        with patch.object(updater.pal, 'is_macos', return_value=False), \
             patch.object(updater, 'STATE', {'state': 'available'}), \
             patch.object(updater, 'RELEASE', updater.parse_manifest(manifest)), \
             patch.object(updater, '_open', side_effect=delayed_response), \
             patch.object(updater, '_download', side_effect=lambda *args: download_started.set()) as download:
            checker = threading.Thread(target=lambda: result.append(updater.check()), daemon=True)
            checker.start()
            try:
                self.assertTrue(checking.wait(5))
                self.assertEqual(updater.start_download()['state'], 'downloading')
                self.assertTrue(download_started.wait(5))
            finally:
                release_check.set()
                checker.join(5)
            self.assertEqual(result[0]['state'], 'downloading')
            self.assertEqual(updater.start_download()['state'], 'downloading')
            download.assert_called_once()

    def test_check_keeps_verified_file_for_same_release_or_offline(self):
        manifest = self.manifest()
        release = updater.parse_manifest(manifest)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, 'installer.exe')
            path.write_bytes(b'installer')
            with patch.object(updater.pal, 'is_macos', return_value=False), \
                 patch.object(updater, 'STATE', {'state': 'downloaded', 'path': str(path)}), \
                 patch.object(updater, 'RELEASE', release), \
                 patch.object(updater, '_open', side_effect=[io.BytesIO(json.dumps(manifest).encode()), OSError()]):
                self.assertEqual(updater.check()['state'], 'downloaded')
                self.assertEqual(updater.check()['path'], str(path))
                self.assertEqual(updater.RELEASE['sha256'], release['sha256'])

    def test_corrupt_download_is_not_saved(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(updater,'_open',return_value=io.BytesIO(b'corrupt!!')):
            updater._download(updater.parse_manifest(self.manifest()),tmp)
            self.assertEqual(updater.status()['state'],'error')
            self.assertEqual(list(Path(tmp).iterdir()),[])

    def test_only_authenticated_local_owner_can_start_download(self):
        self.assertEqual(support.call('/api/update/download', {})[0],403)
        self.assertEqual(support.call('/api/update/download', {}, owner=True,
                                      headers={'X-Forwarded-For':'10.0.0.2'})[0],403)
        with patch.object(updater,'start_download',return_value={'state':'downloading'}):
            self.assertEqual(support.call('/api/update/download', {}, owner=True)[0],200)

    def test_install_revalidates_and_targets_current_desktop_directory(self):
        payload=b'verified-installer'
        release=updater.parse_manifest(self.manifest(payload))
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp,'My AnY');folder.mkdir()
            core=folder/'AnYCore.exe';core.write_bytes(b'core')
            (folder/'AnY.exe').write_bytes(b'shell')
            installer=Path(tmp,'AnY-Setup-99.0.0.exe');installer.write_bytes(payload)
            old_state=dict(updater.STATE);old_release=updater.RELEASE
            self.addCleanup(lambda: (updater.STATE.clear(),updater.STATE.update(old_state),setattr(updater,'RELEASE',old_release)))
            updater.STATE.update(state='downloaded',path=str(installer));updater.RELEASE=release
            with patch.object(updater.sys,'platform','win32'), patch.object(updater.sys,'frozen',True,create=True), \
                 patch.object(updater.pal, '_impl', _win32), \
                 patch.object(updater.sys,'executable',str(core)), patch.object(updater.subprocess,'Popen') as launch, \
                 patch.object(updater,'_watch_install'):
                self.assertEqual(updater.start_install(lambda: True)['state'],'installing')
                args=launch.call_args.args[0]
                self.assertIn('-EncodedCommand',args)
                env=launch.call_args.kwargs['env']
                self.assertEqual(Path(env['ANY_UPDATE_DIRECTORY']),folder.resolve())
                self.assertEqual(env['ANY_UPDATE_INSTALLER'],str(installer))
                self.assertIn('/NOFORCECLOSEAPPLICATIONS',updater._INSTALL_HELPER)
                self.assertIn('Start-Process -FilePath $shellPath',updater._INSTALL_HELPER)
                updater.STATE['state']='downloaded';installer.write_bytes(b'altered-installer!')
                with self.assertRaisesRegex(ValueError,'更改|校验'):
                    updater.start_install(lambda: True)
                self.assertEqual(launch.call_count,1)
                installer.write_bytes(payload)
                updater.STATE['state']='downloaded'
                with self.assertRaisesRegex(ValueError,'安全退出'):
                    updater.start_install(lambda: False)
                launch.return_value.terminate.assert_called_once()
                self.assertEqual(updater.STATE['state'],'downloaded')

    def test_electron_layout_install_targets_application_root(self):
        payload=b'verified-electron-installer'
        release=updater.parse_manifest(self.manifest(payload))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp,'AnY Electron');root.mkdir()
            (root/'AnY.exe').write_bytes(b'shell')
            core_dir=root/'resources'/'core';core_dir.mkdir(parents=True)
            core=core_dir/'AnYCore.exe';core.write_bytes(b'core')
            installer=Path(tmp,'AnY-Setup-99.0.0.exe');installer.write_bytes(payload)
            old_state=dict(updater.STATE);old_release=updater.RELEASE
            self.addCleanup(lambda: (updater.STATE.clear(),updater.STATE.update(old_state),setattr(updater,'RELEASE',old_release)))
            updater.STATE.update(state='downloaded',path=str(installer));updater.RELEASE=release
            with patch.object(updater.sys,'platform','win32'), patch.object(updater.sys,'frozen',True,create=True), \
                 patch.object(updater.pal, '_impl', _win32), \
                 patch.object(updater.sys,'executable',str(core)), patch.object(updater.subprocess,'Popen') as launch, \
                 patch.object(updater,'_watch_install'):
                self.assertTrue(updater.can_install())
                self.assertEqual(updater.start_install(lambda: True)['state'],'installing')
                env=launch.call_args.kwargs['env']
                self.assertEqual(Path(env['ANY_UPDATE_DIRECTORY']),root.resolve())
                self.assertEqual(env['ANY_UPDATE_CORE_EXECUTABLE'],str(core.resolve()))
            # Portable builds unpack to a temporary directory, so overwriting them never updates the real program.
            with patch.dict('os.environ',{'PORTABLE_EXECUTABLE_DIR':str(root)}), \
                 patch.object(updater.sys,'platform','win32'), patch.object(updater.sys,'frozen',True,create=True), \
                 patch.object(updater.sys,'executable',str(core)):
                self.assertFalse(updater.can_install())
                with self.assertRaisesRegex(ValueError,'Windows 桌面版'):
                    updater.start_install(lambda: True)

    def test_install_requires_local_owner_and_idle(self):
        self.assertEqual(support.call('/api/update/install', {})[0],403)
        self.assertEqual(support.call('/api/update/install', {}, owner=True,
                                      headers={'X-Forwarded-For':'10.0.0.2'})[0],403)
        with patch('bridge.web.R.rooms.listing',return_value=[{'running':['codex']}]), \
             patch.object(updater,'start_install') as launch:
            self.assertEqual(support.call('/api/update/install', {}, owner=True)[0],409)
            launch.assert_not_called()

    def test_automatic_install_waits_if_tasks_are_running(self):
        release=updater.parse_manifest(self.manifest())
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(updater,'_open',return_value=io.BytesIO(b'installer')), \
             patch.object(updater,'start_install') as launch:
            updater._download(release,tmp,auto_install=True,busy=lambda:True)
            result=updater.status()
            self.assertEqual(result['state'],'downloaded')
            self.assertIn('运行',result['error'])
            self.assertTrue(Path(result['path']).is_file())
            launch.assert_not_called()

    def test_install_failure_is_available_for_retry(self):
        from unittest.mock import Mock
        old=dict(updater.STATE)
        self.addCleanup(lambda: (updater.STATE.clear(),updater.STATE.update(old)))
        updater.STATE.update(state='installing',error='')
        updater._watch_install(Mock(wait=Mock(return_value=1)))
        self.assertEqual(updater.status()['state'],'downloaded')
        self.assertIn('安装未完成',updater.status()['error'])

    def test_update_shutdown_does_not_stop_busy_rooms(self):
        from bridge import web
        from unittest.mock import Mock
        with patch.object(web.R.rooms,'listing',return_value=[{'running':['codex']}]), \
             patch.object(web,'stop_application') as stop:
            self.assertFalse(web.stop_idle_for_update(Mock()))
            stop.assert_not_called()

    def test_parallel_range_download_retries_and_verifies(self):
        import threading
        payload = b'0123456789abcdef' * (128 * 1024)  # 2 MiB >= RANGE_THRESHOLD
        release = updater.parse_manifest(self.manifest(payload))
        attempts: dict[int, int] = {}
        attempt_lock = threading.Lock()

        class _RangeResp(io.BytesIO):
            def __init__(self, body: bytes, start: int, end: int, total: int):
                super().__init__(body)
                self.status = 206
                self.headers = {'Content-Range': f'bytes {start}-{end}/{total}'}

        def fake_open(url, headers=None):
            self.assertEqual(url, release['url'])
            header = (headers or {}).get('Range', '')
            self.assertTrue(header.startswith('bytes='))
            start_s, end_s = header[len('bytes='):].split('-')
            start, end = int(start_s), int(end_s)
            with attempt_lock:
                attempts[end] = attempts.get(end, 0) + 1
                hit = attempts[end]
            body = payload[start:end + 1]
            # Simulate a dropped connection mid-slice on the first attempt of slice 2.
            if start > 0 and hit == 1 and len(body) > 1024:
                body = body[:1024]
            return _RangeResp(body, start, end, len(payload))

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(updater, '_open', side_effect=fake_open), \
             patch.object(updater.time, 'sleep'):
            updater._download(release, tmp)
            result = updater.status()
            self.assertEqual(result['state'], 'downloaded')
            self.assertEqual(Path(result['path']).read_bytes(), payload)
            self.assertFalse(list(Path(tmp).glob('*.tmp')))

    def test_large_download_falls_back_when_server_returns_200(self):
        payload = b'single-stream-' * (96 * 1024)
        release = updater.parse_manifest(self.manifest(payload))

        class _FullResp(io.BytesIO):
            status = 200
            headers = {}

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(updater, '_open', return_value=_FullResp(payload)) as opener:
            updater._download(release, tmp)
            self.assertEqual(opener.call_count, 1)
            result = updater.status()
            self.assertEqual(result['state'], 'downloaded')
            self.assertEqual(Path(result['path']).read_bytes(), payload)

    def test_microsoft_store_managed_update_endpoints(self):
        import os
        with patch('bridge.web.pal.is_msix_packaged', return_value=True), \
             patch.dict(os.environ, {'ANY_STORE_URL': 'https://apps.microsoft.com/detail/9NZST5K4R2LT'}):
            code, body = support.call('/api/update/check', owner=True)
            self.assertEqual(code, 200)
            self.assertEqual(body['state'], 'store_managed')
            self.assertEqual(body['channel'], 'microsoft_store')
            self.assertFalse(body['can_install'])
            self.assertEqual(body['store_url'], 'https://apps.microsoft.com/detail/9NZST5K4R2LT')

            code, status_body = support.call('/api/update/status', owner=True)
            self.assertEqual(code, 200)
            self.assertEqual(status_body['state'], 'store_managed')

            code, dl_body = support.call('/api/update/download', {}, owner=True)
            self.assertEqual(code, 409)
            self.assertIn('Microsoft Store', dl_body['error'])

            code, inst_body = support.call('/api/update/install', {}, owner=True)
            self.assertEqual(code, 409)
            self.assertIn('Microsoft Store', inst_body['error'])

    def _make_bundle_zip(self, *, version: str = '99.0.1', runtime_abi: int = 1, api_revision: int = 3,
                         extra_entries: dict[str, bytes] | None = None, corrupt_checksum: bool = False) -> bytes:
        import zipfile
        files: dict[str, bytes] = {
            'index.html': b'<html><body>AnY Updated</body></html>',
            'static/app.js': b'console.log("updated");',
            'bridge/__init__.py': b'',
            'bridge/version.py': (
                f'VERSION = "{version}"\nCLI_VERSION = "2.8.55"\nAPI_REVISION = {api_revision}\nRUNTIME_ABI = {runtime_abi}\n'
            ).encode('utf-8'),
        }
        meta = {'app': 'AnY', 'version': version, 'api_revision': api_revision, 'runtime_abi': runtime_abi}
        files['BUNDLE.json'] = (json.dumps(meta, indent=2) + '\n').encode('utf-8')
        checksums = {k: hashlib.sha256(v).hexdigest() for k, v in sorted(files.items())}
        if corrupt_checksum:
            checksums['index.html'] = '0' * 64
        files['CHECKSUMS.json'] = (json.dumps(checksums, indent=2) + '\n').encode('utf-8')
        if extra_entries:
            files.update(extra_entries)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for name, data in sorted(files.items()):
                zf.writestr(name, data)
        return buf.getvalue()

    def test_pal_bundle_install_root_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'data'
            core = root / 'resources' / 'core' / 'AnYCore.exe'
            core.parent.mkdir(parents=True)
            core.write_bytes(b'core')
            (root / 'AnY.exe').write_bytes(b'shell')
            self.assertEqual(
                updater.pal.bundle_install_root(
                    frozen=False, executable=str(core), platform='win32', environ={}, log_dir=str(data_dir)
                ),
                (None, 'source'),
            )
            self.assertEqual(
                updater.pal.bundle_install_root(
                    frozen=True, executable=str(core), platform='win32', environ={}, log_dir=str(data_dir)
                ),
                ((data_dir / 'app').resolve(), 'windows_electron'),
            )
            portable = root / 'AnY-Portable.exe'
            portable.write_bytes(b'portable')
            self.assertEqual(
                updater.pal.bundle_install_root(
                    frozen=True, executable=str(portable), platform='win32', environ={}, log_dir=str(data_dir)
                ),
                ((data_dir / 'app').resolve(), 'portable'),
            )
            mac_core = root / 'AnY.app' / 'Contents' / 'Resources' / 'core' / 'AnYCore'
            mac_core.parent.mkdir(parents=True)
            mac_core.write_bytes(b'mac-core')
            self.assertEqual(
                updater.pal.bundle_install_root(
                    frozen=True, executable=str(mac_core), platform='darwin', environ={}, log_dir=str(data_dir)
                ),
                ((data_dir / 'app').resolve(), 'macos_electron'),
            )
            self.assertEqual(
                updater.pal.bundle_install_root(
                    frozen=True,
                    executable=str(core),
                    platform='win32',
                    environ={'ANY_DISTRIBUTION_CHANNEL': 'microsoft_store'},
                    log_dir=str(data_dir),
                ),
                (None, 'msix'),
            )

    def test_parse_manifest_supports_bundle_and_portable_and_validates_urls(self):
        bundle_bytes = b'bundle-zip'
        portable_bytes = b'portable-exe'
        manifest = dict(
            self.manifest(),
            runtime_abi=1,
            portable={
                'version': '99.0.0',
                'url': updater.DOWNLOAD_ROOT + 'AnY-Portable-99.0.0.exe',
                'sha256': hashlib.sha256(portable_bytes).hexdigest(),
                'size': len(portable_bytes),
            },
            bundle={
                'version': '99.0.1',
                'api_revision': 3,
                'runtime_abi': 1,
                'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                'sha256': hashlib.sha256(bundle_bytes).hexdigest(),
                'size': len(bundle_bytes),
                'notes': 'bundle note',
            },
        )
        parsed = updater.parse_manifest(manifest)
        self.assertEqual(parsed['bundle']['version'], '99.0.1')
        self.assertEqual(parsed['portable']['version'], '99.0.0')

        bad_bundle = json.loads(json.dumps(manifest))
        bad_bundle['bundle']['url'] = 'https://evil.test/AnY-App-99.0.1.zip'
        with self.assertRaises(ValueError):
            updater.parse_manifest(bad_bundle)

        bad_portable = json.loads(json.dumps(manifest))
        bad_portable['portable']['url'] = updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe'
        with self.assertRaises(ValueError):
            updater.parse_manifest(bad_portable)

    def test_check_selects_bundle_when_runtime_abi_matches_and_falls_back_when_mismatched(self):
        bundle_bytes = self._make_bundle_zip(version='99.0.1', runtime_abi=updater.RUNTIME_ABI)
        portable_bytes = b'portable-exe'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'data'
            core = root / 'resources' / 'core' / 'AnYCore.exe'
            core.parent.mkdir(parents=True)
            core.write_bytes(b'core')
            (root / 'AnY.exe').write_bytes(b'shell')
            manifest = {
                'app': 'AnY',
                'version': updater.VERSION,
                'url': updater.DOWNLOAD_ROOT + f'AnY-Setup-{updater.VERSION}.exe',
                'sha256': 'a' * 64,
                'size': 1024,
                'runtime_abi': updater.RUNTIME_ABI,
                'bundle': {
                    'version': '99.0.1',
                    'api_revision': updater.API_REVISION,
                    'runtime_abi': updater.RUNTIME_ABI,
                    'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                    'sha256': hashlib.sha256(bundle_bytes).hexdigest(),
                    'size': len(bundle_bytes),
                    'notes': 'lightweight bundle',
                },
            }
            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.sys, 'executable', str(core)), \
                 patch.object(updater, 'STATE', {'state': 'idle'}), \
                 patch.object(updater, 'RELEASE', None), \
                 patch('bridge.common.LOG_DIR', str(data_dir)), \
                 patch.object(updater, '_open', return_value=io.BytesIO(json.dumps(manifest).encode())):
                res = updater.check()
                self.assertEqual(res['state'], 'available')
                self.assertEqual(res['update_mode'], 'bundle')
                self.assertEqual(res['latest'], '99.0.1')
                self.assertTrue(res['can_install'])
                self.assertTrue(res['hot_restart'])

            # Mismatched runtime_abi + Portable binary -> full fallback targeting portable exe.
            portable = root / 'AnY-Portable.exe'
            portable.write_bytes(b'portable')
            full_manifest = {
                'app': 'AnY',
                'version': '99.0.0',
                'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe',
                'sha256': 'b' * 64,
                'size': 2048,
                'runtime_abi': updater.RUNTIME_ABI + 1,
                'portable': {
                    'version': '99.0.0',
                    'url': updater.DOWNLOAD_ROOT + 'AnY-Portable-99.0.0.exe',
                    'sha256': hashlib.sha256(portable_bytes).hexdigest(),
                    'size': len(portable_bytes),
                },
                'bundle': {
                    'version': '99.0.0',
                    'api_revision': updater.API_REVISION,
                    'runtime_abi': updater.RUNTIME_ABI + 1,
                    'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.0.zip',
                    'sha256': hashlib.sha256(bundle_bytes).hexdigest(),
                    'size': len(bundle_bytes),
                },
            }
            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.sys, 'executable', str(portable)), \
                 patch.object(updater, 'STATE', {'state': 'idle'}), \
                 patch.object(updater, 'RELEASE', None), \
                 patch('bridge.common.LOG_DIR', str(data_dir)), \
                 patch.object(updater, '_open', return_value=io.BytesIO(json.dumps(full_manifest).encode())):
                res_full = updater.check()
                self.assertEqual(res_full['state'], 'available')
                self.assertEqual(res_full['update_mode'], 'full')
                self.assertTrue(res_full['portable_exe'])
                self.assertEqual(res_full['size'], len(portable_bytes))
                self.assertTrue(res_full['can_install'])

    def test_bundle_download_extract_rejects_traversal_and_writes_complete_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / 'data' / 'app'
            bad_zip = self._make_bundle_zip(extra_entries={'../escape.txt': b'evil'})
            bad_release = {
                'version': '99.0.1',
                'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                'sha256': hashlib.sha256(bad_zip).hexdigest(),
                'size': len(bad_zip),
                'update_mode': 'bundle',
                'bundle_runtime_abi': updater.RUNTIME_ABI,
                'app_dir': str(app_dir),
            }
            with patch.object(updater, 'STATE', {'state': 'downloading'}), \
                 patch.object(updater, '_open', return_value=io.BytesIO(bad_zip)):
                updater._download(bad_release, str(app_dir))
                self.assertEqual(updater.status()['state'], 'error')
                self.assertFalse((Path(tmp) / 'data' / 'escape.txt').exists())

            good_zip = self._make_bundle_zip(version='99.0.1', runtime_abi=updater.RUNTIME_ABI)
            good_sha = hashlib.sha256(good_zip).hexdigest()
            good_release = dict(
                bad_release,
                sha256=good_sha,
                size=len(good_zip),
            )
            with patch.object(updater, 'STATE', {'state': 'downloading'}), \
                 patch.object(updater, '_open', return_value=io.BytesIO(good_zip)):
                updater._download(good_release, str(app_dir))
                st = updater.status()
                self.assertEqual(st['state'], 'downloaded')
                gen_dir = Path(st['path'])
                self.assertTrue((gen_dir / '.complete').is_file())
                self.assertEqual((gen_dir / '.complete').read_text(encoding='utf-8').strip(), good_sha)

    def test_bundle_start_install_sets_state_pending_and_restarting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'data'
            app_dir = data_dir / 'app'
            core = root / 'resources' / 'core' / 'AnYCore.exe'
            core.parent.mkdir(parents=True)
            core.write_bytes(b'core')
            (root / 'AnY.exe').write_bytes(b'shell')

            good_zip = self._make_bundle_zip(version='99.0.1', runtime_abi=updater.RUNTIME_ABI)
            good_sha = hashlib.sha256(good_zip).hexdigest()
            release = {
                'version': '99.0.1',
                'api_revision': updater.API_REVISION,
                'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                'sha256': good_sha,
                'size': len(good_zip),
                'update_mode': 'bundle',
                'bundle_runtime_abi': updater.RUNTIME_ABI,
                'hot_restart': True,
                'bundle_mode': 'windows_electron',
                'app_dir': str(app_dir),
            }
            old_state = dict(updater.STATE)
            old_release = updater.RELEASE
            self.addCleanup(lambda: (updater.STATE.clear(), updater.STATE.update(old_state), setattr(updater, 'RELEASE', old_release)))
            updater.STATE.update(state='downloading', update_mode='bundle', hot_restart=True)
            updater.RELEASE = release
            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.sys, 'executable', str(core)), \
                 patch.dict('os.environ', {'ROUNDTABLE_OWNER_LIFECYCLE': '1'}), \
                 patch('bridge.common.LOG_DIR', str(data_dir)), \
                 patch.object(updater, '_open', return_value=io.BytesIO(good_zip)):
                updater._download(release, str(app_dir))
                self.assertEqual(updater.status()['state'], 'downloaded')
                res = updater.start_install(lambda: True)
                self.assertEqual(res['state'], 'restarting')
                saved = json.loads((app_dir / 'state.json').read_text(encoding='utf-8'))
                self.assertEqual(saved['active']['version'], '99.0.1')
                self.assertEqual(saved['pending']['dir'], saved['active']['dir'])
                self.assertEqual(saved['pending']['attempts'], 0)

    def test_make_update_manifest_writes_bundle_and_portable_fields(self):
        script = Path(__file__).resolve().parents[1] / 'packaging' / 'make_update_manifest.py'
        spec = importlib.util.spec_from_file_location('any_manifest_generator', script)
        self.assertIsNotNone(spec)
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'dist').mkdir()
            (root / 'website').mkdir()
            (root / 'bridge').mkdir()
            (root / 'pyproject.toml').write_text('[project]\nversion = "99.0.0"\n', encoding='utf-8')
            (root / 'bridge' / 'version.py').write_text(
                'VERSION = "99.0.0"\nCLI_VERSION = "2.8.55"\nAPI_REVISION = 3\nRUNTIME_ABI = 1\n',
                encoding='utf-8',
            )
            (root / 'dist' / 'AnY-Setup-99.0.0.exe').write_bytes(b'setup-installer')
            (root / 'dist' / 'AnY-Portable-99.0.0.exe').write_bytes(b'portable-exe')
            (root / 'dist' / 'AnY-App-99.0.0.zip').write_bytes(b'bundle-zip')
            with patch.object(generator, 'ROOT', root), patch.object(sys, 'argv', ['make_update_manifest.py']):
                generator.main()
            generated = json.loads((root / 'website' / 'update.json').read_text(encoding='utf-8'))
            parsed = updater.parse_manifest(generated)
            self.assertEqual(parsed['runtime_abi'], 1)
            self.assertEqual(parsed['portable']['url'], updater.DOWNLOAD_ROOT + 'AnY-Portable-99.0.0.exe')
            self.assertEqual(parsed['bundle']['url'], updater.DOWNLOAD_ROOT + 'AnY-App-99.0.0.zip')

    def test_make_update_manifest_bundle_only_preserves_base_installer_fields(self):
        script = Path(__file__).resolve().parents[1] / 'packaging' / 'make_update_manifest.py'
        spec = importlib.util.spec_from_file_location('any_manifest_generator', script)
        self.assertIsNotNone(spec)
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'dist').mkdir()
            (root / 'website').mkdir()
            (root / 'bridge').mkdir()
            base_manifest = {
                'app': 'AnY',
                'version': '98.0.0',
                'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-98.0.0.exe',
                'sha256': hashlib.sha256(b'base-setup').hexdigest(),
                'size': 10,
                'notes': 'base release',
                'runtime_abi': 1,
                'windows_release': 'v98.0.0',
                'macos_version': '98.0.0',
                'macos_release': 'v98.0.0',
                'portable': {
                    'version': '98.0.0',
                    'url': updater.DOWNLOAD_ROOT + 'AnY-Portable-98.0.0.exe',
                    'sha256': hashlib.sha256(b'base-portable').hexdigest(),
                    'size': 13,
                },
            }
            (root / 'website' / 'update.json').write_text(json.dumps(base_manifest), encoding='utf-8')
            (root / 'pyproject.toml').write_text('[project]\nversion = "99.0.1"\n', encoding='utf-8')
            (root / 'bridge' / 'version.py').write_text(
                'VERSION = "99.0.1"\nCLI_VERSION = "2.8.55"\nAPI_REVISION = 3\nRUNTIME_ABI = 1\n',
                encoding='utf-8',
            )
            (root / 'dist' / 'AnY-App-99.0.1.zip').write_bytes(b'new-bundle-zip')
            with patch.object(generator, 'ROOT', root), \
                 patch.object(sys, 'argv', ['make_update_manifest.py', '--bundle-only', '--notes', 'hotfix']):
                generator.main()
            generated = json.loads((root / 'website' / 'update.json').read_text(encoding='utf-8'))
            self.assertEqual(generated['version'], '98.0.0')
            self.assertEqual(generated['windows_release'], 'v98.0.0')
            self.assertEqual(generated['portable']['version'], '98.0.0')
            parsed = updater.parse_manifest(generated)
            self.assertEqual(parsed['bundle']['version'], '99.0.1')
            self.assertEqual(parsed['bundle']['notes'], 'hotfix')

    def test_check_after_bundle_update_preserves_bundle_latest_as_current(self):
        bundle_bytes = self._make_bundle_zip(version='99.0.1', runtime_abi=updater.RUNTIME_ABI)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'data'
            core = root / 'resources' / 'core' / 'AnYCore.exe'
            core.parent.mkdir(parents=True)
            core.write_bytes(b'core')
            (root / 'AnY.exe').write_bytes(b'shell')
            manifest = {
                'app': 'AnY',
                'version': '99.0.0',
                'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe',
                'sha256': 'a' * 64,
                'size': 1024,
                'runtime_abi': updater.RUNTIME_ABI,
                'bundle': {
                    'version': '99.0.1',
                    'api_revision': updater.API_REVISION,
                    'runtime_abi': updater.RUNTIME_ABI,
                    'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                    'sha256': hashlib.sha256(bundle_bytes).hexdigest(),
                    'size': len(bundle_bytes),
                    'notes': 'bundle current',
                },
            }
            with patch.object(updater, 'VERSION', '99.0.1'), \
                 patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.sys, 'executable', str(core)), \
                 patch.object(updater, 'STATE', {'state': 'idle'}), \
                 patch.object(updater, 'RELEASE', None), \
                 patch('bridge.common.LOG_DIR', str(data_dir)), \
                 patch.object(updater, '_open', return_value=io.BytesIO(json.dumps(manifest).encode())):
                res = updater.check()
                self.assertEqual(res['state'], 'current')
                self.assertEqual(res['current'], '99.0.1')
                self.assertEqual(res['latest'], '99.0.1')

    def test_make_update_manifest_rejects_version_mismatch_between_pyproject_and_bridge(self):
        script = Path(__file__).resolve().parents[1] / 'packaging' / 'make_update_manifest.py'
        spec = importlib.util.spec_from_file_location('any_manifest_generator', script)
        self.assertIsNotNone(spec)
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'dist').mkdir()
            (root / 'website').mkdir()
            (root / 'bridge').mkdir()
            (root / 'pyproject.toml').write_text('[project]\nversion = "99.0.1"\n', encoding='utf-8')
            (root / 'bridge' / 'version.py').write_text('VERSION = "99.0.0"\nAPI_REVISION = 3\nRUNTIME_ABI = 1\n', encoding='utf-8')
            (root / 'dist' / 'AnY-Setup-99.0.1.exe').write_bytes(b'x')
            with patch.object(generator, 'ROOT', root), patch.object(sys, 'argv', ['make_update_manifest.py']):
                with self.assertRaises(RuntimeError):
                    generator.main()

    def test_stop_idle_for_update_abort_reverts_bundle_state(self):
        from bridge import web
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'data'
            app_dir = data_dir / 'app'
            core = root / 'resources' / 'core' / 'AnYCore.exe'
            core.parent.mkdir(parents=True)
            core.write_bytes(b'core')
            (root / 'AnY.exe').write_bytes(b'shell')

            good_zip = self._make_bundle_zip(version='99.0.1', runtime_abi=updater.RUNTIME_ABI)
            good_sha = hashlib.sha256(good_zip).hexdigest()
            release = {
                'version': '99.0.1',
                'api_revision': updater.API_REVISION,
                'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                'sha256': good_sha,
                'size': len(good_zip),
                'update_mode': 'bundle',
                'bundle_runtime_abi': updater.RUNTIME_ABI,
                'hot_restart': True,
                'bundle_mode': 'windows_electron',
                'app_dir': str(app_dir),
            }
            old_state = dict(updater.STATE)
            old_release = updater.RELEASE
            self.addCleanup(lambda: (updater.STATE.clear(), updater.STATE.update(old_state), setattr(updater, 'RELEASE', old_release)))
            updater.STATE.update(state='downloading', update_mode='bundle', hot_restart=True)
            updater.RELEASE = release

            aborted_callbacks = []

            def fake_stop_idle(on_abort=None):
                aborted_callbacks.append(on_abort)
                return True

            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.sys, 'executable', str(core)), \
                 patch.dict('os.environ', {'ROUNDTABLE_OWNER_LIFECYCLE': '1'}), \
                 patch('bridge.common.LOG_DIR', str(data_dir)), \
                 patch.object(updater, '_open', return_value=io.BytesIO(good_zip)):
                updater._download(release, str(app_dir))
                res = updater.start_install(lambda on_abort=None: fake_stop_idle(on_abort))
                self.assertEqual(res['state'], 'restarting')
                self.assertEqual(len(aborted_callbacks), 1)
                self.assertIsNotNone(aborted_callbacks[0])
                aborted_callbacks[0]()
                self.assertEqual(updater.status()['state'], 'downloaded')
                self.assertFalse((app_dir / 'state.json').exists() and json.loads((app_dir / 'state.json').read_text(encoding='utf-8')).get('active'))

            # Also test web.stop_idle_for_update invokes on_abort if a room becomes busy before shutdown acquires locks.
            busy_room = Mock()
            busy_room.lock = threading.RLock()
            busy_room.state = {'running': True}
            busy_room.pending = []
            aborted_event = threading.Event()
            with patch.object(web.R.rooms, 'listing', return_value=[{'running': [], 'queued': 0}]), \
                 patch.object(web.R.rooms, 'all', return_value=[busy_room]):
                self.assertTrue(web.stop_idle_for_update(Mock(), on_abort=aborted_event.set))
                self.assertTrue(aborted_event.wait(2))

    def test_portable_electron_core_uses_owner_hot_restart_without_relaunch_helper(self):
        bundle_bytes = self._make_bundle_zip(version='99.0.1', runtime_abi=updater.RUNTIME_ABI)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'portable-data'
            app_dir = data_dir / 'app'
            core = root / 'temp-unpack' / 'resources' / 'core' / 'AnYCore.exe'
            core.parent.mkdir(parents=True)
            core.write_bytes(b'core')

            manifest = dict(
                self.manifest(),
                runtime_abi=updater.RUNTIME_ABI,
                bundle={
                    'version': '99.0.1',
                    'api_revision': updater.API_REVISION,
                    'runtime_abi': updater.RUNTIME_ABI,
                    'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                    'sha256': hashlib.sha256(bundle_bytes).hexdigest(),
                    'size': len(bundle_bytes),
                    'notes': 'bundle note',
                },
            )
            old_state = dict(updater.STATE)
            old_release = updater.RELEASE
            self.addCleanup(lambda: (updater.STATE.clear(), updater.STATE.update(old_state), setattr(updater, 'RELEASE', old_release)))

            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.sys, 'executable', str(core)), \
                 patch.dict('os.environ', {
                     'PORTABLE_EXECUTABLE_DIR': str(root),
                     'ROUNDTABLE_OWNER_LIFECYCLE': '1',
                 }, clear=False), \
                 patch('bridge.common.LOG_DIR', str(data_dir)), \
                 patch.object(updater, '_open', return_value=io.BytesIO(bundle_bytes)), \
                 patch.object(updater.pal, 'launch_hidden_powershell') as relaunch_mock:
                selected = updater._select_release(updater.parse_manifest(manifest), macos=False)
                self.assertEqual(selected['update_mode'], 'bundle')
                self.assertTrue(selected['hot_restart'])
                updater.RELEASE = selected
                updater.STATE.update(state='downloading', update_mode='bundle', hot_restart=True)
                updater._download(selected, str(app_dir))
                res = updater.start_install(lambda on_abort=None: True)
                self.assertEqual(res['state'], 'restarting')
                relaunch_mock.assert_not_called()

    def test_windows_installers_and_relaunch_strip_stale_active_bundle_dir(self):
        payload = b'verified-installer-payload'
        release = updater.parse_manifest(self.manifest(payload))
        bundle_bytes = self._make_bundle_zip(version='99.0.1', runtime_abi=updater.RUNTIME_ABI)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Windows Electron installer update
            elec_root = root / 'AnY Electron'
            elec_root.mkdir()
            (elec_root / 'AnY.exe').write_bytes(b'shell')
            core_dir = elec_root / 'resources' / 'core'
            core_dir.mkdir(parents=True)
            core = core_dir / 'AnYCore.exe'
            core.write_bytes(b'core')
            installer = root / 'AnY-Setup-99.0.0.exe'
            installer.write_bytes(payload)
            old_state = dict(updater.STATE)
            old_release = updater.RELEASE
            self.addCleanup(lambda: (updater.STATE.clear(), updater.STATE.update(old_state), setattr(updater, 'RELEASE', old_release)))

            updater.STATE.update(state='downloaded', path=str(installer))
            updater.RELEASE = release
            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.pal, '_impl', _win32), \
                 patch.object(updater.sys, 'executable', str(core)), \
                 patch.dict('os.environ', {'ANY_ACTIVE_BUNDLE_DIR': str(root / 'stale-bundle')}, clear=False), \
                 patch.object(updater.subprocess, 'Popen') as launch, \
                 patch.object(updater, '_watch_install'):
                self.assertEqual(updater.start_install(lambda: True)['state'], 'installing')
                self.assertNotIn('ANY_ACTIVE_BUNDLE_DIR', launch.call_args.kwargs['env'])

            # 2. Windows Portable full exe update
            port_dir = root / 'AnY Portable'
            port_dir.mkdir()
            port_exe = port_dir / 'AnY-Portable.exe'
            port_exe.write_bytes(b'old-portable')
            port_new = root / 'AnY-Portable-99.0.0.exe'
            port_new.write_bytes(payload)
            port_release = {
                'version': '99.0.0',
                'portable_exe': True,
                'sha256': hashlib.sha256(payload).hexdigest(),
                'size': len(payload),
            }
            updater.STATE.update(state='downloaded', path=str(port_new))
            updater.RELEASE = port_release
            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.pal, '_impl', _win32), \
                 patch.object(updater.sys, 'executable', str(port_exe)), \
                 patch('bridge.common.LOG_DIR', str(port_dir / 'data')), \
                 patch.dict('os.environ', {'ANY_ACTIVE_BUNDLE_DIR': str(root / 'stale-bundle')}, clear=False), \
                 patch.object(updater.subprocess, 'Popen') as launch, \
                 patch.object(updater, '_watch_install'):
                self.assertEqual(updater.start_install(lambda: True)['state'], 'installing')
                self.assertNotIn('ANY_ACTIVE_BUNDLE_DIR', launch.call_args.kwargs['env'])

            # 3. Windows Portable bundle hot-relaunch
            port_data = port_dir / 'data'
            port_app = port_data / 'app'
            bundle_release = {
                'version': '99.0.1',
                'update_mode': 'bundle',
                'url': updater.DOWNLOAD_ROOT + 'AnY-App-99.0.1.zip',
                'sha256': hashlib.sha256(bundle_bytes).hexdigest(),
                'size': len(bundle_bytes),
                'runtime_abi': updater.RUNTIME_ABI,
                'api_revision': updater.API_REVISION,
            }
            updater.RELEASE = bundle_release
            updater.STATE.update(state='downloading', update_mode='bundle')
            with patch.object(updater.sys, 'platform', 'win32'), \
                 patch.object(updater.sys, 'frozen', True, create=True), \
                 patch.object(updater.pal, '_impl', _win32), \
                 patch.object(updater.sys, 'executable', str(port_exe)), \
                 patch('bridge.common.LOG_DIR', str(port_data)), \
                 patch.dict('os.environ', {'ANY_ACTIVE_BUNDLE_DIR': str(root / 'stale-bundle')}, clear=False), \
                 patch.object(updater, '_open', return_value=io.BytesIO(bundle_bytes)), \
                 patch.object(updater.subprocess, 'Popen') as launch, \
                 patch.object(updater, '_watch_install'):
                updater._download(bundle_release, str(port_app))
                self.assertEqual(updater.start_install(lambda on_abort=None: True)['state'], 'restarting')
                self.assertNotIn('ANY_ACTIVE_BUNDLE_DIR', launch.call_args.kwargs['env'])


if __name__ == '__main__':
    unittest.main()
