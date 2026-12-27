"""Pure-stdlib blockmap generation, verification, and delta reconstruction."""
from __future__ import annotations

import base64
from collections.abc import Callable, Sequence
import gzip
import hashlib
import io
import json
import mmap
from pathlib import Path
import re
from typing import Any

BLOCKMAP_FORMAT_VERSION = 1
DEFAULT_CHUNK_SIZE = 64 * 1024
MAX_BLOCKMAP_BYTES = 4 * 1024 * 1024
MAX_BLOCKMAP_RAW_BYTES = 16 * 1024 * 1024
MAX_TARGET_BYTES = 512 * 1024 * 1024
MAX_REMOTE_SPAN_BYTES = 4 * 1024 * 1024
ANCHOR_LEN = 16
MAX_ANCHOR_PROBES = 16
DEFAULT_MIN_REUSE_RATIO = 0.20

_HEX64_RE = re.compile(r'^[0-9a-f]{64}$')


def _pick_anchor(chunk: bytes) -> tuple[int, bytes]:
    """Select a short high-entropy anchor slice inside chunk to avoid zero-run collisions."""
    if len(chunk) < ANCHOR_LEN:
        return 0, chunk
    best_off = 0
    best_bytes = chunk[:ANCHOR_LEN]
    best_score = len(set(best_bytes))
    if best_score >= 10:
        return best_off, best_bytes
    step = max(ANCHOR_LEN, (len(chunk) - ANCHOR_LEN) // 16)
    for off in range(0, len(chunk) - ANCHOR_LEN + 1, step):
        sample = chunk[off : off + ANCHOR_LEN]
        score = len(set(sample))
        if score > best_score:
            best_score = score
            best_off = off
            best_bytes = sample
            if score >= 12:
                break
    return best_off, best_bytes


def build_blockmap(path: Path, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> bytes:
    """Build a gzip-compressed JSON blockmap for the file at path."""
    if chunk_size < 4096 or chunk_size > 1024 * 1024:
        raise ValueError(f'chunk_size out of range: {chunk_size}')
    digest = hashlib.sha256()
    chunks: list[list[Any]] = []
    total = 0
    with path.open('rb') as stream:
        while True:
            data = stream.read(chunk_size)
            if not data:
                break
            total += len(data)
            digest.update(data)
            chunk_sha = hashlib.sha256(data).hexdigest()
            anchor_off, anchor_bytes = _pick_anchor(data)
            chunks.append([
                len(data),
                chunk_sha,
                anchor_off,
                base64.b64encode(anchor_bytes).decode('ascii'),
            ])
    payload = {
        'v': BLOCKMAP_FORMAT_VERSION,
        'algo': 'sha256',
        'chunk_size': chunk_size,
        'size': total,
        'sha256': digest.hexdigest(),
        'chunks': chunks,
    }
    raw = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    return gzip.compress(raw, compresslevel=9, mtime=0)


def parse_blockmap(raw: bytes, *, expected_size: int, expected_sha256: str) -> dict[str, Any]:
    """Safely decompress, parse, and validate a blockmap against expected target metadata."""
    if len(raw) > MAX_BLOCKMAP_BYTES:
        raise ValueError('blockmap 文件过大')
    if expected_size <= 0 or expected_size > MAX_TARGET_BYTES:
        raise ValueError('目标文件大小超出允许范围')
    expected_sha = expected_sha256.lower()
    if not _HEX64_RE.fullmatch(expected_sha):
        raise ValueError('目标文件 SHA-256 无效')

    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw), mode='rb') as gz:
            decompressed = gz.read(MAX_BLOCKMAP_RAW_BYTES + 1)
    except (OSError, EOFError) as exc:
        raise ValueError('blockmap 解压失败') from exc
    if len(decompressed) > MAX_BLOCKMAP_RAW_BYTES:
        raise ValueError('blockmap 解压后体积过大')

    try:
        data = json.loads(decompressed.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError('blockmap JSON 无效') from exc

    if not isinstance(data, dict):
        raise ValueError('blockmap 格式无效')
    if data.get('v') != BLOCKMAP_FORMAT_VERSION or data.get('algo') != 'sha256':
        raise ValueError('不支持的 blockmap 版本或摘要算法')
    chunk_size = data.get('chunk_size')
    if type(chunk_size) is not int or chunk_size < 4096 or chunk_size > 1024 * 1024:
        raise ValueError('blockmap chunk_size 无效')
    if data.get('size') != expected_size or str(data.get('sha256') or '').lower() != expected_sha:
        raise ValueError('blockmap 与目标安装包摘要不匹配')

    raw_chunks = data.get('chunks')
    if not isinstance(raw_chunks, list) or not raw_chunks:
        raise ValueError('blockmap 分块列表为空')

    chunks: list[tuple[int, int, str, int, bytes]] = []
    offset = 0
    for entry in raw_chunks:
        if not isinstance(entry, list) or len(entry) != 4:
            raise ValueError('blockmap 分块条目格式无效')
        length, chunk_sha, anchor_off, anchor_b64 = entry
        if type(length) is not int or length <= 0 or length > chunk_size:
            raise ValueError('blockmap 分块长度无效')
        if not isinstance(chunk_sha, str) or not _HEX64_RE.fullmatch(chunk_sha.lower()):
            raise ValueError('blockmap 分块摘要无效')
        if type(anchor_off) is not int or not isinstance(anchor_b64, str):
            raise ValueError('blockmap 锚点无效')
        try:
            anchor = base64.b64decode(anchor_b64.encode('ascii'), validate=True)
        except Exception as exc:
            raise ValueError('blockmap 锚点解码失败') from exc
        if not anchor or anchor_off < 0 or anchor_off + len(anchor) > length or len(anchor) > ANCHOR_LEN:
            raise ValueError('blockmap 锚点越界')
        chunks.append((offset, length, chunk_sha.lower(), anchor_off, anchor))
        offset += length

    if offset != expected_size:
        raise ValueError('blockmap 分块总长度与目标文件不一致')
    return {
        'chunk_size': chunk_size,
        'size': expected_size,
        'sha256': expected_sha,
        'chunks': chunks,
    }


def _match_in_mmap(
    mm: mmap.mmap,
    mm_len: int,
    dst_offset: int,
    length: int,
    chunk_sha: str,
    anchor_off: int,
    anchor: bytes,
    cursor: int,
    delta: int | None,
) -> int | None:
    """Try O(1) cursor, O(1) delta hint, then bounded C-speed anchor search."""
    def matches_at(pos: int) -> bool:
        if pos < 0 or pos + length > mm_len:
            return False
        return hashlib.sha256(mm[pos : pos + length]).hexdigest() == chunk_sha

    if matches_at(cursor):
        return cursor
    if delta is not None:
        hinted = dst_offset + delta
        if hinted != cursor and matches_at(hinted):
            return hinted

    probes = 0
    for search_start, search_end in ((cursor, mm_len), (0, min(mm_len, cursor + length))):
        if search_start >= search_end:
            continue
        pos = search_start
        while probes < MAX_ANCHOR_PROBES:
            found = mm.find(anchor, pos, search_end)
            if found < 0:
                break
            candidate_start = found - anchor_off
            probes += 1
            if matches_at(candidate_start):
                return candidate_start
            pos = found + 1
        if probes >= MAX_ANCHOR_PROBES:
            break
    return None


def coalesce_remote_spans(
    remote_chunks: list[tuple[int, int, str]],
    *,
    max_span_bytes: int = MAX_REMOTE_SPAN_BYTES,
) -> list[tuple[int, int, list[tuple[int, int, str]]]]:
    """Merge contiguous remote chunks into bounded HTTP Range spans."""
    if not remote_chunks:
        return []
    spans: list[tuple[int, int, list[tuple[int, int, str]]]] = []
    cur_start, cur_len, cur_sha = remote_chunks[0]
    cur_end = cur_start + cur_len - 1
    group = [(cur_start, cur_len, cur_sha)]
    for off, length, sha in remote_chunks[1:]:
        new_end = off + length - 1
        if off == cur_end + 1 and (new_end - cur_start + 1) <= max_span_bytes:
            cur_end = new_end
            group.append((off, length, sha))
        else:
            spans.append((cur_start, cur_end, group))
            cur_start, cur_end = off, new_end
            group = [(off, length, sha)]
    spans.append((cur_start, cur_end, group))
    return spans


def plan_reconstruction(
    blockmap: dict[str, Any],
    candidates: Sequence[Path],
    *,
    min_reuse_ratio: float = DEFAULT_MIN_REUSE_RATIO,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any] | None:
    """Match blockmap chunks against local candidate installers.

    Returns None if no candidate files exist or matched bytes fall below min_reuse_ratio.
    """
    valid_candidates = [p for p in candidates if p.is_file() and 0 < p.stat().st_size <= MAX_TARGET_BYTES]
    if not valid_candidates:
        return None

    chunks = blockmap['chunks']
    total_size = int(blockmap['size'])
    local_ops: list[tuple[int, int, int, int]] = []  # (cand_idx, src_off, dst_off, length)
    remote_chunks: list[tuple[int, int, str]] = []  # (dst_off, length, sha)
    reused_bytes = 0

    handles = []
    mmaps: list[tuple[mmap.mmap, int]] = []
    cursors: list[int] = []
    deltas: list[int | None] = []
    try:
        for path in valid_candidates:
            fh = path.open('rb')
            handles.append(fh)
            size = path.stat().st_size
            mmaps.append((mmap.mmap(fh.fileno(), length=0, access=mmap.ACCESS_READ), size))
            cursors.append(0)
            deltas.append(None)

        last_cand = 0
        for dst_offset, length, chunk_sha, anchor_off, anchor in chunks:
            if cancel_check and cancel_check():
                return None
            matched_idx: int | None = None
            matched_pos: int | None = None
            order = [last_cand] + [i for i in range(len(mmaps)) if i != last_cand]
            for idx in order:
                mm, mm_len = mmaps[idx]
                pos = _match_in_mmap(
                    mm, mm_len, dst_offset, length, chunk_sha,
                    anchor_off, anchor, cursors[idx], deltas[idx],
                )
                if pos is not None:
                    matched_idx = idx
                    matched_pos = pos
                    break
            if matched_idx is not None and matched_pos is not None:
                cursors[matched_idx] = matched_pos + length
                deltas[matched_idx] = matched_pos - dst_offset
                last_cand = matched_idx
                local_ops.append((matched_idx, matched_pos, dst_offset, length))
                reused_bytes += length
            else:
                remote_chunks.append((dst_offset, length, chunk_sha))
    finally:
        for mm, _ in mmaps:
            mm.close()
        for fh in handles:
            fh.close()

    if reused_bytes < int(total_size * min_reuse_ratio):
        return None
    remote_bytes = total_size - reused_bytes
    return {
        'candidates': valid_candidates,
        'local_ops': local_ops,
        'remote_spans': coalesce_remote_spans(remote_chunks),
        'reused_bytes': reused_bytes,
        'remote_bytes': remote_bytes,
        'total_size': total_size,
    }
