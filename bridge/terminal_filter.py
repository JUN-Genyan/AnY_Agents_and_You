"""Room picker query language, independent of Textual."""
from typing import Any

from .i18n import tr


def parse_room_filter_query(value: str) -> dict[str, Any]:
    """Parse TUI room filter string supporting keywords plus p:/@/a:/m:/s: tokens."""
    tokens: list[str] = []
    project = ""
    agent = ""
    mode = ""
    status = "all"
    for raw in str(value or "").split():
        low = raw.casefold()
        if low.startswith(("p:", "project:")):
            project = raw.split(":", 1)[1].strip().casefold()
        elif low.startswith("@") and len(raw) > 1:
            agent = raw[1:].strip().casefold()
        elif low.startswith(("a:", "agent:")):
            agent = raw.split(":", 1)[1].strip().casefold()
        elif low.startswith(("m:", "mode:")):
            val = raw.split(":", 1)[1].strip().casefold()
            if val in ("work", "干活"):
                mode = "work"
            elif val in ("discuss", "讨论"):
                mode = "discuss"
        elif low.startswith(("s:", "status:")):
            val = raw.split(":", 1)[1].strip().casefold()
            if val in ("running", "运行", "运行中"):
                status = "running"
            elif val in ("archived", "归档", "已归档"):
                status = "archived"
            elif val in ("all", "全部"):
                status = "all"
            elif val in ("active", "活跃"):
                status = "active"
        else:
            tokens.append(low)
    return {"words": tokens, "project": project, "agent": agent, "mode": mode, "status": status}


def filter_tui_rooms(rooms, projects_map, value: str):
    """Filter TUI room list using structured filter query."""
    parsed = parse_room_filter_query(value)
    out = []
    for item in rooms or ():
        archived = bool(item.get("archived"))
        if parsed["status"] == "active" and archived:
            continue
        if parsed["status"] == "archived" and not archived:
            continue
        if parsed["status"] == "running":
            running = [x for x in (item.get("running") or ()) if not str(x).startswith("compact:")]
            if archived or not running:
                continue
        if parsed["mode"] and str(item.get("mode") or "discuss").casefold() != parsed["mode"]:
            continue
        participants = [str(p).casefold() for p in (item.get("participants") or ())]
        if parsed["agent"] and parsed["agent"] not in participants:
            continue
        project_name = projects_map.get(item.get("project"), tr("独立会话", "Standalone"))
        if parsed["project"]:
            if parsed["project"] in ("standalone", "独立", "独立会话"):
                if item.get("project"):
                    continue
            elif parsed["project"] not in project_name.casefold() and parsed["project"] != str(item.get("project") or "").casefold():
                continue
        searchable = " ".join((
            str(item.get("title") or ""),
            project_name,
            str(item.get("workdir") or ""),
            str(item.get("id") or ""),
            " ".join(participants),
        )).casefold()
        if not all(word in searchable for word in parsed["words"]):
            continue
        out.append(item)
    return out
