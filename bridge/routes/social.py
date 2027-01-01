"""HTTP routes for friends, directed invites, and external Agent onboarding/probe."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .. import contacts_social
from ..contacts_social import SocialError

if TYPE_CHECKING:
    from ..web import Handler


def _require_owner(self: "Handler") -> bool:
    if not self._from_browser() or not self._is_host_owner():
        self._json(403, {"error": "请在运行 AnY 的本机操作联系人与好友设置", "error_code": "ACCESS_REVOKED"})
        return False
    return True


def handle_get(self: "Handler", path: str, q: dict[str, list[str]]) -> bool:
    if not (path.startswith("/api/social/") or path == "/api/contacts/status"):
        return False
    if not _require_owner(self):
        return True
    try:
        if path == "/api/contacts/status":
            self._json(200, contacts_social.contact_status_list())
            return True
        if path == "/api/social/profile":
            self._json(200, contacts_social.get_profile())
            return True
        if path == "/api/social/friends":
            self._json(200, contacts_social.list_friends())
            return True
        if path == "/api/social/invites":
            self._json(200, contacts_social.list_directed_invites())
            return True
    except SocialError as err:
        self._json(err.status, err.payload())
        return True
    self._json(404, {"error": "未找到联系人接口", "error_code": "not_found"})
    return True


def handle_post(self: "Handler", path: str) -> bool:
    if not (path.startswith("/api/social/") or path in ("/api/contacts/onboard", "/api/contacts/probe", "/api/contacts/revoke")):
        return False

    # Only a local owner may initiate redemption with the session stored on this machine.
    if path == "/api/social/invites/redeem":
        data = self._read_json()
        if data is None:
            return True
        auth = (self.headers.get("Authorization") or "").strip()
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else str(data.get("cloud_token") or "").strip()
        try:
            code = str(data.get("code") or "")
            label = str(data.get("device_label") or "")
            ticket = str(data.get("ticket") or "")
            if not auth and not bearer and not ticket and self._from_browser() and self._is_host_owner():
                res = contacts_social.join_directed_invite(code, label)
            else:
                res = contacts_social.redeem_directed_invite(code, caller_cloud_token=bearer, ticket=ticket, device_label=label)
            self._json(200, res)
        except SocialError as err:
            self._json(err.status, err.payload())
        return True

    if not _require_owner(self):
        return True
    data = self._read_json()
    if data is None:
        return True

    try:
        if path == "/api/social/profile":
            self._json(200, contacts_social.set_profile(data))
            return True
        if path == "/api/social/lookup":
            self._json(200, contacts_social.lookup_user(str(data.get("query") or "")))
            return True
        if path in ("/api/social/blocks/add", "/api/social/blocks/remove"):
            self._json(200, contacts_social.friend_action("block" if path.endswith("/add") else "unblock", data))
            return True
        if path.startswith("/api/social/friends/"):
            act = path[len("/api/social/friends/"):]
            self._json(200, contacts_social.friend_action(act, data))
            return True
        if path == "/api/social/invites/create":
            self._json(200, contacts_social.create_directed_invite(
                str(data.get("room") or data.get("room_id") or ""),
                str(data.get("target") or data.get("to_account") or ""),
                target_label=str(data.get("label") or ""),
                permissions=data.get("permissions"),
                expires_days=int(data.get("expires_days") or 7),
            ))
            return True
        if path == "/api/social/invites/revoke":
            self._json(200, contacts_social.revoke_directed_invite(str(data.get("id") or data.get("invite_id") or "")))
            return True
        if path == "/api/contacts/onboard":
            self._json(200, contacts_social.onboard_external_agent(
                str(data.get("id") or data.get("label") or ""),
                room_id=str(data.get("room") or data.get("room_id") or ""),
                base_url=str(data.get("base") or ""),
            ))
            return True
        if path == "/api/contacts/probe":
            res = contacts_social.probe_external_agent(
                str(data.get("id") or ""),
                room_id=str(data.get("room") or data.get("room_id") or ""),
                timeout=float(data.get("timeout") or 8.0),
            )
            self._json(200 if res.get("verified") else 409, res)
            return True
        if path == "/api/contacts/revoke":
            self._json(200, contacts_social.revoke_external_agent(str(data.get("id") or "")))
            return True
    except SocialError as err:
        self._json(err.status, err.payload())
        return True

    self._json(404, {"error": "未找到联系人接口", "error_code": "not_found"})
    return True
