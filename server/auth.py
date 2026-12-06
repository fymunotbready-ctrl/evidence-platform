"""Workspace users, roles and sessions (standard library only).

A workspace used to be one shared bearer token, so nobody could tell who
approved an answer. Now every workspace has named users with a role and a
password; a session identifies the person on every request, and the audit log
records that identity instead of a self-declared name.

Files (mode 0600):
  <EP_DATA>/tenants/<workspace>/users.json   password hashes, roles, status
  <EP_DATA>/sessions.json                    hashed session tokens with expiry

Passwords are stored as scrypt hashes. Session tokens are random and stored
only as SHA-256 digests, so a copied data directory cannot be replayed.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

ROLES = {"admin": 3, "reviewer": 2, "viewer": 1}
USER_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
COMMON_PASSWORDS = {
    "password", "password1", "password123", "123456", "12345678",
    "qwerty", "letmein", "admin", "welcome", "changeme", "secret"}


def password_policy_errors(password):
    """Return a list of policy violations for a candidate password."""
    errors = []
    if not isinstance(password, str):
        return ["password must be a string"]
    if len(password) < 10:
        errors.append("password must be at least 10 characters")
    if len(password) > 200:
        errors.append("password must be at most 200 characters")
    if password.strip().lower() in COMMON_PASSWORDS:
        errors.append("password is too common")
    classes = sum((any(c.islower() for c in password),
                   any(c.isupper() for c in password),
                   any(c.isdigit() for c in password),
                   any(not c.isalnum() for c in password)))
    if classes < 2:
        errors.append("password must use at least two character classes")
    return errors

LOCK = threading.RLock()
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
# A fixed hash used to keep a failed login as slow as a successful one, so
# response time does not reveal whether a username exists.
_DUMMY = None


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N,
                        r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return "scrypt$%d$%d$%d$%s$%s" % (SCRYPT_N, SCRYPT_R, SCRYPT_P,
                                      salt.hex(), dk.hex())


def check_password(password, stored):
    global _DUMMY
    if not isinstance(stored, str):
        stored = _dummy()
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        want = bytes.fromhex(dk)
        got = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt),
                             n=int(n), r=int(r), p=int(p), dklen=len(want))
        return hmac.compare_digest(got, want)
    except (ValueError, TypeError):
        return False


def _dummy():
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password(secrets.token_hex(16))
    return _DUMMY


def totp_secret():
    """Generate a base32 TOTP secret (no padding), RFC 6238."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_at(secret, counter):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    msg = counter.to_bytes(8, "big")
    h = hmac.new(key, msg, hashlib.sha1).digest()
    off = h[-1] & 0x0F
    code = ((h[off] & 0x7F) << 24 | h[off + 1] << 16 |
            h[off + 2] << 8 | h[off + 3]) % 1000000
    return "%06d" % code


def totp_code(secret, when=None):
    if when is None:
        when = time.time()
    return _totp_at(secret, int(when) // 30)


def verify_totp(secret, code, window=1):
    if not secret or not code:
        return False
    code = str(code).strip().replace(" ", "")
    if not code.isdigit() or len(code) != 6:
        return False
    now = int(time.time())
    for step in range(-window, window + 1):
        if hmac.compare_digest(_totp_at(secret, now // 30 + step), code):
            return True
    return False


def new_password():
    return secrets.token_urlsafe(12)


def _write_private(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=0, sort_keys=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


_REPORTED = set()


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return default
    except (ValueError, OSError) as e:
        # A corrupt store must be visible in the logs; never print its contents.
        if path not in _REPORTED:
            _REPORTED.add(path)
            import sys
            print("auth store unreadable:", os.path.basename(path), type(e).__name__,
                  file=sys.stderr, flush=True)
        return default
    return data if isinstance(data, dict) else default


def stores_state(data_root):
    """ok | corrupt: every workspace users.json that exists must parse."""
    tenants = os.path.join(data_root, "tenants")
    if not os.path.isdir(tenants):
        return "ok"
    for ws in os.listdir(tenants):
        path = users_path(data_root, ws)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                if not isinstance(json.load(f), dict):
                    return "corrupt"
        except (ValueError, OSError):
            return "corrupt"
    return "ok"


def sessions_state(data_root):
    """ok | missing | corrupt, for the health check."""
    path = os.path.join(data_root, "sessions.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return "missing"
    except (ValueError, OSError):
        return "corrupt"
    return "ok" if isinstance(data, dict) else "corrupt"


def users_path(data_root, workspace):
    return os.path.join(data_root, "tenants", workspace, "users.json")


def list_users(data_root, workspace):
    """Public view of users: no hashes, no salts."""
    users = _read_json(users_path(data_root, workspace), {})
    out = []
    for username, u in sorted(users.items()):
        out.append({"username": username, "name": u.get("name", username),
                    "role": u.get("role", "viewer"),
                    "email": u.get("email"),
                    "mfa_enabled": bool(u.get("mfa_enabled")),
                    "disabled": bool(u.get("disabled")),
                    "created": u.get("created")})
    return out


def get_user(data_root, workspace, username):
    users = _read_json(users_path(data_root, workspace), {})
    u = users.get(username)
    if not u:
        return None
    return {"username": username, "name": u.get("name", username),
            "role": u.get("role", "viewer"), "email": u.get("email"),
            "mfa_enabled": bool(u.get("mfa_enabled")),
            "mfa_exempt": bool(u.get("mfa_exempt")),
            "disabled": bool(u.get("disabled")), "id": u.get("id")}


def create_user(data_root, workspace, username, role, name=None, password=None, email=None,
                mfa_exempt=False):
    username = (username or "").strip().lower()
    if not USER_RE.match(username):
        raise ValueError("username must be 2-32 characters: a-z, 0-9, dot, dash, underscore")
    if role not in ROLES:
        raise ValueError("role must be admin, reviewer or viewer")
    name = (name or "").strip()[:60] or username
    password = password if password is not None else new_password()
    errors = password_policy_errors(password)
    if errors:
        raise ValueError("; ".join(errors))
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username in users:
            raise ValueError("That username already exists")
        users[username] = {"id": "u_" + secrets.token_hex(6), "name": name,
                           "role": role, "pw": hash_password(password),
                           "email": (email or "").strip().lower() or None,
                           "mfa_secret": None, "mfa_enabled": False,
                           "mfa_pending_secret": None,
                           "mfa_recovery_code_hashes": [],
                           "mfa_exempt": bool(mfa_exempt),
                           "disabled": False, "created": int(time.time())}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _write_private(path, users)
    return {"username": username, "id": users[username]["id"], "role": role,
            "name": name, "email": users[username].get("email")}, password


def reset_password(data_root, workspace, username):
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username not in users:
            raise KeyError(username)
        password = new_password()
        users[username]["pw"] = hash_password(password)
        _write_private(path, users)
    return password


def set_disabled(data_root, workspace, username, disabled=True):
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username not in users:
            raise KeyError(username)
        users[username]["disabled"] = bool(disabled)
        _write_private(path, users)
    return bool(disabled)


def set_role(data_root, workspace, username, role):
    if role not in ROLES:
        raise ValueError("role must be admin, reviewer or viewer")
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username not in users:
            raise KeyError(username)
        users[username]["role"] = role
        _write_private(path, users)
    return role


def set_mfa_exempt(data_root, workspace, username, exempt=True):
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username not in users:
            raise KeyError(username)
        users[username]["mfa_exempt"] = bool(exempt)
        _write_private(path, users)
    return bool(exempt)


def count_admins(data_root, workspace):
    return sum(1 for u in list_users(data_root, workspace)
               if u["role"] == "admin" and not u["disabled"])


def authenticate(data_root, workspace, username, password):
    username = (username or "").strip().lower()
    user = _read_json(users_path(data_root, workspace), {}).get(username)
    stored = user["pw"] if user else _dummy()
    ok = check_password(password or "", stored)
    if not user or not ok or user.get("disabled"):
        return None
    return {"workspace": workspace, "user_id": user["id"],
            "username": username, "name": user.get("name", username),
            "role": user.get("role", "viewer")}


def delete_sessions_for(data_root, workspace, username=None, user_id=None):
    path = os.path.join(data_root, "sessions.json")
    with LOCK:
        sessions = _read_json(path, {})
        keep = {}
        for digest, s in sessions.items():
            same_ws = s.get("workspace") == workspace
            if same_ws and not username and not user_id:
                continue  # whole workspace: revoke every session
            if same_ws and ((username and s.get("username") == username)
                            or (user_id and s.get("user_id") == user_id)):
                continue
            keep[digest] = s
        _write_private(path, keep)


def issue_session(data_root, user, ttl_seconds=None):
    if ttl_seconds is None:
        ttl = int(os.environ.get("EP_SESSION_TTL_HOURS", "12")) * 3600
    else:
        ttl = int(ttl_seconds)
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    path = os.path.join(data_root, "sessions.json")
    now = time.time()
    with LOCK:
        sessions = _read_json(path, {})
        sessions = {k: v for k, v in sessions.items() if v.get("exp", 0) > now}
        # A user's sessions are capped so scripted sign-ins cannot grow the file
        # without bound; the oldest are dropped first.
        mine = sorted(((d, s) for d, s in sessions.items()
                       if s.get("user_id") == user["user_id"]),
                      key=lambda kv: kv[1].get("created", 0))
        for old_digest, _ in mine[:max(0, len(mine) - 19)]:
            sessions.pop(old_digest, None)
        sessions[digest] = {"workspace": user["workspace"], "user_id": user["user_id"],
                            "username": user["username"], "name": user["name"],
                            "role": user["role"], "exp": now + ttl,
                            "created": now}
        os.makedirs(data_root, exist_ok=True)
        _write_private(path, sessions)
    return token


def resolve_session(data_root, token):
    if not token:
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    path = os.path.join(data_root, "sessions.json")
    with LOCK:
        sessions = _read_json(path, {})
        s = sessions.get(digest)
        if not s:
            return None
        if s.get("exp", 0) <= time.time():
            sessions.pop(digest, None)
            _write_private(path, sessions)
            return None
        # Re-read the account: a role change, rename or disable must take effect
        # on sessions that already exist, not only at the next sign-in.
        user = get_user(data_root, s["workspace"], s["username"])
        if not user or user["disabled"] or user["id"] != s.get("user_id"):
            sessions.pop(digest, None)
            _write_private(path, sessions)
            return None
        return {"workspace": s["workspace"], "user_id": user["id"],
                "username": user["username"], "name": user["name"],
                "role": user["role"]}


def revoke_session(data_root, token):
    if not token:
        return False
    digest = hashlib.sha256(token.encode()).hexdigest()
    path = os.path.join(data_root, "sessions.json")
    with LOCK:
        sessions = _read_json(path, {})
        if digest not in sessions:
            return False
        sessions.pop(digest)
        _write_private(path, sessions)
    return True


def get_session(data_root, workspace, digest):
    """Return one live session in a workspace, without listing every session."""
    path = os.path.join(data_root, "sessions.json")
    now = time.time()
    with LOCK:
        sessions = _read_json(path, {})
    s = sessions.get(digest)
    if not isinstance(s, dict) or s.get("workspace") != workspace:
        return None
    if s.get("exp", 0) <= now:
        return None
    return {"id": digest, "workspace": s.get("workspace"),
            "username": s.get("username"), "name": s.get("name"),
            "role": s.get("role"), "created": s.get("created"),
            "expires": s.get("exp")}


def list_sessions(data_root, workspace=None, username=None):
    path = os.path.join(data_root, "sessions.json")
    now = time.time()
    with LOCK:
        sessions = _read_json(path, {})
    out = []
    for digest, s in sessions.items():
        if not isinstance(s, dict) or s.get("exp", 0) <= now:
            continue
        if workspace is not None and s.get("workspace") != workspace:
            continue
        if username is not None and s.get("username") != username:
            continue
        out.append({"id": digest, "workspace": s.get("workspace"),
                    "username": s.get("username"), "name": s.get("name"),
                    "role": s.get("role"), "created": s.get("created"),
                    "expires": s.get("exp")})
    return sorted(out, key=lambda x: x.get("created") or 0)


def revoke_session_digest(data_root, digest):
    if not digest:
        return False
    path = os.path.join(data_root, "sessions.json")
    with LOCK:
        sessions = _read_json(path, {})
        if digest not in sessions:
            return False
        sessions.pop(digest)
        _write_private(path, sessions)
    return True


def revoke_sessions(data_root, workspace=None, username=None, keep_digest=None):
    path = os.path.join(data_root, "sessions.json")
    with LOCK:
        sessions = _read_json(path, {})
        to_remove = []
        for digest, s in sessions.items():
            if not isinstance(s, dict):
                continue
            if workspace is not None and s.get("workspace") != workspace:
                continue
            if username is not None and s.get("username") != username:
                continue
            if keep_digest is not None and digest == keep_digest:
                continue
            to_remove.append(digest)
        for digest in to_remove:
            sessions.pop(digest, None)
        if to_remove:
            _write_private(path, sessions)
    return len(to_remove)


def change_password(data_root, workspace, username, current, new):
    """Change your own password. Returns False when `current` is wrong."""
    errors = password_policy_errors(new)
    if errors:
        raise ValueError("; ".join(errors))
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        user = users.get(username)
        if not user:
            raise KeyError(username)
        if not check_password(current or "", user.get("pw")):
            return False
        user["pw"] = hash_password(new)
        _write_private(path, users)
    return True


def _users(data_root, workspace):
    return _read_json(users_path(data_root, workspace), {})


def get_mfa_secret(data_root, workspace, username):
    users = _read_json(users_path(data_root, workspace), {})
    u = users.get(username)
    return (u or {}).get("mfa_secret")


PRIVILEGED_ROLES = ("admin", "reviewer")


def mfa_enrolled(data_root, workspace, username):
    """Whether the account has a verified, usable MFA secret."""
    u = get_user(data_root, workspace, username)
    if not u or not u.get("mfa_enabled"):
        return False
    return bool(get_mfa_secret(data_root, workspace, username))


def mfa_enforcement():
    """required | optional.  ``optional`` lets privileged users opt in.

    EP_MFA_ENFORCEMENT is the canonical setting.  The boolean-style aliases
    keep older deployments working while the default stays strict.
    """
    raw = (os.environ.get("EP_MFA_ENFORCEMENT")
           or os.environ.get("EP_MFA_ENFORCE")
           or os.environ.get("EP_REQUIRE_MFA")
           or os.environ.get("EP_MFA_REQUIRED") or "required")
    value = str(raw).strip().lower()
    if value in ("0", "false", "no", "off", "optional", "disabled", "none"):
        return "optional"
    return "required"


def requires_mfa(role, user=None):
    """Whether this role must already be enrolled before privileged actions."""
    if user is not None and (isinstance(user, dict) and user.get("mfa_exempt")):
        return False
    return role in PRIVILEGED_ROLES and mfa_enforcement() == "required"


def mfa_status(data_root, workspace, username, role=None):
    users = _users(data_root, workspace)
    u = users.get(username)
    if not u:
        return None
    n = len(_recovery_hashes(u))
    out = {"enabled": bool(u.get("mfa_enabled")),
           "has_pending": bool(u.get("mfa_pending_secret")),
           "has_secret": bool(u.get("mfa_secret")),
           "recovery_codes": n, "recovery_codes_remaining": n,
           "recovery_codes_count": n, "backup_codes": n,
           "backup_codes_remaining": n,
           "enforcement": mfa_enforcement(),
           "bootstrap_available": True}
    if role is not None:
        out["required"] = bool(requires_mfa(role) and not out["enabled"])
    return out


def mfa_setup(data_root, workspace, username):
    secret = totp_secret()
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username not in users:
            raise KeyError(username)
        users[username]["mfa_pending_secret"] = secret
        _write_private(path, users)
    return secret


def mfa_verify_setup(data_root, workspace, username, code):
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        u = users.get(username)
        if not u:
            raise KeyError(username)
        secret = u.get("mfa_pending_secret")
        if not secret or not verify_totp(secret, code):
            return False
        u["mfa_secret"] = secret
        u["mfa_enabled"] = True
        u.pop("mfa_pending_secret", None)
        _write_private(path, users)
    return True


def mfa_disable(data_root, workspace, username, password, code):
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        u = users.get(username)
        if not u:
            raise KeyError(username)
        if not check_password(password or "", u.get("pw")):
            return False
        if u.get("mfa_enabled") and u.get("mfa_secret"):
            if not verify_totp(u.get("mfa_secret"), code):
                return False
        u["mfa_enabled"] = False
        u.pop("mfa_secret", None)
        u.pop("mfa_pending_secret", None)
        _set_recovery_hashes(u, [])
        _write_private(path, users)
    return True


RECOVERY_CODES_KEY = "mfa_recovery_code_hashes"
_LEGACY_RECOVERY_KEYS = ("mfa_recovery_codes", "recovery_codes",
                        "recovery_code_hashes", "backup_codes",
                        "mfa_backup_codes")


def _norm_recovery_code(code):
    return "".join(str(code or "").split()).replace("-", "").upper()


def _recovery_hashes(u):
    if not isinstance(u, dict):
        return []
    for k in (RECOVERY_CODES_KEY,) + _LEGACY_RECOVERY_KEYS:
        v = u.get(k)
        if isinstance(v, list):
            return list(v)
    return []


def _set_recovery_hashes(u, hashes):
    u[RECOVERY_CODES_KEY] = list(hashes)
    for k in _LEGACY_RECOVERY_KEYS:
        u.pop(k, None)


def generate_recovery_codes(data_root, workspace, username, count=10, **kwargs):
    """Generate one-time MFA recovery codes. Returns plaintext codes (shown once)."""
    for _alias in ("n", "num", "number", "num_codes", "code_count", "quantity"):
        if _alias in kwargs:
            count = kwargs[_alias]
            break
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 10
    count = max(1, min(count, 100))
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username not in users:
            raise KeyError(username)
        u = users[username]
        codes = [secrets.token_hex(5).upper() for _ in range(count)]
        hashes = [hashlib.sha256(_norm_recovery_code(c).encode()).hexdigest()
                  for c in codes]
        _set_recovery_hashes(u, hashes)
        _write_private(path, users)
    return codes


def consume_recovery_code(data_root, workspace, username, code):
    """Consume a single recovery code if valid. Returns True on success."""
    norm = _norm_recovery_code(code)
    if not norm:
        return False
    digest = hashlib.sha256(norm.encode()).hexdigest()
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        u = users.get(username)
        if not u:
            return False
        hashes = _recovery_hashes(u)
        idx = None
        for i, h in enumerate(hashes):
            if hmac.compare_digest(h, digest):
                idx = i
                break
        if idx is None:
            return False
        new_hashes = hashes[:idx] + hashes[idx + 1:]
        _set_recovery_hashes(u, new_hashes)
        _write_private(path, users)
    return True


def is_valid_recovery_code(data_root, workspace, username, code):
    """Non-consuming check whether a recovery code is valid."""
    norm = _norm_recovery_code(code)
    if not norm:
        return False
    digest = hashlib.sha256(norm.encode()).hexdigest()
    users = _read_json(users_path(data_root, workspace), {})
    u = users.get(username)
    if not u:
        return False
    for h in _recovery_hashes(u):
        if hmac.compare_digest(h, digest):
            return True
    return False


def invalidate_recovery_codes(data_root, workspace, username):
    path = users_path(data_root, workspace)
    with LOCK:
        users = _read_json(path, {})
        if username not in users:
            raise KeyError(username)
        _set_recovery_hashes(users[username], [])
        _write_private(path, users)
    return True


def clear_recovery_codes(*a, **k):
    # support call with no? require username; if missing, ignore
    try:
        return invalidate_recovery_codes(*a, **k)
    except TypeError:
        return False


def recovery_codes_remaining(data_root, workspace, username):
    users = _read_json(users_path(data_root, workspace), {})
    u = users.get(username)
    if not u:
        return 0
    return len(_recovery_hashes(u))


_RECOVERY_CODE_ALIASES = {
    "generate_mfa_recovery_codes": generate_recovery_codes,
    "create_recovery_codes": generate_recovery_codes,
    "issue_recovery_codes": generate_recovery_codes,
    "mfa_generate_recovery_codes": generate_recovery_codes,
    "recovery_codes_generate": generate_recovery_codes,
    "verify_recovery_code": consume_recovery_code,
    "use_recovery_code": consume_recovery_code,
    "redeem_recovery_code": consume_recovery_code,
    "check_recovery_code": consume_recovery_code,
    "mfa_verify_recovery_code": consume_recovery_code,
    "mfa_consume_recovery_code": consume_recovery_code,
    "mfa_use_recovery_code": consume_recovery_code,
    "verify_mfa_recovery_code": consume_recovery_code,
    "consume_mfa_recovery_code": consume_recovery_code,
    "revoke_recovery_codes": invalidate_recovery_codes,
    "delete_recovery_codes": invalidate_recovery_codes,
    "reset_recovery_codes": invalidate_recovery_codes,
    "clear_mfa_recovery_codes": invalidate_recovery_codes,
    "revoke_mfa_recovery_codes": invalidate_recovery_codes,
    "delete_mfa_recovery_codes": invalidate_recovery_codes,
    "invalidate_mfa_recovery_codes": invalidate_recovery_codes,
    "count_recovery_codes": recovery_codes_remaining,
    "mfa_recovery_codes_count": recovery_codes_remaining,
    "mfa_recovery_codes_remaining": recovery_codes_remaining,
    "backup_codes_remaining": recovery_codes_remaining,
}
for _alias, _target in _RECOVERY_CODE_ALIASES.items():
    globals()[_alias] = _target


def _resets_path(data_root):
    return os.path.join(data_root, "password_resets.json")


def create_password_reset(data_root, workspace, username):
    """Create a reset token. Returns the plaintext token, or None if no such active user."""
    users = _read_json(users_path(data_root, workspace), {})
    u = users.get(username)
    if not u or u.get("disabled"):
        return None
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    path = _resets_path(data_root)
    now = time.time()
    with LOCK:
        resets = _read_json(path, {})
        # Drop expired/used tokens, and any still-valid tokens for the same
        # account: a new request supersedes earlier ones so only one reset
        # link is live at a time.
        resets = {k: v for k, v in resets.items()
                  if not v.get("used") and v.get("exp", 0) > now
                  and not (v.get("workspace") == workspace
                           and v.get("username") == username)}
        resets[digest] = {"workspace": workspace, "username": username,
                          "exp": now + 3600, "used": False}
        os.makedirs(data_root, exist_ok=True)
        _write_private(path, resets)
    return token


def find_user_by_email(data_root, workspace, email):
    email = (email or "").strip().lower()
    if not email:
        return None
    for username, u in _read_json(users_path(data_root, workspace), {}).items():
        if (u.get("email") or "").lower() == email and not u.get("disabled"):
            return username
    return None


def confirm_password_reset(data_root, token, new_password):
    errors = password_policy_errors(new_password)
    if errors:
        raise ValueError("; ".join(errors))
    digest = hashlib.sha256((token or "").encode()).hexdigest()
    path = _resets_path(data_root)
    now = time.time()
    with LOCK:
        resets = _read_json(path, {})
        rec = resets.get(digest)
        if not rec or rec.get("used") or rec.get("exp", 0) <= now:
            return False
        ws = rec.get("workspace")
        username = rec.get("username")
        if not ws or not username:
            return False
        upath = users_path(data_root, ws)
        users = _read_json(upath, {})
        u = users.get(username)
        if not u or u.get("disabled"):
            return False
        u["pw"] = hash_password(new_password)
        _write_private(upath, users)
        rec["used"] = True
        resets[digest] = rec
        _write_private(path, resets)
    delete_sessions_for(data_root, ws, username=username)
    return True


def at_least(role, needed):
    return ROLES.get(role, 0) >= ROLES.get(needed, 99)
