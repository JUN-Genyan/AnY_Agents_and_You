"""HTTP projects handlers."""
import sys
import tempfile
from subprocess import SubprocessError
from typing import TYPE_CHECKING

from .. import projects
from .. import room as R

if TYPE_CHECKING:
    from ..web import Handler




def post_projects_practice(self: "Handler", path, data):
    if not self._is_host_owner():
        return self._json(403, {"error": "仅限在本机创建体验文件夹。"})
    try:
        folder = tempfile.mkdtemp(prefix="AnY-practice-")
    except OSError:
        return self._json(503, {"error": "无法创建体验文件夹，请检查临时目录权限。"})
    return self._json(200, {"workdir": folder})


def post_projects_choose_workdir(self: "Handler", path, data):
    from .. import web
    if not self._is_host_owner():
        return self._json(403, {"error": "只能在运行 AnY 的 Mac 上选择项目文件夹。"})
    if sys.platform != "darwin":
        return self._json(404, {"error": "此系统不提供网页文件夹选择器。"})
    try:
        workdir = projects.choose_macos_workdir()
    except (OSError, SubprocessError, UnicodeError) as error:
        web.logger.warning("macOS folder picker failed: %s", error)
        return self._json(503, {"error": "无法打开 macOS 文件夹选择器，请重试或手动填写路径。"})
    return self._json(200, {"workdir": workdir})


def post_projects_new(self: "Handler", path, data):
    if not self._is_host_owner():
        return self._json(403, {"error": "不能从其他设备指定这台电脑的文件夹；请在运行 AnY 的设备上管理项目。"})
    try:
        if path == "/api/projects/new":
            p = projects.create(data.get("name"), data.get("workdir"), data.get("workdirs"))
        else:
            pid = str(data.get("id") or "")
            with R.rooms.lock:
                rows = R.rooms.listing()
                if path == "/api/projects/update":
                    p = projects.update(pid, data.get("name"), data.get("workdirs"), rows)
                else:
                    p = next((p for p in projects.listing(rows) if p["id"] == pid), None)
            if p is None:
                return self._json(404, {"error": "项目不存在"})
            if path == "/api/projects/workspaces":
                return self._json(200, {"workspaces": projects.workspaces(p)})
        return self._json(200, {"ok": True, "project": p})
    except ValueError as e:
        return self._json(400, {"error": str(e)})
    except OSError:
        return self._json(500, {"error": "无法保存项目变更，请检查数据目录的写入权限和剩余空间"})


def post_projects_delete(self: "Handler", path, data):
    try:
        with R.rooms.lock:
            rows = R.rooms.listing()
            if path == "/api/projects/delete":
                pid = str(data.get("id") or "")
                project_rows = [row for row in rows if (row.get("project") or ("" if row.get("standalone") else projects.legacy_id(row["workdir"]))) == pid]
                if any(row.get("running") or row.get("queued") or ((loaded := R.rooms.loaded.get(row["id"])) is not None and loaded.busy_for())
                       for row in project_rows):
                    return self._json(409, {"ok": False, "error": "项目下有正在运行或排队的会话，请先停止后再删除"})
                trashed_rooms: list[str] = []
                for row in project_rows:
                    ok, msg = R.trash_meeting(row["id"])
                    if not ok:
                        return self._json(409, {"ok": False, "error": msg, "trashed_rooms": trashed_rooms})
                    trashed_rooms.append(row["id"])
                ok, msg = projects.delete(pid, rows)
                return self._json(200 if ok else 409, {"ok": ok, "error": msg, "trashed_rooms": trashed_rooms})
            else:
                pid = str(data.get("project") or "")
                if not any(p["id"] == pid for p in projects.listing(rows)):
                    return self._json(404, {"error": "目标项目不存在"})
                ok, msg = R.rooms.move_project(str(data.get("id") or ""), pid)
    except OSError:
        return self._json(500, {"error": "无法保存项目变更，请检查数据目录的写入权限和剩余空间"})
    return self._json(200 if ok else 409, {"ok": ok, "error": msg})
