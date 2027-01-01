"""HTTP rooms handlers."""
import io
import os
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, unquote

from .. import access, app_settings, common, debate, devices, execution, model_catalog, projects, registry
from .. import room as R
from .. import group_dispatch as group
from .. import group_semantic
from ..common import MAX_ANN, MAX_UPLOAD
from ..guard import USER, guard
from ..room_store import CreationConflict, creation_receipt

if TYPE_CHECKING:
    from ..web import Handler


def _room_post(self: "Handler", r, act, qs):
    device = getattr(self, "_device_id", "")
    can_dispatch = not device or r.device_can_dispatch(device)
    if not can_dispatch and act in {"mode", "turn/retry", "turn/approval", "wrapup", "compact", "undo",
                                    "debate/start", "debate/continue", "debate/resume", "debate/finish", "debate/proposal/dismiss"}:
        return self._json(403, {"error": "这台设备尚未获准在本会话派活，请在运行 AnY 的电脑上授权"})
    if device and act in {"execution", "tools", "handoff", "session/reset", "compact"}:
        return self._json(403, {"error": "请在运行 AnY 的电脑上管理执行环境"})
    if act in {"members", "participants", "participants/compare", "invite", "contact/revoke", "guest/discussion/revoke", "continue"} and not self._can_manage_collaboration():
        return self._json(403, {"error": "请使用有管理权限的个人设备管理本会话成员"})
    if act in ('send', 'dispatch/send', 'dispatch/approve', 'dispatch/takeover', 'turn/retry', 'compact', 'wrapup', 'debate/start', 'debate/continue', 'debate/resume'):
        from .. import updater
        if updater.status().get('state') in ('installing', 'restarting'):
            return self._json(409, {"error": "AnY 正在更新，请重新打开后再操作"})
    if act == "upload":
        name = (parse_qs(qs).get("name") or [""])[0]
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            try:
                body = self._read_chunked_body(MAX_UPLOAD)
            except ValueError as e:
                code = 413 if "too large" in str(e) else 400
                return self._json(code, {"error": "附件上传失败，请检查文件和连接后重试。"})
            if not body:
                return self._json(400, {"error": "empty"})
            try:
                full = r.save_upload(name, io.BytesIO(body).read, len(body))
            except Exception:
                return self._json(500, {"error": "附件上传失败，请检查文件和连接后重试。"})
            return self._json(200, R.make_attachment(full))
        n = self._length()
        if n <= 0:
            return self._json(400, {"error": "empty"})
        if n > MAX_UPLOAD:
            return self._json(413, {"error": "too large (max 25MB)"})
        try:
            full = r.save_upload(name, self.rfile.read, n)
        except Exception:
            return self._json(500, {"error": "附件上传失败，请检查文件和连接后重试。"})
        return self._json(200, R.make_attachment(full))
    data = self._read_json()
    if data is None:
        return
    if act == "remote/workspace":
        if not self._is_host_owner():
            return self._json(403, {"error": "请在运行 AnY 的电脑上开放工作目录"})
        if type(data.get("allow")) is not bool:
            return self._json(400, {"error": "请选择是否允许远程干活"})
        path = r.workdir()
        devices.set_remote_workspace(path, data["allow"])
        if not data["allow"]:
            for room in R.rooms.all():
                if os.path.normcase(os.path.realpath(room.workdir())) == os.path.normcase(os.path.realpath(path)):
                    room.revoke_workspace_dispatch()
        return self._json(200, {"ok": True, "remote_workspace": data["allow"]})
    if device and (act == "undo" or (act == "turn/retry" and data.get("action") == "undo")
                   or (act == "turn/approval" and data.get("decision") == "allow")):
        if not devices.dispatch_work_allowed((device,), r.workdir()):
            return self._json(403, {"error": "请在执行电脑开放此工作目录的远程干活权限"})
    if act == "open":   # 页面打开了这场会议：记成"最近打开的"（外部程序不指定会议时发到这里）
        R.set_last(r.id)
        return self._json(200, {"ok": True})
    if act == "dispatch/check":
        from .. import task_checks
        if not self._is_host_owner():
            return self._json(403, {"error": "请在运行 AnY 的电脑上核对本地文件"})
        try:
            return self._json(200, task_checks.check(r, data))
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
    if act == "dispatch/branch":
        from .. import task_branches
        if not self._can_manage_collaboration() or not can_dispatch:
            return self._json(403, {"error": "需要会话管理和派活权限"})
        try:
            if data.get("op") == "list":
                with r.lock:
                    return self._json(200, task_branches.view(r))
            return self._json(200, task_branches.change(r, data))
        except ValueError as exc:
            return self._json(409, {"error": str(exc)})
    if act == "dispatch/handoff":
        from .. import task_handoff
        if not self._can_manage_collaboration() or not can_dispatch:
            return self._json(403, {"error": "需要会话管理和派活权限"})
        with r.lock:
            try:
                return self._json(200, task_handoff.project(r, data.get("source"), data.get("target")))
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
    if act in ("dispatch/preview", "dispatch/settings", "dispatch/approve", "dispatch/takeover", "dispatch/semantic"):
        if not can_dispatch and act != "dispatch/preview":
            return self._json(403, {"error": "当前设备无派活权限"})
        with r.lock:
            try:
                if act == "dispatch/semantic":
                    if not self._can_manage_collaboration():
                        return self._json(403, {"error": "需要管理权限"})
                    if "mode" in data:
                        try:
                            group_semantic.configure(r, data)
                        except OSError:
                            return self._json(500, {"error": "无法保存话题分工，请检查数据目录"})
                    return self._json(200, group_semantic.view(r))
                if act == "dispatch/settings":
                    if device and not self._can_manage_collaboration():
                        return self._json(403, {"error": "需要管理权限"})
                    return self._json(200, group.configure(r, data))
                if act == "dispatch/approve":
                    group.approve(r, data, device)
                    return self._json(200, {"ok": True})
                if act == "dispatch/takeover":
                    group.takeover(r, data, device)
                    return self._json(200, {"ok": True})
                reply = r.make_reply(data.get("reply_to")) if data.get("reply_to") is not None else None
                plan = group.plan(r, str(data.get("text", "")), reply, data.get("targets"), data.get("relay_targets"))
                if not can_dispatch or r.state.get("debate_active"):
                    plan.update(targets=[], relay=[], chosen_count=0)
                elif (data.get("suggest") is True and r.meta.get("semantic_routing", {}).get("mode") == "suggest"
                      and data.get("targets") is None and data.get("reply_to") is None
                      and not data.get("attachments") and data.get("relay_targets") is None):
                    plan["suggestion"] = group_semantic.evaluate(r, plan, str(data.get("text", "")).strip(), device)
                return self._json(200, plan)
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
    if act in ("send", "dispatch/send"):
        status, response = r.send_once(data, device)
        if status == 200:
            R.set_last(r.id)
        return self._json(status, response)
    if act == "recall":
        return self._recall(r, data.get("id"), "你")
    if act in ("rename", "session/reset"):
        try:
            if act == "rename":
                ok, msg = r.rename(data.get("title"))
            else:
                ok, msg = r.reset_session(str(data.get("ai") or ""))
        except OSError:
            return self._json(500, {"error": "无法保存会话，请检查数据目录权限或文件是否被占用后重试"})
        return self._json(200 if ok else 409, {"ok": ok, "error": msg, "title": r.title()})
    if act == "debate/proposal/dismiss":
        try:
            debate.dismiss_proposal(r, data.get("message_id"))
        except ValueError as error:
            return self._json(409, {"ok": False, "error": str(error)})
        except OSError:
            return self._json(500, {"ok": False, "error": "无法保存论道提案状态"})
        return self._json(200, {"ok": True})
    if act in ("debate/start", "debate/finish", "debate/continue", "debate/resume"):
        try:
            if act == "debate/start":
                state = debate.start(r, data, device)
            elif act == "debate/continue":
                state = debate.continue_debate(r, data, device)
            elif act == "debate/resume":
                state = debate.resume(r, data, device)
            else:
                state = debate.finish(r)
        except ValueError as error:
            return self._json(409, {"ok": False, "error": str(error)})
        except OSError:
            return self._json(500, {"ok": False, "error": "无法保存论道状态"})
        return self._json(200, {"ok": True, "debate": state})
    if act == "announcement":
        text = str(data.get("text", ""))
        if len(text.encode("utf-8")) > MAX_ANN:
            return self._json(413, {"error": "too large (max 16KB)"})
        r.write_announcement(text)
        return self._json(200, {"ok": True})
    if act == "board":
        try:
            ids = [int(data.get("id"))] if data.get("id") is not None else []
        except (TypeError, ValueError):
            return self._json(400, {"error": "bad id"})
        res = r.board_op("你", str(data.get("op", "")), str(data.get("kind", "")), str(data.get("text", "")), ids)
        if not res:
            return self._json(400, {"error": "没改成"})
        r.board_note("你", [res])
        return self._json(200, {"ok": True})
    if act == "mode":
        ok, msg = r.set_mode(str(data.get("mode", "")))
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act in ("turn/retry", "turn/retry/preview"):
        message_id = data.get("id")
        if type(message_id) is not int:
            return self._json(400, {"ok": False, "error": "bad id"})
        if act.endswith("/preview"):
            ok, msg, plan = r.retry_preview(message_id)
            return self._json(200 if ok else 409, {"ok": ok, "error": msg, "plan": plan})
        ok, msg = r.retry_turn(message_id, data.get("action"), device)
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act == "turn/approval":
        approval_id, decision = data.get("id"), data.get("decision")
        if not isinstance(approval_id, str) or decision not in ("allow", "deny"):
            return self._json(400, {"ok": False, "error": "bad approval"})
        ok, msg = r.resolve_turn_approval(approval_id, decision)
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act in ("step/info", "step/diff"):
        seq, path = data.get("step"), data.get("path")
        if type(seq) is not int:
            return self._json(400, {"ok": False, "error": "bad step"})
        if act == "step/info":
            step = r.step_info(seq)
            return self._json(200 if step else 404, {"ok": bool(step), "step": step})
        if not isinstance(path, str):
            return self._json(400, {"ok": False, "error": "bad step or path"})
        ok, diff, reason = r.step_diff(seq, path)
        return self._json(200 if ok else 404, {"ok": ok, "diff": diff, "reason": reason})
    if act in ("undo", "undo/preview"):
        try:
            seq = int(data.get("step"))
        except (TypeError, ValueError):
            return self._json(400, {"ok": False, "error": "bad step"})
        if act == "undo/preview":
            ok, msg, plan = r.undo_preview(seq)
            return self._json(200 if ok else 409, {"ok": ok, "error": msg, "plan": plan})
        ok, msg = r.undo_step(seq)
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act == "models":
        ok, msg, changed = r.set_models(str(data.get("ai", "")), str(data.get("model") or ""), str(data.get("effort") or ""))
        return self._json(200 if ok else 409, {"ok": ok, "error": msg, "model_changed": changed, "model": r.model_info(str(data.get("ai", ""))) if ok else None})
    if act == "models/refresh":
        ai = str(data.get("ai") or "")
        try:
            model_catalog.refresh(r, ai)
            return self._json(200, {"ok": True, "model": r.model_info(ai)})
        except ValueError as error:
            return self._json(409, {"error": str(error)})
    if act == "execution":
        pid = str(data.get("ai") or "")
        try:
            expected = data.get("version")
            if not isinstance(expected, int) or isinstance(expected, bool):
                raise ValueError("请提供当前执行端版本")
            result = execution.cancel(r, pid, expected) if data.get("op") == "cancel" else execution.prepare(r, pid, str(data.get("endpoint") or ""), expected)
            return self._json(200, dict(result, ok=True))
        except (ValueError, OSError) as error:
            return self._json(409, {"error": str(error)})
    if act == "tools":
        ok, msg = r.set_tools(str(data.get("ai", "")), data.get("tools"))
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act == "handoff":
        ok, msg = r.set_handoff(str(data.get("ai", "")), bool(data.get("on")))
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act == "wrapup":
        ok, msg = r.request_wrapup(device)
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act == "stop":
        who = str(data.get("ai") or "")
        if who and who not in r.ais:
            return self._json(400, {"error": "ai 只能是这场会议里的：" + "、".join(r.ais) + "；不填 = 全停"})
        try:
            msg = r.stop_ais([who] if who else None, expected=data.get("turns"))
        except ValueError as error:
            return self._json(409, {"error": str(error)})
        return self._json(200, {"ok": True, "msg": msg})
    if act == "participants":
        ok, msg = r.set_participants(data.get("participants"))
        return self._json(200 if ok else 409, {"ok": ok, "error": msg, "participants": list(r.ais)})
    if act == "participants/compare":
        expected, chosen = data.get("expected"), data.get("participants")
        if not all(isinstance(ids, list) and all(isinstance(pid, str) for pid in ids)
                   for ids in (expected, chosen)):
            return self._json(400, {"error": "成员必须是联系人 ID 列表"})
        try:
            with r.lock:
                current = set(r.ais)
                if current != set(expected):
                    ok, msg = False, "成员已在其他客户端修改，请重新打开成员窗口"
                elif set(chosen) == current:
                    ok, msg = True, ""
                elif current - set(registry.enabled_ids()):
                    ok, msg = False, "会话包含外部或停用的成员，请在浏览器管理"
                else:
                    permissions = {pid: access.permissions(r, pid) if pid in current else
                                   (registry.get(pid) or {}).get("default_permissions") or {}
                                   for pid in chosen}
                    ok, msg = r.set_participants(chosen, permissions)
        except OSError:
            return self._json(500, {"error": "无法保存会话，请检查数据目录权限后重试"})
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act == "members":
        try:
            shared = data.get("guest_discussion")
            dispatch_devices = data.get("dispatch_devices")
            if dispatch_devices is not None:
                if not self._is_host_owner():
                    return self._json(403, {"error": "请在运行 AnY 的电脑上管理设备派活权限"})
                paired = {row["id"] for row in devices.listing()}
                if not isinstance(dispatch_devices, list) or any(not isinstance(pid, str) or pid not in paired for pid in dispatch_devices):
                    return self._json(400, {"error": "请选择有效的配对设备"})
                dispatch_devices = list(dict.fromkeys(dispatch_devices))
            with r.lock:
                if not self._check_external_work_grants(data, r):
                    return self._json(403, {"approval_required": self._can_manage_collaboration() and self._secure_device_channel(),
                                            "error": "给外部 Agent 增加干活权限需要在主机确认，或通过 HTTPS 提供审批密钥"})
                ok, msg = r.set_members(data.get("participants"), data.get("permissions"), shared, dispatch_devices)
        except OSError:
            return self._json(500, {"error": "无法保存会话，请检查数据目录权限或文件是否被占用后重试"})
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})
    if act == "contact/policies":
        if not self._is_host_owner():
            return self._json(403, {"error": "请在运行 AnY 的电脑上管理联系人授权"})
        try:
            r.set_contact_policy(str(data.get("contact") or ""), data.get("policy"))
        except ValueError as error:
            return self._json(409, {"error": str(error)})
        except OSError:
            return self._json(500, {"error": "无法保存联系人授权"})
        return self._json(200, {"ok": True})
    if act == "contact/revoke":
        try:
            pid = str(data.get("contact") or "")
            revoked = r.remove_external_human(pid) if access.human(pid) else r.revoke_agent(pid)
        except OSError:
            return self._json(500, {"error": "撤权操作遇到本机文件或进程错误，请查看状态"})
        return self._json(200 if revoked else 404, {"ok": revoked, "error": "" if revoked else "找不到本会话的联系人"})
    if act == "guest/discussion/revoke":
        try:
            revoked = r.revoke_guest_discussion(str(data.get("id") or ""))
        except OSError:
            return self._json(500, {"error": "无法保存本会话的撤权设置"})
        return self._json(200 if revoked else 404, {"ok": revoked, "error": "" if revoked else "找不到该 Agent"})
    if act == "guest/work/decision":
        if not self._can_manage_collaboration():
            return self._json(403, {"error": "该设备没有审批权限"})
        allow = data.get("allow")
        reference = data.get("reference", "")
        if type(allow) is not bool or not isinstance(reference, str) or len(reference.encode()) > 7000:
            return self._json(400, {"error": "请选择是否批准，提供的资料不能超过 7 KB"})
        if allow and not self._can_expand_trust(data):
            return self._json(403, {"approval_required": self._secure_device_channel(),
                                    "error": "请在执行电脑确认，或通过 HTTPS 提供审批密钥"})
        try:
            r.decide_guest_work(str(data.get("id") or ""), allow, device, reference)
        except ValueError as error:
            return self._json(409, {"error": str(error)})
        return self._json(200, {"ok": True})
    if act == "contact/share":
        if not self._is_host_owner():
            return self._json(403, {"error": "请在运行 AnY 的电脑上确认外发"})
        try:
            message = r.share_result(data.get("id"), data.get("recipients"), data.get("attachments", []),
                                     data.get("share_text", True) is True)
        except ValueError as error:
            return self._json(400, {"error": str(error)})
        except OSError:
            return self._json(500, {"error": "无法复制并发布所选附件"})
        return self._json(200, {"ok": True, "id": message["id"]})
    if act == "invite":
        pid = str(data.get("contact") or "")
        value = data.get("permissions")
        if not isinstance(value, dict):
            return self._json(400, {"error": "请选择此联系人的会话权限"})
        if "joined" in data and not isinstance(data["joined"], bool):
            return self._json(400, {"error": "加入状态必须是布尔值"})
        if not registry.get(pid):
            return self._json(409, {"error": "联系人不存在"})
        try:
            with r.lock:
                member_ids: list[str] = list(dict.fromkeys([str(a) for a in r.meta.get("participants", [])] + [pid]))
                if data.get("joined") is False:
                    member_ids = [a for a in member_ids if a != pid]
                perms: dict[str, Any] = {a: access.permissions(r, a) for a in member_ids}
                if pid in member_ids:
                    perms[pid] = value
                if not self._check_external_work_grants({**data, "permissions": perms}, r):
                    return self._json(403, {"approval_required": self._can_manage_collaboration() and self._secure_device_channel(),
                                            "error": "给外部 Agent 增加干活权限需要在主机确认，或通过 HTTPS 提供审批密钥"})
                ok, msg = r.set_members(member_ids, perms)
        except OSError:
            return self._json(500, {"error": "无法保存会话，请检查数据目录权限或文件是否被占用后重试"})
        return self._json(200 if ok else 409, {"ok": ok, "error": msg})

    if act == "continue/preview":
        from .. import room_continuation
        return self._json(200, room_continuation.build_handoff_preview(r))
    if act == "continue":
        from .. import room_continuation
        try:
            child = room_continuation.create_continuation(r, data)
        except ValueError as error:
            return self._json(409, {"ok": False, "error": str(error)})
        except OSError:
            return self._json(500, {"ok": False, "error": "无法创建续接会话，请检查数据目录权限"})
        return self._json(200, {"ok": True, "id": child.id, "title": child.title(), "lineage": child.meta.get("lineage")})
    if act == "compact":
        who = str(data.get("ai") or "")
        if who and who not in r.ais:
            return self._json(400, {"error": "ai 只能是这场会议里的：" + "、".join(r.ais) + "；不填 = 全压"})
        todo = r.request_compact([who] if who else None)
        if not todo:
            return self._json(409, {"error": "%s已经在压缩了" % (who or "两个都")})
        return self._json(200, {"ok": True, "ais": todo})
    return self._send(404, b"not found", "text/plain")


def _recall(self: "Handler", room, mid, speaker, external=False):
    try:
        code, result = room.recall_message(mid, speaker)
    except OSError:
        return self._json(500, {"error": "无法保存撤回，请检查数据目录的写入权限"})
    if external and code == 200:
        result = dict(result)
        for key in ("draft", "restored"):
            if isinstance(result.get(key), dict):
                result[key] = {"text": result[key].get("text", "")}
    return self._json(code, result)



def get_room(self: "Handler", path, q):
    from .. import web
    m = web.ROOM_PATH.match(path)
    if m:
        r = R.rooms.get(unquote(m.group(1)))
        if r is None:
            return self._json(404, {"error": "没有这场会议（可能删了）", "gone": True})
        act = m.group(2)
        device = getattr(self, "_device_id", "")
        if act == "messages":
            result = r.messages_since(web._int(q, "since"), include_live=q.get("live") == ["1"])
            if device:
                for item in result.get("live", {}).values():
                    item.pop("observed", None)
            return self._json(200, result)
        if act == "state":
            for ai in list(r.ais):
                model_catalog.schedule_refresh(r, ai)
            state = r.api_state()
            if device:
                state.pop("observations", None)
                for item in state.get("live", {}).values():
                    item.pop("observed", None)
            return self._json(200, dict(state, can_dispatch=not device or r.device_can_dispatch(device)))
        if act == "models/catalog":
            ai = (q.get("ai") or [""])[0]
            if ai not in r.ais:
                return self._json(400, {"error": "请选择当前会话的 Agent"})
            model_catalog.schedule_refresh(r, ai)
            return self._json(200, r.model_info(ai))
        if act == "tools":
            ai = (q.get("ai") or [""])[0]
            if ai not in r.ais:
                return self._json(400, {"error": "ai 只能是这场会议里的：" + "、".join(r.ais)})
            return self._json(200, r.tools_info(ai))
    return self._send(404, b"not found", "text/plain")


def lifecycle(self: "Handler", path, data):
    if path == "/api/rooms/archive":
        ok, msg = R.set_archived(str(data.get("id", "")), bool(data.get("on")))
    elif path == "/api/rooms/delete":
        ok, msg = R.trash_meeting(str(data.get("id", "")))
    elif path == "/api/trash/restore":
        ok, msg, _new = R.restore_meeting(str(data.get("id", "")))
    elif path == "/api/trash/purge":
        cleanup: list[dict[str, str]] = []
        if "id" in data:
            ok, msg = R.purge_meeting(str(data.get("id") or ""), cleanup)
        else:
            ok, msg = R.purge_all(cleanup)
        return self._json(200 if ok else 409, {"ok": ok, "error": msg, "cleanup": cleanup})
    elif path == "/api/claims/release":
        it = guard.force_release(str(data.get("key", "")))
        if it is None:
            return self._json(409, {"ok": False, "error": "已经放开了"})
        r = R.rooms.loaded.get(it["room"])
        if r is not None:
            r.add_message("系统", "你放开了 %s 占着的 %s" % (it["ai"], it["shown"]))
        return self._json(200, {"ok": True})
    elif path == "/api/claims/mine":   # 用户自己占：我在手动改这些，AI 别动
        paths = [os.path.normpath(os.path.expanduser(str(p).strip().strip('"'))) for p in data.get("paths") or [] if str(p).strip()]
        if not paths or not all(os.path.isabs(p) for p in paths):
            return self._json(400, {"error": "填完整路径"})
        res = guard.claim(("", USER), paths, data.get("minutes"), str(data.get("reason") or "用户自己在改"), "")
        return self._json(200, {"ok": True, "claimed": [p for p, ok_, _ in res if ok_],
                                "blocked": [{"path": p, "by": hit["ai"]} for p, ok_, hit in res if not ok_]})
    else:
        return self._send(404, b"not found", "text/plain")
    return self._json(200 if ok else 409, {"ok": ok, "error": msg})


def get_rooms(self: "Handler", path, q):
    with R.rooms.lock:
        rows = R.rooms.listing()
        for row in rows:
            if not row.get("project") and not row.get("standalone"):
                row["project"] = projects.legacy_id(row["workdir"])
        groups = projects.listing(rows)
    return self._json(200, {"rooms": rows, "projects": groups, "last": R.last_room(), "default_workdir": common.PROJECT})


def get_trash(self: "Handler", path, q):
    rows = R.list_trash()
    for row in rows:
        if not row.get("project") and not row.get("standalone"):
            row["project"] = projects.legacy_id(row["workdir"])
    return self._json(200, {"trash": rows})


def get_claims(self: "Handler", path, q):
    return self._json(200, {"claims": guard.listing()})


def get_import_providers(self: "Handler", path, q):
    if not self._is_host_owner():
        return self._json(403, {"error": "请在运行 AnY 的电脑上导入本机 Harness 会话"})
    from .. import session_import
    return self._json(200, {"providers": session_import.list_providers()})


def post_import_list(self: "Handler", path, data):
    if not self._is_host_owner():
        return self._json(403, {"error": "请在运行 AnY 的电脑上导入本机 Harness 会话"})
    from .. import session_import
    try:
        result = session_import.list_sessions(
            str(data.get("agent") or ""),
            workdir=str(data.get("workdir") or ""),
            limit=int(data.get("limit") or 40),
            probe_locks=bool(data.get("probe_locks", False)),
        )
    except ValueError as error:
        return self._json(400, {"error": str(error)})
    except Exception as error:
        return self._json(500, {"error": "读取会话列表失败：" + str(error)})
    return self._json(200, result)


def post_import_preview(self: "Handler", path, data):
    if not self._is_host_owner():
        return self._json(403, {"error": "请在运行 AnY 的电脑上导入本机 Harness 会话"})
    from .. import session_import
    try:
        result = session_import.read_session(
            str(data.get("agent") or ""),
            str(data.get("session_id") or ""),
            probe_locks=True,
        )
    except ValueError as error:
        return self._json(400, {"error": str(error)})
    except Exception as error:
        return self._json(500, {"error": "预览会话失败：" + str(error)})
    return self._json(200, result)


def post_import_session(self: "Handler", path, data):
    if not self._is_host_owner():
        return self._json(403, {"error": "请在运行 AnY 的电脑上导入本机 Harness 会话"})
    from .. import session_import
    try:
        room = session_import.import_native_session(data)
    except ValueError as error:
        return self._json(409, {"ok": False, "error": str(error)})
    except OSError:
        return self._json(500, {"ok": False, "error": "无法创建导入会话，请检查数据目录权限"})
    except Exception as error:
        return self._json(500, {"ok": False, "error": "导入失败：" + str(error)})
    return self._json(200, {
        "ok": True,
        "id": room.id,
        "title": room.title(),
        "workdir": room.workdir(),
        "imported_from": room.meta.get("imported_from"),
        "message_count": len(room.messages),
    })


def get_state(self: "Handler", path, q):
    from .. import web
    rid = R.last_room()
    r = R.rooms.get(rid) if rid else None
    if r is None:
        return self._json(200, {"meeting": None, "messages": [], "next": 0, "running": [], "queued": 0, "reload": True})
    if path == "/api/state":
        return self._json(200, dict(r.api_state(), reload=True))
    return self._json(200, dict(r.messages_since(web._int(q, "since")), reload=True))


def _creation_actor(self: "Handler"):
    device = getattr(self, "_device_id", "")
    return "device:" + device if device else "owner"


def _creation_error(self: "Handler", status, zh, en, **details):
    return self._json(status, {"error": zh, "error_en": en, **details})


def _creation_validation_en(message, status):
    if message.startswith("工作文件夹不存在："):
        return "Working folder does not exist: " + message.split("：", 1)[1]
    return {
        "缺少创建编号": "The creation request ID is missing.",
        "无效的创建编号": "The creation request ID is invalid.",
        "工作目录不在项目中，或已不可用": "This working folder is unavailable or no longer belongs to the project.",
        "项目不存在": "This project no longer exists.",
        "项目工作目录已更新，请重新选择": "The project's working folders changed. Select one again.",
        "权限必须是对象": "Check the member permissions and try again.",
        "请勿重复选择同一成员": "Select each member only once.",
        "请选择仅讨论或干活模式": "Choose Discuss or Work mode.",
        "该创建编号已用于其他配置，请先核对已创建的会话": "This request ID was used with different settings. Check the original result.",
        "原会话已移除，请核对会话列表和回收站": "The original session was removed. Check the session list and Trash.",
        "无法读取原会话，请先核对会话列表": "The original session could not be read. Check the session list.",
    }.get(message, "Creation could not be confirmed. Check the session list." if status == 409
          else "Check the session settings and member permissions, then try again.")


def post_creation_status(self: "Handler", path, data):
    try:
        receipt = creation_receipt(_creation_actor(self), data)
        if not receipt:
            raise ValueError("缺少创建编号")
        if not R.rooms.lock.acquire(blocking=False):
            return self._json(200, {"state": "checking"})
        try:
            rid = R.rooms.creation_result(receipt, lookup=True)
        finally:
            R.rooms.lock.release()
    except CreationConflict as error:
        return _creation_error(self, 409, str(error), _creation_validation_en(str(error), 409))
    except ValueError as error:
        return _creation_error(self, 400, str(error), _creation_validation_en(str(error), 400))
    return self._json(200, {"state": "created", "id": rid} if rid else {"state": "unknown"})


def post_rooms_new(self: "Handler", path, data):
    if not self._check_external_work_grants(data):
        return _creation_error(self, 403, "给外部 Agent 增加干活权限需要在主机确认，或通过 HTTPS 提供审批密钥",
                               "Approve Work access for external agents on the computer running AnY, or use an approval key over HTTPS.",
                               approval_required=self._can_manage_collaboration() and self._secure_device_channel())
    if data.get("workdir") and (not self._is_local_owner() or getattr(self, "_device_id", "")):
        return _creation_error(self, 403, "不能从其他设备指定这台电脑的文件夹。",
                               "Choose the working folder on the computer running AnY.")
    mode = data.get("mode")
    if mode == "work" and not self._is_host_owner():
        return _creation_error(self, 403, "请在主机确认会话的干活权限",
                               "Approve Work mode on the computer running AnY.")
    ann = str(data.get("announcement", ""))
    if len(ann.encode("utf-8")) > MAX_ANN:
        return self._json(413, {"error": "too large (max 16KB)"})
    pid = str(data.get("project") or "")
    workspace = data.get("workspace")
    if workspace is not None and (not isinstance(workspace, str) or not pid):
        return _creation_error(self, 400, "请选择项目里的工作目录", "Choose a working folder in the project.")
    if workspace and not self._is_host_owner() and (
            not self._can_manage_collaboration() or not devices.remote_workspace_allowed(workspace)):
        return _creation_error(self, 403, "请先在执行电脑开放此工作目录",
                               "Allow access to this working folder on the computer running AnY.")
    member_ids = data.get("participants")
    if member_ids is not None and (not isinstance(member_ids, list) or any(not isinstance(a, str) or a not in registry.enabled_ids() for a in member_ids)):
        return _creation_error(self, 400, "请选择已有且启用的联系人", "Choose existing, enabled contacts.")
    try:
        receipt = creation_receipt(_creation_actor(self), data)
        if prior := R.rooms.creation_result(receipt):
            return self._json(200, {"ok": True, "id": prior})
        if "permissions" in data and not isinstance(data["permissions"], dict):
            raise ValueError("权限必须是对象")
        if isinstance(member_ids, list) and len(member_ids) != len(set(member_ids)):
            raise ValueError("请勿重复选择同一成员")
        project = None
        if workspace:
            project = projects.find(pid)
            # Only worktrees not already configured need git discovery.
            if project is None or (workspace not in project["workdirs"]
                                   and workspace not in {w["path"] for w in projects.workspaces(project)}):
                raise ValueError("工作目录不在项目中，或已不可用")
        with R.rooms.lock:
            current = projects.find(pid) if pid else None
            if pid and current is None:
                raise ValueError("项目不存在")
            if workspace and current != project:
                raise ValueError("项目工作目录已更新，请重新选择")
            wd = workspace or (current["workdir"] if current else str(data.get("workdir") or "").strip().strip('"')) or app_settings.get("default_workdir") or common.default_workspace_dir()
            wd = os.path.normpath(os.path.expandvars(os.path.expanduser(wd)))
            if not os.path.isabs(wd) or not os.path.isdir(wd):
                raise ValueError("工作文件夹不存在：" + wd)
            title = str(data.get("title", "")).strip()
            if not title and data.get("ui_lang") == "en":
                title = "Untitled session"
            r = R.rooms.create(title, ann, wd, pid, member_ids, data.get("permissions"),
                               standalone=not pid, mode=mode, receipt=receipt)
    except CreationConflict as error:
        return _creation_error(self, 409, str(error), _creation_validation_en(str(error), 409))
    except ValueError as error:
        return _creation_error(self, 400, str(error), _creation_validation_en(str(error), 400))
    return self._json(200, {"ok": True, "id": r.id})
