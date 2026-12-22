"""Delegate the full AnY release ('推') workflow to local OpenCode CLI.

Uses packaging/release_all.py as the deterministic backbone (zero manual SHA-256 transcription,
resumable state file) while letting OpenCode run the pipeline, diagnose CI/build failures,
apply safe fixes when appropriate, and produce a concise closing report.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def _quote_arg(value: str) -> str:
    if sys.platform == "win32":
        escaped = value.replace('"', '\\"')
        return f'"{escaped}"'
    return shlex.quote(value)


def _resolve_opencode_bin(override: str | None = None) -> str:
    if override:
        return override
    if sys.platform == "win32":
        for name in ("opencode.cmd", "opencode.exe", "opencode"):
            found = shutil.which(name)
            if found and not found.lower().endswith(".ps1"):
                return found
    return shutil.which("opencode") or "opencode"


def build_release_prompt(
    *,
    version: str = "",
    cli_version: str = "",
    notes: str = "",
    cli_notes: str = "",
    handoff_summary: str = "",
    apple_runner: str = "macos-26",
    submit_store: bool = False,
    state_file: Path | None = None,
    resume: bool = False,
) -> str:
    cmd_parts = ["python", "packaging/release_all.py", f"--apple-runner {apple_runner}"]
    if submit_store:
        cmd_parts.append("--submit-store")
    if version:
        cmd_parts.append(f"--version {version}")
    if cli_version:
        cmd_parts.append(f"--cli-version {cli_version}")
    if notes:
        cmd_parts.append(f"--notes {_quote_arg(notes)}")
    if cli_notes:
        cmd_parts.append(f"--cli-notes {_quote_arg(cli_notes)}")
    if handoff_summary:
        cmd_parts.append(f"--handoff-summary {_quote_arg(handoff_summary)}")
    if state_file is not None:
        cmd_parts.append(f"--state-file {_quote_arg(str(state_file))}")
    if resume:
        cmd_parts.append("--resume")
    release_cmd = " ".join(cmd_parts)

    store_clause = (
        "6. 本次包含 Microsoft Store MSIX 认证提交（`publish-store.yml`，`commit_submission=true`），"
        "请确认 `store_submit` workflow 成功完成并将 MSIX 字节数、SHA-256 与提交模式写入 `docs/HANDOFF.md`。\n"
        if submit_store
        else ""
    )

    return (
        "请按照仓库根目录 AGENTS.md 的「推 = 完整发布」和「所有客户端与系统同步迭代」约定完成本次 AnY 全平台正式发布。\n\n"
        "执行要求：\n"
        f"1. 直接以确定性发布脚本为主干执行：`{release_cmd}`。\n"
        "2. 不要手工抄写版本号、文件字节数或 SHA-256，全部由 `packaging/release_all.py` 自动从 GitHub Release 与线上页面抓取并校验。\n"
        "3. 如果某一步失败：\n"
        "   - 先阅读脚本打印的错误与 `gh run view --log-failed` 日志；\n"
        "   - 若只是 GitHub Runner 排队/瞬时网络故障，且尚未发布该版本附件，用 `--resume` 续跑；\n"
        "   - 若是代码或测试问题，修复并提交后重新触发构建；若某个版本号已有已发布的 Release 附件，绝不能覆盖旧附件，必须递增到下一个 patch 版本重新发布；\n"
        "   - 若遇到凭据过期、权限缺失等外部阻塞，立即停止并明确汇报已完成环节、未完成环节、原因和影响，绝不把未验证渠道说成已完成。\n"
        "4. 只提交本次发布相关文件，严禁提交 `supabase/.temp/`、凭据、本机会议数据或与本次发布无关的改动。\n"
        "5. 完成后给出简洁汇报：最终版本号、基线 commit、各平台 Release 链接/Run ID、官网验证结果与 `docs/HANDOFF.md` 收尾提交。\n"
        f"{store_clause}"
    )


def build_opencode_command(
    *,
    prompt: str,
    model: str = "",
    title: str = "AnY Full Release",
    archived: bool = False,
    standalone: bool = True,
    opencode_bin: str | None = None,
) -> list[str]:
    exe = _resolve_opencode_bin(opencode_bin)
    cmd = [exe, "run"]
    if standalone:
        cmd.append("--standalone")
    cmd.extend(["--auto", "--title", title])
    if model:
        cmd.extend(["--model", model])
    if archived:
        cmd.append("--archived")
    cmd.append(prompt)
    return cmd


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="", help="Target desktop version (optional; defaults to patch + 1)")
    parser.add_argument("--cli-version", default="", help="Target CLI version (optional; defaults to patch + 1)")
    parser.add_argument("--notes", default="", help="Desktop release notes")
    parser.add_argument("--cli-notes", default="", help="CLI release notes")
    parser.add_argument("--handoff-summary", default="", help="Summary for docs/HANDOFF.md")
    parser.add_argument("--apple-runner", choices=("macos-15", "macos-26"), default="macos-26")
    parser.add_argument("--submit-store", action="store_true", help="Include Microsoft Store MSIX certification submission")
    parser.add_argument("--model", default="", help="OpenCode model (e.g. zhipu/glm-5.3 or opencode/big-pickle)")
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--archived", action="store_true", help="Archive the OpenCode session")
    parser.add_argument("--use-service", action="store_true", help="Connect to OpenCode background service instead of --standalone")
    parser.add_argument("--cwd", type=Path, default=ROOT, help="Working directory to run OpenCode in")
    parser.add_argument("--dry-run", action="store_true", help="Print the opencode command and prompt without executing")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    prompt = build_release_prompt(
        version=args.version,
        cli_version=args.cli_version,
        notes=args.notes,
        cli_notes=args.cli_notes,
        handoff_summary=args.handoff_summary,
        apple_runner=args.apple_runner,
        submit_store=args.submit_store,
        state_file=args.state_file,
        resume=args.resume,
    )
    title = f"AnY Release {args.version or 'next'}"
    cmd = build_opencode_command(
        prompt=prompt,
        model=args.model,
        title=title,
        archived=args.archived,
        standalone=not args.use_service,
    )
    if args.dry_run:
        print("CWD:", args.cwd)
        print("CMD:", cmd[:-1], "<prompt>")
        print("--- PROMPT ---")
        print(prompt)
        return 0
    return subprocess.call(cmd, cwd=str(args.cwd), stdin=subprocess.DEVNULL)


if __name__ == "__main__":
    raise SystemExit(main())
