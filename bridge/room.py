# -*- coding: utf-8 -*-
"""一场会议 = 一个 Room。几个 Room 可以同时跑：各自的消息、排队、锁、AI 会话、codex 后台进程都分开。

同一个 Room 里的规矩跟原来一样：
1. 用户发言叫起来的 AI 并行回答（每个 AI 一个线程）；AI 之间的对话进这个 Room 自己的串行队列。
2. 同一个 AI 永远串行，任务分支只在空闲时切换。每个 AI 一把锁，无论来源都排队等它自己。
3. 增量在拿到锁之后才取快照，所以排着队的那段时间里新来的消息也会带上。

Room 组合各领域方法。目录、回收站、持久化与租约由 room_store 负责。"""
import copy
import json
import math
import os
import queue
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Any, Sequence
from urllib.parse import quote

from . import (
    access,
    agents,
    app_settings,
    common,
    debate,
    detached_jobs,
    devices,
    drivers,
    execution,
    model_catalog,
    registry,
    task_waits,
)
from . import workspace as ws
from .common import (
    MAX_ATTACH,
    MAX_IMAGES,
    MAX_UPLOAD,
    MODES,
    ROOM_RE,
    atomic_writer,
    current_mode_line,
    get_logger,
    in_dir,
    is_archived,
    kill_tree,
    kind_of,
    mentions,
    mode_key,
    norm,
    now_str,
    preamble,
    read_json,
    ref_safe,
    safe_title,
    sanitize_name,
    write_json,
)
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
        if any(k not in access.VALID_PERMISSION_KEYS or not isinstance(v, bool) for k, v in value.items()):
            return "未知权限或权限值不是布尔值"
        if value.get("ws_write") is True and value.get("ws_exec") is False:
            caps = access.driver_capabilities(pid)
            if not caps.get("split_write_exec"):
                return caps.get("note") or "此执行端不支持「只改代码（禁命令）」，请选择「仅讨论」或「完整干活」"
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


def fmt_message(m, *, english=False):
    text = m.get("text_en", m["text"]) if english and m["speaker"] == "系统" else m["text"]
    def speaker_name(speaker):
        return {"你": "User", "系统": "System"}.get(speaker, speaker) if english else speaker

    atts = m.get("attachments") or []
    if not text and any(a["kind"] == "audio" for a in atts):
        text = "(Untranscribed audio)" if english else "（语音，未转文字）"
    rt = m.get("reply_to")
    if rt:
        if english:
            text = f'(Replying to [{speaker_name(rt["speaker"])}]: "{rt["text"]}") {text}'
        else:
            text = ("（回复 [%s] 那条里的这段：“%s”）%s" if rt.get("part") else "（回复 [%s] 的“%s”）%s") % (rt["speaker"], rt["text"], text)
    lines = [("[%s] %s" % (speaker_name(m["speaker"]), text)).rstrip()]
    for a in atts:
        if english:
            label = {"image": "image", "audio": "audio"}.get(a["kind"], "file")
            lines.append("[Attachment %s] %s" % (label, abs_path(a)))
        else:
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


from . import room_board, room_files, room_members, room_prompts, room_runner, room_undo, room_view
from .room_store import (
    MAX_LOADED_ROOMS,
    Rooms,
    _move_meeting as _move_meeting,
    _room_has_handed_off_agent as _room_has_handed_off_agent,
    _rooms,
    _tag_ref_name as _tag_ref_name,
    _unused_sessions as _unused_sessions,
    cleanup_expired_trash,
    delete_sessions,
    last_room,
    list_trash,
    meeting_sessions,
    purge_all,
    purge_meeting,
    remove_contact,
    repository,
    restore_meeting,
    room_title_of,
    set_archived,
    set_last,
    steps_in_repo,
    trash_meeting,
)

if TYPE_CHECKING:
    rooms: Rooms


class Room:
    files_dir = room_files.files_dir
    save_upload = room_files.save_upload
    clean_attachments = room_files.clean_attachments
    share_result = room_files.share_result
    shared_attachment = room_files.shared_attachment
    send_path = room_files.send_path
    allow_send_paths = room_files.allow_send_paths
    _consume_send_allow = room_files._consume_send_allow
    send_file = room_files.send_file
    apply_send_cmds = room_files.apply_send_cmds
    send_note = room_files.send_note

    write_announcement = room_board.write_announcement
    board_text = room_board.board_text
    board_op = room_board.board_op
    apply_board_cmds = room_board.apply_board_cmds
    board_note = room_board.board_note

    _lookup_context_window = room_prompts._lookup_context_window
    ctx_info = room_prompts.ctx_info
    note_ctx = room_prompts.note_ctx
    prompt_in_english = room_prompts.prompt_in_english
    system_instructions = room_prompts.system_instructions
    instruction_signature = room_prompts.instruction_signature
    delta_for = room_prompts.delta_for
    build_prompt = room_prompts.build_prompt
    _can_compact_locked = room_prompts._can_compact_locked
    request_compact = room_prompts.request_compact
    compact_one = room_prompts.compact_one
    process_compact = room_prompts.process_compact
    _wrapup_target = room_prompts._wrapup_target
    wrapup_text = room_prompts.wrapup_text
    request_wrapup = room_prompts.request_wrapup

    own_models = room_members.own_models
    effective_models = room_members.effective_models
    model_label = room_members.model_label
    model_info = room_members.model_info
    set_models = room_members.set_models
    tools_info = room_members.tools_info
    set_tools = room_members.set_tools
    _ensure_meta_for = room_members._ensure_meta_for
    set_participants = room_members.set_participants
    set_members = room_members.set_members
    remove_external_human = room_members.remove_external_human
    prune_contact_policies = room_members.prune_contact_policies
    revoke_agent = room_members.revoke_agent
    revoke_guest_discussion = room_members.revoke_guest_discussion
    revoke_dispatch_device = room_members.revoke_dispatch_device
    revoke_workspace_dispatch = room_members.revoke_workspace_dispatch
    _revoke_dispatch = room_members._revoke_dispatch
    set_device_dispatch = room_members.set_device_dispatch
    set_contact_policies = room_members.set_contact_policies
    set_contact_policy = room_members.set_contact_policy
    reset_session = room_members.reset_session
    _recall_requires_rebuild = room_members._recall_requires_rebuild
    _prepare_recall_context = room_members._prepare_recall_context
    member_mode = room_members.member_mode
    active_member_mode = room_members.active_member_mode
    execution_workdir = room_members.execution_workdir
    set_mode = room_members.set_mode

    record_step = room_undo.record_step
    _record_step = room_undo._record_step
    step_diff = room_undo.step_diff
    step_info = room_undo.step_info
    _undo_operation = room_undo._undo_operation
    _undo_target = room_undo._undo_target
    _undo_plan = room_undo._undo_plan
    undo_preview = room_undo.undo_preview
    undo_step = room_undo.undo_step

    add_turn_failure = room_runner.add_turn_failure
    _approval_active = room_runner._approval_active
    request_turn_approval = room_runner.request_turn_approval
    resolve_turn_approval = room_runner.resolve_turn_approval
    _retry_candidate = room_runner._retry_candidate
    retry_preview = room_runner.retry_preview
    retry_turn = room_runner.retry_turn
    ai_lock = room_runner.ai_lock
    job_tag = room_runner.job_tag
    busy_for = room_runner.busy_for
    queued_count = room_runner.queued_count
    dispatch_context = room_runner.dispatch_context
    enqueue = room_runner.enqueue
    make_reply = room_runner.make_reply
    send_once = room_runner.send_once
    handle_message = room_runner.handle_message
    post_progress = room_runner.post_progress
    turn_secs = room_runner.turn_secs
    push_live = room_runner.push_live
    run_job = room_runner.run_job
    _worker = room_runner._worker
    device_can_dispatch = room_runner.device_can_dispatch
    request_guest_work = room_runner.request_guest_work
    _guest_workspace_allows_work = room_runner._guest_workspace_allows_work
    _guest_work_active = room_runner._guest_work_active
    decide_guest_work = room_runner.decide_guest_work
    _run_guest_work = room_runner._run_guest_work
    _guest_discussion = room_runner._guest_discussion
    process_job = room_runner.process_job
    turn_recalled = room_runner.turn_recalled
    turn_revoked = room_runner.turn_revoked
    register_process = room_runner.register_process
    _retain_queued_replies = room_runner._retain_queued_replies
    _interrupt_turns = room_runner._interrupt_turns
    stop_ais = room_runner.stop_ais
    abort_blind_peers = room_runner.abort_blind_peers
    set_handoff = room_runner.set_handoff
    can_handoff = room_runner.can_handoff
    handoff_cmd = room_runner.handoff_cmd

    summary = room_view.summary
    api_state = room_view.api_state
    _live_snapshot = room_view._live_snapshot
    messages_since = room_view.messages_since


    def __init__(self, rid, d, meta, messages, *, store=None):
        self.store = store or repository(d)
        if store is None and self.store.metadata() is None:
            self.store.save(meta)
        self.id, self.dir, self.meta, self.messages = rid, d, meta, messages
        from .sse_hub import events
        self.events = events()
        self._stream_acl = self._acl_signature()
        self.lock = threading.RLock()
        self.send_receipts = {m["send_key"]: (m["send_digest"], m["id"]) for m in messages
                              if m.get("send_key") and m.get("send_digest")}
        self.send_receipts.update(self.store.receipts())
        self.recall_order = list(dict.fromkeys(self.store.recalls() or []))
        self.recalled = set(self.recall_order)
        if self.recalled:
            self._apply_recalls()
        self.turn_failures = {}
        self.task_messages: dict[int, list[int]] = {}
        for message in self.messages:
            self._index_turn(message)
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
        if branch := self.meta.get("branches", {}).get(self.meta.get("branch_id")):
            raw = raw[:30] + " · " + branch["name"]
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

    def _acl_signature(self):
        fields = ("participants", "permissions", "execution", "dispatch_devices", "user_policies", "agent_policies")
        return json.dumps([self.meta.get(k) for k in fields], sort_keys=True)

    def save_meta(self):
        with self.lock:
            if not self.closed:
                signature = self._acl_signature()
                if signature != self._stream_acl:
                    from . import task_branches
                    task_branches.invalidate(self.meta, permissions=True)
                    self.meta["perm_rev"] = self.meta.get("perm_rev", 0) + 1
                    self.meta.pop("compact_checkpoints", None)
                    self.meta.pop("task_waits", None)
                self.store.save(self.meta)
                self.events.change(self.id, revoke="room" if signature != self._stream_acl else "")
                self._stream_acl = signature

    def cancel_debate(self):
        self.state["debate_cancelled"] = True
        ev = self.state.get("debate_cancel_event")
        if ev is not None:
            ev.set()

    def close(self, release_guard=True):
        """会议移进回收站前：停后台、钥匙作废。"""
        with self.lock:
            self.closed = True
            self.cancel_debate()
        self.jobs.put(None)
        agents.stop_codex(self)
        from . import acp
        acp.stop(self)
        with keys_lock:
            for k in self.keys.values():
                common.app_context().keys.pop(k, None)
        if release_guard:
            self.events.change(self.id, revoke="room")
            guard.release_room(self.id)

    def _index_turn(self, message):
        source = message.get("source_message")
        if message.get("step") is not None:
            source = self.meta.get("steps", {}).get(str(message["step"]), {}).get("task_id", source)
        if type(source) is int:
            self.task_messages.setdefault(source, []).append(message["id"])
        if message.get("branch_id", "") == self.meta.get("branch_id", ""):
            self._index_failure(message)

    def _index_failure(self, message):
        failure = message.get("failure")
        if failure:
            self.turn_failures[failure["ai"]] = message
        elif message.get("origin") != "external":
            self.turn_failures.pop(message.get("retry_ai", message["speaker"]), None)

    def add_message(self, speaker, text, attachments=None, to_user=False, quiet=False, step=None, not_for=None, origin=None, reply_to=None, progress=None, duration=None, source=None, failure=None, retry_ai=None, approval=None, dispatch_device="", shared_with=None, receipt=None, source_device=None, execution_id="", waits=None, commit_meta=False, debate_proposal=None, ui_lang=None, text_en=None):
        now = datetime.now()
        with self.lock:
            m = {"id": len(self.messages), "speaker": speaker, "text": text, "time": now.strftime("%H:%M:%S")}
            if ui_lang in ("en", "zh"):
                m["ui_lang"] = ui_lang
            if text_en is not None:
                m["text_en"] = text_en
            if self.meta.get("branch_id"):
                m["branch_id"] = self.meta["branch_id"]
                m["branch_name"] = self.meta["branches"][m["branch_id"]]["name"]
            if source is not None:
                m["source_message"] = source
            if execution_id:
                m["execution_id"] = execution_id
            if dispatch_device:
                m["dispatch_device"] = dispatch_device
            if isinstance(source_device, dict) and source_device.get("id"):
                m["source_device"] = {
                    "id": str(source_device["id"]),
                    "label": str(source_device.get("label") or "我的设备")[:60],
                }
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
            if debate_proposal:
                m["debate_proposal"] = debate_proposal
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
            if not self.closed:
                # Commit a one-shot wait and its message/receipt in the same transaction.
                if waits is not None:
                    self.store.append(m, dict(self.meta, task_waits=waits))
                    self.meta["task_waits"] = waits
                else:
                    self.store.append(m, self.meta if step is not None or commit_meta else None)
            self.messages.append(m)
            self._index_turn(m)
            self.touched = time.time()
            if not self.closed:
                self.events.change(self.id, "msg")
                if receipt:
                    self.send_receipts[receipt[0]] = (receipt[1], m["id"])
        return m

    def _apply_recalls(self):
        for index, message in enumerate(self.messages):
            if message["id"] in self.recalled:
                self.messages[index] = {**{k: message[k] for k in ("id", "speaker", "time", "origin", "source_message", "branch_id") if k in message},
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
            self.store.recall(order)
            self.events.change(self.id, "msg")
            self.recall_order = order
            self.recalled.update(newly_recalled)
            self.state.pop("semantic_cache", None)
            self._apply_recalls()
            checkpoints = self.meta.get("compact_checkpoints", {})
            stale = [a for a, cp in checkpoints.items() if isinstance(cp, dict) and mid <= cp.get("upto", -1)]
            for a in stale:
                del checkpoints[a]
            if stale or self.meta.get("task_waits") or self.meta.get("branch_slots"):
                from . import task_branches
                task_branches.invalidate(self.meta, permissions=False)
                task_waits.clear(self)
                self.save_meta()
            def keep(job):
                return job[2] != mid and not job[3].depends_on(mid)

            queued = {job[0] for job in self.pending if not keep(job)}
            self.pending[:] = [job for job in self.pending if keep(job)]
            self._retain_queued_replies(keep)
            running = [ai for ai, source in self.turn_sources.items()
                       if source == mid or (ai in self.turn_dispatch and self.turn_dispatch[ai].depends_on(mid))]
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

    def system_note(self, text, *, text_en=None):
        self.add_message("系统", text, quiet=True, text_en=text_en)

    # ---------- 附件 ----------
# Compatibility for callers importing paths from this module.
def __getattr__(name: str) -> Any:
    if name == "KEYS":
        return common.app_context().keys
    if name == "rooms":
        return _rooms()
    return common.__getattr__(name)


# Keep the pre-split public import surface.
__all__ = [
    "APPROVAL_TIMEOUT", "Any", "BOARD_CMD", "BOARD_KIND", "CLOSING", "ExitStack", "KIND_CN", "MAX_ATTACH",
    "MAX_BOARD", "MAX_BOARD_TEXT", "MAX_CONTEXT", "MAX_IMAGES", "MAX_LOADED_ROOMS", "MAX_UPLOAD", "MD_IMAGE",
    "MODES", "PER_AI_EMPTY", "QUOTE_LEN", "ROOM_RE", "Room", "Rooms", "SEND_CMD", "Sequence", "TYPE_CHECKING",
    "WRAPUP_GENERIC", "WRAPUP_TEXT", "abs_path", "access", "agents", "ai_caller", "ai_native_compact",
    "app_settings", "atomic_writer", "cleanup_expired_trash", "common", "contextmanager", "copy",
    "current_mode_line", "datetime", "debate", "default_meta", "delete_sessions", "delta_images", "detached_jobs",
    "devices", "drivers", "execution", "fix_meta", "fmt_message", "get_logger", "guard", "in_dir", "is_archived",
    "json", "keys_lock", "kill_tree", "kind_of", "last_room", "list_trash", "log_stats", "logger",
    "make_attachment", "math", "md_local_path", "meeting_sessions", "member_permissions_error", "mentions",
    "mode_key", "model_catalog", "norm", "now_str", "os", "preamble", "purge_all", "purge_meeting", "queue",
    "quote", "re", "read_json", "ref_safe", "registry", "remove_contact", "restore_meeting", "room_title_of",
    "safe_title", "sanitize_name", "scan", "secrets", "set_archived", "set_last", "shutil", "steps_in_repo",
    "subprocess", "tempfile", "threading", "time", "trash_meeting", "unique_name", "who_by_key", "write_json", "ws",
]
