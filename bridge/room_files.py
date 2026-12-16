"""Room files. Methods bound by bridge.room.Room."""
import os
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

from . import access, common, devices
from .common import MAX_ATTACH, MAX_UPLOAD, get_logger, sanitize_name

logger = get_logger(__name__)

if TYPE_CHECKING:
    from .room import Room


def files_dir(self: "Room"):
    return os.path.join(self.dir, "files")


def save_upload(self: "Room", name, reader, size):
    """从 reader 读 size 字节，写进这场会议的 files/ 下，返回完整路径。"""
    from . import room as api
    fd_ = self.files_dir()
    os.makedirs(fd_, exist_ok=True)
    root, ext = os.path.splitext("%s_%s" % (datetime.now().strftime("%H%M%S"), sanitize_name(name)))
    full, i = os.path.join(fd_, root + ext), 1
    while True:
        if not api.in_dir(full, fd_):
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
            api.logger.debug("Cleanup partial attachment %s failed: %s", full, cleanup_err)
        raise
    with self.lock:
        if not self.closed:
            self.store.upload(full)
    return full


def clean_attachments(self: "Room", raw):
    """校验客户端传来的附件：只认这场会议 files 目录里真实存在的文件，其余信息由服务端重算。"""
    from . import room as api
    out: list[dict[str, Any]] = []
    fd_ = self.files_dir()
    if not isinstance(raw, list):
        return out
    for a in raw[:MAX_ATTACH]:
        if not isinstance(a, dict):
            continue
        full = os.path.normpath(os.path.join(common.ATT_BASE, str(a.get("path", ""))))
        if api.in_dir(full, fd_) and os.path.isfile(full):
            out.append(api.make_attachment(full))
    return out


def share_result(self: "Room", message_id, recipients, selection, share_text=True):
    from . import room as api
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
                copies.append(dict(api.make_attachment(copy_path), name=item["name"]))
            return self.add_message(original["speaker"], text, copies, origin="shared-result",
                                    shared_with=list(dict.fromkeys(recipients)))
        except (ValueError, OSError):
            for path in paths:
                try:
                    os.unlink(path)
                except OSError:
                    api.logger.warning("无法清理未发布的分享附件：%s", path)
            raise


def shared_attachment(self: "Room", pid, message_id, index):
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


def send_path(self: "Room", path):
    """AI 写的路径 → 本机完整路径（去引号、展开 ~ 和环境变量、相对路径按工作目录）。"""
    p = path.strip().strip("`'\"“”‘’<>").strip()
    if not p:
        return ""
    p = os.path.expandvars(os.path.expanduser(p))
    if not os.path.isabs(p):
        p = os.path.join(self.workdir(), p)
    return os.path.normpath(p)


def allow_send_paths(self: "Room", paths):
    """登记本轮内部工具生成的可外发路径（如 Codex 生图输出目录），仅允许通过 send_file 发送一次。"""
    with self.lock:
        allow = getattr(self, "_send_allow", None)
        if allow is None:
            allow = self._send_allow = set()
        for path in paths or ():
            p = self.send_path(str(path))
            if p:
                allow.add(os.path.normcase(os.path.realpath(p)))


def _consume_send_allow(self: "Room", path):
    key = os.path.normcase(os.path.realpath(path))
    with self.lock:
        allow = getattr(self, "_send_allow", None)
        if allow and key in allow:
            allow.discard(key)
            return True
    return False


def send_file(self: "Room", path):
    """把 AI 指名的本机文件复制进这场会议 files/，返回附件；不行就抛 ValueError（原因给人看）。"""
    from . import room as api
    p = self.send_path(path)
    if not p:
        raise ValueError("没写路径")
    if not os.path.isfile(p):
        raise ValueError("找不到文件 %s" % p)
    wd = self.workdir()
    fd_ = self.files_dir()
    if not api.in_dir(p, fd_) and not api.in_dir(p, wd) and not self._consume_send_allow(p):
        raise ValueError("安全拦截：不允许发送工作目录外的文件（%s）" % p)
    size = os.path.getsize(p)
    if size > MAX_UPLOAD:
        raise ValueError("%s 太大（%.1f MB，上限 %d MB）" % (p, size / 1048576, MAX_UPLOAD // 1048576))
    if api.in_dir(p, fd_):   # 本来就是会议附件，不用再复制一份
        return api.make_attachment(p)
    with open(p, "rb") as f:
        full = self.save_upload(os.path.basename(p), f.read, size)
    return api.make_attachment(full)


def apply_send_cmds(self: "Room", text, ai=None):
    """把 AI 回复里的【发送】路径行收走、复制文件；正文里指向本机路径的 markdown 图片 ![](路径) 也当发送（它们习惯这么写，网页又显示不了本地路径）。
    返回 (剩下的正文, [附件], [没发成的原因])。代码块里的不算。"""
    from . import room as api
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
        from . import room as api
        if m.string[:m.start()].count("`") % 2:   # 在行内代码里
            return m.group(0)
        path = api.md_local_path(m.group(2))
        if path is None:
            return m.group(0)
        return "" if send(path, path) else m.group(0)   # 没发成就留着原文，至少看得到路径

    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        if fence:
            keep.append(line)
            continue
        m = api.SEND_CMD.match(line)
        if m:
            send(m.group(1), m.group(1))
            continue
        if "![" in line:
            new = api.MD_IMAGE.sub(md_img, line)
            if new != line and not new.strip():
                continue   # 整行只有图片，收走后不留空行
            line = new.rstrip() if new != line else line
        keep.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip(), atts, errs


def send_note(self: "Room", by, errs):
    if errs:
        self.add_message("系统", "%s 的文件没发成：%s" % (by, "；".join(errs)))   # 不 quiet：发的人下一轮能看到

# ---------- 目标（原来的"公告"）----------
