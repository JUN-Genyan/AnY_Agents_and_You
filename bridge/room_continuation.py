"""Continuation rooms (Plan A): spawn an independent child room with editable handoff summary and fresh 1:1 sessions."""
from __future__ import annotations

import copy
import re
from typing import TYPE_CHECKING, Any

from . import access, registry
from .common import MAX_ANN, is_archived, now_str

if TYPE_CHECKING:
    from .room import Room

CONTEXT_ALERT_RATIO = 0.80
CONTEXT_ALERT_TOKENS_FALLBACK = 160000
MAX_HANDOFF_MSGS = 12
MAX_SNIPPET_CHARS = 400
MAX_SUMMARY_CHARS = 6000


def context_alert(room: "Room") -> dict[str, Any] | None:
    """Return a context-overflow warning when any active AI approaches its context window."""
    flagged: list[dict[str, Any]] = []
    max_ratio = 0.0
    for ai in room.ais:
        spec = registry.get(ai) or {}
        if spec.get("kind") == "user":
            continue
        info = room.ctx_info(ai)
        if not isinstance(info, dict):
            continue
        used = int(info.get("used") or 0)
        win = int(info.get("window") or 0)
        ratio = info.get("ratio")
        if not isinstance(ratio, (int, float)) or isinstance(ratio, bool):
            ratio = (used / win) if (used > 0 and win > 0) else 0.0
        ratio = float(ratio)
        if ratio >= CONTEXT_ALERT_RATIO or (win == 0 and used >= CONTEXT_ALERT_TOKENS_FALLBACK):
            max_ratio = max(max_ratio, ratio)
            flagged.append({
                "id": ai,
                "used": used,
                "window": win or None,
                "ratio": round(ratio, 4) if ratio else None,
            })
    if not flagged:
        return None
    return {
        "recommended": True,
        "max_ratio": round(max_ratio, 4) if max_ratio else None,
        "agents": flagged,
    }


def _suggested_title(raw_title: str) -> str:
    base = (raw_title or "会话").strip()
    m = re.match(r"^(.*?)\s*·\s*续接(?:\s*(\d+))?$", base)
    if m:
        prefix = m.group(1).strip() or "会话"
        num = int(m.group(2)) + 1 if m.group(2) else 2
        candidate = f"{prefix} · 续接 {num}"
    else:
        candidate = f"{base} · 续接"
    return candidate[:60]


def build_handoff_preview(room: "Room") -> dict[str, Any]:
    """Generate an instant, user-editable handoff summary for continuing in a new room."""
    with room.lock:
        title = room.title()
        goal = room.goal()
        board = list(room.meta.get("board") or [])
        open_todos = [item for item in board if item.get("kind") == "todo" and not item.get("done")]
        notes = [item for item in board if item.get("kind") == "note"]
        recent: list[dict[str, Any]] = []
        for msg in reversed(room.messages):
            if msg.get("recalled") or msg.get("quiet"):
                continue
            text = str(msg.get("text") or "").strip()
            if not text:
                continue
            recent.append(msg)
            if len(recent) >= MAX_HANDOFF_MSGS:
                break
        recent.reverse()

        sections: list[str] = [f"- 原会话：{title}（`{room.id}`）", f"- 工作目录：{room.workdir()}"]
        if goal:
            sections.append("### 会议目标\n" + goal)
        if notes:
            sections.append("### 重要公告\n" + "\n".join(f"- {item.get('text', '')}" for item in notes[:10]))
        if open_todos:
            sections.append("### 未完成待办\n" + "\n".join(f"- [ ] {item.get('text', '')}" for item in open_todos[:15]))
        if recent:
            lines = []
            for m in recent:
                body = " ".join(str(m.get("text") or "").split())
                if len(body) > MAX_SNIPPET_CHARS:
                    body = body[:MAX_SNIPPET_CHARS - 1] + "…"
                lines.append(f"- **{m.get('speaker')}**：{body}")
            sections.append("### 近期关键进展\n" + "\n".join(lines))
        summary = "\n\n".join(sections)[:MAX_SUMMARY_CHARS]
        enabled = set(registry.enabled_ids())
        participants = [a for a in room.ais if a in enabled]
        return {
            "parent_id": room.id,
            "parent_title": title,
            "suggested_title": _suggested_title(title),
            "summary": summary,
            "participants": participants,
            "open_todos": len(open_todos),
            "notes_count": len(notes),
            "message_count": len(room.messages),
            "context_alert": context_alert(room),
        }


def create_continuation(room: "Room", data: dict[str, Any] | None = None) -> "Room":
    """Create a brand-new independent child room inheriting config and editable handoff context."""
    from . import room as R

    data = data if isinstance(data, dict) else {}
    archive_parent = bool(data.get("archive_parent", False))
    copy_todos = bool(data.get("copy_todos", True))

    with room.lock:
        if room.closed:
            raise ValueError("原会话已关闭")
        if archive_parent and room.busy_for():
            raise ValueError("原会话仍在运行任务，请等待完成后再归档并续接")
        preview = build_handoff_preview(room)
        title = str(data.get("title") or "").strip() or preview["suggested_title"]
        if len(title) > 60 or not title.isprintable():
            raise ValueError("新会话名称须为 1 至 60 个字符，不能含换行或控制字符")
        summary = str(data.get("summary") if data.get("summary") is not None else preview["summary"]).strip()
        if not summary:
            summary = preview["summary"]
        if len(summary.encode("utf-8")) > MAX_ANN:
            raise ValueError("交接摘要长度不能超过 16 KB")

        enabled = registry.enabled_ids()
        raw_participants = data.get("participants")
        if raw_participants is None:
            participants = [a for a in room.ais if a in enabled] or registry.default_participants()
        else:
            if (not isinstance(raw_participants, list)
                    or any(not isinstance(a, str) or a not in enabled for a in raw_participants)
                    or len(raw_participants) != len(set(raw_participants))):
                raise ValueError("请选择已有且启用的联系人")
            participants = list(raw_participants)

        parent_perms = {a: access.permissions(room, a) for a in participants if a in room.ais}
        perms_arg = None
        if parent_perms:
            perms_arg = {
                a: parent_perms[a] if a in parent_perms
                else access.normalize_member_permissions(a, (registry.get(a) or {}).get("default_permissions") or {})
                for a in participants
            }

        parent_id = room.id
        parent_title = room.title()
        parent_wd = room.workdir()
        parent_project = room.meta.get("project", "")
        parent_standalone = bool(room.meta.get("standalone")) and not parent_project
        parent_mode = room.mode()
        parent_goal = room.goal()
        parent_models = copy.deepcopy(room.meta.get("models") or {})
        parent_tools = copy.deepcopy(room.meta.get("tools") or {})
        parent_policy = copy.deepcopy(room.meta.get("reply_policy")) if isinstance(room.meta.get("reply_policy"), dict) else None
        parent_board = copy.deepcopy(room.meta.get("board") or [])
        forked_at_msg_id = len(room.messages) - 1

    child = R.rooms.create(
        title,
        ann=parent_goal,
        wd=parent_wd,
        project=parent_project,
        participants=participants,
        permissions=perms_arg,
        standalone=parent_standalone,
        mode=parent_mode,
    )
    created_at = now_str()
    with child.lock:
        # Preserve model/effort & tool selections for retained members; NEVER copy native session IDs or desktop locks.
        for ai in participants:
            if isinstance(parent_models.get(ai), dict):
                child.meta.setdefault("models", {})[ai] = dict(parent_models[ai])
            if ai in parent_tools:
                child.meta.setdefault("tools", {})[ai] = copy.deepcopy(parent_tools[ai])
        if parent_policy:
            if parent_policy.get("mode") != "lead" or parent_policy.get("lead") in participants:
                backups = [b for b in (parent_policy.get("backups") or []) if b in participants and b != parent_policy.get("lead")]
                child.meta["reply_policy"] = {**parent_policy, "backups": backups}
        if copy_todos and parent_board:
            carried = [item for item in parent_board if item.get("kind") == "note" or (item.get("kind") == "todo" and not item.get("done"))]
            seq = 0
            new_board = []
            for item in carried[:100]:
                seq += 1
                new_board.append({
                    "id": seq,
                    "kind": item.get("kind", "todo"),
                    "text": str(item.get("text") or ""),
                    "done": False,
                    "by": item.get("by", "你"),
                    "time": item.get("time", created_at),
                })
            child.meta["board"] = new_board
            child.meta["board_seq"] = seq
        child.meta["lineage"] = {
            "parent_id": parent_id,
            "parent_title": parent_title,
            "forked_at_msg_id": forked_at_msg_id,
            "created_at": created_at,
        }
        child.save_meta()
        child.add_message(
            "系统",
            f"【续接交接摘要 · 承接自「{parent_title}」】\n\n{summary}",
            origin="handoff",
        )

    with room.lock:
        if not room.closed:
            children = room.meta.setdefault("children", [])
            children.append({
                "id": child.id,
                "title": child.title(),
                "created_at": created_at,
                "forked_at_msg_id": forked_at_msg_id,
            })
            room.save_meta()
            room.system_note(f"已续接创建新会话「{child.title()}」（{child.id}）")
    if archive_parent and not is_archived(room.meta.get("status")):
        R.set_archived(room.id, True)
    return child
