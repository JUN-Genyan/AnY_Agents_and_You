"""Room board. Methods bound by bridge.room.Room."""
import re
from typing import TYPE_CHECKING, Sequence

from .common import get_logger, now_str

logger = get_logger(__name__)

if TYPE_CHECKING:
    from .room import Room


def write_announcement(self: "Room", text):
    with self.lock:
        self.meta["announcement"] = text
        self.meta["ann_ver"] += 1
        self.save_meta()
    self.add_message("系统", "会议目标改了", quiet=True)

# ---------- 看板（公告 + 待办），用户和两个 AI 都能写 ----------
def board_text(self: "Room"):
    from . import room as api
    items = self.meta.get("board") or []
    if not items:
        return "（看板是空的）"
    out = []
    for it in items:
        tag = "已完成" if it.get("done") else api.KIND_CN.get(it["kind"], "公告")
        out.append("#%d [%s] %s（%s）" % (it["id"], tag, it["text"], it["by"]))
    return "\n".join(out)


def board_op(
    self, by: str, op: str, kind: str | None = None, text: str = "", ids: Sequence[int] = ()
) -> str | None:
    """改看板，返回给人看的一句话（没改成返回 None）。调用方负责发消息。"""
    from . import room as api
    with self.lock:
        board = self.meta["board"]
        if op == "add":
            text = (text or "").strip()[:api.MAX_BOARD_TEXT]
            if not text or kind not in api.KIND_CN or len(board) >= api.MAX_BOARD:
                return None
            self.meta["board_seq"] += 1
            board.append({"id": self.meta["board_seq"], "kind": kind, "text": text, "by": by,
                          "done": False, "time": now_str()})
            self.save_meta()
            return "加了%s #%d：%s" % (api.KIND_CN[kind], self.meta["board_seq"], text)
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


def apply_board_cmds(self: "Room", speaker, text):
    """把 AI 回复里的【公告】【待办】【完成】【删】行收走、改看板。返回 (剩下的正文, [改动描述])。代码块里的不算。"""
    from . import room as api
    keep, changes, fence = [], [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else api.BOARD_CMD.match(line)
        if not m:
            keep.append(line)
            continue
        word, body = m.group(1), m.group(2)
        if word in api.BOARD_KIND:
            r = self.board_op(speaker, "add", api.BOARD_KIND[word], body)
        else:
            ids = [int(x) for x in re.findall(r"\d+", body)]
            r = self.board_op(speaker, "done" if word == "完成" else "del", ids=ids)
        changes.append(r or "（没改成：%s）" % line.strip())
    return "\n".join(keep).strip(), changes


def board_note(self: "Room", by, changes, not_for=None):
    if changes:
        self.add_message("系统", "看板：%s %s" % (by, "；".join(changes)), not_for=not_for)

# ---------- 上下文用量 ----------
