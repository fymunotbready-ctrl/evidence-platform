"""SCIM v2 user provisioning mapped onto workspace users (standard library).

Endpoints (per workspace, auth via a SCIM bearer token):
  GET    /scim/v2/ServiceProviderConfig
  GET    /scim/v2/Users
  GET    /scim/v2/Users/{id}
  POST   /scim/v2/Users
  PATCH  /scim/v2/Users/{id}
  DELETE /scim/v2/Users/{id}
  GET    /scim/v2/Groups
"""
import json
import os
import re
import secrets

from server import auth


def _token_path(data_root, workspace):
    return os.path.join(data_root, "tenants", workspace, "scim_token.json")


def get_token(data_root, workspace):
    p = _token_path(data_root, workspace)
    if not os.path.isfile(p):
        return None
    try:
        with open(p) as f:
            return json.load(f).get("token")
    except (ValueError, OSError):
        return None


def set_token(data_root, workspace):
    tok = secrets.token_urlsafe(32)
    p = _token_path(data_root, workspace)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump({"token": tok}, f)
    os.chmod(p, 0o600)
    return tok


def _user_to_scim(u):
    return {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "id": u["username"],
        "userName": u["username"],
        "name": {"formatted": u["name"]},
        "active": not u.get("disabled", False),
        "meta": {"resourceType": "User"},
    }


def _find_user(data_root, workspace, uid):
    for u in auth.list_users(data_root, workspace):
        if u["username"] == uid or u.get("id") == uid:
            return u
    return None


def handle(data_root, workspace, method, path, body, token):
    # returns (status, obj)
    if path == "/scim/v2/ServiceProviderConfig":
        return 200, {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
                     "patch": {"supported": True}, "bulk": {"supported": False},
                     "filter": {"supported": True}, "changePassword": {"supported": True},
                     "sort": {"supported": False}, "etag": {"supported": False},
                     "authenticationSchemes": [{"type": "oauthbearertoken",
                                                "name": "OAuth Bearer Token"}]}
    if path == "/scim/v2/Groups":
        return 200, {"schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
                     "totalResults": 0, "Resources": []}
    m = re.fullmatch(r"/scim/v2/Users/([^/]+)", path)
    if method == "GET" and path == "/scim/v2/Users":
        users = [_user_to_scim(u) for u in auth.list_users(data_root, workspace)]
        return 200, {"schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
                     "totalResults": len(users), "Resources": users}
    if method == "GET" and m:
        u = _find_user(data_root, workspace, m.group(1))
        if not u:
            return 404, {"detail": "not found"}
        return 200, _user_to_scim(u)
    if method == "POST" and path == "/scim/v2/Users":
        body = body or {}
        username = (body.get("userName") or "").strip().lower()
        name = (body.get("name", {}).get("formatted") or username)
        role = "viewer"
        # map groups/roles if provided
        emails = body.get("emails") or []
        try:
            created, pw = auth.create_user(data_root, workspace, username, role, name)
        except ValueError as e:
            return 409, {"detail": str(e)}
        return 201, _user_to_scim(created)
    if method == "PATCH" and m:
        uid = m.group(1)
        u = _find_user(data_root, workspace, uid)
        if not u:
            return 404, {"detail": "not found"}
        for op in (body or {}).get("Operations", []):
            if op.get("op", "").lower() == "replace":
                val = op.get("value", {})
                if isinstance(val, dict):
                    if "active" in val:
                        auth.set_disabled(data_root, workspace, u["username"], not val["active"])
                    if val.get("name", {}).get("formatted"):
                        # rename not supported in auth; skip
                        pass
        return 200, _user_to_scim(auth.get_user(data_root, workspace, u["username"]))
    if method == "DELETE" and m:
        uid = m.group(1)
        u = _find_user(data_root, workspace, uid)
        if not u:
            return 404, {"detail": "not found"}
        auth.set_disabled(data_root, workspace, u["username"], True)
        auth.delete_sessions_for(data_root, workspace, username=u["username"])
        return 204, None
    return 404, {"detail": "not found"}
