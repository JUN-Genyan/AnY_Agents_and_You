# -*- coding: utf-8 -*-
r"""验一个 agent 能不能接上：拿一句无伤大雅的问话真跑一次，看回复和会话 id 对不对。

    python -m bridge.doctor              列出读到的 agent 和状态
    python -m bridge.doctor gemini       真跑一次（会花掉一点额度）
    python -m bridge.doctor gemini "你好"  换个问法

自己加一个 agent 之后先用它验一遍：命令行拼错、输出格式写错，在这里就能看出来，
不用开会、不用占着会议室。所有配置（bin / args / parse）的写法见 docs/PROVIDERS.md。
"""
import os, sys, time

from . import common
from . import drivers, i18n, registry
from .i18n import tr


def _show(spec):
    bits = [
        spec["id"],
        (tr("（%s）", " (%s)") % spec["label"]) if spec["label"] != spec["id"] else "",
        "driver=%s" % spec["driver"],
        tr("启用", "enabled") if spec["enabled"] else tr("没启用", "disabled"),
        tr("实测过", "verified") if spec["verified"] else tr("没实测", "unverified"),
    ]
    print("  " + "  ".join(x for x in bits if x))
    if spec["bin"]:
        exe = registry.exe_of(spec)
        missing = tr("找不到（PATH 里没有：%s）", "not found (not in PATH: %s)") % tr("、", ", ").join(spec["bin"])
        print(tr("    命令：%s", "    Command: %s") % (" ".join(exe) if exe else missing))
    if spec["driver"] == "http":
        print(tr("    服务：%s", "    Endpoint: %s") % spec["endpoint"])
    if spec["note"]:
        print(tr("    说明：%s", "    Note: %s") % spec["note"])
    if spec["source"]:
        print(tr("    来自：%s", "    Source: %s") % spec["source"])


def main(argv):
    i18n.configure_stdio()
    registry.load()
    args = [a for a in argv if not a.startswith("-")]
    if not args:
        print(tr("读到的 agent（数据目录：%s）\n", "Discovered agents (data dir: %s)\n") % common.LOG_DIR)
        for s in registry.all_specs():
            _show(s)
        if registry.ERRORS:
            print(tr("\n有配置读不了（不影响别的）：", "\nUnreadable configs (other agents unaffected):"))
            for e in registry.ERRORS:
                print("  " + e)
        print(tr("\n检测单个：python -m bridge.doctor <id>", "\nCheck one agent: python -m bridge.doctor <id>"))
        return 0
    pid = args[0].lower()
    spec = registry.get(pid)
    if not spec:
        avail = tr("、", ", ").join(s["id"] for s in registry.all_specs())
        print(tr("没有这个 agent：%s。能用的：%s", "Unknown agent: %s. Available: %s") % (pid, avail))
        return 2
    print(tr("验 %s：\n", "Checking %s:\n") % pid)
    _show(spec)
    if not spec["enabled"]:
        print(tr("\n未启用，已跳过。", "\nDisabled; skipped."))
        return 1
    if spec["driver"] in ("claude", "codex"):
        print(tr("\n内置驱动请在会话中直接使用。", "\nBuilt-in driver; use directly inside a session."))
        return 0
    prompt = args[1] if len(args) > 1 else tr(
        "用一句话说你好，并说明你是哪个模型。",
        "Say hello in one sentence and state which model you are.",
    )
    print(tr("\n发出去的问题：%s", "\nPrompt: %s") % prompt)
    t0 = time.time()
    ok, text, sid, _edits = drivers.call(pid, prompt, None, (), "discuss", None)
    print(tr("用时 %.1fs", "Elapsed %.1fs") % (time.time() - t0))
    print(tr("结果：%s", "Result: %s") % (tr("成功", "OK") if ok else tr("失败", "Failed")))
    if sid:
        print(tr("会话 id：%s", "Session ID: %s") % sid)
    print(tr("回复：\n%s", "Reply:\n%s") % (text or tr("（空）", "(empty)")))
    if not ok:
        src = os.path.basename(spec["source"] or tr("配置", "config"))
        print(tr("\n请检查 %s 中的 args / parse 配置（参考 docs/PROVIDERS.md）。", "\nCheck args / parse in %s (see docs/PROVIDERS.md).") % src)
        return 1
    return 0


def cli():
    """pip 装完之后的控制台命令：ai-bridge-doctor"""
    raise SystemExit(main(sys.argv[1:]))


if __name__ == "__main__":
    import os
    sys.exit(main(sys.argv[1:]))


__getattr__ = common.legacy_path  # legacy path imports
