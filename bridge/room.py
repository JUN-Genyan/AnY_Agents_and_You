# -*- coding: utf-8 -*-
"""一场会议 = 一个 Room。几个 Room 可以同时跑：各自的消息、排队、锁、AI 会话、codex 后台进程都分开。

同一个 Room 里的规矩跟原来一样：
1. 用户发言叫起来的 AI 并行回答（每个 AI 一个线程）；AI 之间的对话进这个 Room 自己的串行队列。
2. 同一个 AI 永远串行（它在这场会议里只有一个会话）：每个 AI 一把锁，无论来源都排队等它自己。
3. 增量在拿到锁之后才取快照，所以排着队的那段时间里新来的消息也会带上。

本文件后半段是会议目录的增删（新建、列表、归档、回收站）和 Rooms（已经读进内存的会议）。"""
import copy, json, math, os, queue, re, secrets, shutil, subprocess, tempfile, threading, time
from contextlib import ExitStack, contextmanager
from datetime import datetime
from typing import Any, Sequence, TYPE_CHECKING
from urllib.parse import quote

from . import common
from . import access, agents, app_settings, debate, detached_jobs, devices, drivers, execution, model_catalog, registry, workspace as ws
from .common import (MAX_ATTACH, MAX_IMAGES, MAX_UPLOAD, MODES,
                     ROOM_RE, current_mode_line, get_logger, in_dir, is_archived, kill_tree, kind_of, mentions, mode_key,
                     norm, now_str, preamble, read_json, ref_safe, safe_title, sanitize_name, write_json, atomic_writer)
from .guard import guard
from .room_history import log_stats, scan, unique_name

logger = get_logger(__name__)
registry.ensure()

# 测试时可替换：ai_caller(ai, prompt, sid, images, mode, room) -> (ok, text, sid, edits)
ai_caller = drivers.call
ai_native_compact = agents.compact_native   # (ai, sid, room) -> bool

QUOTE_LEN = 200
APPROVAL_TIMEOUT = 90
MAX_CONTEXT = 120          # context = full 的 AI（没有会话、每轮递整份记录）最多递多少条，再长就只给最近的
MAX_BOARD = 100
MAX_BOARD_TEXT = 500
BOARD_CMD = re.compile(r"^\s*[【\[](公告|待办|完成|删)[】\]]\s*(.*?)\s*$")
BOARD_KIND = {"公告": "note", "待办": "todo"}
KIND_CN = {"note": "公告", "todo": "待办"}
SEND_CMD = re.compile(r"^\s*[【\[]发送[】\]]\s*(.*?)\s*$")
MD_IMAGE = re.compile(r"!\[([^\]\n]*)\]\(\s*(<[^>\n]+>|(?:[^()\s]|\([^()\n]*\))(?:[^()\n]|\([^()\n]*\))*?)\s*\)")   # 路径里允许一层成对括号，比如 a(1).png
CLOSING = "现在轮到你（%s）回复。只输出你要说的话，不要加发言人前缀。"

# 每场会议每个 AI 一把钥匙：会议室起 claude / codex 时带上，它们的钩子、MCP 调用拿这把钥匙证明"我是哪场会议的哪个 AI"
keys_lock = threading.Lock()


def _replace_undo_file(full, data, suffix):
    """Write beside the target without overwriting an existing user temp file."""
    directory = os.path.dirname(full)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if os.path.isfile(full):
            shutil.copymode(full, tmp)
        os.replace(tmp, full)
    finally:
        if os.path.lexists(tmp):
            try:
                os.remove(tmp)
            except OSError as error:
                logger.debug("Undo temp file remove failed (%s): %s", tmp, error)


def who_by_key(key: str | None) -> tuple[str, str] | None:
    with keys_lock:
        return common.app_context().keys.get(key or "")


# 每个 AI 各一份的那些字段，缺了按这里的默认值补（装了新 agent 之后老会议也能用）
PER_AI_EMPTY = {"last_seen": -1, "announcement_seen": 0, "handed_off": False, "returned": False,
                "mode_seen": "discuss", "ctx": None, "old_sessions": []}


def default_meta(title, ann, wd=None):
    return {"title": title or "会议", "announcement": ann or "", "ann_ver": 1, "created": now_str(),
            "workdir": wd or common.PROJECT,
            "status": "open",
            "last_seen": {a: -1 for a in common.AIS}, "announcement_seen": {a: 0 for a in common.AIS},
            "handed_off": {a: False for a in common.AIS}, "returned": {a: False for a in common.AIS},
            "mode": "discuss", "mode_seen": {a: "discuss" for a in common.AIS},
            "step_seq": 0, "steps": {},
            "board": [], "board_seq": 0, "ctx": {a: None for a in common.AIS},
            "models": {a: {"model": "", "effort": ""} for a in common.AIS},
            "tools": {a: agents.default_tools(a) for a in common.AIS},
            "goal_synced": {"codex": None},
            "participants": registry.default_participants(),
            "old_sessions": {a: [] for a in common.AIS}}


def member_permissions_error(ids, permissions):
    if not isinstance(permissions, dict):
        return "权限必须是对象"
    for pid, value in permissions.items():
        if pid not in ids or not isinstance(value, dict):
            return "权限只能配置给已选择的联系人"
        if any(k not in access.PERMISSIONS or not isinstance(v, bool) for k, v in value.items()):
            return "未知权限或权限值不是布尔值"
    return ""


def fix_meta(m):
    d = default_meta("", "")
    for k, v in d.items():
        m.setdefault(k, v)
    for k, empty in PER_AI_EMPTY.items():
        if not isinstance(m.get(k), dict):
            m[k] = dict(d.get(k) or {})
        for a in common.AIS:
            if a in d.get(k, {}):
                m[k].setdefault(a, d[k][a])
            else:
                m[k].setdefault(a, list() if isinstance(empty, list) else empty)
    if not isinstance(m.get("models"), dict):
        m["models"] = dict(d["models"])
    for a in common.AIS:
        if not isinstance(m["models"].get(a), dict):
            m["models"][a] = {"model": "", "effort": ""}
        m["models"][a].setdefault("model", "")
        m["models"][a].setdefault("effort", "")
    if not isinstance(m.get("tools"), dict):
        m["tools"] = dict(d["tools"])
    for a in common.AIS:
        m["tools"][a] = agents.fix_tools(a, m["tools"].get(a))
    if not isinstance(m.get("goal_synced"), dict):
        m["goal_synced"] = {"codex": None}
    # 谁参加这场会议。老会议没有这个字段：按原来的 claude + codex 算，不让它们突然多出几个 AI
    ok = registry.enabled_ids()
    cur = m.get("participants")
    if not isinstance(cur, list):
        cur = [a for a in ("claude", "codex") if a in ok] or list(ok)
    cur = [a for a in cur if isinstance(a, str) and (a in ok or registry.get(a) is None)]
    m["participants"] = cur
    # 2026-12 一次性迁移：files 权限旧默认 False 让「发文件/发图」从没生效过（真正的边界是工作区路径检查，
    # 文本外泄本就等效），存量房间里 Agent 的 files=False 按新默认纠正为 True；迁移后用户再显式关掉不反复。
    perms = m.get("permissions")
    if isinstance(perms, dict) and not m.get("files_perm_v2"):
        for pid, value in perms.items():
            if isinstance(value, dict) and value.get("files") is False and not access.human(pid):
                value["files"] = True
        m["files_perm_v2"] = True
    return m


# ===== 附件 =====
def _safe_relpath(path, start):
    try:
        return os.path.relpath(path, start).replace("\\", "/")
    except ValueError:
        return os.path.abspath(path).replace("\\", "/")


def make_attachment(full):
    full = os.path.normpath(full)
    real_full = os.path.realpath(full)
    real_meet = os.path.realpath(common.MEET_DIR)
    try:
        same_meet = in_dir(real_full, real_meet)
    except ValueError:
        same_meet = False
    url = ("/files/" + quote(_safe_relpath(real_full, real_meet))) if same_meet else ""
    return {"name": os.path.basename(full).split("_", 1)[-1],
            "path": _safe_relpath(full, common.ATT_BASE),
            "url": url,
            "kind": kind_of(full), "size": os.path.getsize(full)}


def abs_path(att):
    p = att["path"]
    if os.path.isabs(p) or (len(p) >= 2 and p[1] == ":" and p[0].isalpha()):
        return os.path.normpath(p)
    return os.path.normpath(os.path.join(common.ATT_BASE, p))


def fmt_message(m):
    text = m["text"]
    atts = m.get("attachments") or []
    if not text and any(a["kind"] == "audio" for a in atts):
        text = "（语音，未转文字）"
    rt = m.get("reply_to")
    if rt:
        text = ("（回复 [%s] 那条里的这段：“%s”）%s" if rt.get("part") else "（回复 [%s] 的“%s”）%s") % (rt["speaker"], rt["text"], text)
    lines = [("[%s] %s" % (m["speaker"], text)).rstrip()]
    for a in atts:
        label = {"image": "图片", "audio": "音频"}.get(a["kind"], "文件")
        lines.append("[附件 %s] %s" % (label, abs_path(a)))
    return "\n".join(lines)


def delta_images(msgs):
    imgs = []
    for m in reversed(msgs):
        for a in reversed(m.get("attachments") or []):
            if a["kind"] == "image":
                p = abs_path(a)
                if os.path.isfile(p) and p not in imgs:
                    imgs.append(p)
    return list(reversed(imgs[:MAX_IMAGES]))


def md_local_path(target):
    """markdown 图片的目标是不是本机路径；是就返回路径，网址 / data: 之类返回 None。"""
    from urllib.parse import unquote
    t = target.strip().strip("<>").strip()
    if t.lower().startswith("file:"):
        t = unquote(re.sub(r"^file:/*", "", t, flags=re.I))
        if not re.match(r"^[A-Za-z]:", t):
            t = "/" + t
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]+:(?![\\/])", t) and not re.match(r"^[A-Za-z]:[\\/]", t):
        return None   # http:、data: 这类
    if re.match(r"^(//|https?:)", t, re.I):
        return None
    return t


def _hidden_from(m, ai):
    if m.get("origin") in ("shared-result", "guest-discussion", "guest-work-result"):
        return True
    nf = m.get("not_for")
    if isinstance(nf, (list, tuple, set)):
        return ai in nf
    return nf == ai


WRAPUP_TEXT = (
    "【落盘】用户点了落盘按钮。@claude 请按工作文件夹里的 wrapup 技能（.claude/skills/wrapup/SKILL.md）把这场会议到目前为止定下的东西落盘，"
    "技能里怎么写就怎么做。"
    "然后 git commit 并 push：只提交这次落盘改到的文件和改动块，工作区里别人没提交的改动不要带上。"
    "技能里要是有「提醒用户 /compact」之类要用户在终端里敲的步骤，在会议室里省掉。"
    "这一轮不管会议在什么模式，你都有完整权限。没有能落盘的结论就直说，不要硬写。"
    "做完 @用户 汇报：改了哪些文件、提交号、推送成没成。"
)

WRAPUP_GENERIC = (
    "【落盘】用户点了落盘按钮。@claude 请把这场会议到目前为止定下的东西写进工作文件夹（{wd}）里合适的文档："
    "先看这个文件夹有没有自己的规矩（CLAUDE.md / AGENTS.md / README 之类）并照着做；没有就写进最相关的现有文档，"
    "实在没有合适的，就新建一份 .md 会议纪要（已定结论 + 没解决的问题）。"
    "如果这是 git 仓库：git commit，有远端就 push；只提交这次落盘改到的文件和改动块，工作区里别人没提交的改动不要带上。"
    "这一轮不管会议在什么模式，你都有完整权限。没有能落盘的结论就直说，不要硬写。"
    "做完 @用户 汇报：改了哪些文件、提交号、推送成没成。"
)


class Room:
    def __init__(self, rid, d, meta, messages):
        self.id, self.dir, self.meta, self.messages = rid, d, meta, messages
        self.lock = threading.RLock()
        self.send_receipts = {m["send_key"]: (m["send_digest"], m["id"]) for m in messages
                              if m.get("send_key") and m.get("send_digest")}
        self.recall_order = list(dict.fromkeys(read_json(os.path.join(d, "recalled.json")) or []))
        self.recalled = set(self.recall_order)
        if self.recalled:
            self._apply_recalls()
        self.turn_failures = {}
        for message in self.messages:
            self._update_turn_failure(message)
        self.pending: list[tuple[str, str, int | None, access.DispatchContext]] = []
        self.turn_sources: dict[str, int | None] = {}
        self.turn_dispatch: dict[str, access.DispatchContext] = {}
        self.guest_work_requests = {}
        self.interrupting: set[str] = set()
        self.turn_ready = threading.Condition(self.lock)
        self.state: dict[str, Any] = {
            "running": [], "chain": 0,         # running：正在跑的名字列表（压缩时是 "compact:claude" 这样）
            "compacting": set(),                # 排上或正在压缩的 AI（每个 AI 各压各的）
            "force_work": set(),                # 下一轮不管会议在什么模式都按干活模式叫的 AI（落盘用）
            "epoch": {a: 0 for a in common.AIS},       # 停了谁就给谁加一；排队时记下，开跑时对不上就不跑
            "stopped": set(),                   # 被"停"打断、还没收尾的 AI
        }
        self.live = {}        # ai -> {"text": 这一轮最近说的一句中途的话, "time": 时:分:秒, "since": 开跑的时间戳}
        self.turn_approvals = {}
        self.last_ctx = {}    # call_ai 填，process_job 成功后搬进 meta["ctx"]
        self.procs = {}       # ai -> 正在跑的子进程（claude -p），"停"的时候连同子孙进程一起杀
        self.ai_locks = {}           # 按需创建：会开完之后才装上的 agent 也得能叫
        self._locks_guard = threading.Lock()
        self.jobs: queue.Queue[Any] = queue.Queue()   # 这场会议 AI 之间的对话：(标签, 类型, ai)，一个跑完下一个才开始
        self.codex = None     # agents.CodexServer，第一次叫 codex 时起
        self.keys = {}
        with keys_lock:
            for a in common.AIS:
                k = secrets.token_urlsafe(18)
                self.keys[a] = k
                common.app_context().keys[k] = (rid, a)
        # 联系人定义可能比房间先退役或消失；即使 id 已不在注册表，也补齐每个成员
        # 的元数据，让旧房间按“不可用”降级展示，而不是在加载或渲染时抛 KeyError。
        self._ensure_meta_for(self.ais)
        self.closed = False
        self._step_lock = threading.Lock()
        self._undoing = False
        self._recovering = False
        self._leases = 0
        self.touched = time.time()
        self._send_allow = set()
        common.context_thread(target=self._worker, daemon=True, name="room-" + rid).start()
        common.context_thread(target=agents.prewarm, args=(self.workdir(),), daemon=True).start()


    # ---------- 基本 ----------
    @property
    def ais(self):
        """这场会议有哪些 AI。注册表里启用的 + 会外参与者（自己经 /api/post 报到的，注册表里没有）。"""
        cur = self.meta.get("participants") or []
        got = [a for a in cur if a in common.AIS or registry.get(a) is None]
        return got

    def is_guest(self, ai):
        """会外参与者：不在注册表里（IDE 里的 agent、随便哪个 harness 自己报到的）。"""
        return registry.get(ai) is None

    def join_external(self, pid, label=None):
        """让一个会外的东西自己进来：第一次发言带 join=true 就到这场会议报到。返回 (ok, 错误)。"""
        pid = (pid or "").strip().lower()
        if not registry.ID_RE.match(pid):
            return False, "id 只能是小写字母开头、字母数字和 - _，最长 24"
        if pid in registry.RESERVED or pid in registry.CANT_MENTION:
            return False, "%s 是会议室自己用的名字" % pid
        with self.lock:
            cur = list(self.meta.get("participants") or [])
            if pid in cur:
                return True, ""
            self._ensure_meta_for([pid])
            self.meta["participants"] = cur + [pid]
            self.save_meta()
            self.add_message("系统", "%s 加入了（会外参与者，会议室不主动叫它）" % (label or pid), quiet=True)
        return True, ""

    def workdir(self):
        """这场会议的工作文件夹：两个 AI 在这里跑、git 存档 / 撤回也在这里。开会时定死（claude 的会话按文件夹存，中途换了接不上）。"""
        return self.meta.get("workdir") or common.PROJECT

    def title(self):
        return self.meta.get("title") or self.id

    def rename(self, title):
        title = title.strip() if isinstance(title, str) else ""
        if not title or len(title) > 60 or not title.isprintable():
            return False, "会话名称须为 1 至 60 个字符，不能含换行或控制字符"
        with self.lock:
            if self.closed:
                return False, "会话已关闭"
            previous = self.meta["title"]
            self.meta["title"] = title
            try:
                self.save_meta()
            except OSError:
                self.meta["title"] = previous
                raise
        return True, ""

    ANY_SESSION_PREFIX = "[AnY] "

    def session_name(self):
        """AI 那边的会话名带 [AnY] 标注，在各 Harness 原生会话列表里能一眼区分；AnY 自身列表仍显示原始标题。"""
        raw = (self.meta.get("title") or "").strip()
        if not raw:
            return f"{self.ANY_SESSION_PREFIX}会议"
        if raw.startswith(self.ANY_SESSION_PREFIX):
            return raw[:80]
        return f"{self.ANY_SESSION_PREFIX}{raw}"[:80]

    def mode(self):
        return self.meta.get("mode", "discuss")

    def ref_name(self):
        return self.meta.get("ref_name") or ref_safe(self.id)

    def goal(self):
        return (self.meta.get("announcement") or "").strip()

    def goal_text(self):
        return self.goal() or "（还没写目标）"

    def save_meta(self):
        with self.lock:
            if not self.closed:
                write_json(os.path.join(self.dir, "meeting.json"), self.meta)

    def close(self, release_guard=True):
        """会议移进回收站前：停后台、钥匙作废。"""
        with self.lock:
            self.closed = True
        self.jobs.put(None)
        agents.stop_codex(self)
        from . import acp
        acp.stop(self)
        with keys_lock:
            for k in self.keys.values():
                common.app_context().keys.pop(k, None)
        if release_guard:
            guard.release_room(self.id)

    def _update_turn_failure(self, message):
        failure = message.get("failure")
        if failure:
            self.turn_failures[failure["ai"]] = message
        elif message.get("origin") != "external":
            self.turn_failures.pop(message.get("retry_ai", message["speaker"]), None)

    def add_message(self, speaker, text, attachments=None, to_user=False, quiet=False, step=None, not_for=None, origin=None, reply_to=None, progress=None, duration=None, source=None, failure=None, retry_ai=None, approval=None, dispatch_device="", shared_with=None, receipt=None):
        now = datetime.now()
        with self.lock:
            m = {"id": len(self.messages), "speaker": speaker, "text": text, "time": now.strftime("%H:%M:%S")}
            if source is not None:
                m["source_message"] = source
            if dispatch_device:
                m["dispatch_device"] = dispatch_device
            if receipt:
                m["send_key"], m["send_digest"] = receipt
            if shared_with:
                m["shared_with"] = list(shared_with)
            if failure:
                m["failure"] = failure
            if retry_ai:
                m["retry_ai"] = retry_ai
            if approval:
                m["approval"] = approval
            if origin:
                m["origin"] = origin   # 不显示；external = 会议室外的同名 AI 经 /api/post 发的
            if progress:
                m["progress"] = progress
            if duration:
                m["duration"] = duration
            if attachments:
                m["attachments"] = attachments
            if to_user:
                m["to_user"] = True
            if quiet:
                m["quiet"] = True
            if step is not None:
                m["step"] = step
            if not_for:
                m["not_for"] = not_for
            if reply_to:
                if reply_to["id"] in self.recalled:
                    reply_to = {"id": reply_to["id"], "speaker": reply_to["speaker"], "text": "消息已撤回"}
                m["reply_to"] = reply_to
            self.messages.append(m)
            self._update_turn_failure(m)
            self.touched = time.time()
            if not self.closed:
                with open(os.path.join(self.dir, "log.md"), "a", encoding="utf-8") as f:
                    f.write("### %s · %s%s\n%s\n" % (speaker, m["time"], "（→ 用户）" if to_user else "", text))
                    for at in attachments or []:
                        f.write("附件：%s\n" % at["path"])
                    if reply_to:
                        f.write("（回复 %s 的：%s）\n" % (reply_to["speaker"], reply_to["text"]))
                    f.write("\n")
                with open(os.path.join(self.dir, "log.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(m, ensure_ascii=False) + "\n")
                    if receipt:
                        f.flush()
                        os.fsync(f.fileno())
                if receipt:
                    self.send_receipts[receipt[0]] = (receipt[1], m["id"])
        return m

    def _apply_recalls(self):
        for index, message in enumerate(self.messages):
            if message["id"] in self.recalled:
                self.messages[index] = {**{k: message[k] for k in ("id", "speaker", "time", "origin", "source_message") if k in message},
                                        "text": "消息已撤回", "recalled": True}
            elif (reply := message.get("reply_to")) and reply["id"] in self.recalled:
                self.messages[index] = {**message, "reply_to": {
                    "id": reply["id"], "speaker": reply["speaker"], "text": "消息已撤回"}}

    def recall_message(self, mid, speaker):
        with self.lock:
            if self.closed or type(mid) is not int or not 0 <= mid < len(self.messages):
                return 404, {"error": "没有这条消息"}
            if self.messages[mid]["speaker"] != speaker:
                return 403, {"error": "只能撤回自己发的消息"}
            if mid in self.recalled:
                return 200, {"ok": True}
            message = self.messages[mid]
            draft = {key: message[key] for key in ("text", "attachments", "reply_to") if key in message}
            newly_recalled = [mid] + [m["id"] for m in self.messages if m.get("source_message") == mid]
            order = self.recall_order + [i for i in newly_recalled if i not in self.recalled]
            write_json(os.path.join(self.dir, "recalled.json"), order)
            self.recall_order = order
            self.recalled.update(newly_recalled)
            self._apply_recalls()
            queued = {job[0] for job in self.pending if job[2] == mid}
            self.pending[:] = [job for job in self.pending if job[2] != mid]
            self._retain_queued_replies(lambda job: job[2] != mid)
            running = [ai for ai, source in self.turn_sources.items() if source == mid]
            self.interrupting.update(running)
        result = {"ok": True, "draft": draft, "recalled": newly_recalled,
                  "stopped": sorted(queued.union(running))}
        try:
            self._interrupt_turns(running, running)
            detached_jobs.cancel_jobs(self, source=mid)
        except OSError:
            logger.warning("Could not interrupt all work for recalled message %s in %s", mid, self.id, exc_info=True)
            result["stop_error"] = "部分任务未能停止，请检查会议运行状态。"
        finally:
            with self.turn_ready:
                self.interrupting.difference_update(running)
                self.turn_ready.notify_all()
        return 200, result

    def system_note(self, text):
        self.add_message("系统", text, quiet=True)

    # ---------- 附件 ----------
    def files_dir(self):
        return os.path.join(self.dir, "files")

    def save_upload(self, name, reader, size):
        """从 reader 读 size 字节，写进这场会议的 files/ 下，返回完整路径。"""
        fd_ = self.files_dir()
        os.makedirs(fd_, exist_ok=True)
        root, ext = os.path.splitext("%s_%s" % (datetime.now().strftime("%H%M%S"), sanitize_name(name)))
        full, i = os.path.join(fd_, root + ext), 1
        while True:
            if not in_dir(full, fd_):
                raise ValueError("bad path")
            try:
                f = open(full, "xb")
                break
            except FileExistsError:
                i += 1
                full = os.path.join(fd_, "%s_%d%s" % (root, i, ext))
        try:
            with f:
                left = size
                while left > 0:
                    chunk = reader(min(left, 1 << 20))
                    if not chunk:
                        raise IOError("short body")
                    f.write(chunk)
                    left -= len(chunk)
        except Exception:
            try:
                os.remove(full)
            except OSError as cleanup_err:
                logger.debug("Cleanup partial attachment %s failed: %s", full, cleanup_err)
            raise
        return full

    def clean_attachments(self, raw):
        """校验客户端传来的附件：只认这场会议 files 目录里真实存在的文件，其余信息由服务端重算。"""
        out: list[dict[str, Any]] = []
        fd_ = self.files_dir()
        if not isinstance(raw, list):
            return out
        for a in raw[:MAX_ATTACH]:
            if not isinstance(a, dict):
                continue
            full = os.path.normpath(os.path.join(common.ATT_BASE, str(a.get("path", ""))))
            if in_dir(full, fd_) and os.path.isfile(full):
                out.append(make_attachment(full))
        return out

    def share_result(self, message_id, recipients, selection, share_text=True):
        with self.lock:
            if self.closed or type(message_id) is not int or not 0 <= message_id < len(self.messages):
                raise ValueError("找不到这条结果")
            original = self.messages[message_id]
            if original.get("recalled") or original.get("quiet") or original["speaker"] == "系统":
                raise ValueError("这条结果无法分享")
            if not isinstance(recipients, list) or not recipients or any(
                    not isinstance(pid, str) or not access.human(pid) or not access.allowed(self, pid)
                    for pid in recipients):
                raise ValueError("请选择有权查看本会话的外部成员")
            if original.get("origin") == "guest-work-result" and (
                    any(pid not in original.get("shared_with", ()) or access.guest_call_error(self, pid, original["speaker"])
                        for pid in recipients) or not access.permissions(self, original["speaker"])["work"]
                    or not devices.remote_workspace_allowed(self.workdir())):
                raise ValueError("隔离干活的结果仅可分享给仍有授权的请求人")
            raw = original.get("attachments") or []
            if not isinstance(selection, list) or any(type(i) is not int or not 0 <= i < len(raw) for i in selection):
                raise ValueError("附件选择无效")
            selected = self.clean_attachments([raw[i] for i in dict.fromkeys(selection)])
            if len(selected) != len(set(selection)):
                raise ValueError("部分附件已不存在")
            text = original["text"] if share_text else ""
            if not text and not selected:
                raise ValueError("请选择要分享的正文或附件")
            copies = []
            paths = []
            try:
                for item in selected:
                    if item["size"] > MAX_UPLOAD:
                        raise ValueError("附件超过可分享大小")
                    full = os.path.join(common.ATT_BASE, item["path"])
                    with open(full, "rb") as reader:
                        copy_path = self.save_upload(item["name"], reader.read, item["size"])
                    paths.append(copy_path)
                    copies.append(dict(make_attachment(copy_path), name=item["name"]))
                return self.add_message(original["speaker"], text, copies, origin="shared-result",
                                        shared_with=list(dict.fromkeys(recipients)))
            except (ValueError, OSError):
                for path in paths:
                    try:
                        os.unlink(path)
                    except OSError:
                        logger.warning("无法清理未发布的分享附件：%s", path)
                raise

    def shared_attachment(self, pid, message_id, index):
        with self.lock:
            if not access.allowed(self, pid) or not 0 <= message_id < len(self.messages):
                return None
            message = self.messages[message_id]
            attachments = message.get("attachments", [])
            if (message.get("origin") != "shared-result" or message.get("recalled")
                    or not access.visible_message(self, pid, message) or not 0 <= index < len(attachments)):
                return None
            verified = self.clean_attachments([attachments[index]])
            return verified[0] if verified else None

    def send_path(self, path):
        """AI 写的路径 → 本机完整路径（去引号、展开 ~ 和环境变量、相对路径按工作目录）。"""
        p = path.strip().strip("`'\"“”‘’<>").strip()
        if not p:
            return ""
        p = os.path.expandvars(os.path.expanduser(p))
        if not os.path.isabs(p):
            p = os.path.join(self.workdir(), p)
        return os.path.normpath(p)

    def allow_send_paths(self, paths):
        """登记本轮内部工具生成的可外发路径（如 Codex 生图输出目录），仅允许通过 send_file 发送一次。"""
        with self.lock:
            allow = getattr(self, "_send_allow", None)
            if allow is None:
                allow = self._send_allow = set()
            for path in paths or ():
                p = self.send_path(str(path))
                if p:
                    allow.add(os.path.normcase(os.path.realpath(p)))

    def _consume_send_allow(self, path):
        key = os.path.normcase(os.path.realpath(path))
        with self.lock:
            allow = getattr(self, "_send_allow", None)
            if allow and key in allow:
                allow.discard(key)
                return True
        return False

    def send_file(self, path):
        """把 AI 指名的本机文件复制进这场会议 files/，返回附件；不行就抛 ValueError（原因给人看）。"""
        p = self.send_path(path)
        if not p:
            raise ValueError("没写路径")
        if not os.path.isfile(p):
            raise ValueError("找不到文件 %s" % p)
        wd = self.workdir()
        fd_ = self.files_dir()
        if not in_dir(p, fd_) and not in_dir(p, wd) and not self._consume_send_allow(p):
            raise ValueError("安全拦截：不允许发送工作目录外的文件（%s）" % p)
        size = os.path.getsize(p)
        if size > MAX_UPLOAD:
            raise ValueError("%s 太大（%.1f MB，上限 %d MB）" % (p, size / 1048576, MAX_UPLOAD // 1048576))
        if in_dir(p, fd_):   # 本来就是会议附件，不用再复制一份
            return make_attachment(p)
        with open(p, "rb") as f:
            full = self.save_upload(os.path.basename(p), f.read, size)
        return make_attachment(full)

    def apply_send_cmds(self, text, ai=None):
        """把 AI 回复里的【发送】路径行收走、复制文件；正文里指向本机路径的 markdown 图片 ![](路径) 也当发送（它们习惯这么写，网页又显示不了本地路径）。
        返回 (剩下的正文, [附件], [没发成的原因])。代码块里的不算。"""
        keep: list[str] = []
        atts: list[dict[str, Any]] = []
        errs: list[str] = []
        fence = False
        seen: set[str] = set()

        def send(path, label):
            key = os.path.normcase(self.send_path(path))
            if key and key in seen:
                return True   # 同一个文件写了两遍（比如 codex 自己写了【发送】，会议室又按生图结果补了一行），只发一次
            if len(atts) >= MAX_ATTACH:
                errs.append("一次最多发 %d 个，%s 没发" % (MAX_ATTACH, label))
                return False
            try:
                if ai is not None and not access.workspace_path_allowed(self, ai, "read", self.send_path(path)):
                    raise ValueError("此附件不在获准读取的工作区范围内")
                atts.append(self.send_file(path))
                seen.add(key)
                return True
            except Exception as e:
                errs.append(str(e) if isinstance(e, ValueError) else "%s 复制失败：%s" % (label, e))
                return False

        def md_img(m):
            if m.string[:m.start()].count("`") % 2:   # 在行内代码里
                return m.group(0)
            path = md_local_path(m.group(2))
            if path is None:
                return m.group(0)
            return "" if send(path, path) else m.group(0)   # 没发成就留着原文，至少看得到路径

        for line in text.split("\n"):
            if line.lstrip().startswith("```"):
                fence = not fence
            if fence:
                keep.append(line)
                continue
            m = SEND_CMD.match(line)
            if m:
                send(m.group(1), m.group(1))
                continue
            if "![" in line:
                new = MD_IMAGE.sub(md_img, line)
                if new != line and not new.strip():
                    continue   # 整行只有图片，收走后不留空行
                line = new.rstrip() if new != line else line
            keep.append(line)
        return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip(), atts, errs

    def send_note(self, by, errs):
        if errs:
            self.add_message("系统", "%s 的文件没发成：%s" % (by, "；".join(errs)))   # 不 quiet：发的人下一轮能看到

    # ---------- 目标（原来的"公告"）----------
    def write_announcement(self, text):
        with self.lock:
            self.meta["announcement"] = text
            self.meta["ann_ver"] += 1
            self.save_meta()
        self.add_message("系统", "会议目标改了", quiet=True)

    # ---------- 看板（公告 + 待办），用户和两个 AI 都能写 ----------
    def board_text(self):
        items = self.meta.get("board") or []
        if not items:
            return "（看板是空的）"
        out = []
        for it in items:
            tag = "已完成" if it.get("done") else KIND_CN.get(it["kind"], "公告")
            out.append("#%d [%s] %s（%s）" % (it["id"], tag, it["text"], it["by"]))
        return "\n".join(out)

    def board_op(
        self, by: str, op: str, kind: str | None = None, text: str = "", ids: Sequence[int] = ()
    ) -> str | None:
        """改看板，返回给人看的一句话（没改成返回 None）。调用方负责发消息。"""
        with self.lock:
            board = self.meta["board"]
            if op == "add":
                text = (text or "").strip()[:MAX_BOARD_TEXT]
                if not text or kind not in KIND_CN or len(board) >= MAX_BOARD:
                    return None
                self.meta["board_seq"] += 1
                board.append({"id": self.meta["board_seq"], "kind": kind, "text": text, "by": by,
                              "done": False, "time": now_str()})
                self.save_meta()
                return "加了%s #%d：%s" % (KIND_CN[kind], self.meta["board_seq"], text)
            hit = [it for it in board if it["id"] in ids]
            if not hit:
                return None
            if op in ("done", "undone"):
                for it in hit:
                    it["done"] = op == "done"
                word = "勾掉了" if op == "done" else "取消勾选了"
            elif op == "del":
                self.meta["board"] = [it for it in board if it["id"] not in ids]
                word = "删了"
            else:
                return None
            self.save_meta()
            return word + "、".join("#%d" % it["id"] for it in hit)

    def apply_board_cmds(self, speaker, text):
        """把 AI 回复里的【公告】【待办】【完成】【删】行收走、改看板。返回 (剩下的正文, [改动描述])。代码块里的不算。"""
        keep, changes, fence = [], [], False
        for line in text.split("\n"):
            if line.lstrip().startswith("```"):
                fence = not fence
            m = None if fence else BOARD_CMD.match(line)
            if not m:
                keep.append(line)
                continue
            word, body = m.group(1), m.group(2)
            if word in BOARD_KIND:
                r = self.board_op(speaker, "add", BOARD_KIND[word], body)
            else:
                ids = [int(x) for x in re.findall(r"\d+", body)]
                r = self.board_op(speaker, "done" if word == "完成" else "del", ids=ids)
            changes.append(r or "（没改成：%s）" % line.strip())
        return "\n".join(keep).strip(), changes

    def board_note(self, by, changes, not_for=None):
        if changes:
            self.add_message("系统", "看板：%s %s" % (by, "；".join(changes)), not_for=not_for)

    # ---------- 上下文用量 ----------
    def _lookup_context_window(self, ai):
        try:
            caps = model_catalog.capabilities(self, ai)
            resolved = model_catalog.resolve_effective(self, ai, caps)
            active_model = resolved["effective_model"] or resolved["default_model"]
            win, src = model_catalog.resolve_context_window(ai, active_model, self.workdir(), caps)
            if win:
                return win, src
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.debug("context window lookup skipped for %s: %s", ai, exc)
        return 0, ""

    def ctx_info(self, ai):
        raw = self.meta.get("ctx", {}).get(ai)
        if not isinstance(raw, dict):
            return raw
        entry = dict(raw)
        used = entry.get("used") or 0
        win = entry.get("window") or 0
        src = str(entry.get("window_source") or "")
        # Refresh dynamic window when missing (e.g. historical records) or when
        # only a non-reported fallback was stored so user custom edits apply immediately.
        if used and (not win or src in ("custom", "reference")):
            looked_up, looked_src = self._lookup_context_window(ai)
            if looked_up:
                entry["window"] = int(looked_up)
                entry["window_source"] = looked_src
            elif src == "custom":
                entry["window"] = None
                entry.pop("window_source", None)
        return entry

    def note_ctx(self, ai, res):
        used, win = res.get("ctx_used"), res.get("ctx_win")
        win_src = "reported" if win else ""
        raw_ratio = res.get("ctx_ratio")
        ratio = None
        if isinstance(raw_ratio, (int, float)) and not isinstance(raw_ratio, bool) and raw_ratio > 0:
            ratio = min(1.0, float(raw_ratio))
        if used and not win:
            looked_up, looked_src = self._lookup_context_window(ai)
            if looked_up:
                win = looked_up
                win_src = looked_src
        if used or ratio is not None:
            entry: dict[str, Any] = {"used": int(used) if used else 0, "window": int(win) if win else None, "time": now_str()}
            if win and win_src:
                entry["window_source"] = win_src
            if ratio is not None:
                entry["ratio"] = round(ratio, 4)
            self.last_ctx[ai] = entry

    # ---------- 给 AI 的提示 ----------
    def system_instructions(self, ai, mode=None):
        mode = mode or self.mode()
        base = ("你在本会话中的身份是 @%s。\n" % ai +
                preamble(mode, self.execution_workdir(ai), self.ais, current=ai) +
                "\n本会话授予你的权限：" + json.dumps(access.permissions(self, ai), ensure_ascii=False) +
                "。false 表示禁止，不得绕过；具体工具和文件操作仍受服务端权限及文件护栏约束。")
        suffix = app_settings.prompt_suffix()
        return base + ("\n" + suffix if suffix else "")

    def instruction_signature(self, ai, mode=None):
        import hashlib
        return hashlib.sha256(self.system_instructions(ai, mode).encode("utf-8")).hexdigest()

    def delta_for(self, ai):
        """自 last_seen 之后、别人说的新消息（不含它自己、不含 quiet 的系统记号）。返回 (消息列表, 截止 id)。"""
        with self.lock:
            ls = self.meta["last_seen"][ai]
            upto = len(self.messages) - 1
            d = [m for m in self.messages[ls + 1:]
                 if not m.get("recalled") and (m["speaker"] != ai or m.get("origin") == "external") and not m.get("quiet") and not _hidden_from(m, ai)]
        return d, upto

    def build_prompt(self, ai, mode=None, fresh=False):
        """返回 (prompt, upto, ann_ver, images)。会话还没建 = 第一次叫，带前言和目标；否则只递增量。
        配置里 context = full 的（没有会话概念的 CLI：gemini、crush 之类）每轮都递整份会议记录，它自己没有记忆。
        fresh=True：会话刚失效、要按第一次叫重来，即使旧会话还在也带前言并递整份记录。"""
        with self.lock:
            spec = registry.get(ai) or {}
            full = spec.get("context") == "full"
            cp = (self.meta.get("compact_checkpoints") or {}).get(ai)
            cp = cp if isinstance(cp, dict) and cp.get("summary") else None
            cp_upto = int(cp.get("upto", -1)) if cp is not None else -1
            first = fresh or not self.meta.get(ai + "_session")
            rebuilding = first and self.meta.get("recall_context", {}).get(ai, {}).get("rebuild")
            d, upto = self.delta_for(ai)
            if full:                      # 没会话的：给整份记录（或压缩检查点之后的记录），太长的截掉前面
                tail = self.messages[cp_upto + 1:] if cp is not None else self.messages
                d = [m for m in tail if not m.get("recalled") and not m.get("quiet") and not _hidden_from(m, ai)][-MAX_CONTEXT:]
                first = True
            elif fresh or rebuilding or (first and (cp is not None or self.meta["last_seen"].get(ai, -1) >= 0)):
                tail = self.messages[cp_upto + 1:] if cp is not None else self.messages
                d = [m for m in tail
                     if not m.get("recalled") and (rebuilding or m["speaker"] != ai or m.get("origin") == "external")
                     and not m.get("quiet") and not _hidden_from(m, ai)][-MAX_CONTEXT:]
            ver = self.meta["ann_ver"]
            parts = []
            mode = mode or self.mode()
            native = (registry.get(ai) or {}).get("driver") in ("claude", "codex") and execution.local(self, ai)
            changed = self.meta.get("instruction_seen", {}).get(ai) != self.instruction_signature(ai, mode)
            if not native and (first or changed):
                allowed = [label for key, label in {"read":"读消息", "post":"发言", "trigger":"唤起成员", "board":"改看板", "files":"发文件", "work":"修改文件/执行命令"}.items() if access.permissions(self, ai)[key] and (key != "work" or mode == "work")]
                title_prefix = (self.session_name() + "\n") if first else ""
                parts.append(title_prefix + "【AnY】你是 @%s；工作目录：%s；%s。仅允许：%s。遵守文件护栏；用 @成员 交接、@用户 汇报。附件用【发送】路径；看板用【公告】/【待办】内容、【完成】编号。" %
                             (ai, self.execution_workdir(ai), "讨论模式，只读" if mode != "work" else "干活模式", "、".join(allowed) or "无"))
            elif native and not first and changed:
                perms = access.permissions(self, ai)
                allowed = [label for key, label in {"read":"读消息", "post":"发言", "trigger":"唤起成员", "board":"改看板", "files":"发文件", "work":"修改文件/执行命令"}.items() if perms[key] and (key != "work" or mode == "work")]
                parts.append("【AnY 模式与权限已更新】当前为%s；最新允许：%s（最新权限：%s）。以此为准，覆盖此前会话中的旧模式/旧权限。" %
                             ("干活模式" if mode == "work" else "讨论模式，只读", "、".join(allowed) or "无",
                              json.dumps(perms, ensure_ascii=False)))
            if not first and not parts:
                parts.append(current_mode_line(mode))
            if first:
                if self.goal():
                    parts.append("这场会议的目标：\n" + self.goal_text())
                if self.meta.get("board"):
                    parts.append("看板：\n" + self.board_text())
                if cp is not None:
                    parts.append("此前会议摘要：\n" + cp["summary"])
            else:
                if self.meta["announcement_seen"][ai] != ver:
                    parts.append("会议目标改了，新的目标：\n" + self.goal_text())
                if self.meta["returned"][ai]:
                    parts.append("（你刚才在终端里跟用户单独干了一段活，那段你自己记得；下面是这期间会议室里的新消息）")
            body = "\n\n".join(fmt_message(m) for m in d) or "（没有新消息）"
            head = "会议记录：" if full else ("会议记录：" if first else "新消息：")
            parts.append(head + "\n" + body)
        return "\n\n".join(parts), upto, ver, delta_images(d)

    # ---------- 模型 / effort ----------
    def own_models(self, ai):
        mo = (self.meta.get("models") or {}).get(ai) or {}
        return (mo.get("model") or "").strip(), (mo.get("effort") or "").strip()

    def effective_models(self, ai):
        """实际生效的 (模型, effort)：会议自己设了用自己的，没设用会议室默认 ROOM_DEFAULTS。"""
        m, e = self.own_models(ai)
        dm, de = agents.ROOM_DEFAULTS[ai]
        options = model_catalog.capabilities(self, ai).get("efforts_by_model", {})
        if m and de and de not in options.get(m, agents.effort_options(ai, m)):
            de = ""
        return (m or dm), (e or de)

    def model_label(self, ai, model_labels=None, state=None, live=None, capabilities=None, resolved=None):
        capabilities = capabilities or model_catalog.capabilities(self, ai)
        state = state or model_catalog.state(self, ai)
        if live is not None and not state.get("observed"):
            state = dict(state, observed=live)
        resolved = resolved or model_catalog.resolve_effective(self, ai, capabilities, state)
        m = resolved["effective_model"]
        e = resolved["effective_effort"]
        if model_labels is None:
            model_labels = capabilities.get("model_labels")
        shown = model_catalog.display_model_name(m, model_labels) if m else ""
        if not shown:
            return "未获取模型索引"
        return ("%s · %s" % (shown, e)) if e else shown

    def model_info(self, ai):
        m, e = self.own_models(ai)
        capabilities = model_catalog.capabilities(self, ai)
        model_labels = capabilities.get("model_labels")
        state = model_catalog.state(self, ai)
        live = capabilities.get("observed")
        if live is not None:
            state["observed"] = live
        resolved = model_catalog.resolve_effective(self, ai, capabilities, state)
        effective_model = resolved["effective_model"]
        effective_effort = resolved["effective_effort"]
        default_model = resolved["default_model"]
        default_effort = resolved["default_effort"]
        if capabilities["effort_supported"]:
            for key in (effective_model, default_model):
                if key:
                    capabilities["efforts_by_model"].setdefault(key, agents.effort_options(ai, key))
        label = self.model_label(ai, model_labels=model_labels, state=state, live=live, capabilities=capabilities, resolved=resolved)
        efforts = capabilities["efforts_by_model"].get(effective_model, agents.effort_options(ai, effective_model)) if capabilities["effort_supported"] else []
        default_parts = [p for p in (model_catalog.display_model_name(default_model, model_labels) if default_model else "", default_effort) if p]
        return {"model": m, "effort": e, "effective_model": effective_model, "effective_effort": effective_effort,
                "label": label, "default": " · ".join(default_parts),
                "default_model": default_model,
                "default_effort": default_effort,
                "efforts": efforts,
                **capabilities, **state}

    def set_models(self, ai, model, effort):
        """改某个 AI 在这场会议的模型 / effort（空 = 恢复当前接入默认）。返回 (ok, 错误, 是否换了模型)。"""
        if ai not in self.ais:
            return False, "未知 AI", False
        model, effort = (model or "").strip(), (effort or "").strip()
        capabilities = model_catalog.capabilities(self, ai)
        if model and not capabilities["model_supported"]:
            return False, "当前执行端没有模型写入接口，会议室不能修改其模型", False
        if effort and not capabilities["effort_supported"]:
            return False, "此 Agent 的接入方式尚不支持设置思考强度", False
        if model and not agents.MODEL_RE.match(model):
            return False, "模型名不合法", False
        resolved = model_catalog.resolve_effective(self, ai, capabilities)
        cur_model = model or resolved["default_model"] or agents.ROOM_DEFAULTS[ai][0]
        if effort and (not agents.EFFORT_RE.match(effort) or effort not in capabilities["efforts_by_model"].get(cur_model, agents.effort_options(ai, cur_model))):
            return False, "effort 不在可选范围内", False
        with self.lock:
            if self.busy_for(ai):
                return False, "%s 还在回复，等它说完再改" % ai, False
            if execution.binding(self, ai)["phase"] != "ready":
                return False, "执行端正在交接，结束后再修改模型", False
            if (model or effort) and execution.binding(self, ai)["endpoint"] == "desktop":
                return False, "当前桌面接入没有模型写入接口", False
            old_m, old_e = self.own_models(ai)
            if (old_m, old_e) == (model, effort):
                return True, "", False
            self.meta["models"][ai] = {"model": model, "effort": effort}
            try:
                self.save_meta()
            except OSError:
                self.meta["models"][ai] = {"model": old_m, "effort": old_e}
                raise
            self.add_message("系统", "%s 换成了 %s" % (ai, self.model_label(ai)), quiet=True)
        return True, "", old_m != model

    # ---------- MCP / 技能 / 插件 ----------
    def tools_info(self, ai):
        return agents.tools_info(ai, self.meta["tools"][ai], self.workdir())

    def set_tools(self, ai, cfg):
        """改这场会议里某个 AI 的 MCP / 技能 / 插件开关。返回 (ok, 错误)。"""
        if ai not in self.ais:
            return False, "未知 AI"
        new = agents.fix_tools(ai, cfg)
        with self.lock:
            if self.busy_for(ai):
                return False, "%s 还在回复，等它说完再改" % ai
            if new == self.meta["tools"][ai]:
                return True, ""
            self.meta["tools"][ai] = new
            self.save_meta()
            self.add_message("系统", "%s 的工具换了：%s" % (ai, agents.tools_summary(ai, new)), quiet=True)
        if ai == "codex":
            agents.stop_codex(self)   # 下一轮按新配置重起
        return True, ""

    # ---------- 谁参加这场会议 ----------
    def _ensure_meta_for(self, ids):
        """把一个新 agent 在这场比赛里要用的那些字段补上（老会议里没有它）。"""
        for a in ids:
            for k, empty in PER_AI_EMPTY.items():
                self.meta.setdefault(k, {})
                self.meta[k].setdefault(a, list() if isinstance(empty, list) else empty)
            self.meta.setdefault("models", {}).setdefault(a, {"model": "", "effort": ""})
            self.meta.setdefault("tools", {}).setdefault(a, agents.default_tools(a))
            if a not in self.keys:
                with keys_lock:
                    self.keys[a] = secrets.token_urlsafe(18)
                    common.app_context().keys[self.keys[a]] = (self.id, a)

    def set_participants(self, ids, member_permissions=None, guest_discussion=None, dispatch_devices=None):
        """Change members and optional permissions in one metadata save; an empty room is valid."""
        ok_ids = registry.enabled_ids()
        if not isinstance(ids, list):
            return False, "成员必须是联系人 ID 列表"
        want = [a for a in ids if isinstance(a, str)]
        bad = [a for a in want if a not in ok_ids]
        if bad:
            return False, "没装或没启用：%s" % "、".join(bad)
        want = [a for a in ok_ids if a in want]      # 按注册表的顺序
        with self.lock:
            old = list(self.ais)
            if want == old and member_permissions is None and guest_discussion is None and dispatch_devices is None:
                return True, ""
            old_perms = {pid: access.permissions(self, pid) for pid in old}
            old_guest = dict(self.meta.get("guest_discussion", {}))
            affected: set[str] = set(old) - set(want)
            if member_permissions is not None:
                for pid in want:
                    if pid in old:
                        next_perm = dict(access.HUMAN_PERMISSIONS if access.human(pid) else access.PERMISSIONS,
                                         **member_permissions.get(pid, {}))
                        if next_perm != old_perms.get(pid):
                            affected.add(pid)
            if guest_discussion is not None:
                for pid in want:
                    if pid in old and bool(guest_discussion.get(pid)) != bool(old_guest.get(pid)):
                        affected.add(pid)
            busy_affected = [pid for pid in affected if self.busy_for(pid)]
            if busy_affected:
                return False, "%s 还在回复，等它说完再调整其权限或移除" % "、".join(busy_affected)
            previous = copy.deepcopy(self.meta)
            old_work = {pid: old_perms[pid]["work"] for pid in old}
            self._ensure_meta_for(want)
            self.meta["participants"] = want
            for pid in set(old) - set(want):
                self.prune_contact_policies(pid)
            if "revoked_users" in self.meta:
                self.meta["revoked_users"] = [pid for pid in self.meta["revoked_users"] if pid not in want]
            joined = self.meta.get("member_joined_at", {})
            self.meta["member_joined_at"] = {
                pid: joined.get(pid, 0) if pid in old else len(self.messages)
                for pid in want if access.human(pid)
            }
            shared = self.meta.get("guest_discussion", {}) if guest_discussion is None else guest_discussion
            self.meta["guest_discussion"] = {pid: True for pid in want if shared.get(pid) and access.guest_model(pid)}
            grants = self.meta.setdefault("guest_runner_grants", {})
            if guest_discussion is not None:
                for pid in want:
                    runner = access.guest_model(pid) if shared.get(pid) else None
                    if runner:
                        grants[pid] = runner["image"]
                    elif pid not in self.meta.get("agent_policies", {}) or "accept_users" not in self.meta["agent_policies"][pid]:
                        grants.pop(pid, None)
            if dispatch_devices is not None:
                self.meta["dispatch_devices"] = list(dispatch_devices)
            self.meta["tools"] = {a: self.meta["tools"].get(a) or agents.default_tools(a) for a in common.AIS}
            if member_permissions is not None:
                self.meta["permissions"] = {
                    pid: dict(access.HUMAN_PERMISSIONS if access.human(pid) else access.PERMISSIONS,
                              **member_permissions.get(pid, {})) for pid in want
                }
                self.meta["files_perm_v2"] = True
            try:
                self.save_meta()
            except OSError:
                self.meta = previous
                raise
            enabled: list[str] = []
            disabled: list[str] = []
            for pid in want:
                allowed = access.permissions(self, pid)["work"]
                if allowed != old_work.get(pid, False):
                    (enabled if allowed else disabled).append(pid)
            if enabled:
                self.system_note("已允许干活：" + "、".join(enabled))
            if disabled:
                self.system_note("已关闭干活权限：" + "、".join(disabled))
            if want == old:
                return True, ""
            added = [a for a in want if a not in old]
            gone = [a for a in old if a not in want]
            bits = ["这场会议现在有：" + "、".join(want)]
            if added:
                bits.append("新加入：" + "、".join(added))
            if gone:
                bits.append("退出：" + "、".join(gone) + "（它的会话还留着，重新勾上就能接上）")
            self.add_message("系统", "；".join(bits), quiet=True)
        return True, ""

    def set_members(self, ids, permissions, guest_discussion=None, dispatch_devices=None):
        if not isinstance(ids, list) or any(not isinstance(pid, str) for pid in ids):
            return False, "成员必须是联系人 ID 列表"
        if error := member_permissions_error(ids, permissions):
            return False, error
        if guest_discussion is not None and (not isinstance(guest_discussion, dict) or any(
                pid not in ids or not access.guest_model(pid) or type(value) is not bool
                for pid, value in guest_discussion.items())):
            return False, "当前没有可隔离开放给外部成员的 Agent"
        with self.lock:
            codex_before = (
                "codex" in self.ais,
                copy.deepcopy(access.permissions(self, "codex")) if "codex" in self.ais else None,
                bool(self.meta.get("guest_discussion", {}).get("codex")),
            )
        ok, msg = self.set_participants(ids, permissions, guest_discussion, dispatch_devices)
        if not ok:
            return ok, msg
        with self.lock:
            codex_after = (
                "codex" in self.ais,
                copy.deepcopy(access.permissions(self, "codex")) if "codex" in self.ais else None,
                bool(self.meta.get("guest_discussion", {}).get("codex")),
            )
        if codex_before != codex_after:
            agents.stop_codex(self)
        return True, ""

    def remove_external_human(self, pid):
        with self.lock:
            if not access.human(pid) or pid not in self.ais:
                return False
            previous = copy.deepcopy(self.meta)
            self.meta["participants"] = [member for member in self.ais if member != pid]
            self.meta["revoked_users"] = list(dict.fromkeys([*self.meta.get("revoked_users", []), pid]))
            for key in ("permissions", "member_joined_at"):
                self.meta.get(key, {}).pop(pid, None)
            self.prune_contact_policies(pid)
            try:
                self.save_meta()
            except OSError:
                self.meta = previous
                raise
            self.pending[:] = [job for job in self.pending if job[3].root != pid]
            self._retain_queued_replies(lambda job: job[3].root != pid)
            return True

    def prune_contact_policies(self, pid):
        for key in ("user_policies", "agent_policies"):
            policies = self.meta.get(key, {})
            policies.pop(pid, None)
            for row in policies.values():
                for field in ("call_agents", "accept_users", "accept_agents", "handoff_targets"):
                    if field in row:
                        row[field] = [value for value in row[field] if value != pid]

    def revoke_agent(self, pid):
        with self.turn_ready:
            if pid not in self.ais or access.human(pid):
                return False
            previous = copy.deepcopy(self.meta)
            self.meta["participants"] = [member for member in self.ais if member != pid]
            for key in ("permissions", "guest_discussion"):
                self.meta.get(key, {}).pop(pid, None)
            self.prune_contact_policies(pid)
            try:
                self.save_meta()
            except OSError:
                self.meta = previous
                raise
            self.interrupting.add(pid)
            self.state["epoch"][pid] = self.state["epoch"].get(pid, 0) + 1
            self.state["force_work"].discard(pid)
            self.pending[:] = [job for job in self.pending if job[0] != pid]
            self._retain_queued_replies(lambda job: job[0] != pid)
            if pid in self.state["running"]:
                self.state["stopped"].add(pid)
        try:
            self._interrupt_turns([pid], [pid], revoked=True)
            detached_jobs.cancel_jobs(self, [pid])
        finally:
            with self.turn_ready:
                self.interrupting.discard(pid)
                self.turn_ready.notify_all()
        self.add_message("系统", "已撤销 @%s 的本会话授权" % pid)
        return True

    def revoke_guest_discussion(self, pid):
        with self.lock:
            if pid not in self.ais or access.human(pid):
                return False
            previous = copy.deepcopy(self.meta)
            self.meta.setdefault("guest_discussion", {}).pop(pid, None)
            self.meta.setdefault("guest_runner_grants", {}).pop(pid, None)
            for request in self.guest_work_requests.values():
                if request["agent"] == pid:
                    request["state"] = "revoked"
            policy = self.meta.get("agent_policies", {}).get(pid, {})
            if "accept_users" in policy:
                policy["accept_users"] = []
            try:
                self.save_meta()
            except OSError:
                self.meta = previous
                raise

            def keep(job):
                return job[0] != pid or not access.human(job[3].root)

            self.pending[:] = [job for job in self.pending if keep(job)]
            self._retain_queued_replies(keep)
            context = self.turn_dispatch.get(pid)
            if context and access.human(context.root):
                self.state["stopped"].add(pid)
            return True

    def revoke_dispatch_device(self, device_id):
        self._revoke_dispatch(lambda context: device_id in context.devices(), device_id)

    def revoke_workspace_dispatch(self):
        def denied(context):
            return context.ceiling == "work" and not devices.dispatch_work_allowed(context.devices(), self.workdir())

        self._revoke_dispatch(denied)

    def _revoke_dispatch(self, denied, device_id=None):
        with self.turn_ready:
            running = [ai for ai, context in self.turn_dispatch.items() if denied(context)]

            def keep(job):
                return not denied(job[3])

            self.pending[:] = [job for job in self.pending if keep(job)]
            self._retain_queued_replies(keep)
            if device_id and self.state.get("debate_active") and self.meta.get("debate", {}).get("device") == device_id:
                self.state["debate_cancelled"] = True
            if not running:
                return
            self.interrupting.update(running)
            self.state["stopped"].update(running)
        try:
            self._interrupt_turns(running, running, revoked=True)
            for ai in running:
                detached_jobs.cancel_jobs(self, [ai])
        finally:
            with self.turn_ready:
                self.interrupting.difference_update(running)
                self.turn_ready.notify_all()

    def set_device_dispatch(self, device_id, allowed):
        """Grant or revoke room dispatch authorization for a paired owner device."""
        with self.lock:
            current = list(self.meta.get("dispatch_devices", []))
            want = list(dict.fromkeys([*current, device_id])) if allowed else [pid for pid in current if pid != device_id]
            if want != current:
                previous = list(current)
                self.meta["dispatch_devices"] = want
                try:
                    self.save_meta()
                except OSError:
                    self.meta["dispatch_devices"] = previous
                    raise
        if not allowed:
            self.revoke_dispatch_device(device_id)

    def set_contact_policies(self, users, agent_policies, confirm_agent=""):
        with self.lock:
            if self.closed or self.busy_for():
                raise ValueError("请先结束正在执行的任务，再调整共享权限")
            users, agent_policies = access.normalize_policies(self, users, agent_policies)
            previous = copy.deepcopy(self.meta)
            self.meta.update(user_policies=users, agent_policies=agent_policies)
            grants = self.meta.setdefault("guest_runner_grants", {})
            for pid, policy in agent_policies.items():
                if pid != confirm_agent and policy.get("accept_users") == previous.get("agent_policies", {}).get(pid, {}).get("accept_users"):
                    continue
                runner = access.guest_model(pid) if policy.get("accept_users") else None
                if runner:
                    grants[pid] = runner["image"]
            try:
                self.save_meta()
            except OSError:
                self.meta = previous
                raise

    def set_contact_policy(self, pid, policy):
        with self.lock:
            if pid not in self.ais or not isinstance(policy, dict):
                raise ValueError("请选择本会话的联系人与有效授权")
            users = copy.deepcopy(self.meta.get("user_policies", {}))
            agents = copy.deepcopy(self.meta.get("agent_policies", {}))
            (users if access.human(pid) else agents)[pid] = policy
            self.set_contact_policies(users, agents, "" if access.human(pid) else pid)

    def reset_session(self, ai):
        with self.lock:
            if self.closed or ai not in self.ais:
                return False, "此 Agent 不在当前会话"
            if self.busy_for(ai) or self.meta.get("handed_off", {}).get(ai) or execution.binding(self, ai)["phase"] != "ready":
                return False, "请先等 %s 空闲并收回执行端" % ai
            sid = self.meta.get(ai + "_session")
            if not sid:
                return False, "此 Agent 没有可重开的会话"
            previous = copy.deepcopy(self.meta)
            self.meta["old_sessions"][ai].append(sid)
            self.meta.pop(ai + "_session")
            self.meta["last_seen"][ai] = -1
            self.meta["ctx"][ai] = None
            try:
                self.save_meta()
            except OSError:
                self.meta = previous
                raise
            self.system_note("已重置 %s 的会话接续，下次 @ 它时会新开会话" % ai)
        return True, ""

    def _recall_requires_rebuild(self, ai):
        previous = self.meta.get("recall_context", {}).get(ai, {})
        frontier = max(previous.get("upto", -1), self.meta["last_seen"][ai])
        return any(mid <= frontier for mid in self.recall_order[previous.get("count", 0):])

    def _prepare_recall_context(self, ai):
        """Rotate a local session if its previously supplied context includes a new recall.

        Called under the room lock immediately before taking the next prompt snapshot.
        """
        if not execution.local(self, ai):
            return
        state = self.meta.setdefault("recall_context", {})
        previous = state.get(ai, {})
        rebuild = previous.get("rebuild", False) and not self.meta.get(ai + "_session")
        if self._recall_requires_rebuild(ai):
            rebuild = True
            sid = self.meta.pop(ai + "_session", None)
            if sid and sid not in self.meta["old_sessions"][ai]:
                self.meta["old_sessions"][ai].append(sid)
            self.meta["last_seen"][ai] = -1
            self.meta["ctx"][ai] = None
            self.meta.get("instruction_seen", {}).pop(ai, None)
            self.meta.get("compact_checkpoints", {}).pop(ai, None)
        state[ai] = {"count": len(self.recall_order), "upto": len(self.messages) - 1, "rebuild": rebuild}
        self.save_meta()

    def member_mode(self, ai, requested=None):
        allowed = access.permissions(self, ai)["work"]
        if (registry.get(ai) or {}).get("driver") == "external":
            from .members import broker
            allowed = allowed and broker.status(ai)["allow_work"]
        return (requested or self.mode()) if allowed else "discuss"

    def active_member_mode(self, ai):
        context = self.turn_dispatch.get(ai)
        return context.ceiling if context else self.member_mode(ai)

    def execution_workdir(self, ai):
        if (registry.get(ai) or {}).get("driver") == "external":
            from .members import broker
            return broker.status(ai)["workdir"] or "该成员设备上配置的工作文件夹"
        return self.workdir()

    # ---------- 模式 ----------
    def set_mode(self, mode):
        """切模式。返回 (ok, 错误)。"""
        if mode not in MODES:
            return False, "未知模式"
        with self.lock:
            if self.meta.get("mode") == mode:
                return True, ""
            if self.busy_for():
                return False, "AI 还在回复，等它们说完再切模式"
            self.meta["mode"] = mode
            self.state["chain"] = 0
            self.save_meta()
        agents.stop_codex(self)   # 两种模式加载的工具不一样，下一轮按新模式重起
        return True, ""

    # ---------- 干活模式：一步一步的改动记录、撤回 ----------
    def record_step(self, ai, pre_tree, edits, t0, t1, *, raw_snapshot=True, job_id=""):
        """AI 跑完后，按它自己的操作记录生成这一步的改动清单（只有记录里出现的文件才算）。有改动就记一步、插系统消息。"""
        with self._step_lock:
            if job_id:
                with self.lock:
                    for seq, step in self.meta["steps"].items():
                        if step.get("job_id") == job_id:
                            return int(seq)
            return self._record_step(ai, pre_tree, edits, t0, t1, raw_snapshot=raw_snapshot, job_id=job_id)

    def _record_step(self, ai, pre_tree, edits, t0, t1, *, raw_snapshot, job_id):
        edits = [{"path": e} if isinstance(e, str) else e for e in edits or [] if isinstance(e, (str, dict))]
        ncmd = sum(1 for e in edits if e.get("op") == "command")
        wd = self.workdir()
        try:
            top, _ = ws.git_dirs(wd)
            inside, outside = ws.split_edits(edits, top, wd)
            files = ws.build_files(wd, pre_tree, inside) if inside else []
        except Exception as e:
            self.add_message("系统", "改动记录生成失败：%s。%s 这一步改了什么看不到，也撤不回" % (e, ai))
            return None
        if not files and not outside and not ncmd:
            return None
        seq = None
        mine = {f["path"] for f in files}
        clash: dict[str, str] = {}
        for who, o in steps_in_repo(top):   # 时间上重叠、又改了同一个文件（这场会议的另一个 AI，或别的会议里的 AI）
            if (who == self.id and o["ai"] == ai) or o.get("undone") or o.get("t0") is None:
                continue
            if o["t0"] < t1 and t0 < o["t1"]:
                for f in o["files"]:
                    if f["path"] in mine:
                        clash.setdefault(f["path"], o["ai"] if who == self.id else "%s（会议「%s」）" % (o["ai"], room_title_of(who)))
        if files:
            with self.lock:
                if self.closed:
                    return None
                seq = self.meta["step_seq"] + 1
                name = self.ref_name()
            ref = None
            try:
                ref = ws.save_checkpoint(wd, name, seq, pre_tree, files)
            except Exception as e:
                self.add_message("系统", "存档点引用没存上（%s），撤回仍可用，但 git gc 后可能失效" % e)
            with self.lock:
                self.meta["step_seq"] = seq
                step = {"v": 2, "raw_snapshot": raw_snapshot, "ai": ai, "pre_tree": pre_tree, "ref": ref, "files": files, "outside": outside,
                        "commands": ncmd, "undone": False, "time": now_str(), "t0": t0, "t1": t1}
                if job_id:
                    step["job_id"] = job_id
                self.meta["steps"] = {**self.meta["steps"], str(seq): step}
                self.save_meta()
        self.add_message("系统", ws.files_text(ai, files, outside, clash, ncmd), step=seq, not_for=ai)
        return seq

    def step_diff(self, seq, path):
        with self.lock:
            step = self.meta["steps"].get(str(seq), {})
            entry = next((f for f in step.get("files", []) if f["path"] == path), None)
            if entry is None:
                return False, "", "没有找到这一步的文件"
            wd = self.workdir()
        try:
            diff, reason = ws.file_diff(wd, entry, legacy=step.get("v") != 2)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
            return True, "", "这一步的文件版本已不可用"
        return True, diff, reason

    def step_info(self, seq):
        with self.lock:
            st = self.meta["steps"].get(str(seq))
            if st is None:
                return None
            return {"seq": seq, "ai": st.get("ai", "?"), "time": st.get("time", ""), "undone": bool(st.get("undone")),
                    "files": [{"path": f.get("path", ""), "st": f.get("st", "M")} for f in st.get("files") or []]}

    def add_turn_failure(self, ai, text, mode, source, step=None, retryable=True, receipt=None):
        with self.lock:
            if source in self.recalled:
                return
            saved = self.meta["steps"].get(str(step), {})
            can_undo = bool(saved and not saved.get("commands") and not saved.get("outside")
                            and not any(f.get("nb") for f in saved["files"]))
            context = self.turn_dispatch.get(ai) or self.dispatch_context(source, mode)
            self.add_message("系统", text or "%s 执行失败" % ai, source=source,
                             progress=self.live.get(ai, {}).get("details"), duration=self.turn_secs(ai), receipt=receipt,
                             failure={"ai": ai, "mode": mode, "step": step, "undo_possible": can_undo,
                                      "dispatch": context.stored() if context else None,
                                      "changes": "recorded" if step is not None else "none" if mode == "discuss" else "unknown",
                                      "retryable": bool(retryable and source is not None)})

    def _approval_active(self, ai):
        return (not self.closed and ai in self.state["running"] and ai not in self.state["stopped"]
                and not self.turn_recalled(ai) and not self.turn_revoked(ai)
                and self.active_member_mode(ai) == "work"
                and all(access.allowed(self, ai, perm) for perm in ("read", "post", "work")))

    def request_turn_approval(self, ai, title):
        timeout = max(0.1, float(app_settings.get("approval_timeout_seconds") or APPROVAL_TIMEOUT))
        deadline = time.monotonic() + timeout
        expires_at = time.time() + timeout
        timed_out = False
        approval_title = title[:300]
        with self.turn_ready:
            if not self._approval_active(ai) or ai in self.turn_approvals:
                return False
            approval = {
                "id": secrets.token_urlsafe(12),
                "ai": ai,
                "title": approval_title,
                "timeout": int(math.ceil(timeout)),
                "expires_at": round(expires_at, 3),
            }
            pending = {"request": approval, "decision": None, "deadline": deadline}
            self.turn_approvals[ai] = pending
            try:
                self.add_message("系统", "%s 正在等待确认：%s" % (ai, approval["title"]),
                                 source=self.turn_sources.get(ai), approval=approval)
                while self._approval_active(ai):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = True
                        break
                    if pending["decision"] is not None:
                        return pending["decision"] == "allow"
                    self.turn_ready.wait(min(remaining, 0.5))
                if timed_out and pending["decision"] is None and self._approval_active(ai):
                    self.system_note("%s 的工具确认已超时（%d 秒），操作已自动拒绝：%s" % (
                        ai, int(math.ceil(timeout)), approval["title"],
                    ))
                return False
            finally:
                self.turn_approvals.pop(ai, None)

    def resolve_turn_approval(self, approval_id, decision):
        with self.turn_ready:
            for ai, pending in self.turn_approvals.items():
                if pending["request"]["id"] != approval_id:
                    continue
                if (pending["decision"] is not None or decision not in ("allow", "deny")
                        or time.monotonic() >= pending["deadline"] or not self._approval_active(ai)):
                    break
                pending["decision"] = decision
                self.turn_ready.notify_all()
                return True, ""
            return False, "这项审批已失效"

    def _retry_candidate(self, message_id):
        if not 0 <= message_id < len(self.messages):
            return None, None, "找不到可重试的失败消息"
        message = self.messages[message_id]
        failure = message.get("failure") or {}
        ai = str(failure.get("ai") or "")
        source = message.get("source_message")
        if (not failure.get("retryable") or source in self.recalled or message_id in self.recalled
                or self.turn_failures.get(ai, {}).get("id") != message_id or not ai or ai not in self.ais):
            return None, None, "这条失败消息已失效"
        if (self.closed or is_archived(self.meta["status"]) or self.state.get("debate_active")
                or self.busy_for(ai) or self.meta["handed_off"].get(ai)
                or execution.binding(self, ai)["phase"] != "ready"
                or not access.allowed(self, ai, "read") or not access.allowed(self, ai, "post")):
            return None, None, "该成员现在无法重试"
        if self.member_mode(ai) != failure["mode"]:
            return None, None, "成员的工作模式已变化，请确认后重新发消息"
        context = access.DispatchContext.restore(failure["dispatch"]) if failure.get("dispatch") else self.dispatch_context(source, failure["mode"])
        if context is None or (error := access.can_dispatch(self, context, ai)):
            return None, None, "原任务的派发权限已变更" if context is None else error
        return failure, source, ""

    def retry_preview(self, message_id):
        with self.lock:
            failure, _, error = self._retry_candidate(message_id)
            if not failure:
                return False, error, None
            if not failure.get("undo_possible"):
                return False, "这一步的改动无法完整撤回", None
        return self.undo_preview(failure["step"])

    def retry_turn(self, message_id, action, device=""):
        with self.lock:
            failure, source, error = self._retry_candidate(message_id)
            if not failure:
                return False, error
            if action not in ("continue", "undo"):
                return False, "未知的重试方式"
            ai = failure["ai"]
            if action == "undo":
                if not failure.get("undo_possible"):
                    return False, "这一步的改动无法完整撤回"
        if action == "undo":
            ok, error = self.undo_step(failure["step"])
            if not ok:
                return False, error
        with self.lock:
            failure, source, error = self._retry_candidate(message_id)
            if not failure:
                return False, error
            self.add_message("系统", "你让 %s 重试" % ai, source=source, retry_ai=ai)
            self.state["chain"] = 0
            context = access.DispatchContext.restore(failure["dispatch"]) if failure.get("dispatch") else self.dispatch_context(source, failure["mode"])
            if device:
                from dataclasses import replace
                context = replace(context, retry_device=device)
            self.enqueue(ai, user=True, source=source, dispatch=context)
            return True, ""

    @contextmanager
    def _undo_operation(self):
        with self._step_lock:
            with self.turn_ready:
                self._undoing = True
            try:
                yield
            finally:
                with self.turn_ready:
                    self._undoing = False
                    self.turn_ready.notify_all()

    def _undo_target(self, seq):
        with self.lock:
            st = self.meta["steps"].get(str(seq))
            if not st or self.closed:
                return "没有这一步", None, None, None
            if st.get("undone"):
                return "这一步已经撤回过了", None, None, None
            if self.busy_for(st["ai"]):
                return "%s 还在回复，等它说完再撤回" % st["ai"], None, None, None
        try:
            top, _ = ws.git_dirs(self.workdir())
            paths = {f["path"]: ws.full_of(top, f["path"]) for f in st["files"] if not f.get("nb")}
        except Exception as e:
            return "撤回出错：%s" % e, None, None, None
        if not paths:
            return "这一步的文件都撤不回（被 git 忽略或不在存档范围）", None, None, None
        return "", st, top, paths

    def _undo_plan(self, st, top, paths):
        """核对存档、跨会议的改动和当前文件，生成撤回清单。"""
        # 别的 AI（这场会议的另一个，或别的会议里的）时间上重叠、改了同一个文件：这一步的"改前"是自己开工那一刻拍的，
        # 不含对方同时写进去的东西，撤回会把对方的改动一起抹掉。不管哪一步先记下，只要对方那步还没撤，就整步拒绝
        mine = {os.path.normcase(path) for path in paths}
        shared, who_set = [], set()
        if st.get("t0") is not None:
            for who, o in steps_in_repo(top):
                if o is st or (who == self.id and o["ai"] == st["ai"]) or o.get("undone") or o.get("t0") is None:
                    continue
                if o["t0"] < st["t1"] and st["t0"] < o["t1"]:
                    for f in o["files"]:
                        if os.path.normcase(f["path"]) in mine and f["path"] not in shared:
                            shared.append(f["path"])
                            who_set.add(o["ai"] if who == self.id else "%s（会议「%s」）" % (o["ai"], room_title_of(who)))
        if shared:
            return False, "%s 同时也改过这些文件，撤回会把它的改动一起抹掉，不能撤：" % "、".join(sorted(who_set)) \
                + "、".join(shared[:8]) + ("…" if len(shared) > 8 else ""), None
        legacy = st.get("v") != 2   # 旧版（整体快照差异）的步：改后用 git blob sha1 比
        try:
            tree = st.get("pre_tree") or ((st["ref"] + "^{tree}") if st.get("ref") else None)
            if not st.get("raw_snapshot"):
                restores = [f["path"] for f in st["files"] if not f.get("nb") and f["pre"] is not None]
                if restores and (not tree or ws.legacy_snapshot_converts(top, tree, restores)):
                    return False, "旧存档无法确认文件的原始字节，请从文件差异中手动还原。", None
            # 旧版会把 SHA-256 仓库中的已有文件误记为新增，删除前再核对原始存档。
            deletions = [f["path"] for f in st["files"] if not f.get("nb") and f["pre"] is None]
            if deletions:
                if not tree:
                    return False, "没有原始存档，无法确认哪些文件是这一步新增的", None
                for path, oid in ws.tree_blobs(top, tree, deletions).items():
                    if oid is not None:
                        return False, "该文件在原始存档中已存在，不能按新增文件撤回：" + path, None
                if any(f.get("confirmed_new") is not True for f in st["files"]
                       if not f.get("nb") and f["pre"] is None):
                    return False, "旧存档无法确认新增文件，不能自动删除，请手动核对。", None
            items, conflicts = [], []
            for f in st["files"]:
                if f.get("nb"):
                    items.append({"path": f["path"], "act": "撤不回"})
                    continue
                full = paths[f["path"]]
                if os.path.islink(full):
                    return False, "无法安全撤回符号链接：" + f["path"], None
                if f["post"] is None:
                    ok = not os.path.lexists(full)
                else:
                    ok = False
                    if os.path.isfile(full):
                        with open(full, "rb") as fh:
                            data = fh.read()
                        ok = (ws.blob_sha(data, f["post"]) if legacy else ws.sha256_of(data)) == f["post"]
                if not ok:
                    conflicts.append(f["path"])
                items.append({"path": f["path"], "act": "删除" if f["pre"] is None else "还原"})
        except Exception as e:
            return False, "撤回出错：%s" % e, None
        if conflicts:
            return False, "这些文件在这一步之后又被改过（不是这个 AI 这一步的结果了），不能撤：" + "、".join(conflicts[:8]) + ("…" if len(conflicts) > 8 else ""), None
        return True, "", {"ai": st["ai"], "items": items, "outside": st.get("outside") or []}

    def undo_preview(self, seq):
        """给确认框用：返回 (ok, 错误, 清单)。"""
        with self._undo_operation():
            error, st, top, paths = self._undo_target(seq)
            if error:
                return False, error, None
            if blocked := guard.conflicting_path(paths.values()):
                return False, "文件现在被占用，不能撤回：" + os.path.relpath(blocked, top), None
            return self._undo_plan(st, top, paths)

    def undo_step(self, seq):
        """撤回某一步：只动这个 AI 这一步记录里的文件。返回 (ok, 错误)。"""
        with self._undo_operation(), ExitStack() as reservation:
            error, st, top, paths = self._undo_target(seq)
            if error:
                return False, error
            blocked = reservation.enter_context(guard.reserve_undo(paths.values(), self.id, self.title()))
            if blocked:
                return False, "文件现在被占用，不能撤回：" + os.path.relpath(blocked, top)
            ok, err, _ = self._undo_plan(st, top, paths)
            if not ok:
                return False, err
            ai = st["ai"]
            applied = []
            try:
                todo = [f for f in st["files"] if not f.get("nb")]
                olds = {}
                for f in todo:
                    if f["pre"] is not None:
                        olds[f["path"]] = ws.git(["cat-file", "blob", f["pre"]], top)
                for f in todo:
                    full = paths[f["path"]]
                    existed = os.path.lexists(full)
                    backup = None
                    if existed:
                        if os.path.islink(full):
                            raise ValueError("无法安全撤回符号链接：" + f["path"])
                        with open(full, "rb") as fh:
                            backup = fh.read()
                    if backup is None:
                        matches = f["post"] is None
                    else:
                        digest = ws.sha256_of(backup) if st.get("v") == 2 else ws.blob_sha(backup, f["post"])
                        matches = digest == f["post"]
                    if not matches:
                        raise ValueError("文件已变更，请重新核对：" + f["path"])
                    if f["pre"] is None:
                        if existed:
                            os.remove(full)
                        ws.remove_empty_dirs(full, top)
                    else:
                        _replace_undo_file(full, olds[f["path"]], ".rt_undo.tmp")
                    applied.append((full, backup))
            except Exception as e:
                for full, backup in reversed(applied):
                    try:
                        if backup is None:
                            if os.path.lexists(full):
                                os.remove(full)
                            ws.remove_empty_dirs(full, top)
                        else:
                            _replace_undo_file(full, backup, ".rt_undo_rb.tmp")
                    except Exception as rb_err:
                        logger.warning("Undo rollback failed for %s: %s", self.id, rb_err, exc_info=True)
                return False, "撤回出错：%s" % e
            with self.lock:
                self.meta["steps"] = {**self.meta["steps"], str(seq): {**st, "undone": True}}
                self.save_meta()
            nb = len(st["files"]) - len(todo)
        self.add_message("系统", "已撤回 %s 的这一步（%d 个文件%s）" % (ai, len(todo), "，另有 %d 个撤不回" % nb if nb else ""))
        return True, ""

    # ---------- 发言、排队、叫 AI ----------
    def ai_lock(self, ai):
        with self._locks_guard:
            lk = self.ai_locks.get(ai)
            if lk is None:
                lk = self.ai_locks[ai] = threading.RLock()
            return lk

    def job_tag(self, ai):
        return "%s#%d" % (self.id, self.state["epoch"].get(ai, 0))

    def busy_for(self, ai=None):
        with self.lock:
            if ai is None:
                return bool(self._step_lock.locked() or self._undoing or self._recovering or self.state["running"] or self.pending or self.state["compacting"] or self.state.get("debate_active"))
            return ai in self.state["running"] or any(job[0] == ai for job in self.pending) or ai in self.state["compacting"]

    def queued_count(self):
        """排着还没开始的：等着回话的 AI + 等着压缩的 AI。"""
        return len(self.pending) + len([a for a in self.state["compacting"] if "compact:" + a not in self.state["running"]])

    def dispatch_context(self, source, ceiling=None):
        if source is None:
            post = {}
        elif type(source) is int and 0 <= source < len(self.messages):
            post = self.messages[source]
        else:
            return None
        root = post.get("speaker", "你")
        return access.DispatchContext.from_speaker(root, post.get("dispatch_device", ""), ceiling or self.mode())

    def enqueue(self, ai, user=False, source=None, dispatch=None):
        """排上一个 AI 的回复。已排上还没开始的不重复排（它开始时才取增量，自然会看到新消息）。
        user=True（用户发言触发）：立刻开线程，和另一个 AI 并行；
        user=False（AI 之间的对话）：进这场会议的串行队列，一个跑完下一个才开始。两种都要等自己 AI 的锁（同一个 AI 永远串行）。"""
        with self.lock:
            # 用户发话不能被串行队列挡住：它已经排在 AI 之间的队列里（前面可能是别人的长活）时，照样马上另开一个并行的。
            # 队列里那份轮到时发现该看的都看过了，会自己跳过。
            context = dispatch or self.dispatch_context(source)
            if context is None:
                return
            job = (ai, self.job_tag(ai), source, context)
            if job in self.pending and not user:
                return
            self.pending.append(job)
            if user:
                common.context_thread(target=self.run_job, args=(job, True), daemon=True).start()
            else:
                self.jobs.put(job)

    def make_reply(self, mid, part=None):
        """用户引用的那条：只认会议里真有的、人或 AI 说的话；摘一段原文（太长截断）。part = 用户在那条里选中的一段（右键引用），有就只引这段。"""
        try:
            mid = int(mid)
        except (TypeError, ValueError):
            return None
        with self.lock:
            if not 0 <= mid < len(self.messages) or mid in self.recalled:
                return None
            m = self.messages[mid]
        if m["speaker"] not in ("你",) + tuple(common.AIS):
            return None
        t = re.sub(r"(\*\*|__|~~|`+|^#+\s*|^\s*[-*>]\s+)", "", m.get("text") or "", flags=re.M)   # 摘要里不要 markdown 符号
        t = " ".join(t.split())
        part = " ".join(str(part or "").split())
        if part:
            return {"id": mid, "speaker": m["speaker"], "part": True,
                    "text": part[:QUOTE_LEN] + ("…" if len(part) > QUOTE_LEN else "")}
        if not t:
            t = "（附件）" if m.get("attachments") else ""
        return {"id": mid, "speaker": m["speaker"], "text": t[:QUOTE_LEN] + ("…" if len(t) > QUOTE_LEN else "")}

    def send_once(self, data, device):
        """Serialize a retry with its original send, including enqueue and the durable receipt."""
        request_id = data.get("request_id")
        receipt = None
        if request_id is not None:
            if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request_id):
                return 400, {"error": "无效的发送编号"}
            key = ws.sha256_of(json.dumps([device or "", request_id]).encode())
            payload = {field: data.get(field) for field in ("text", "attachments", "reply_to", "reply_part")}
            digest = ws.sha256_of(json.dumps(payload, sort_keys=True).encode())
            receipt = (key, digest)
        with self.lock:
            if receipt and receipt[0] in self.send_receipts:
                previous, mid = self.send_receipts[receipt[0]]
                if previous != receipt[1]:
                    return 409, {"error": "该发送编号已用于另一条消息"}
                return 200, {"ok": True, "id": mid}
            text = str(data.get("text", "")).strip()
            atts = self.clean_attachments(data.get("attachments"))
            if not text and not atts:
                return 400, {"error": "empty"}
            reply = self.make_reply(data.get("reply_to"), data.get("reply_part")) if data.get("reply_to") is not None else None
            if not self.handle_message("你", text, atts, reply_to=reply, dispatch_device=device, receipt=receipt):
                return 409, {"error": "会话已关闭"}
            if receipt:
                # Slash commands may not create a message.
                _, mid = self.send_receipts.setdefault(receipt[0], (receipt[1], None))
                return 200, {"ok": True, "id": mid}
            return 200, {"ok": True}

    def handle_message(self, speaker, text, attachments=None, origin="room", reply_to=None, source=None,
                       dispatch_errors=None, dispatch_device="", dispatch=None, receipt=None):
        """记录一条消息并按 @ 路由。origin：room = 用户或会议室自己叫起来的 AI；external = 会议室外的 claude/codex（/api/post、MCP）。"""
        external = origin == "external"
        with self.lock:
            if self.closed or source in self.recalled:
                return False
            allow_dispatch = not dispatch_device or self.device_can_dispatch(dispatch_device)
            if external and speaker in self.state.get("debate_blind_posts", {}):
                return self.post_progress(speaker, text, attachments) is not None
            cmd = text.strip().lower().split()
            if allow_dispatch and speaker == "你" and not attachments and cmd and cmd[0] == "/compact" and len(cmd) <= 2 and set(cmd[1:]) <= set(common.AIS):
                self.request_compact(cmd[1:] or self.ais)
                return True
            outside_human = access.human(speaker)
            human = speaker == "你" or outside_human
            if human:
                names = mentions(text)
                # 没 @ 人、引用的是某个 AI 的话：就是回它，只叫它
                quoted = reply_to["speaker"] if reply_to and reply_to["speaker"] in self.ais else None
                want = [n for n in names if n not in ("用户",)]
                targets = [n for n in want if n in self.ais]
                if not names and not outside_human:  # 明确点名用户时，不自动叫 AI；外部真人须明确点名 AI
                    targets = [quoted] if quoted else list(self.ais)
                elif want and not targets:                 # @ 了一个不在会里的 AI：别顺手把别人叫起来
                    if outside_human and dispatch_errors is not None:
                        dispatch_errors.extend({"agent": name, "reason": "此 Agent 不在本会话"} for name in want)
                    elif not outside_human:
                        self.system_note("%s 不在这场会议里（现在有：%s）" % ("、".join(want), "、".join(self.ais)))
                to_user = False
            elif speaker in self.ais:
                # external 的 @自己 也要叫会议室里的同名 AI，所以不排除
                names = mentions(text, exclude=None if external else speaker)
                targets = [n for n in names if n in self.ais]
                to_user = "用户" in names
            else:
                targets, to_user = [], False
            changes, send_errs = [], []
            if speaker in self.ais:
                if access.permissions(self, speaker)["board"]:
                    text, changes = self.apply_board_cmds(speaker, text)
                if access.permissions(self, speaker)["files"] and not execution.remote(self, speaker):
                    text, sent, send_errs = self.apply_send_cmds(text, speaker)
                    attachments = (attachments or []) + sent
                if (external and not outside_human) or (not outside_human and not access.permissions(self, speaker)["trigger"]):
                    targets = []
            if text or attachments or not (changes or send_errs):
                progress = self.live.get(speaker, {}).get("details") if not external else None
                message = self.add_message(speaker, text, attachments, to_user, origin="external" if external else None,
                                           reply_to=reply_to, progress=progress, duration=None if external else self.turn_secs(speaker),
                                           source=source, dispatch_device=dispatch_device, receipt=receipt)
                if human:
                    source = message["id"]
            self.board_note(speaker, changes, not_for=None if external else speaker)
            self.send_note(speaker, send_errs)
            if speaker == "你":
                self.state["chain"] = 0
            if self.state.get("debate_active"):
                if human and targets:
                    self.system_note("论道进行中，已记录你的发言，暂不单独唤起 %s。" % "、".join(targets))
                return True  # 论道期间的发言仍进记录，调度权留给主持流程
            if not allow_dispatch:
                if targets:
                    self.system_note("消息已发送。这台设备尚未获准在本会话派活，请在运行 AnY 的电脑上授权。")
                return True
            context = dispatch or self.turn_dispatch.get(speaker) or self.dispatch_context(source)
            if context is None:
                return True
            if not human:
                context = context.handoff(speaker)
            for t in targets:
                if access.human(t):
                    continue
                if error := access.can_dispatch(self, context, t):
                    if dispatch_errors is not None:
                        dispatch_errors.append({"agent": t, "reason": error})
                    elif speaker != "你" or want:
                        self.system_note("@%s：%s" % (t, error))
                    continue
                if self.meta["handed_off"][t]:
                    self.system_note("%s 现在在终端里，回来后会补看" % t)
                else:
                    self.enqueue(t, user=human, source=source, dispatch=context)
        return True

    def post_progress(self, ai, text, atts):
        """AI 一轮中途经 bridge 发进来的一句进度 / 文件：照登，但里面的 @ 不叫人（它这一轮还没说完）。"""
        text = (text or "").strip()
        with self.lock:
            if self.turn_recalled(ai) or self.turn_revoked(ai) or ai in self.state["stopped"] or (not text and not atts):
                return None
            blind_posts = self.state.get("debate_blind_posts", {})
            if ai in blind_posts:
                blind_posts[ai].append((text, atts))
                return {"deferred": True}
            return self.add_message(ai, text, atts or None, to_user="用户" in mentions(text, exclude=ai),
                                    source=self.turn_sources.get(ai))

    def turn_secs(self, ai):
        since = (self.live.get(ai) or {}).get("since")
        return max(1, int(time.time() - since)) if since else None

    def push_live(self, ai, res):
        """Keep user-visible commentary for the current turn and its final reply."""
        if "answer_delta" in res:
            with self.lock:
                entry = self.live.get(ai)
                if entry is not None and not self.turn_recalled(ai):
                    item = res["answer_item"]
                    previous = entry.get("answer", "") if entry.get("answer_item") == item else ""
                    entry.update(answer_item=item, answer=(previous + res["answer_delta"])[-12000:])
            return
        with self.lock:
            t = res.pop("live", None)
            tool = res.pop("tool", None)
            entry = self.live.get(ai)
            if entry is None or self.turn_recalled(ai):
                return
            if tool and (title := tool.strip()[:300]) and title != entry.get("last_tool"):
                entry["last_tool"] = title
                details = entry.get("details", "")
                entry["details"] = (details + ("\n\n" if details else "") + title)[-12000:]
                entry["latest"] = ""
                entry["text"] = title
                entry["time"] = datetime.now().strftime("%H:%M:%S")
            if not t or not (t := t.strip()):
                return
            previous, latest = entry.get("details", ""), entry.get("latest", "")
            if t != latest:
                if latest and t.startswith(latest):
                    previous = previous[:-len(latest)]
                entry["details"] = (previous + ("\n\n" if previous else "") + t)[-12000:]
                entry["latest"] = t
            entry["text"] = t if len(t) <= 400 else t[:400] + "…"
            entry["time"] = datetime.now().strftime("%H:%M:%S")

    def run_job(self, job, user):
        ai, tag, source, context = job
        try:
            self.process_job(ai, tag, user, job=job, source=source, dispatch=context)
        except Exception as e:
            if source not in self.recalled:
                self.add_message("系统", "内部错误：%s" % e)

    def _worker(self):
        while True:
            item = self.jobs.get()
            if item is None:
                return
            self.run_job(item, False)

    def device_can_dispatch(self, device_id):
        return devices.can_dispatch(device_id, self.id, device_id in self.meta.get("dispatch_devices", []))

    def request_guest_work(self, user, agent, task):
        import secrets

        with self.lock:
            if self.closed or is_archived(self.meta["status"]) or not access.human(user):
                raise ValueError("此会话当前无法请求隔离干活")
            if error := access.can_dispatch(self, access.DispatchContext.from_speaker(user), agent):
                raise ValueError(error)
            runner = access.guest_model(agent)
            if not runner or not self._guest_workspace_allows_work(agent):
                raise ValueError("此执行端尚未开放隔离干活")
            now = time.time()
            self.guest_work_requests = {key: value for key, value in self.guest_work_requests.items()
                                        if value["expires"] > now and value["state"] != "finished"}
            if len(self.guest_work_requests) >= 50 or any(value["user"] == user and value["state"] == "pending"
                                                        for value in self.guest_work_requests.values()):
                raise ValueError("已有待审批请求，请稍后再试")
            request_id = secrets.token_hex(16)
            self.guest_work_requests[request_id] = {"id": request_id, "user": user, "agent": agent, "task": task,
                "image": runner["image"], "workspace": self.workdir(),
                "expires": now + 600, "state": "pending"}
            self.add_message("系统", "隔离干活申请 %s · @%s 申请调用 @%s" % (request_id, user, agent), quiet=True)
            return request_id

    def _guest_workspace_allows_work(self, agent):
        scoped = access.workspace_cap(self, agent)
        return (devices.remote_workspace_allowed(self.workdir()) and access.permissions(self, agent)["work"]
                and (scoped is None or (scoped["write"] and scoped["exec"])))

    def _guest_work_active(self, request, state):
        if not request or request["state"] != state or request["expires"] <= time.time():
            return False
        ai, user = request["agent"], request["user"]
        runner = access.guest_model(ai)
        return bool(runner and request["image"] == runner["image"] and self.workdir() == request["workspace"]
                    and self._guest_workspace_allows_work(ai)
                    and (not request.get("approval_device") or self.device_can_dispatch(request["approval_device"]))
                    and not access.can_dispatch(self, access.DispatchContext.from_speaker(user), ai))

    def decide_guest_work(self, request_id, allow, device, reference):
        with self.lock:
            request = self.guest_work_requests.get(request_id)
            if request is None or not self._guest_work_active(request, "pending"):
                raise ValueError("请求已失效、撤回或执行权限已变更")
            if allow and device and not self.device_can_dispatch(device):
                raise ValueError("此审批设备没有本会话的派活权限")
            scoped = access.workspace_cap(self, request["agent"])
            if allow and reference and scoped is not None and not scoped["read"]:
                raise ValueError("此工作区未授予读取资料权限")
            request["state"] = "queued" if allow else "finished"
            self.add_message("系统", "隔离干活申请 %s · %s %s" % (request_id, device or "本机所有者", "批准" if allow else "拒绝"), quiet=True)
            if allow:
                request["reference"] = reference
                request["approval_device"] = device
                user = request["user"]
                context = access.DispatchContext(user, user, principal_id=user, guest_work=request_id)
                self.enqueue(request["agent"], user=True, dispatch=context)

    def _run_guest_work(self, ai, context):
        from . import guest_runner

        def cancelled():
            with self.lock:
                return self.closed or ai in self.state["stopped"] or not self._guest_work_active(request, "running")

        with self.lock:
            request = self.guest_work_requests.get(context.guest_work)
            if request is None or not self._guest_work_active(request, "queued") or request["agent"] != ai or request["user"] != context.root:
                return
            request["state"] = "running"
            payload = "隔离工作请求：\n" + request["task"] + "\n\n所有者批准提供的资料：\n" + request["reference"]
            runner = access.guest_model(ai)
        try:
            result = guest_runner.discuss(runner, payload, cancelled, work=True)
        except OSError:
            result = ""
        with self.lock:
            if not cancelled() and result:
                self.add_message(ai, result, origin="guest-work-result", shared_with=[request["user"]])
            elif not cancelled():
                self.add_message("系统", "隔离干活申请 %s 未生成可审核的结果" % context.guest_work, quiet=True)
            if request["state"] == "running":
                request["state"] = "finished"

    def _guest_discussion(self, ai, source, context):
        from . import guest_runner

        def cancelled():
            with self.lock:
                return (self.closed or self.turn_recalled(ai) or ai in self.state["stopped"]
                        or bool(access.can_dispatch(self, context, ai))
                        or access.guest_model(ai) != runner)

        with self.lock:
            runner = access.guest_model(ai)
            if (type(source) is not int or not 0 <= source < len(self.messages)
                    or self.messages[source]["speaker"] != context.root or cancelled()):
                return
            question = str(self.messages[source]["text"])
        try:
            reply = guest_runner.discuss(runner, question, cancelled)
        except OSError:
            reply = ""
        with self.lock:
            if cancelled():
                return
            if reply:
                self.add_message(ai, reply, origin="guest-discussion", source=source)
            else:
                self.add_message(ai, "隔离讨论未收到回复。请联系 Agent 所有人检查执行端。",
                                 origin="guest-discussion", source=source)

    def process_job(self, ai, tag, user=False, *, debate_prompt=None, debate_summary=False, debate_defer=False, job=None, source=None, dispatch=None):
        """叫一次 AI。整个过程持有这个 AI 自己的锁（同一个 AI 永远串行）；增量在拿到锁之后才取快照。"""
        with self.ai_lock(ai):
            with self.turn_ready:
                self.turn_ready.wait_for(lambda: ai not in self.interrupting and not self._undoing)
                if job is not None:
                    if job not in self.pending:
                        return
                    self.pending.remove(job)
                forced = ai in self.state["force_work"]   # 先取走：下面提前返回时也不能留到下一轮
                self.state["force_work"].discard(ai)
                if self.closed or source in self.recalled or ai not in self.ais or not access.allowed(self, ai, "read") or not access.allowed(self, ai, "post") or tag != self.job_tag(ai) or self.meta.get("handed_off", {}).get(ai):
                    return
                if debate_prompt and self.state.get("debate_cancelled"):
                    return
                if execution.binding(self, ai)["phase"] != "ready":
                    self.system_note("%s 正在交接执行端，本条消息已保留；接管完成后再 @ 它处理" % ai)
                    return
                context = dispatch or self.dispatch_context(source, "work" if forced else None)
                if context is None:
                    return
                if error := access.can_dispatch(self, context, ai):
                    self.system_note("@%s：%s" % (ai, error))
                    return
                mode = access.effective_mode(self, context, ai, "discuss" if debate_prompt else "work" if forced else self.mode())
                if mode == "work" and not devices.dispatch_work_allowed(context.devices(), self.workdir()):
                    self.system_note("@%s：请在执行电脑确认开放此工作目录的远程干活权限" % ai)
                    return
                context = context.limited(mode)
                if context.is_owner() and not user and not debate_prompt and self.meta.get(ai + "_session") and not self.delta_for(ai)[0]:
                    return   # AI 之间的对话排到它时，该看的它已经看过了，不白叫
                self.state["running"].append(ai)
                self.turn_sources[ai] = source
                self.turn_dispatch[ai] = context
                self.live[ai] = {"text": "", "time": "", "since": time.time()}
            try:
                if context.guest_work:
                    self._run_guest_work(ai, context)
                    return
                if not context.is_owner():
                    self._guest_discussion(ai, source, context)
                    return
                if forced and mode == "work":
                    self.live[ai]["forced_work"] = True
                wd = self.workdir()
                remote = execution.remote(self, ai)
                pre = None
                t0 = time.time()
                if mode == "work" and not remote and not ws.in_git(wd):
                    if app_settings.get("non_git_work_policy") == "block":
                        self.add_turn_failure(ai, "工作文件夹 %s 不是 git 仓库，无法拍摄快照与按步撤回；当前执行安全设置已阻止在非 Git 目录中执行。可改用 Git 项目目录，或在设置里放宽非 Git 目录策略。" % wd, mode, source)
                        return
                    with self.lock:
                        warn = not self.meta.get("nogit_warned")
                        self.meta["nogit_warned"] = True
                        self.save_meta()
                    if warn:
                        self.add_message("系统", "工作文件夹 %s 不是 git 仓库：干活模式照常改，但改了什么记不下来，也撤不回" % wd)
                elif mode == "work" and not remote:
                    try:
                        pre = ws.snapshot_tree(wd)   # 只用来取"改前"原文件；改了哪些文件以 AI 自己的操作记录为准
                    except Exception as e:
                        self.add_turn_failure(ai, "存档点拍不出来：%s。干活模式下不叫 %s" % (e, ai), mode, source)
                        return
                with self.lock:
                    if self.turn_recalled(ai) or self.turn_revoked(ai):
                        return
                    self._prepare_recall_context(ai)
                    prompt, upto, ver, imgs = self.build_prompt(ai, mode)
                    sid = self.meta.get(ai + "_session")
                    # 这轮成功才记"已告知"；失败、被打断时会话里可能已收到本轮的模式说明，下轮无条件重发最新模式
                    self.meta.get("instruction_seen", {}).pop(ai, None)
                if debate_prompt:
                    prompt += "\n\n" + debate_prompt
                model_revision = model_catalog.request_id(self, ai)
                if not debate_prompt and detached_jobs.should_detach(self, ai, ai_caller):
                    with self.lock:
                        if self.turn_recalled(ai) or self.turn_revoked(ai):
                            return
                    job_path = detached_jobs.spawn_job(
                        self, ai, prompt, sid, imgs, mode,
                        upto=upto, ver=ver, pre_tree=pre, raw_snapshot=pre is not None, t0=t0, model_revision=model_revision, source=source,
                        dispatch=context.stored(), cancelled=lambda: ai in self.state["stopped"] or source in self.recalled or self.closed,
                    )
                    if not job_path:
                        return
                    jstate, jdata = detached_jobs.wait_for_job(
                        job_path,
                        on_live=lambda rr: self.push_live(ai, rr),
                        is_cancelled=lambda: ai in self.state["stopped"] or self.turn_recalled(ai),
                    )
                    if jstate in ("detached", "collected"):
                        # The watcher detached or another collector already applied the reply.
                        return
                    if jstate == "done" and isinstance(jdata, dict):
                        with self.lock:
                            was_stopped = ai in self.state["stopped"]
                            self.state["stopped"].discard(ai)
                        detached_jobs.apply_job_result(self, job_path, jdata, was_stopped=was_stopped)
                        return
                    if jstate == "cancelled":
                        with self.lock:
                            self.state["stopped"].discard(ai)
                        if not self.turn_recalled(ai):
                            self.add_message("系统", "%s 被你打断了" % ai)
                        return
                    self.add_turn_failure(ai, "%s 后台任务意外退出，未返回结果。" % ai, mode, source)
                    return
                try:
                    if self.turn_recalled(ai) or self.turn_revoked(ai):
                        return
                    res = ai_caller(ai, prompt, sid, imgs, mode, self)   # 明着传：落盘那一轮是强制干活模式，跟会议的模式不一样
                except Exception as error:
                    logger.exception("Agent %s failed in %s", ai, self.id)
                    self.add_turn_failure(ai, "内部错误：%s" % error, mode, source)
                    return
                ok, out, new_sid = res[0], res[1], res[2]
                edits = res[3] if len(res) > 3 else []
                if self.turn_recalled(ai) or self.turn_revoked(ai):
                    if pre is not None:
                        self.record_step(ai, pre, edits, t0, time.time())
                    return
                model_catalog.result(self, ai, model_revision, ok, out, new_sid)
                with self.lock:
                    was_stopped = ai in self.state["stopped"]
                    self.state["stopped"].discard(ai)
                    was_blind_aborted = ai in self.state.get("blind_aborted", ())
                    if "blind_aborted" in self.state:
                        self.state["blind_aborted"].discard(ai)
                if was_blind_aborted and not ok:
                    return
                if was_stopped and not ok:
                    ok, out = False, "%s 被你打断了" % ai
                if ok:
                    with self.lock:
                        self.meta[ai + "_session"] = new_sid
                        self.meta["last_seen"][ai] = upto
                        self.meta["announcement_seen"][ai] = ver
                        self.meta["mode_seen"][ai] = mode_key(mode)
                        self.meta.setdefault("instruction_seen", {})[ai] = self.instruction_signature(ai, mode)
                        self.meta["returned"][ai] = False
                        if ai in self.last_ctx:
                            self.meta["ctx"][ai] = self.last_ctx.pop(ai)
                        self.save_meta()
                        if not debate_prompt:
                            self.state["chain"] += 1
                    if debate_prompt:
                        if (was_stopped and not was_blind_aborted) or (not debate_defer and self.state.get("debate_cancelled")) or not out.strip():
                            return
                        progress = self.live.get(ai, {}).get("details")
                        if debate_summary:
                            self.add_message(ai, out, to_user=True, origin="debate-summary", progress=progress, duration=self.turn_secs(ai))
                            return out
                        text, is_ready, is_skipped = debate.parse_turn(out)
                        if debate_defer:
                            return {"raw": out, "text": text, "ready": is_ready, "skipped": is_skipped, "progress": progress,
                                    "duration": self.turn_secs(ai)}
                        if is_skipped:
                            return out
                        self.add_message(ai, text, to_user=False, origin="debate", progress=progress, duration=self.turn_secs(ai))
                        return out
                    elif was_stopped and remote:
                        self.add_message(ai, out, to_user="用户" in mentions(out, exclude=ai), source=source)
                    elif was_stopped:   # 刚好在"停"的时候说完：话照登，但里面的 @ 不再叫人
                        rest, ch = self.apply_board_cmds(ai, out)
                        rest, sent, errs = self.apply_send_cmds(rest, ai)
                        if rest or sent or not (ch or errs):
                            self.add_message(ai, rest, sent, to_user="用户" in mentions(rest, exclude=ai), source=source)
                        self.board_note(ai, ch, not_for=ai)
                        self.send_note(ai, errs)
                    else:
                        self.handle_message(ai, out, source=source)
                else:
                    if new_sid and new_sid != sid:   # 会话建好了但回复出错（比如额度不足）：记下会话 id，下轮接着用，不再开新的
                        with self.lock:
                            self.meta[ai + "_session"] = new_sid
                            self.save_meta()
                    step = self.record_step(ai, pre, edits, t0, time.time()) if pre is not None else None
                    if was_stopped or debate_prompt:
                        self.add_message("系统", out)
                    else:
                        self.add_turn_failure(ai, out, mode, source, step)
                    return
                if pre is not None:
                    self.record_step(ai, pre, edits, t0, time.time())
            finally:
                with self.turn_ready:
                    if ai in self.state["running"]:
                        self.state["running"].remove(ai)
                    self.turn_sources.pop(ai, None)
                    self.turn_dispatch.pop(ai, None)
                    self.state["stopped"].discard(ai)
                    if "blind_aborted" in self.state:
                        self.state["blind_aborted"].discard(ai)
                    self.live.pop(ai, None)
                    self.turn_ready.notify_all()
                guard.release_turn((self.id, ai))

    # ---------- 压缩 ----------
    def _can_compact_locked(self, ai):
        spec = registry.get(ai) or {}
        if spec.get("kind") == "user":
            return False, "%s 是人工联系人，不用压" % ai
        if error := access.can_dispatch(self, access.DispatchContext.from_speaker("你"), ai):
            return False, error
        bound = execution.binding(self, ai)
        if bound["endpoint"] == "desktop" or bound["phase"] != "ready":
            return False, "%s 当前不由 CLI 执行，请在当前执行端压缩" % ai
        if self.meta["handed_off"][ai]:
            return False, "%s 在终端里，没压" % ai
        sid = self.meta.get(ai + "_session")
        if sid:
            return True, ""
        full = spec.get("context") == "full"
        if spec.get("driver") in ("claude", "codex", "acp") and not full:
            return False, "%s 还没建会话，不用压" % ai
        cp = (self.meta.get("compact_checkpoints") or {}).get(ai)
        cp_upto = int(cp.get("upto", -1)) if isinstance(cp, dict) and cp.get("summary") else -1
        has_msgs = any(not m.get("quiet") and not _hidden_from(m, ai) for m in self.messages[cp_upto + 1:])
        if not has_msgs:
            return False, "%s 暂无可压缩的新记录" % ai
        return True, ""

    def _compact_head(self, ai, mode):
        spec = registry.get(ai) or {}
        if spec.get("driver") in ("claude", "codex") and execution.local(self, ai):
            return preamble(mode, self.workdir())
        allowed = [label for key, label in {"read": "读消息", "post": "发言", "trigger": "唤起成员", "board": "改看板",
                                            "files": "发文件", "work": "修改文件/执行命令"}.items()
                   if access.permissions(self, ai)[key] and (key != "work" or mode == "work")]
        return ("【AnY】你是 @%s；工作目录：%s；%s。仅允许：%s。遵守文件护栏；用 @成员 交接、@用户 汇报。附件用【发送】路径；看板用【公告】/【待办】内容、【完成】编号。" %
                (ai, self.execution_workdir(ai), "讨论模式，只读" if mode != "work" else "干活模式", "、".join(allowed) or "无"))

    def request_compact(self, targets=None):
        """每个 AI 各压各的：各开一个线程，只等它自己的锁，另一个 AI 照常能叫。返回这次排上的 AI（已在压的不重复排）。"""
        targets = self.ais if targets is None else targets
        with self.lock:
            if self.state.get("debate_active"):
                return []
            todo = [a for a in self.ais if a in targets and a not in self.state["compacting"]
                    and (registry.get(a) or {}).get("kind") != "user"]
            self.state["compacting"].update(todo)
            if todo:
                self.system_note("开始压缩：" + "、".join(todo))
        for a in todo:
            common.context_thread(target=self.process_compact, args=(a,), daemon=True).start()
        return todo

    def compact_one(self, ai):
        """压缩一个 AI 的会话。返回给人看的结果描述。"""
        with self.lock:
            ok_can, reason = self._can_compact_locked(ai)
            if not ok_can:
                return reason
            self._prepare_recall_context(ai)
            spec = registry.get(ai) or {}
            full = spec.get("context") == "full"
            sid = self.meta.get(ai + "_session")
            cp = (self.meta.get("compact_checkpoints") or {}).get(ai)
            cp = cp if isinstance(cp, dict) and cp.get("summary") else None
            cp_upto = int(cp.get("upto", -1)) if cp is not None else -1
        if sid and ai_native_compact(ai, sid, self):
            with self.lock:
                self.meta["ctx"][ai] = None   # 压完多少不知道，下一轮回话后再显示
                if isinstance(self.meta.get("compact_checkpoints"), dict):
                    self.meta["compact_checkpoints"].pop(ai, None)
                self.save_meta()
            return "%s 压缩好了" % ai
        if ai == "codex":   # codex 不走"摘要换新会话"：压不了就直说，它快满时自己也会自动压
            if agents.CODEX_BACKEND == "exec":
                return "codex（exec 方式）不支持手动压缩，它快装不下时会自己压"
            return "codex 没压成（没看到压缩记录），会话没动"
        if sid and not full:
            # 退化：让它写摘要，再新建会话，第一条消息是前言 + 目标 + 摘要
            d, upto = self.delta_for(ai)
            body = "\n\n".join(fmt_message(m) for m in d)
            ask = ("会议室要压缩上下文了。请把这场会议到目前为止的要点写成一份摘要："
                   "已定的结论、没解决的问题、各人的立场、谁答应了要做什么、重要的文件路径。"
                   "不要 @ 任何人，直接输出摘要。\n\n" + ("还没递给你的新消息：\n" + body if body else "（没有新消息）"))
            r = ai_caller(ai, ask, sid, (), None, self)
            ok, summary = r[0], r[1]
            if not ok:
                return "%s 压缩失败（写摘要出错：%s）" % (ai, summary.splitlines()[0] if summary else "")
            if not (summary or "").strip():
                return "%s 压缩失败（摘要为空）" % ai
            with self.lock:
                ver = self.meta["ann_ver"]
                mode = self.mode()
                head_inst = self._compact_head(ai, mode)
            first = "\n\n".join([head_inst, "这场会议的目标：\n" + self.goal_text(), "看板：\n" + self.board_text(),
                                 "这场会议到目前为止的摘要：\n" + summary.strip() + "\n\n以上是这场会议之前的摘要。",
                                 "收到后只回复“收到”两个字。"])
            r2 = ai_caller(ai, first, None, (), None, self)
            ok2, new_sid = r2[0], r2[2]
            if not ok2:
                return "%s 压缩失败（新建会话出错）" % ai
            with self.lock:
                if sid and sid != new_sid:
                    self.meta["old_sessions"][ai].append(sid)   # 摘要续接换了新会话；旧的留着记录，删会议时一起删
                if new_sid:
                    self.meta[ai + "_session"] = new_sid
                    if isinstance(self.meta.get("compact_checkpoints"), dict):
                        self.meta["compact_checkpoints"].pop(ai, None)
                    msg = "%s 续接（摘要 + 新会话）" % ai
                else:
                    self.meta[ai + "_session"] = None
                    self.meta.setdefault("compact_checkpoints", {})[ai] = {
                        "summary": summary.strip(), "upto": upto, "time": now_str()}
                    msg = "%s 压缩好了（摘要检查点）" % ai
                self.meta["last_seen"][ai] = upto
                self.meta["announcement_seen"][ai] = ver
                self.meta["mode_seen"][ai] = mode_key(mode)
                self.meta.setdefault("instruction_seen", {})[ai] = self.instruction_signature(ai, mode)
                self.meta["returned"][ai] = False
                self.meta["ctx"][ai] = self.last_ctx.pop(ai, None)
                self.save_meta()
            return msg
        with self.lock:
            upto = len(self.messages) - 1
            tail = self.messages[cp_upto + 1:] if cp is not None else self.messages
            d = [m for m in tail if not m.get("quiet") and not _hidden_from(m, ai)][-MAX_CONTEXT:]
            prev_sum = cp["summary"] if cp is not None else ""
            ver = self.meta["ann_ver"]
            mode = self.mode()
        sections = []
        if prev_sum:
            sections.append("此前会议摘要：\n" + prev_sum)
        body = "\n\n".join(fmt_message(m) for m in d)
        if body:
            sections.append("需要压缩的会议记录：\n" + body)
        ask = ("会议室要压缩上下文了。请把这场会议到目前为止的要点写成一份精炼摘要："
               "已定的结论、没解决的问题、各人的立场、谁答应了要做什么、重要的文件路径。"
               "不要 @ 任何人，直接输出摘要。\n\n" + "\n\n".join(sections))
        r = ai_caller(ai, ask, None, (), None, self)
        ok, summary = r[0], r[1]
        if not ok:
            return "%s 压缩失败（写摘要出错：%s）" % (ai, summary.splitlines()[0] if summary else "")
        if not (summary or "").strip():
            return "%s 压缩失败（摘要为空）" % ai
        with self.lock:
            if sid:
                self.meta["old_sessions"][ai].append(sid)
                self.meta[ai + "_session"] = None
            self.meta.setdefault("compact_checkpoints", {})[ai] = {
                "summary": summary.strip(), "upto": upto, "time": now_str()}
            self.meta["last_seen"][ai] = upto
            self.meta["announcement_seen"][ai] = ver
            self.meta["mode_seen"][ai] = mode_key(mode)
            self.meta.setdefault("instruction_seen", {})[ai] = self.instruction_signature(ai, mode)
            self.meta["returned"][ai] = False
            self.meta["ctx"][ai] = self.last_ctx.pop(ai, None)
            self.save_meta()
        return "%s 压缩好了（摘要检查点）" % ai

    def process_compact(self, ai):
        """压一个 AI：等它手上的活干完（它自己的锁），压完插一条系统消息。"""
        try:
            with self.ai_lock(ai):
                with self.lock:
                    if self.closed:
                        return
                    self.state["running"].append("compact:" + ai)
                try:
                    r = self.compact_one(ai)
                except Exception as e:
                    r = "%s 压缩出错：%s" % (ai, e)
                finally:
                    with self.lock:
                        if "compact:" + ai in self.state["running"]:
                            self.state["running"].remove("compact:" + ai)
            self.system_note(r)
        finally:
            with self.lock:
                self.state["compacting"].discard(ai)

    # ---------- 落盘 ----------
    def _wrapup_target(self):
        ais = self.ais
        candidates = [a for a in ("claude", "codex") if a in ais] + [a for a in ais if a not in ("claude", "codex")]
        for a in candidates:
            if (registry.get(a) or {}).get("kind") != "user" and access.allowed(self, a, "work"):
                return a
        return None

    def wrapup_text(self, target="claude"):
        if os.path.isfile(os.path.join(self.workdir(), ".claude", "skills", "wrapup", "SKILL.md")):
            text = WRAPUP_TEXT
        else:
            text = WRAPUP_GENERIC.replace("{wd}", self.workdir())
        return text if target == "claude" else text.replace("@claude", "@" + target)

    def request_wrapup(self, device=""):
        """叫负责落盘的 AI（优先 claude，无则选本场可用的 AI）按 wrapup 落盘并提交推送；这一轮强制干活模式。返回 (ok, 错误)。"""
        with self.lock:
            if self.state.get("debate_active"):
                return False, "请先结束论道"
            target = self._wrapup_target()
            if not target:
                return False, "没有可用来落盘（且有干活权限）的 AI 参与者"
            if self.meta.get("handed_off", {}).get(target):
                return False, "%s 现在在终端里，先收回再落盘" % target
            if self.busy_for(target):
                return False, "%s 还在回复或排队，等它说完再落盘" % target
            self.state["force_work"].add(target)
            others = [a for a in self.ais if a != target]
            not_for = others[0] if len(others) == 1 else (others if others else None)
            self.add_message("系统", self.wrapup_text(target), not_for=not_for)
            self.enqueue(target, user=True, dispatch=access.DispatchContext.from_speaker("你", device, "work"))
        return True, ""

    # ---------- 停 ----------
    def turn_recalled(self, ai):
        with self.lock:
            return self.turn_sources.get(ai) in self.recalled

    def turn_revoked(self, ai):
        with self.lock:
            context = self.turn_dispatch.get(ai)
            return ai not in self.ais or bool(context and (
                any(not self.device_can_dispatch(device) for device in context.devices())
                or (context.ceiling == "work" and not devices.dispatch_work_allowed(context.devices(), self.workdir()))))

    def register_process(self, ai, proc):
        with self.lock:
            self.procs[ai] = proc
            cancelled = self.turn_recalled(ai) or ai in self.state["stopped"]
        if cancelled and proc.poll() is None:
            kill_tree(proc)

    def _retain_queued_replies(self, keep):
        retained = []
        while True:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                break
            if job is None or keep(job):
                retained.append(job)
        for job in retained:
            self.jobs.put(job)

    def _interrupt_turns(self, running, targets, revoked=False):
        from . import acp
        from .members import broker
        broker.cancel(self.id, targets, revoked=revoked)
        for ai in running:
            proc = self.procs.get(ai)
            if proc is not None and proc.poll() is None:
                kill_tree(proc)
            if ai == "codex":
                agents.stop_codex(self)
            acp.stop(self, ai)

    def stop_ais(self, targets=None):
        """用户按"停"：targets 里正在跑的 AI 连同它起的命令（git push 之类）一起杀掉，它们排着的全部作废；别的 AI、别的会议不受影响。
        返回给人看的描述。"""
        targets = [a for a in (self.ais if targets is None else targets) if a in self.ais]
        with self.lock:
            if self.state.get("debate_active") and set(targets).intersection(self.meta["debate"]["participants"]):
                self.state["debate_cancelled"] = True
            for a in targets:
                self.state["epoch"][a] = self.state["epoch"].get(a, 0) + 1     # 已经排上的（队列里、等锁的）开跑时对不上计数，自己放弃
            self.pending[:] = [job for job in self.pending if job[0] not in targets]
            self._retain_queued_replies(lambda job: job[0] not in targets)
            running = [a for a in self.state["running"] if a in targets]
            self.state["stopped"].update(running)
            for a in targets:
                self.state["force_work"].discard(a)
        detached_jobs.cancel_jobs(self, targets)
        self._interrupt_turns(running, targets)
        who = "、".join(targets)
        if running:
            msg = "你强行打断了：%s。%s排着的也清掉了。" % ("、".join(running), who)
            msg += "已经改了的文件不会自动还原，干活模式下可以按步骤撤回；起的命令（比如 git push）也一起停了，可能只做了一半。"
        else:
            msg = "你按了停（%s）：排着的都清掉了。" % who
        self.add_message("系统", msg)
        return msg

    def abort_blind_peers(self, others, failed_ai):
        """盲发首轮有成员失败时，提前中止仍在跑的其余参辩成员，避免空等。"""
        with self.lock:
            done = set(self.state.get("debate_blind_done") or ())
            targets = [a for a in others if a in self.ais and a not in done]
            if not targets:
                return []
            for a in targets:
                self.state["epoch"][a] = self.state["epoch"].get(a, 0) + 1
            running = [a for a in self.state["running"] if a in targets]
            self.state.setdefault("blind_aborted", set()).update(running)
            self.state["stopped"].update(running)
        detached_jobs.cancel_jobs(self, targets)
        self._interrupt_turns(running, targets)
        if running:
            self.system_note("%s 本轮未完成，已提前中止其余参辩成员（%s）以避免空等" % (failed_ai, "、".join(running)))
        return running

    # ---------- 交给终端 ----------
    def set_handoff(self, ai, on):
        """返回 (ok, 错误或提示)。"""
        if ai not in self.ais:
            return False, "未知 AI"
        if on and (error := access.can_dispatch(self, access.DispatchContext.from_speaker("你"), ai)):
            return False, error
        with self.lock:
            if on == self.meta["handed_off"][ai]:
                return True, ""
            if on:
                if not execution.local(self, ai):
                    return False, "当前执行端不是 CLI，不能再交给终端"
                if not (registry.get(ai) or {}).get("caps", {}).get("handoff"):
                    return False, "这个 AI 不支持交给终端"
                if not self.meta.get(ai + "_session"):
                    return False, "还没叫过它，先在会议里 @ 它一次"
                if self.busy_for(ai):
                    return False, "它正在跑或排着队，等它说完再交"
                if self._recall_requires_rebuild(ai):
                    return False, "请先在会议里 @ 此 Agent，用撤回后的会议记录新建会话"
                self.meta["handed_off"][ai] = True
                self.save_meta()
                self.system_note("%s 去终端了" % ai)
            else:
                self.meta["handed_off"][ai] = False
                self.meta["returned"][ai] = True
                self.save_meta()
                self.system_note("%s 回到会议室" % ai)
        return True, ""

    def can_handoff(self, ai):
        """这个 AI 能不能"交给终端"：得有会话，而且驱动支持（配置里给了 handoff 命令模板）。"""
        spec = registry.get(ai) or {}
        return (execution.local(self, ai) and bool(self.meta.get(ai + "_session"))
                and bool((spec.get("caps") or {}).get("handoff")) and not self._recall_requires_rebuild(ai))

    def handoff_cmd(self, ai):
        """在终端里接着聊这个会话的命令；不支持返回 None。"""
        sid = self.meta.get(ai + "_session")
        spec = registry.get(ai) or {}
        if not sid or not (spec.get("caps") or {}).get("handoff") or self._recall_requires_rebuild(ai):
            return None
        if ai == "claude":
            line = "claude --resume " + sid
        elif ai == "codex":
            line = "codex resume " + sid
        else:
            tpl = spec.get("handoff") or ""
            if not tpl:
                return None
            line = tpl.replace("{session}", sid)
        return "cd \"%s\"; %s" % (self.workdir(), line)

    # ---------- 给页面 ----------
    def summary(self):
        """会议列表里一行：标题、状态、谁在跑、消息数、最后一条 → 用户 的编号。"""
        with self.lock:
            last_tu = next((m["id"] for m in reversed(self.messages) if m.get("to_user")), -1)
            return {"id": self.id, "title": self.meta["title"], "created": self.meta.get("created", ""),
                    "status": self.meta.get("status", "open"), "archived": is_archived(self.meta.get("status")),
                    "workdir": self.workdir(), "project": self.meta.get("project", ""),
                    "standalone": bool(self.meta.get("standalone")) and not (self.meta.get("project") or ""),
                    "participants": list(self.ais), "mode": self.mode(), "loaded": True,
                    "running": [a for a in self.state["running"]], "queued": self.queued_count(),
                    "count": len(self.messages), "last_to_user": last_tu,
                    "last_time": self.messages[-1]["time"] if self.messages else ""}

    def api_state(self):
        from .members import broker
        gi = ws.git_info(self.workdir())   # 锁外跑 git
        with self.lock:
            cps = self.meta.get("compact_checkpoints") or {}
            ais = {}
            for a in self.ais:
                cp = cps.get(a) if isinstance(cps, dict) else None
                cp_at = cp.get("time", "") if isinstance(cp, dict) and cp.get("summary") else ""
                failure = self.turn_failures.get(a)
                failure_id = failure["id"] if failure and failure["id"] not in self.recalled else None
                pending = self.turn_approvals.get(a)
                approval_payload = None
                if pending and pending["decision"] is None:
                    approval_payload = {
                        **pending["request"],
                        "remaining": max(0, int(math.ceil(pending["deadline"] - time.monotonic()))),
                    }
                ais[a] = {"session": bool(self.meta.get(a + "_session")), "handed_off": self.meta["handed_off"][a],
                          "failure": failure_id,
                          "approval": approval_payload,
                          "busy": self.busy_for(a), "compacting": a in self.state["compacting"],
                          "can_compact": self._can_compact_locked(a)[0] and a not in self.state["compacting"],
                          "compact_at": cp_at, "cmd": self.handoff_cmd(a),
                          "caps": dict((registry.get(a) or {}).get("caps") or {}), "handoff": self.can_handoff(a),
                          "model": self.model_info(a), "ctx": self.ctx_info(a),
                          "tools": agents.tools_summary(a, self.meta["tools"][a])}
            return {"meeting": self.id, "title": self.meta["title"], "status": self.meta["status"],
                    "participants": list(self.ais), "agents": registry.catalog()["agents"],
                    "execution": {a: execution.describe(self, a) for a in self.ais if (registry.get(a) or {}).get("kind") != "user"},
                    "members": {a: dict(broker.status(a, self.id if execution.binding(self, a)["endpoint"] == "desktop" else None), transport="desktop" if execution.binding(self, a)["endpoint"] == "desktop" else "member") if execution.remote(self, a) and (registry.get(a) or {}).get("kind") != "user" else {"automatic": (registry.get(a) or {}).get("kind") != "user", "transport": "human" if (registry.get(a) or {}).get("kind") == "user" else "http" if (registry.get(a) or {}).get("driver") == "http" else "local"} for a in self.ais},
                    "project": self.meta.get("project", ""), "permissions": {a: access.permissions(self, a) for a in self.ais},
                    "guest_discussion": dict(self.meta.get("guest_discussion", {})),
                    "guest_work_requests": [{key: req[key] for key in ("id", "user", "agent", "task", "expires")}
                                            for req in self.guest_work_requests.values()
                                            if req["state"] == "pending" and req["expires"] > time.time()],
                    "dispatch_devices": list(self.meta.get("dispatch_devices", [])),
                    "remote_workspace": devices.remote_workspace_allowed(self.workdir()),
                    "revoked_tasks": broker.cancellation_status(self.id),
                    "user_policies": self.meta.get("user_policies", {}),
                    "agent_policies": self.meta.get("agent_policies", {}),
                    "archived": is_archived(self.meta["status"]),
                    "announcement": self.meta["announcement"], "ann_ver": self.meta["ann_ver"], "ais": ais,
                    "board": self.meta["board"], "workdir": self.workdir(), "default_workdir": common.PROJECT, "stop_each": True,
                    "wrapup_target": self._wrapup_target(),
                    "mode": self.mode(),
                    "debate": debate.snapshot(self),
                    "steps_undone": [int(k) for k, v in self.meta["steps"].items() if v.get("undone")],
                    "steps": [self.step_info(seq) for seq in sorted(map(int, self.meta["steps"]))[-40:]],
                    "git": gi,
                    "running": list(self.state["running"]), "queued": self.queued_count(),
                    "claims": [c for c in guard.listing() if c["room"] == self.id or in_dir(c["shown"], self.workdir())],
                    "live": self._live_snapshot()}

    def _live_snapshot(self, include_answer=False):
        return {a: {"text": v["text"], "details": v.get("details", ""), "time": v["time"],
                    "secs": int(time.time() - v["since"]),
                    **({"answer": v.get("answer", "")} if include_answer else {})}
                for a, v in list(self.live.items()) if a not in self.state.get("debate_blind_posts", {})}

    def messages_since(self, since, external_pid=None, *, include_live=False):
        with self.lock:
            messages = self.messages[since:]
            recalled = sorted(self.recalled)
            running, queued = list(self.state["running"]), self.queued_count()
            if external_pid is not None:
                messages = [m for m in messages if access.visible_message(self, external_pid, m)]
                if access.human(external_pid):
                    recalled = [mid for mid in recalled if 0 <= mid < len(self.messages)
                                and access.visible_message(self, external_pid, self.messages[mid])]
                    running, queued = [], 0
            result = {"meeting": self.id, "messages": messages, "next": len(self.messages),
                      "recalled": recalled, "running": running, "queued": queued}
            if include_live and external_pid is None:
                result["live"] = self._live_snapshot(include_answer=True)
            return result


# ===================== 会议目录的增删 =====================
def meeting_sessions(m):
    """一场会议用过的全部会话 id：{ai: [id, ...]}（当前的 + 压缩续接换下来的旧的）。"""
    out: dict[str, list[str]] = {}
    if not isinstance(m, dict):
        return out
    keys = list(common.AIS)
    for k in m:
        if isinstance(k, str) and k.endswith("_session"):
            aid = k[:-8]
            if aid and aid not in keys:
                keys.append(aid)
    old = m.get("old_sessions")
    if isinstance(old, dict):
        for aid in old:
            if isinstance(aid, str) and aid and aid not in keys:
                keys.append(aid)
    for a in keys:
        ss = [m.get(a + "_session")] + list(((old or {}).get(a)) or [])
        ids = [v for i, v in enumerate(ss) if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}", v)
               and v not in ss[:i]]
        if ids or (a + "_session") in m:     # 这场会议用过的才列（老会议没有新 agent 的字段）
            out[a] = ids
    return out


MAX_LOADED_ROOMS = 24


class Rooms:
    """读进内存的会议（打开过的、外部发过言的）。会议在这里才会跑 AI；没读进来的只是磁盘上的目录。"""

    def __init__(self):
        self.lock = threading.RLock()
        self.loaded = {}
        self._requests = threading.local()
        self.max_loaded = MAX_LOADED_ROOMS

    @contextmanager
    def request_scope(self):
        """Hold every room resolved by this request until its last write finishes."""
        previous = getattr(self._requests, "held", None)
        held: set[Room] = set()
        self._requests.held = held
        try:
            yield
        finally:
            self._requests.held = previous
            with self.lock:
                for r in held:
                    r._leases -= 1
                evicted = self._collect_evict()
            for r in evicted:
                r.close(release_guard=False)

    def _pin(self, room):
        held = getattr(self._requests, "held", None)
        if held is not None and room not in held:
            held.add(room)
            room._leases += 1

    def _collect_evict(self, keep=None):
        """需在持有 self.lock 时调用；挑选超限的最久未用空闲会议并从 loaded 移除，由调用方在锁外关闭。"""
        cap = max(1, int(getattr(self, "max_loaded", MAX_LOADED_ROOMS)))
        evicted: list[Room] = []
        if len(self.loaded) <= cap:
            return evicted
        for k, cand in sorted(self.loaded.items(), key=lambda kv: kv[1].touched):
            if len(self.loaded) <= cap:
                break
            if k == keep:
                continue
            with cand.lock:
                if cand._leases or cand.busy_for() or not cand.jobs.empty():
                    continue
                cand.closed = True
                self.loaded.pop(k, None)
            evicted.append(cand)
        return evicted

    def get(self, rid: str) -> Room | None:
        """读进来（已经在就直接给）。没有这场会议返回 None。"""
        if not rid or not ROOM_RE.match(rid) or os.path.basename(rid) != rid or rid in (".", ".."):
            return None
        evicted = []
        with self.lock:
            r = self.loaded.get(rid)
            if r is not None and not r.closed:
                r.touched = time.time()
                self._pin(r)
                return r
            d = os.path.join(common.MEET_DIR, rid)
            m = read_json(os.path.join(d, "meeting.json"))
            if not isinstance(m, dict):
                return None
            msgs: list[dict[str, Any]] = []
            jl = os.path.join(d, "log.jsonl")
            if os.path.exists(jl):
                with open(jl, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                x = json.loads(line)
                                x["id"] = len(msgs)
                                msgs.append(x)
                            except Exception as error:
                                logger.warning("Skipping corrupt message line in %s: %s", jl, error)
            r = Room(rid, d, fix_meta(m), msgs)
            r._recovering = True
            self._pin(r)
            self.loaded[rid] = r
            evicted = self._collect_evict(keep=rid)
        for cand in evicted:
            cand.close(release_guard=False)
        try:
            detached_jobs.collect_for_room(r)
        finally:
            with r.lock:
                r._recovering = False
        return r

    def all(self) -> list[Room]:
        with self.lock:
            return list(self.loaded.values())

    def device_dispatch_map(self) -> dict[str, list[str]]:
        """Return {device_id: [room_id, ...]} across active rooms without evicting loaded rooms."""
        out: dict[str, list[str]] = {}
        with self.lock:
            loaded = dict(self.loaded)
        for row in scan(common.MEET_DIR):
            rid = row["id"]
            room = loaded.get(rid)
            if room is not None:
                with room.lock:
                    devs = list(room.meta.get("dispatch_devices", []))
            else:
                meta = read_json(os.path.join(common.MEET_DIR, rid, "meeting.json"))
                raw = meta.get("dispatch_devices", []) if isinstance(meta, dict) else []
                devs = [str(d) for d in raw if isinstance(d, str)]
            for dev in devs:
                out.setdefault(dev, []).append(rid)
        return out

    def set_device_dispatch(self, device_id: str, room_ids) -> list[str]:
        """Synchronize dispatch authorization for device_id across existing rooms."""
        want = set(room_ids)
        currently_allowed = set(self.device_dispatch_map().get(device_id, []))
        known_ids = {row["id"] for row in scan(common.MEET_DIR)}
        for rid in known_ids:
            if (rid in want) != (rid in currently_allowed):
                room = self.get(rid)
                if room is not None:
                    room.set_device_dispatch(device_id, rid in want)
        return sorted(rid for rid in known_ids if rid in want)

    def create(self, title, ann="", wd=None, project="", participants=None, permissions=None, standalone=False):
        """建一场新的。别的会议照常跑，不受影响。返回 Room。"""
        now = datetime.now()
        title = (title or "").strip() or "会议"
        meta = default_meta(title, ann, wd)
        initial_mode = app_settings.get("default_room_mode")
        if initial_mode in MODES:
            meta["mode"] = initial_mode
            meta["mode_seen"] = {a: initial_mode for a in meta.get("mode_seen", {})}
        meta["project"] = project
        if standalone and not project:
            meta["standalone"] = True
        default_devices = devices.default_dispatch_ids()
        if default_devices:
            meta["dispatch_devices"] = default_devices
        if participants is not None:
            meta["participants"] = list(participants)
        if permissions is not None:
            if error := member_permissions_error(meta["participants"], permissions):
                raise ValueError(error)
        defaults = {a: (registry.get(a) or {}).get("default_permissions") or {} for a in meta["participants"]}
        if participants is not None or permissions is not None or any(defaults.values()):
            meta["permissions"] = {a: {**(access.HUMAN_PERMISSIONS if access.human(a) else access.PERMISSIONS),
                                       **defaults[a], **(permissions or {}).get(a, {})}
                                   for a in meta["participants"]}
            meta["files_perm_v2"] = True   # 新房按新默认/显式选择落定，不走存量迁移
        evicted = []
        with self.lock:
            os.makedirs(common.MEET_DIR, exist_ok=True)
            name = unique_name(common.MEET_DIR, "%s_%s" % (now.strftime("%Y-%m-%d_%H%M"), safe_title(title)))
            d = os.path.join(common.MEET_DIR, name)
            os.makedirs(os.path.join(d, "files"))
            write_json(os.path.join(d, "meeting.json"), meta)
            with open(os.path.join(d, "log.md"), "w", encoding="utf-8") as f:
                f.write("# %s\n\n创建于 %s\n\n" % (title, meta["created"]))
            open(os.path.join(d, "log.jsonl"), "a").close()
            r = Room(name, d, meta, [])
            self._pin(r)
            self.loaded[name] = r
            evicted = self._collect_evict(keep=name)
        for cand in evicted:
            cand.close(release_guard=False)
        set_last(name)
        return r

    def unload(self, rid):
        with self.lock:
            r = self.loaded.pop(rid, None)
        if r is not None:
            r.close()
        return r

    def listing(self):
        """全部会议（不含回收站），带状态。归档的沉到底部。"""
        with self.lock:
            loaded = dict(self.loaded)
        out = []
        for x in scan(common.MEET_DIR):
            r = loaded.get(x["id"])
            if r is not None:
                out.append(r.summary())
                continue
            n, last_tu, last_t = log_stats(os.path.join(common.MEET_DIR, x["id"]))
            x.update({"loaded": False, "running": [], "queued": 0, "count": n, "last_to_user": last_tu, "last_time": last_t})
            out.append(x)
        out.sort(key=lambda x: (x["created"], x["id"]), reverse=True)
        out.sort(key=lambda x: x["archived"])   # 稳定排序：归档的沉到底部
        return out

    def move_project(self, rid, project_id):
        """Change the room's project without rebinding its native sessions or workdir."""
        with self.lock:
            row = next((item for item in scan(common.MEET_DIR) if item["id"] == rid), None)
            if row is None:
                return False, "没有这场会议"
            r = self.loaded.get(rid)
            if r is None:
                path = os.path.join(common.MEET_DIR, rid, "meeting.json")
                meta = read_json(path)
                if not isinstance(meta, dict):
                    return False, "无法读取会话设置"
                updated = {**meta, "project": project_id}
                if project_id:
                    updated.pop("standalone", None)
                write_json(path, updated)
            else:
                with r.lock:
                    updated = {**r.meta, "project": project_id}
                    if project_id:
                        updated.pop("standalone", None)
                        r.meta.pop("standalone", None)
                    write_json(os.path.join(r.dir, "meeting.json"), updated)
                    r.meta["project"] = project_id
            return True, ""

    def busy_rooms(self):
        return [r for r in self.all() if r.busy_for()]


if TYPE_CHECKING:
    rooms: Rooms


def _rooms() -> Rooms:
    store: Rooms = common.app_context().service("Rooms", Rooms)
    return store



def room_title_of(rid):
    r = _rooms().loaded.get(rid)
    if r is not None:
        return r.title()
    m = read_json(os.path.join(common.MEET_DIR, rid, "meeting.json")) or {}
    return m.get("title") or rid


def steps_in_repo(top):
    """同一个仓库里所有会议记下的步（读进内存的用内存里的，别的读 meeting.json）。返回 [(会议号, 步)]。"""
    out, seen = [], set()
    # 已发布的 steps 映射和记录不再原地修改。调用者可能持有自己的 Room.lock，
    # 这里也不拿 Rooms.lock，因为加载会议时会持有它检查其他会议是否空闲。
    for r in _rooms().loaded.copy().values():
        seen.add(r.id)
        if in_dir(r.workdir(), top):
            out += [(r.id, s) for s in r.meta["steps"].values()]
    for x in scan(common.MEET_DIR):
        if x["id"] in seen or not in_dir(x["workdir"], top):
            continue
        m = read_json(os.path.join(common.MEET_DIR, x["id"], "meeting.json")) or {}
        out += [(x["id"], s) for s in (m.get("steps") or {}).values() if isinstance(s, dict)]
    return out


def last_room():
    try:
        with open(common.LAST_FILE, encoding="utf-8") as f:
            rid = f.read().strip()
    except OSError:
        return None
    return rid if rid and os.path.isfile(os.path.join(common.MEET_DIR, rid, "meeting.json")) else None


def set_last(rid):
    try:
        os.makedirs(common.LOG_DIR, exist_ok=True)
        with atomic_writer(common.LAST_FILE) as f:
            f.write(rid or "")
    except OSError as error:
        logger.warning("Failed writing last room marker %s: %s", common.LAST_FILE, error)


def set_archived(rid, on):
    """归档 / 取消归档：只改标记。返回 (ok, 错误)。"""
    with _rooms().lock:
        if rid not in [x["id"] for x in scan(common.MEET_DIR)]:
            return False, "没有这场会议"
        st = "archived" if on else "open"
        r = _rooms().loaded.get(rid)
        if r is not None:
            with r.lock:
                r.meta["status"] = st
                r.save_meta()
        else:
            p = os.path.join(common.MEET_DIR, rid, "meeting.json")
            m = read_json(p) or {}
            m["status"] = st
            write_json(p, m)
    return True, ""


def _tag_ref_name(d, orig):
    """目录改名前，把存档点引用用的名字记在 meeting.json 里，彻底删除时才找得到。"""
    p = os.path.join(d, "meeting.json")
    m = read_json(p) or {}
    if not m.get("ref_name"):
        m["ref_name"] = ref_safe(orig)
        write_json(p, m)


def _move_meeting(src_base, dst_base, name):
    """name 必须是 src_base 服务端列表里的目录名；两头都要落在各自目录内。返回新目录名。"""
    if os.path.basename(name or "") != name or name not in [x["id"] for x in scan(src_base)]:
        raise ValueError("没有这场会议")
    src = os.path.join(src_base, name)
    if not in_dir(src, src_base) or norm(os.path.dirname(src)) != norm(src_base):
        raise ValueError("路径不安全")
    os.makedirs(dst_base, exist_ok=True)
    new = unique_name(dst_base, name)
    dst = os.path.join(dst_base, new)
    if not in_dir(dst, dst_base):
        raise ValueError("路径不安全")
    _tag_ref_name(src, name)
    shutil.move(src, dst)
    return new


def remove_contact(pid):
    """Detach a contact everywhere before removing it; keep historical messages."""
    from . import acp, connections, members
    with _rooms().lock, ExitStack() as locks:
        affected = [r for r in _rooms().loaded.values() if pid in r.meta.get("participants", [])]
        for r in sorted(affected, key=lambda item: item.id):
            locks.enter_context(r.lock)
        locks.enter_context(access.LOCK)
        busy = [r.title() for r in affected if r.busy_for(pid) or r.meta.get("handed_off", {}).get(pid) or
                r.meta.get("execution", {}).get(pid, {}).get("phase", "ready") != "ready"]
        if busy:
            return False, "此联系人还有任务或会话交接未结束：" + "、".join(busy)
        spec = registry.get(pid)
        if not spec:
            return False, "联系人不存在"
        updates = []
        for base in (common.MEET_DIR, common.TRASH_DIR):
            for row in scan(base):
                path = os.path.join(base, row["id"], "meeting.json")
                loaded = _rooms().loaded.get(row["id"]) if base == common.MEET_DIR else None
                old = copy.deepcopy(loaded.meta if loaded is not None else read_json(path) or {})
                if pid not in old.get("participants", []):
                    continue
                new = copy.deepcopy(old)
                new["participants"] = [member for member in old["participants"] if member != pid]
                for key in ("permissions", "execution", "instruction_seen", "guest_discussion", "agent_policies", "user_policies"):
                    if isinstance(new.get(key), dict):
                        new[key].pop(pid, None)
                updates.append((path, old, new, loaded))
        key_path = os.path.join(common.LOG_DIR, "contact_keys.json")
        old_keys = read_json(key_path) or {}
        if pid in old_keys:
            new_keys = dict(old_keys)
            new_keys.pop(pid)
            updates.append((key_path, old_keys, new_keys, None))
        written = []
        try:
            for path, old, new, _loaded in updates:
                write_json(path, new)
                written.append((path, old))
            devices.forget_agent_binding(pid)
            ok, message = registry.remove_agent(pid)
            if not ok:
                for path, old in reversed(written):
                    write_json(path, old)
                return False, message
        except OSError:
            for path, old in reversed(written):
                write_json(path, old)
            raise
        for _path, _old, new, loaded in updates:
            if loaded is not None:
                loaded.meta = new
                with keys_lock:
                    common.app_context().keys.pop(loaded.keys.pop(pid, ""), None)
                try:
                    guard.release((loaded.id, pid))
                except OSError as error:
                    logger.warning("Contact %s removed but claim persistence failed: %s", pid, error)
                try:
                    acp.stop(loaded, pid)
                except OSError as error:
                    logger.warning("Contact %s removed but ACP cleanup failed: %s", pid, error)
    # Broker operations must run after room/credential locks are released.
    members.broker.stop_standby(pid)
    try:
        connections.forget(pid)
    except OSError as error:
        logger.warning("Contact %s removed but connection cache cleanup failed: %s", pid, error)
    return True, ""


def _room_has_handed_off_agent(m):
    return any(bool(v) for v in ((m or {}).get("handed_off") or {}).values())


def _unused_sessions(meta, exclude_dir=None):
    """Return (unused_sids, shared_pairs) excluding sessions still referenced by other rooms."""
    sids = meeting_sessions(meta)
    used: set[tuple[str, str]] = set()
    excluded = norm(exclude_dir) if exclude_dir else ""
    for base in (common.MEET_DIR, common.TRASH_DIR):
        for x in scan(base):
            room_dir = os.path.join(base, x["id"])
            if excluded and norm(room_dir) == excluded:
                continue
            mm = read_json(os.path.join(room_dir, "meeting.json")) or {}
            for a, ss in meeting_sessions(mm).items():
                used.update((a, v) for v in ss)
    shared = [(a, v) for a, ss in sids.items() for v in ss if (a, v) in used]
    unused = {a: [v for v in ss if (a, v) not in used] for a, ss in sids.items()}
    return unused, shared


def trash_meeting(rid, cleanup=None):
    """移进回收站。这场会议的 AI 在跑时不行（别的会议在跑没关系）。若无成员交给终端运行，同时清理各 Agent 端会话。"""
    with _rooms().lock:
        r = _rooms().loaded.get(rid)
        if r is not None and r.busy_for():
            return False, "这场会议的 AI 还在回复，等它们说完再删"
        if rid not in [x["id"] for x in scan(common.MEET_DIR)]:
            return False, "没有这场会议"
        if r is not None:
            _rooms().unload(rid)
        else:
            guard.release_room(rid)
        try:
            new = _move_meeting(common.MEET_DIR, common.TRASH_DIR, rid)
        except Exception as e:
            return False, str(e)
        d = os.path.join(common.TRASH_DIR, new)
        m = read_json(os.path.join(d, "meeting.json")) or {}
        m["trashed_at"] = time.time()
        try:
            write_json(os.path.join(d, "meeting.json"), m)
        except OSError as error:
            logger.debug("failed stamping trash time for %s: %s", new, error)
        title = m.get("title") or new
        handed_off = _room_has_handed_off_agent(m)
        sids, shared = ({}, []) if handed_off else _unused_sessions(m, exclude_dir=d)
    if last_room() is None:
        set_last("")
    if not handed_off and any(sids.values()):
        if cleanup is None:
            common.context_thread(target=delete_sessions, args=(title, sids), name="trash-session-cleanup").start()
        else:
            cleanup.extend(delete_sessions(title, sids))
    elif cleanup is not None and shared:
        cleanup.extend({"room": title, "ai": a, "session": v, "status": "shared", "message": "其他会话仍在使用，已保留"}
                       for a, v in shared)
    return True, ""


def cleanup_expired_trash(cleanup=None):
    """Purge trash older than the host-configured retention period.

    Legacy entries without a trash timestamp are stamped first, so enabling the
    policy never silently deletes pre-existing trash before its first grace period.
    """
    try:
        days = int(app_settings.get("trash_retention_days") or 0)
    except (TypeError, ValueError):
        days = 0
    if days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    purged = 0
    for row in scan(common.TRASH_DIR):
        name = row.get("id") or ""
        d = os.path.join(common.TRASH_DIR, name)
        meta_path = os.path.join(d, "meeting.json")
        m = read_json(meta_path) or {}
        try:
            trashed_at = float(m.get("trashed_at") or 0)
        except (TypeError, ValueError):
            trashed_at = 0
        if not trashed_at:
            m["trashed_at"] = time.time()
            try:
                write_json(meta_path, m)
            except OSError as error:
                logger.debug("failed backfilling trash time for %s: %s", name, error)
            continue
        if trashed_at > cutoff:
            continue
        try:
            ok, msg = purge_meeting(name, cleanup)
        except Exception as error:
            ok, msg = False, str(error)
        if ok:
            purged += 1
        else:
            logger.warning("failed purging expired trash %s: %s", name, msg)
    return purged


def list_trash():
    cleanup_expired_trash()
    out = scan(common.TRASH_DIR)
    out.sort(key=lambda x: (x["created"], x["id"]), reverse=True)
    return out


def restore_meeting(name):
    with _rooms().lock:
        try:
            new = _move_meeting(common.TRASH_DIR, common.MEET_DIR, name)
        except Exception as e:
            return False, str(e), None
    return True, "", new


def purge_all(cleanup=None):
    """清空回收站。返回 (ok, 错误)。"""
    for n in [x["id"] for x in scan(common.TRASH_DIR)]:
        ok, msg = purge_meeting(n, cleanup)
        if not ok:
            return False, msg
    return True, ""


def purge_meeting(name, cleanup=None):
    """彻底删除回收站里的一场。返回 (ok, 错误)。"""
    with _rooms().lock:
        item = next((x for x in scan(common.TRASH_DIR) if x["id"] == name), None)
        if os.path.basename(name or "") != name or not item:
            return False, "回收站里没有这场会议"
        d = os.path.join(common.TRASH_DIR, name)
        if not in_dir(d, common.TRASH_DIR) or norm(os.path.dirname(d)) != norm(common.TRASH_DIR):
            return False, "路径不安全"
        m = read_json(os.path.join(d, "meeting.json")) or {}
        ref_name = m.get("ref_name") or ref_safe(name)
        wd = m.get("workdir") or common.PROJECT
        handed_off = _room_has_handed_off_agent(m)
        raw_sids = meeting_sessions(m)
        shutil.rmtree(d)
        title = m.get("title") or name
        sids, shared = ({}, []) if handed_off else _unused_sessions(m)
    try:
        if os.path.isdir(wd):
            ws.purge_refs(ref_name, wd)
    except Exception as error:
        logger.debug("purge_refs failed for room %s (%s): %s", ref_name, wd, error)
    if handed_off:
        if cleanup is not None:
            cleanup.extend({"room": title, "ai": a, "session": v, "status": "handed_off",
                            "message": "已有 Agent 交给终端运行，已保留"}
                           for a, ss in raw_sids.items() for v in ss)
        return True, ""
    if cleanup is not None:
        cleanup.extend({"room": title, "ai": a, "session": v, "status": "shared", "message": "其他会话仍在使用，已保留"}
                       for a, v in shared)
    if any(sids.values()):
        if cleanup is None:
            common.context_thread(target=delete_sessions, args=(title, sids), daemon=True).start()
        else:
            cleanup.extend(delete_sessions(title, sids))
    return True, ""


def delete_sessions(title, sids):
    """删除会议后在后台删各 AI 的会话，返回清理结果列表。"""
    results = []
    for agent_id, ids in (sids or {}).items():
        if not ids:
            continue
        spec = registry.get(agent_id) or {}
        drv = spec.get("driver") or agent_id
        bins = [str(b).lower() for b in (spec.get("bin") or ())]
        is_opencode = agent_id == "opencode" or any(os.path.basename(b) in ("opencode", "opencode.exe", "opencode.cmd") for b in bins)
        for sid in ids:
            try:
                if drv == "claude" or agent_id == "claude":
                    n = agents.delete_claude_session(sid)
                    status, message = ("deleted", "已删除 %d 项" % n) if n else ("missing", "本机没找到")
                elif drv == "codex" or agent_id == "codex":
                    ok, why = agents.delete_codex_thread(sid)
                    if not ok:
                        status, message = "failed", "没删成（%s）" % why
                    else:
                        status, message = ("missing", why) if why else ("deleted", "已删除")
                elif is_opencode:
                    ok, why = agents.delete_opencode_session(sid, spec)
                    if not ok:
                        status, message = "failed", "没删成（%s）" % why
                    else:
                        status, message = ("missing", why) if why else ("deleted", "已删除")
                else:
                    status = "manual"
                    message = "agy 端需要手动清理" if agent_id == "antigravity" else "无清理接口，需要在 Agent 端手动清理"
            except Exception as error:
                status, message = "failed", "没删成（%s）" % error
            results.append({"room": title, "ai": agent_id, "session": sid, "status": status, "message": message})
    return results


# Compatibility for callers importing paths from this module.
def __getattr__(name: str) -> Any:
    if name == "KEYS":
        return common.app_context().keys
    if name == "rooms":
        return _rooms()
    return common.__getattr__(name)
