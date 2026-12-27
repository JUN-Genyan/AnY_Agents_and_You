"""Tests for blockmap differential generation, reconstruction, and updater integration."""
from __future__ import annotations

import gzip
import hashlib
import io
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge import blockmap, updater


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(body)
        self.status = status
        self.headers = headers or {}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args) -> bool:
        return False


def _random_bytes(seed: int, size: int) -> bytes:
    rng = random.Random(seed)
    return rng.randbytes(size)


class BlockmapEngineTests(unittest.TestCase):
    def test_roundtrip_and_shifted_insertion_reuse(self):
        old_data = _random_bytes(1, 2 * 1024 * 1024)
        # Insert 17,329 bytes near the start and modify one chunk in the middle.
        prefix = _random_bytes(2, 17329)
        mid = len(old_data) // 2
        new_data = prefix + old_data[:mid] + _random_bytes(3, 65536) + old_data[mid + 65536 :]
        new_sha = hashlib.sha256(new_data).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            old_path = Path(tmp) / 'AnY-Setup-2.10.3.exe'
            new_path = Path(tmp) / 'AnY-Setup-2.10.4.exe'
            old_path.write_bytes(old_data)
            new_path.write_bytes(new_data)

            bm_bytes = blockmap.build_blockmap(new_path)
            parsed = blockmap.parse_blockmap(bm_bytes, expected_size=len(new_data), expected_sha256=new_sha)
            plan = blockmap.plan_reconstruction(parsed, [old_path])
            self.assertIsNotNone(plan)
            assert plan is not None
            self.assertGreater(plan['reused_bytes'] / len(new_data), 0.90)
            self.assertLess(plan['remote_bytes'], 256 * 1024)

            # Reconstruct and verify byte-for-byte identity.
            out = bytearray(len(new_data))
            for _cand_idx, src_off, dst_off, length in plan['local_ops']:
                out[dst_off : dst_off + length] = old_data[src_off : src_off + length]
            for start, end, _group in plan['remote_spans']:
                out[start : end + 1] = new_data[start : end + 1]
            self.assertEqual(bytes(out), new_data)

    def test_all_zero_blocks_do_not_stall(self):
        old_data = b'\x00' * (1024 * 1024)
        new_data = _random_bytes(7, 8192) + old_data
        new_sha = hashlib.sha256(new_data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            old_path = Path(tmp) / 'old.exe'
            new_path = Path(tmp) / 'new.exe'
            old_path.write_bytes(old_data)
            new_path.write_bytes(new_data)
            bm_bytes = blockmap.build_blockmap(new_path)
            parsed = blockmap.parse_blockmap(bm_bytes, expected_size=len(new_data), expected_sha256=new_sha)
            plan = blockmap.plan_reconstruction(parsed, [old_path])
            self.assertIsNotNone(plan)
            assert plan is not None
            self.assertGreater(plan['reused_bytes'], 900 * 1024)

    def test_rejects_corrupt_and_mismatched_blockmaps(self):
        data = _random_bytes(9, 128 * 1024)
        sha = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'x.exe'
            p.write_bytes(data)
            bm = blockmap.build_blockmap(p)
        with self.assertRaises(ValueError):
            blockmap.parse_blockmap(bm, expected_size=len(data) + 1, expected_sha256=sha)
        with self.assertRaises(ValueError):
            blockmap.parse_blockmap(bm, expected_size=len(data), expected_sha256='0' * 64)
        with self.assertRaises(ValueError):
            blockmap.parse_blockmap(b'not-gzip', expected_size=len(data), expected_sha256=sha)
        # Decompression bomb guard.
        huge = gzip.compress(b'A' * (blockmap.MAX_BLOCKMAP_RAW_BYTES + 1024))
        with self.assertRaises(ValueError):
            blockmap.parse_blockmap(huge, expected_size=len(data), expected_sha256=sha)
        # Invalid chunk length sum.
        payload = json.loads(gzip.decompress(bm).decode('utf-8'))
        payload['chunks'][0][0] -= 1
        bad = gzip.compress(json.dumps(payload).encode('utf-8'))
        with self.assertRaises(ValueError):
            blockmap.parse_blockmap(bad, expected_size=len(data), expected_sha256=sha)

    def test_coalesce_remote_spans_respects_max_span(self):
        chunks = [(i * 65536, 65536, 'a' * 64) for i in range(5)]
        chunks.append((7 * 65536, 65536, 'b' * 64))
        spans = blockmap.coalesce_remote_spans(chunks, max_span_bytes=2 * 65536)
        self.assertEqual(
            [(s, e, len(g)) for s, e, g in spans],
            [
                (0, 2 * 65536 - 1, 2),
                (2 * 65536, 4 * 65536 - 1, 2),
                (4 * 65536, 5 * 65536 - 1, 1),
                (7 * 65536, 8 * 65536 - 1, 1),
            ],
        )

    def test_make_blockmap_cli_writes_valid_sidecar(self):
        root = Path(__file__).resolve().parents[1]
        data = _random_bytes(11, 200 * 1024)
        sha = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'AnY-Setup-9.9.9.exe'
            target.write_bytes(data)
            res = subprocess.run(
                [sys.executable, str(root / 'packaging' / 'make_blockmap.py'), str(target)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            sidecar = Path(tmp) / 'AnY-Setup-9.9.9.exe.blockmap'
            self.assertTrue(sidecar.is_file())
            parsed = blockmap.parse_blockmap(sidecar.read_bytes(), expected_size=len(data), expected_sha256=sha)
            self.assertEqual(parsed['size'], len(data))


class UpdaterDeltaIntegrationTests(unittest.TestCase):
    def _build_release_fixture(self, tmp: Path, *, old_bytes: bytes, new_bytes: bytes):
        old_file = tmp / 'AnY-Setup-98.0.0.exe'
        old_file.write_bytes(old_bytes)
        new_file = tmp / 'new-installer.bin'
        new_file.write_bytes(new_bytes)
        bm_bytes = blockmap.build_blockmap(new_file)
        bm_sha = hashlib.sha256(bm_bytes).hexdigest()
        new_sha = hashlib.sha256(new_bytes).hexdigest()
        manifest = {
            'app': 'AnY',
            'version': '99.0.0',
            'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe',
            'sha256': new_sha,
            'size': len(new_bytes),
            'blockmap': {
                'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe.blockmap',
                'sha256': bm_sha,
                'size': len(bm_bytes),
            },
        }
        return updater.parse_manifest(manifest), bm_bytes

    def test_parse_manifest_validates_blockmap_url_and_size(self):
        base = {
            'app': 'AnY',
            'version': '99.0.0',
            'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe',
            'sha256': 'a' * 64,
            'size': 2 * 1024 * 1024,
        }
        with self.assertRaises(ValueError):
            updater.parse_manifest(dict(base, blockmap={
                'url': 'https://evil.test/AnY-Setup-99.0.0.exe.blockmap',
                'sha256': 'b' * 64, 'size': 100,
            }))
        with self.assertRaises(ValueError):
            updater.parse_manifest(dict(base, blockmap={
                'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe.blockmap',
                'sha256': 'b' * 64, 'size': blockmap.MAX_BLOCKMAP_BYTES + 1,
            }))
        parsed = updater.parse_manifest(dict(base, blockmap={
            'url': updater.DOWNLOAD_ROOT + 'AnY-Setup-99.0.0.exe.blockmap',
            'sha256': 'B' * 64, 'size': 123,
        }))
        self.assertEqual(parsed['blockmap']['sha256'], 'b' * 64)

    def test_delta_download_reuses_local_and_fetches_minimal_ranges(self):
        old_bytes = _random_bytes(21, 2 * 1024 * 1024)
        new_bytes = _random_bytes(22, 12000) + old_bytes + _random_bytes(23, 65536)
        transferred = 0
        lock = threading.Lock()
        range_re = re.compile(r'^bytes=(\d+)-(\d+)$')

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            release, bm_bytes = self._build_release_fixture(folder, old_bytes=old_bytes, new_bytes=new_bytes)

            def fake_open(url: str, headers=None):
                nonlocal transferred
                if url.endswith('.blockmap'):
                    with lock:
                        transferred += len(bm_bytes)
                    return _FakeResponse(bm_bytes, status=200)
                if headers and 'Range' in headers:
                    m = range_re.fullmatch(headers['Range'])
                    assert m is not None
                    s, e = int(m.group(1)), int(m.group(2))
                    body = new_bytes[s : e + 1]
                    with lock:
                        transferred += len(body)
                    return _FakeResponse(body, status=206, headers={'Content-Range': f'bytes {s}-{e}/{len(new_bytes)}'})
                with lock:
                    transferred += len(new_bytes)
                return _FakeResponse(new_bytes, status=200)

            with patch.object(updater, 'STATE', {'state': 'downloading'}), \
                 patch.object(updater, '_open', side_effect=fake_open):
                updater._download(release, folder)
                status = updater.status()
            self.assertEqual(status['state'], 'downloaded')
            self.assertTrue(status['delta_used'])
            self.assertGreater(status['delta_reused'], int(len(new_bytes) * 0.90))
            self.assertLess(transferred, int(len(new_bytes) * 0.20))
            self.assertEqual(Path(status['path']).read_bytes(), new_bytes)

    def test_delta_falls_back_cleanly_on_404_or_low_reuse_or_no_range(self):
        for scenario in ('bm_404', 'low_reuse', 'no_range'):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                old_bytes = _random_bytes(31 if scenario != 'low_reuse' else 99, 2 * 1024 * 1024)
                new_bytes = (_random_bytes(32, 65536) + old_bytes) if scenario != 'low_reuse' else _random_bytes(33, 2 * 1024 * 1024)
                release, bm_bytes = self._build_release_fixture(folder, old_bytes=old_bytes, new_bytes=new_bytes)
                range_re = re.compile(r'^bytes=(\d+)-(\d+)$')

                def fake_open(
                    url: str,
                    headers=None,
                    *,
                    _scenario=scenario,
                    _bm=bm_bytes,
                    _new=new_bytes,
                    _re=range_re,
                ):
                    if url.endswith('.blockmap'):
                        if _scenario == 'bm_404':
                            raise OSError('404')
                        return _FakeResponse(_bm, status=200)
                    if _scenario == 'no_range':
                        return _FakeResponse(_new, status=200)
                    if headers and 'Range' in headers:
                        m = _re.fullmatch(headers['Range'])
                        assert m is not None
                        s, e = int(m.group(1)), int(m.group(2))
                        return _FakeResponse(_new[s : e + 1], status=206, headers={'Content-Range': f'bytes {s}-{e}/{len(_new)}'})
                    return _FakeResponse(_new, status=200)

                with patch.object(updater, 'STATE', {'state': 'downloading'}), \
                     patch.object(updater, '_open', side_effect=fake_open):
                    updater._download(release, folder)
                    status = updater.status()
                self.assertEqual(status['state'], 'downloaded')
                self.assertFalse(status.get('delta_used'))
                self.assertEqual(Path(status['path']).read_bytes(), new_bytes)

    def test_delta_falls_back_on_corrupt_chunk(self):
        old_bytes = _random_bytes(41, 2 * 1024 * 1024)
        new_bytes = _random_bytes(42, 65536) + old_bytes
        range_re = re.compile(r'^bytes=(\d+)-(\d+)$')
        corrupted_once = False
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            release, bm_bytes = self._build_release_fixture(folder, old_bytes=old_bytes, new_bytes=new_bytes)

            def fake_open(url: str, headers=None):
                nonlocal corrupted_once
                if url.endswith('.blockmap'):
                    return _FakeResponse(bm_bytes, status=200)
                if headers and 'Range' in headers:
                    m = range_re.fullmatch(headers['Range'])
                    assert m is not None
                    s, e = int(m.group(1)), int(m.group(2))
                    body = bytearray(new_bytes[s : e + 1])
                    if not corrupted_once:
                        corrupted_once = True
                        body[0] ^= 0xFF
                    return _FakeResponse(bytes(body), status=206, headers={'Content-Range': f'bytes {s}-{e}/{len(new_bytes)}'})
                return _FakeResponse(new_bytes, status=200)

            with patch.object(updater, 'STATE', {'state': 'downloading'}), \
                 patch.object(updater, '_open', side_effect=fake_open):
                updater._download(release, folder)
                status = updater.status()
            self.assertEqual(status['state'], 'downloaded')
            self.assertEqual(Path(status['path']).read_bytes(), new_bytes)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the update UI test')
    def test_ui_renders_delta_download_progress(self):
        root = Path(__file__).resolve().parents[1]
        code = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const elements={};
function node(id){return elements[id]||=({innerHTML:'',disabled:false,hidden:true,classList:{toggle(){}},insertAdjacentHTML(){}})}
const ctx=vm.createContext({
  document:{getElementById:node},esc:String,showModal(){},hideModal(){},
  setTimeout:()=>1,clearTimeout(){},
  fetch:async()=>({ok:true,json:async()=>({
    state:'downloading',current:'2.10.3',latest:'2.10.4',
    size:158000000,downloaded:5*1048576,speed:2*1048576,
    delta_used:true,delta_reused:148*1048576,delta_download_size:10*1048576
  })}),
  post:async()=>[true,{}]
});
vm.runInContext(fs.readFileSync('static/update.js','utf8'),ctx);
(async()=>{
  node('updateApp').onclick();
  await new Promise(r=>global.setTimeout(r,10));
  const html=node('updateContent').innerHTML;
  assert.match(html,/正在差分下载/);
  assert.match(html,/50%/);
  assert.match(html,/已复用本地 148\.0 MB/);
  assert.match(html,/5\.0 \/ 10\.0 MB/);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        r = subprocess.run(['node', '-e', code], cwd=root, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
