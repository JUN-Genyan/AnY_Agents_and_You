"""Zero-host-context controlled CLI sandbox runner for cross-account Agent sharing.

Unlike guest_runner.py (which requires an offline --network none Docker image that
cloud-backed CLIs like Claude Code or Codex cannot use), this runner isolates the
local CLI in a disposable temp workspace with strict tool restrictions, automatic
sensitive-file filtering, workspace fingerprinting, Unified Diff extraction, and
outbound secret/path leak scanning.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from . import agents, registry
from .common import kill_tree

MAX_REF_FILES = 100
MAX_REF_TOTAL_BYTES = 5 * 1024 * 1024
MAX_OUTPUT_BYTES = 96 * 1024
DEFAULT_TIMEOUT = 180

SENSITIVE_DIR_NAMES = frozenset({
    ".git",
    ".hg",
    ".svn",
    ".ssh",
    ".aws",
    ".gnupg",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".ruff_cache",
    ".any",
})

SENSITIVE_FILE_NAMES = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "credentials.json",
    "secrets.json",
    "contact_keys.json",
    "account_contact_keys.json",
    "devices.json",
    "device_codes.json",
    "cloud_account.json",
    "agent_shares_issued.json",
    "agent_shares_received.json",
})

SENSITIVE_EXTENSIONS = frozenset({".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx"})

_LEAK_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("private_key", "私钥块", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("openai_or_anthropic_key", "API Key (sk-)", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("github_token", "GitHub Token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("google_key", "Google API Key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("aws_key", "AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("any_credential", "AnY 内部凭证", re.compile(r"\b(?:dev|worker|acctk|ws|ashare)_[A-Za-z0-9_-]{20,}\b")),
)


def is_sensitive_path(path: str) -> bool:
    norm = os.path.normpath(str(path or ""))
    parts = [p for p in norm.replace("\\", "/").split("/") if p]
    for part in parts[:-1]:
        if part.lower() in SENSITIVE_DIR_NAMES:
            return True
    name = parts[-1].lower() if parts else ""
    if not name:
        return True
    if name in SENSITIVE_FILE_NAMES or name.startswith(".env.") or name.startswith("id_rsa.") or name.startswith("id_ed25519."):
        return True
    _, ext = os.path.splitext(name)
    return ext in SENSITIVE_EXTENSIONS


def expand_approved_files(paths: list[str] | tuple[str, ...]) -> tuple[list[dict[str, Any]], list[str]]:
    """Expand owner-selected files/dirs into filtered, bounded file descriptors."""
    included: list[dict[str, Any]] = []
    skipped: list[str] = []
    seen: set[str] = set()
    total_bytes = 0

    def add_file(real: str, rel_label: str) -> None:
        nonlocal total_bytes
        key = os.path.normcase(real)
        if key in seen:
            return
        if is_sensitive_path(real):
            skipped.append(f"{rel_label}（自动过滤敏感文件）")
            return
        try:
            st = os.stat(real)
        except OSError:
            skipped.append(f"{rel_label}（无法读取）")
            return
        if not stat.S_ISREG(st.st_mode):
            return
        if len(included) >= MAX_REF_FILES:
            skipped.append(f"{rel_label}（超过单次 {MAX_REF_FILES} 个文件上限）")
            return
        if total_bytes + st.st_size > MAX_REF_TOTAL_BYTES:
            skipped.append(f"{rel_label}（超过单次 5 MB 总大小上限）")
            return
        try:
            with open(real, "rb") as stream:
                digest = hashlib.sha256(stream.read()).hexdigest()
        except OSError:
            skipped.append(f"{rel_label}（无法读取）")
            return
        seen.add(key)
        total_bytes += st.st_size
        included.append({
            "path": real,
            "rel": rel_label.replace("\\", "/").lstrip("/"),
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "sha256": digest,
        })

    for raw in paths or ():
        text = str(raw or "").strip()
        if not text:
            continue
        real = os.path.realpath(os.path.expanduser(text))
        if os.path.isfile(real):
            add_file(real, os.path.basename(real))
        elif os.path.isdir(real):
            root_name = os.path.basename(real.rstrip("\\/")) or "dir"
            for dirpath, dirnames, filenames in os.walk(real):
                dirnames[:] = sorted(d for d in dirnames if d.lower() not in SENSITIVE_DIR_NAMES)
                for fname in sorted(filenames):
                    full = os.path.join(dirpath, fname)
                    rel = os.path.join(root_name, os.path.relpath(full, real))
                    add_file(full, rel)
        else:
            skipped.append(f"{text}（路径不存在）")

    return included, skipped


def workspace_fingerprint(paths: list[str] | tuple[str, ...]) -> str:
    """Compute a deterministic fingerprint over approved files/dirs (and git HEAD if present)."""
    entries: list[dict[str, Any]] = []
    git_heads: dict[str, str] = {}
    included, _ = expand_approved_files(paths)
    for item in sorted(included, key=lambda x: os.path.normcase(x["path"])):
        entries.append({
            "path": os.path.normcase(item["path"]),
            "size": item["size"],
            "mtime_ns": item["mtime_ns"],
            "sha256": item["sha256"],
        })
        parent = os.path.dirname(item["path"])
        if parent not in git_heads:
            git_heads[parent] = _git_head(parent)
    payload = json.dumps({"files": entries, "git": sorted(git_heads.items())}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _git_head(directory: str) -> str:
    cur = os.path.realpath(directory)
    for _ in range(12):
        git_dir = os.path.join(cur, ".git")
        if os.path.isdir(git_dir):
            head_file = os.path.join(git_dir, "HEAD")
            try:
                head = Path(head_file).read_text(encoding="utf-8", errors="ignore").strip()
                if head.startswith("ref:"):
                    ref_path = os.path.join(git_dir, head[4:].strip())
                    if os.path.isfile(ref_path):
                        return head + ":" + Path(ref_path).read_text(encoding="utf-8", errors="ignore").strip()
                return head
            except OSError:
                return ""
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def scan_outbound_leaks(text: str, host_paths: list[str] | tuple[str, ...] = ()) -> list[dict[str, str]]:
    """Detect accidental secrets or owner host absolute paths in outbound text/diffs."""
    findings: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    body = str(text or "")
    for kind, label, pattern in _LEAK_PATTERNS:
        for match in pattern.finditer(body):
            raw = match.group(0)
            masked = raw[:6] + "…" + raw[-4:] if len(raw) > 12 else "***"
            key = (kind, masked)
            if key not in seen:
                seen.add(key)
                findings.append({"kind": kind, "label": label, "snippet": masked})
    for hp in host_paths or ():
        clean = os.path.realpath(str(hp or "")).strip()
        if len(clean) < 5:
            continue
        variants = {clean, clean.replace("\\", "/")}
        parent = os.path.dirname(clean)
        if len(parent) >= 5:
            variants.update({parent, parent.replace("\\", "/")})
        for variant in variants:
            if variant and variant.lower() in body.lower():
                key = ("host_path", variant)
                if key not in seen:
                    seen.add(key)
                    findings.append({"kind": "host_path", "label": "本机绝对路径", "snippet": variant[:80]})
    return findings


def _sanitize_rel_path(name: str, fallback: str) -> str:
    cleaned = str(name or "").replace("\\", "/").lstrip("/")
    parts = [p for p in cleaned.split("/") if p and p not in (".", "..")]
    return "/".join(parts) if parts else fallback


def _extract_claude_text(raw_stdout: str) -> str:
    text_parts: list[str] = []
    final_result = ""
    for line in raw_stdout.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            continue
        if isinstance(obj, dict):
            if obj.get("type") == "result" and isinstance(obj.get("result"), str):
                final_result = obj["result"]
            elif obj.get("type") == "assistant":
                msg = obj.get("message") or {}
                for block in (msg.get("content") or []):
                    if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                        text_parts.append(block["text"])
    return (final_result or "\n".join(text_parts) or raw_stdout).strip()


def _build_isolated_cmd(
    agent_id: str,
    stage: str,
    prompt: str,
    empty_mcp_path: str,
    *,
    allow_exec: bool = False,
) -> tuple[list[str], str | None]:
    spec = registry.get(agent_id) or {}
    driver = str(spec.get("driver") or "")
    exe = agents.agent_executable(agent_id)
    if not exe:
        raise RuntimeError(f"本机未找到可执行程序：{agent_id}")
    cmd = list(exe) + list(((spec.get("args") or {}).get("base") or []))
    if driver == "claude" or agent_id == "claude":
        cmd += ["-p", "--strict-mcp-config", "--mcp-config", empty_mcp_path, "--output-format", "stream-json", "--verbose"]
        if stage == "qa":
            cmd += [
                "--tools", "",
                "--disallowedTools", "Read,Glob,Grep,Edit,Write,NotebookEdit,Bash,WebFetch,WebSearch",
            ]
        elif stage == "read_refs":
            cmd += [
                "--allowedTools", "Read,Glob,Grep",
                "--disallowedTools", "Edit,Write,NotebookEdit,Bash,WebFetch,WebSearch",
            ]
        else:  # propose_patch
            if allow_exec:
                cmd += ["--permission-mode", "bypassPermissions"]
            else:
                cmd += [
                    "--allowedTools", "Read,Glob,Grep,Edit,Write,NotebookEdit",
                    "--disallowedTools", "Bash,WebFetch,WebSearch",
                ]
        return cmd, prompt
    if driver == "codex" or agent_id == "codex":
        sandbox = "workspace-write" if stage == "propose_patch" else "read-only"
        cmd += ["exec", "--sandbox", sandbox, "--skip-git-repo-check", "--color", "never"]
        for srv in agents.codex_mcp_names():
            cmd += ["-c", f"mcp_servers.{srv}.enabled=false"]
        return cmd, prompt
    # Generic CLI driver: run in discuss/read mode inside isolated temp cwd
    mode_args = list(((spec.get("args") or {}).get("read") or []))
    cmd += mode_args
    return cmd, prompt


def _collect_work_copy_patches(baseline: dict[str, str], work_dir: str) -> list[dict[str, Any]]:
    patches: list[dict[str, Any]] = []
    after: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(work_dir):
        dirnames[:] = [d for d in dirnames if d.lower() not in SENSITIVE_DIR_NAMES]
        for fname in sorted(filenames):
            full = os.path.join(dirpath, fname)
            rel = os.path.relpath(full, work_dir).replace("\\", "/")
            if is_sensitive_path(rel):
                continue
            try:
                after[rel] = Path(full).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
    for rel in sorted(set(baseline) | set(after)):
        old_text = baseline.get(rel, "")
        new_text = after.get(rel, "")
        if old_text == new_text:
            continue
        diff_lines = list(difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        ))
        added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
        removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
        patches.append({
            "path": rel,
            "added": added,
            "removed": removed,
            "diff": "".join(diff_lines),
        })
    return patches


def run_isolated_stage(
    agent_id: str,
    stage: str,
    prompt: str,
    *,
    approved_paths: list[str] | tuple[str, ...] = (),
    target_snippets: list[dict[str, str]] | tuple[dict[str, str], ...] = (),
    allow_exec: bool = False,
    cancelled: Callable[[], bool] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    executor_override: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run a single cross-account stage inside a fresh disposable sandbox directory.

    Never reuses the owner's native session, never mounts the owner's live workspace,
    and always deletes the temporary sandbox directory before returning.
    """
    if stage not in ("qa", "read_refs", "propose_patch"):
        raise ValueError(f"不支持的隔离执行阶段：{stage}")
    is_cancelled = cancelled or (lambda: False)
    if is_cancelled():
        return {"ok": False, "cancelled": True, "error": "任务已取消", "text": "", "patches": [], "leak_warnings": []}

    t0 = time.monotonic()
    sandbox_root = tempfile.mkdtemp(prefix="any-share-sandbox-")
    approved_records: list[dict[str, Any]] = []
    skipped_files: list[str] = []
    try:
        refs_dir = os.path.join(sandbox_root, "approved_refs")
        work_dir = os.path.join(sandbox_root, "work_copy")
        os.makedirs(refs_dir, exist_ok=True)
        os.makedirs(work_dir, exist_ok=True)
        empty_mcp_path = os.path.join(sandbox_root, "empty-mcp.json")
        Path(empty_mcp_path).write_text('{"mcpServers":{}}', encoding="utf-8")

        if stage in ("read_refs", "propose_patch") and approved_paths:
            approved_records, skipped_files = expand_approved_files(approved_paths)
            for idx, rec in enumerate(approved_records):
                rel = _sanitize_rel_path(rec["rel"], f"ref_{idx}.txt")
                dest = os.path.join(refs_dir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(rec["path"], dest)
                try:
                    os.chmod(dest, 0o444)
                except OSError:
                    # Expected: best-effort read-only bit on platforms/filesystems without POSIX chmod
                    pass

        baseline: dict[str, str] = {}
        if stage == "propose_patch":
            for idx, item in enumerate(target_snippets or ()):
                rel = _sanitize_rel_path(item.get("path") or f"snippet_{idx}.txt", f"snippet_{idx}.txt")
                content = str(item.get("content") or "")
                dest = os.path.join(work_dir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                Path(dest).write_text(content, encoding="utf-8")
                baseline[rel] = content
            # If caller did not pass snippets but owner approved files for patching, seed work_copy from them
            if not baseline and approved_records:
                for idx, rec in enumerate(approved_records):
                    rel = _sanitize_rel_path(rec["rel"], f"file_{idx}.txt")
                    dest = os.path.join(work_dir, rel)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copy2(rec["path"], dest)
                    try:
                        baseline[rel] = Path(dest).read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        baseline[rel] = ""

        run_cwd = work_dir if stage == "propose_patch" else (refs_dir if stage == "read_refs" else sandbox_root)
        stage_header = {
            "qa": "【跨账号隔离问答】你正在零文件隔离环境中回答对方发来的会话问题。不要假设能访问本机任何文件。",
            "read_refs": "【跨账号只读资料问答】你只能读取当前目录中资源方显式批准的只读资料副本，禁止修改文件或泄漏无关本机信息。",
            "propose_patch": "【跨账号隔离补丁生成】请只在当前临时副本目录中直接修改目标文件以生成可审核补丁；参考资料位于 ../approved_refs。禁止输出密钥或本机绝对路径。",
        }[stage]
        full_prompt = f"{stage_header}\n\n{prompt}"

        if executor_override is not None:
            result = executor_override({
                "agent_id": agent_id,
                "stage": stage,
                "prompt": full_prompt,
                "cwd": run_cwd,
                "refs_dir": refs_dir,
                "work_dir": work_dir,
                "allow_exec": allow_exec,
                "approved_files": [r["rel"] for r in approved_records],
                "cancelled": is_cancelled,
            })
            if is_cancelled():
                return {"ok": False, "cancelled": True, "error": "任务已被撤权或取消", "text": "", "patches": [], "leak_warnings": []}
            text = str(result.get("text") or "").strip()
            ok = bool(result.get("ok", True))
            patches = list(result.get("patches") or [])
            if stage == "propose_patch" and not patches:
                patches = _collect_work_copy_patches(baseline, work_dir)
            combined_out = text + "\n" + "\n".join(p.get("diff", "") for p in patches)
            leaks = scan_outbound_leaks(combined_out, [r["path"] for r in approved_records])
            return {
                "ok": ok,
                "cancelled": False,
                "text": text[:MAX_OUTPUT_BYTES],
                "patches": patches,
                "approved_files": [{"rel": r["rel"], "size": r["size"], "sha256": r["sha256"]} for r in approved_records],
                "skipped_files": skipped_files,
                "leak_warnings": leaks,
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "error": "" if ok else str(result.get("error") or "执行失败"),
            }

        cmd, stdin_text = _build_isolated_cmd(agent_id, stage, full_prompt, empty_mcp_path, allow_exec=allow_exec)
        env = dict(os.environ)
        env.pop("AI_BRIDGE_TOKEN", None)
        env.pop("ROUNDTABLE_KEY", None)
        with subprocess.Popen(
            cmd,
            cwd=run_cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as proc:
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            try:
                if stdin_text is not None:
                    proc.stdin.write(stdin_text)
                proc.stdin.close()
            except OSError:
                # Expected: child process may exit early before stdin write/close completes
                pass
            deadline = time.monotonic() + max(5.0, float(timeout))
            while proc.poll() is None:
                if is_cancelled():
                    kill_tree(proc)
                    return {"ok": False, "cancelled": True, "error": "任务已被撤权或取消", "text": "", "patches": [], "leak_warnings": []}
                if time.monotonic() >= deadline:
                    kill_tree(proc)
                    return {"ok": False, "cancelled": False, "error": "隔离执行超时", "text": "", "patches": [], "leak_warnings": []}
                time.sleep(0.15)
            out_raw = proc.stdout.read(MAX_OUTPUT_BYTES * 2)
            err_raw = proc.stderr.read(8192)
            rc = proc.returncode

        if is_cancelled():
            return {"ok": False, "cancelled": True, "error": "任务已被撤权或取消", "text": "", "patches": [], "leak_warnings": []}

        spec = registry.get(agent_id) or {}
        is_claude = spec.get("driver") == "claude" or agent_id == "claude"
        text = _extract_claude_text(out_raw) if is_claude else out_raw.strip()
        patches = _collect_work_copy_patches(baseline, work_dir) if stage == "propose_patch" else []
        ok = rc == 0 and bool(text or patches)
        combined = text + "\n" + "\n".join(p.get("diff", "") for p in patches)
        leaks = scan_outbound_leaks(combined, [r["path"] for r in approved_records])
        return {
            "ok": ok,
            "cancelled": False,
            "text": text[:MAX_OUTPUT_BYTES],
            "patches": patches,
            "approved_files": [{"rel": r["rel"], "size": r["size"], "sha256": r["sha256"]} for r in approved_records],
            "skipped_files": skipped_files,
            "leak_warnings": leaks,
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "error": "" if ok else (err_raw.strip() or f"执行端退出码 {rc}"),
        }
    finally:
        # Ensure read-only files in approved_refs can be cleaned up on Windows
        def _onerror(func, path, _exc_info):
            try:
                os.chmod(path, 0o700)
                func(path)
            except OSError:
                # Expected: best-effort cleanup of temp sandbox files on Windows
                pass
        shutil.rmtree(sandbox_root, onerror=_onerror)
