"""Google OAuth for the M3 Drive connector: token exchange and storage.

The refresh token for one workspace lives in
``<EP_DATA>/tenants/<t>/connectors/google.json`` with mode 0600, like
``sessions.json`` and ``users.json``. No token is ever logged, echoed by an API
response or put into an audit detail; status() masks the account instead.

The endpoints come from the environment so the tests can point them at a local
fake and the suite stays offline:

    EP_GOOGLE_CLIENT_ID, EP_GOOGLE_CLIENT_SECRET
    EP_DRIVE_TOKEN_URL    default https://oauth2.googleapis.com/token
    EP_DRIVE_REVOKE_URL   default https://oauth2.googleapis.com/revoke
    EP_DRIVE_TIMEOUT      request timeout in seconds, default 30

When the client id or secret is absent configured() is false, the connector is
listed as not configured and the routes answer 501, so the app keeps working
without Drive.
"""
import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from server.drive import DriveError


def client_id():
    return os.environ.get("EP_GOOGLE_CLIENT_ID") or ""


def client_secret():
    return os.environ.get("EP_GOOGLE_CLIENT_SECRET") or ""


def configured():
    return bool(client_id() and client_secret())


def token_url():
    return os.environ.get("EP_DRIVE_TOKEN_URL") or "https://oauth2.googleapis.com/token"


def revoke_url():
    return os.environ.get("EP_DRIVE_REVOKE_URL") or "https://oauth2.googleapis.com/revoke"


def auth_url(redirect):
    """The consent URL the console's Connect button opens.

    It carries only the public client id and the redirect; the code that comes
    back is exchanged on the server, never in the browser.
    """
    params = urllib.parse.urlencode({
        "client_id": client_id(),
        "redirect_uri": redirect,
        "response_type": "code",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "scope": "https://www.googleapis.com/auth/drive.file",
    })
    return "https://accounts.google.com/o/oauth2/v2/auth?" + params


def token_path(data_root, workspace):
    return os.path.join(data_root, "tenants", workspace, "connectors", "google.json")


def mask_account(account):
    """An address for display: a***@b.com, never the full address."""
    text = str(account or "").strip()
    local, _, domain = text.partition("@")
    if not local or not domain:
        return None
    return local[0] + "***@" + domain


def _timeout():
    try:
        return float(os.environ.get("EP_DRIVE_TIMEOUT", "30"))
    except ValueError:
        return 30.0


def _account_from(id_token):
    # The id_token is only read to show which account was connected; it is not
    # verified here and a caller still needs a working token for any Drive call.
    parts = str(id_token or "").split(".")
    if len(parts) < 2:
        return None
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(payload.encode()))
    except (ValueError, TypeError):
        return None
    email = data.get("email") if isinstance(data, dict) else None
    return email if isinstance(email, str) and email else None


def _post(url, data):
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        # The response body may name the code or account; it stays out of str().
        if e.code in (400, 401, 403):
            raise DriveError("Google Drive rejected the authorization; reconnect it") from None
        if e.code >= 500:
            raise DriveError("Google Drive is unavailable right now") from None
        raise DriveError("Google Drive returned HTTP %d" % e.code) from None
    except (urllib.error.URLError, OSError):
        raise DriveError("Google Drive could not be reached") from None


def exchange(code, redirect):
    """Trade an OAuth code for a refresh token record, ready for save()."""
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id(),
        "client_secret": client_secret(),
        "redirect_uri": redirect,
    }).encode()
    raw = _post(token_url(), body)
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise DriveError("Google Drive returned an unreadable response") from None
    if not isinstance(data, dict):
        raise DriveError("Google Drive returned an unreadable response")
    refresh = data.get("refresh_token")
    if not isinstance(refresh, str) or not refresh:
        raise DriveError("Google Drive did not return a refresh token; "
                          "reconnect and approve Drive file access")
    try:
        expires = int(data.get("expires_in") or 3600)
    except (TypeError, ValueError):
        expires = 3600
    now = int(time.time())
    return {"refresh_token": refresh,
            "access_token": str(data.get("access_token") or ""),
            "expires_at": now + max(0, expires),
            "account": _account_from(data.get("id_token")),
            "scopes": [s for s in str(data.get("scope") or "").split() if s],
            "connected_at": now}


def save(data_root, workspace, token):
    path = token_path(data_root, workspace)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(token, f, sort_keys=True)
    os.chmod(path, 0o600)


def load(data_root, workspace):
    """The stored record, or None; a token is never returned to an API client."""
    try:
        with open(token_path(data_root, workspace)) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("refresh_token"):
        return None
    return data


def _expired(expires_at):
    try:
        return int(expires_at or 0) - int(time.time()) <= 60
    except (TypeError, ValueError):
        return True


def access_token(data_root, workspace):
    """A usable access token, refreshed when the stored one is near expiry.

    Google access tokens last about an hour; without a refresh a connection
    would quietly stop working. A failed refresh is the caller's to fix by
    reconnecting Drive, so the DriveError says exactly that.
    """
    token = load(data_root, workspace)
    if not token:
        raise DriveError("Google Drive is not connected")
    current = str(token.get("access_token") or "")
    if current and not _expired(token.get("expires_at")):
        return current
    return _refresh(data_root, workspace, token)


def _refresh(data_root, workspace, token):
    body = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": token["refresh_token"],
        "client_id": client_id(),
        "client_secret": client_secret(),
    }).encode()
    try:
        raw = _post(token_url(), body)
    except DriveError:
        raise DriveError("Google Drive authorization expired; reconnect it") from None
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise DriveError("Google Drive returned an unreadable response") from None
    if not isinstance(data, dict):
        raise DriveError("Google Drive returned an unreadable response")
    fresh = data.get("access_token")
    if not isinstance(fresh, str) or not fresh:
        raise DriveError("Google Drive returned no access token; reconnect it")
    try:
        expires = int(data.get("expires_in") or 3600)
    except (TypeError, ValueError):
        expires = 3600
    token["access_token"] = fresh
    token["expires_at"] = int(time.time()) + max(0, expires)
    if isinstance(data.get("refresh_token"), str) and data["refresh_token"]:
        token["refresh_token"] = data["refresh_token"]
    if data.get("scope"):
        token["scopes"] = [s for s in str(data["scope"]).split() if s]
    save(data_root, workspace, token)
    return fresh


def status(data_root, workspace):
    """What a reviewer may see: no access token and a masked account."""
    token = load(data_root, workspace)
    if not token:
        return {"connected": False, "account": None, "scopes": [], "connected_at": None}
    scopes = [s for s in token.get("scopes") or [] if isinstance(s, str)]
    return {"connected": True, "account": mask_account(token.get("account")),
            "scopes": scopes, "connected_at": token.get("connected_at")}


def delete(data_root, workspace):
    """Revoke the grant (best effort) and remove the stored token.

    Returns the removed record, or None when there was nothing to disconnect.
    """
    token = load(data_root, workspace)
    path = token_path(data_root, workspace)
    if token:
        try:
            _post(revoke_url(),
                  urllib.parse.urlencode({"token": token["refresh_token"]}).encode())
        except DriveError:
            pass  # a failed revoke must not keep the token on disk
    try:
        os.remove(path)
    except OSError:
        pass
    return token
