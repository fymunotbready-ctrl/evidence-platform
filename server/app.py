"""Evidence Engine web API (standard library only).

Run: EP_ADMIN_TOKEN=... python3 -m server.app --port 8080

Every request is authenticated as a named user of one workspace. A session
(browser cookie or bearer token) carries the identity; approve/reject/edit is
recorded against that identity, so a reviewer cannot type someone else's name.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from core.ingest import SUPPORTED
from server import auth, backup, ui
from modules.cybersecurity import memory
from modules.cybersecurity import cli as _cli
from modules.cybersecurity.cli import _engine, _answer_all
from core import verify as _verify_mod
from modules.cybersecurity.questionnaire import read_questions, write_answers, finalize as finalize_file

TENANT_RE = re.compile(r"^[a-z0-9-]{1,40}$")
MAX_BODY = 20 * 1024 * 1024
Q_EXT = (".xlsx", ".docx", ".csv")
LOCK = threading.Lock()
LOGLOCK = threading.Lock()
COOKIE = "ep_session"
MAX_LOG_BYTES = 10 * 1024 * 1024
STATS = {"requests": 0, "errors": 0, "runs": 0, "answers": 0, "logins": 0,
         "login_failed": 0, "started": time.time()}
# One lock per workspace: a slow answer run must not block decisions or other
# workspaces. LOCK stays for process-wide counters and destructive operations.
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


def _tlock(tenant):
    with _LOCKS_GUARD:
        lock = _LOCKS.get(tenant)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[tenant] = lock
        return lock


def _allow(srv, key, limit, window=60):
    now = time.monotonic()
    with srv.hits_lock:
        q = [x for x in srv.hits.get(key, []) if now - x < window]
        if len(q) >= limit:
            srv.hits[key] = q
            return False
        q.append(now)
        srv.hits[key] = q
        if len(srv.hits) > 10000:
            srv.hits = {k: v for k, v in srv.hits.items() if v and now - v[-1] < window}
        return True


def root():
    return os.environ.get("EP_DATA", os.path.join("data", "server"))


def tenant_dir(tenant, *parts):
    return os.path.join(root(), "tenants", tenant, *parts)


def safe_name(name):
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".")
    return base[:100]


def parse_multipart(ctype, body):
    """Binary-safe multipart/form-data parser. Returns [(safe_filename, bytes)]."""
    m = re.search(r'boundary="?([^";]+)"?', ctype or "")
    if not m or not (ctype or "").startswith("multipart/form-data"):
        raise ValueError("Expected a multipart/form-data upload")
    delim = b"--" + m.group(1).encode()
    out = []
    for part in body.split(delim)[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        if data.endswith(b"\r\n"):
            data = data[:-2]
        fm = re.search(rb'filename="([^"]*)"', head)
        if fm:
            out.append((safe_name(fm.group(1).decode("utf-8", "replace")), data))
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "EvidenceEngine/0.2"

    def log_message(self, fmt, *args):
        pass

    # --- plumbing ---------------------------------------------------------
    def _send(self, code, obj=None, raw=None, ctype="application/json", headers=None):
        data = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Request-Id", getattr(self, "_req_id", "-"))
        self.send_header("Cache-Control", "no-store")  # answers are client data
        if self.headers.get("X-Forwarded-Proto", "").lower() == "https":
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self._log(code, len(data))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _fail(self, exc):
        """Last-resort handler: log the class only, never request data."""
        with LOCK:
            STATS["errors"] += 1
        print("request failed:", type(exc).__name__, getattr(self, "_req_id", "-"),
              file=sys.stderr, flush=True)
        try:
            return self._send(500, {"error": "Internal error"})
        except Exception:
            return None

    def _ip(self):
        ip = self.client_address[0]
        if os.environ.get("EP_TRUST_PROXY") == "1":
            try:
                hops = max(1, int(os.environ.get("EP_PROXY_HOPS", "2")))
            except ValueError:
                hops = 2
            parts = [x.strip() for x in self.headers.get("X-Forwarded-For", "").split(",")]
            if len(parts) >= hops:
                cand = parts[-hops]
                if re.fullmatch(r"[0-9a-fA-F:.]{3,45}", cand):
                    return cand
        return ip

    def _log(self, code, size):
        try:
            ip = self._ip()
            path = re.sub(r"[^\x21-\x7e]", "?", self.path.split("?")[0])[:200]
            t = self._tenant() or "-"
            user = (getattr(self, "_user", None) or {}).get("username", "-")
            ms = int((time.monotonic() - getattr(self, "_t0", time.monotonic())) * 1000)
            line = "%s %s %s %s %s %s %s %dms %s %s\n" % (
                time.strftime("%Y-%m-%dT%H:%M:%S"), ip, self.command, path, code,
                t, user, ms, getattr(self, "_req_id", "-"), size)
            os.makedirs(root(), exist_ok=True)
            log_path = os.path.join(root(), "access.log")
            with LOGLOCK:
                try:
                    if os.path.getsize(log_path) > MAX_LOG_BYTES:
                        os.replace(log_path, log_path + ".1")
                except OSError:
                    pass
                with open(log_path, "a") as f:
                    f.write(line)
        except Exception:
            pass

    def _limited(self):
        """Per-IP and per-workspace request limits.

        A rejected permission (403) or an expired session must never lock an
        address out: NAT shares one IP, and a stale open tab retries by itself.
        Password guessing is throttled separately in _login.
        """
        srv = self.server
        ip = self._ip()
        ok = _allow(srv, "ip:" + ip, int(os.environ.get("EP_RATE_IP", "300")))
        if ok:
            t = self._tenant()
            if t:
                ok = _allow(srv, "t:" + t, int(os.environ.get("EP_RATE_TENANT", "120")))
        if not ok:
            self._send(429, {"error": "Too many requests, slow down"})
            return True
        return False

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("Upload too large (max 20 MB)")
        return self.rfile.read(n)

    # --- identity ---------------------------------------------------------
    def _cookie_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return None

    def _auth(self):
        if hasattr(self, "_user"):
            return self._user
        user = None
        authz = self.headers.get("Authorization", "")
        if authz.startswith("Bearer "):
            user = auth.resolve_session(root(), authz[7:].strip())
        if user is None:
            token = self._cookie_token()
            if token:
                user = auth.resolve_session(root(), token)
                self._via_cookie = True
        self._user = user
        return user

    def _tenant(self):
        user = self._auth()
        return user["workspace"] if user else None

    def _need(self, role):
        """Return the user, or send 403 and return None."""
        user = self._auth()
        if not user:
            self._send(401, {"error": "Sign in first"})
            return None
        if not auth.at_least(user["role"], role):
            self._send(403, {"error": "Your role (%s) cannot do that" % user["role"]})
            return None
        return user

    def _same_origin(self):
        source = self.headers.get("Origin") or self.headers.get("Referer") or ""
        if not source:
            return False
        hosts = {self.headers.get("Host") or ""}
        forwarded = self.headers.get("X-Forwarded-Host") or ""
        if forwarded:
            hosts.add(forwarded.split(",")[0].strip())
        try:
            return urlparse(source).netloc in hosts
        except ValueError:
            return False

    def _csrf_blocked(self):
        """Cookie-authenticated writes must carry a header a plain form cannot set.

        An Origin/Host comparison is unreliable behind a reverse proxy that
        rewrites Host, and a wrong comparison locks real users out. A custom
        header is sent by same-origin fetch only after a CORS preflight this
        server never approves, so cross-site form posts cannot reach a write.
        """
        if getattr(self, "_via_cookie", False) and self.headers.get("X-EP-Client") != "console":
            self._send(403, {"error": "Cross-site request refused"})
            return True
        return False

    def _cookie(self, token, max_age):
        bits = ["%s=%s" % (COOKIE, token), "Path=/", "HttpOnly",
                "SameSite=Strict", "Max-Age=%d" % max_age]
        if self.headers.get("X-Forwarded-Proto", "").lower() == "https":
            bits.append("Secure")
        return "; ".join(bits)

    # --- request entry points --------------------------------------------
    def _begin(self):
        self._t0 = time.monotonic()
        self._req_id = secrets.token_hex(4)
        self._via_cookie = False
        with LOCK:
            STATS["requests"] += 1

    def do_GET(self):
        self._begin()
        if self._limited():
            return
        try:
            return self._do_GET()
        except PermissionError as e:
            return self._send(403, {"error": str(e)})
        except Exception as e:
            return self._fail(e)

    def _do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, raw=ui.PAGE.encode(), ctype="text/html; charset=utf-8",
                              headers={"Content-Security-Policy": ui.CSP})
        if self.path == "/ui.js":
            return self._send(200, raw=ui.JS.encode(), ctype="application/javascript; charset=utf-8")
        if self.path == "/favicon.ico":
            return self._send(204, raw=b"", ctype="image/x-icon")
        if self.path == "/api/health":
            return self._health()
        if self.path == "/api/me":
            # 200 with a null user: the console asks this on every load, and a
            # signed-out visit is not a failed sign-in attempt.
            user = self._auth()
            return self._send(200, {"user": self._public(user) if user else None})
        user = self._auth()
        if not user:
            return self._send(401, {"error": "Sign in first"})
        t = user["workspace"]
        if self.path == "/api/workspace":
            return self._workspace(t, user)
        if self.path == "/api/users":
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._send(200, {"users": auth.list_users(root(), t)})
        if self.path == "/api/metrics":
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._metrics(t)
        if self.path == "/api/audit":
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._audit_export(t)
        rv = re.fullmatch(r"/api/runs/([0-9a-f]{32})/review", self.path)
        if rv:
            return self._review_list(t, rv.group(1))
        m = re.fullmatch(r"/api/files/([0-9a-f]{32})/([A-Za-z0-9._-]+)", self.path)
        if m:
            p = tenant_dir(t, "runs", m.group(1), m.group(2))
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    return self._send(200, raw=f.read(), ctype="application/octet-stream",
                                      headers={"Content-Disposition":
                                               'attachment; filename="%s"' % m.group(2)})
        return self._send(404, {"error": "Not found"})

    def do_POST(self):
        self._begin()
        if self._limited():
            return
        return self._do_POST()

    def _do_POST(self):
        try:
            if self.path == "/api/login":
                return self._login()
            if self.path == "/api/workspaces":
                return self._create_workspace()
            user = self._auth()
            if not user:
                return self._send(401, {"error": "Sign in first"})
            if self._csrf_blocked():
                return
            t = user["workspace"]
            if self.path == "/api/logout":
                return self._logout(user)
            if self.path == "/api/me/password":
                return self._change_password(user)
            if self.path == "/api/policies":
                if not self._need("reviewer"):
                    return
                return self._upload_policies(t)
            if self.path == "/api/questionnaires":
                if not self._need("reviewer"):
                    return
                return self._run(t)
            fz = re.fullmatch(r"/api/runs/([0-9a-f]{32})/finalize", self.path)
            if fz:
                if not self._need("reviewer"):
                    return
                return self._finalize(t, fz.group(1), user)
            rv = re.fullmatch(r"/api/review/([0-9a-f]{8})", self.path)
            if rv:
                if not self._need("reviewer"):
                    return
                return self._review_decide(t, rv.group(1), user)
            if self.path == "/api/users":
                return self._add_user(user)
            up = re.fullmatch(r"/api/users/([a-z0-9][a-z0-9._-]{1,31})/(password|disable|role)", self.path)
            if up:
                return self._user_action(user, up.group(1), up.group(2))
            return self._send(404, {"error": "Not found"})
        except PermissionError as e:
            return self._send(403, {"error": str(e)})
        except (ValueError, RuntimeError) as e:
            return self._send(400, {"error": str(e)})
        except KeyError:
            return self._send(404, {"error": "Not found"})
        except Exception as e:
            return self._fail(e)

    def do_DELETE(self):
        self._begin()
        if self._limited():
            return
        try:
            return self._do_DELETE()
        except Exception as e:
            return self._fail(e)

    def _do_DELETE(self):
        user = self._auth()
        if not user:
            return self._send(401, {"error": "Sign in first"})
        if self._csrf_blocked():
            return
        if self.path != "/api/workspace":
            return self._send(404, {"error": "Not found"})
        if not auth.at_least(user["role"], "admin"):
            return self._send(403, {"error": "Only an admin can delete a workspace"})
        t = user["workspace"]
        auth.delete_sessions_for(root(), t)
        with LOCK:
            shutil.rmtree(tenant_dir(t), ignore_errors=True)
            shutil.rmtree(os.path.join(_cli.HOME, t), ignore_errors=True)
        try:
            os.remove(memory._path(t))
        except FileNotFoundError:
            pass
        try:
            os.remove(auth.users_path(root(), t))
        except OSError:
            pass
        return self._send(200, {"deleted": t})

    # --- accounts ---------------------------------------------------------
    def _public(self, user):
        return {"username": user["username"], "name": user["name"],
                "role": user["role"], "workspace": user["workspace"]}

    def _login(self):
        if (self.headers.get("Origin")
                and self.headers.get("X-EP-Client") != "console"
                and not self._same_origin()):
            return self._send(403, {"error": "Cross-site sign-in refused"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        ws = str(body.get("workspace", "")).strip()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        ip = self._ip()
        if not _allow(self.server, "login:" + ip,
                      int(os.environ.get("EP_RATE_LOGIN", "30")), 900):
            return self._send(429, {"error": "Too many sign-in attempts; wait 15 minutes"})
        if not TENANT_RE.match(ws) or not username or not password:
            raise ValueError("workspace, username and password are required")
        # Per account as well as per address: a team behind one proxy shares an IP,
        # but nobody gets more than EP_RATE_LOGIN_ACCOUNT tries at one account.
        account_key = "login:%s:%s" % (ws, username.strip().lower())
        if not _allow(self.server, account_key,
                      int(os.environ.get("EP_RATE_LOGIN_ACCOUNT", "10")), 900):
            return self._send(429, {"error": "Too many sign-in attempts for this account; wait 15 minutes"})
        user = auth.authenticate(root(), ws, username, password)
        if not user:
            with LOCK:
                STATS["login_failed"] += 1
            return self._send(401, {"error": "Wrong workspace, username or password"})
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), user, ttl_hours * 3600)
        with LOCK:
            STATS["logins"] += 1
        self._user = user
        return self._send(200, {"session": token, "user": self._public(user)}, headers={
            "Set-Cookie": self._cookie(token, ttl_hours * 3600)})

    def _logout(self, user):
        token = self._cookie_token()
        authz = self.headers.get("Authorization", "")
        if authz.startswith("Bearer "):
            token = authz[7:].strip()
        if token:
            auth.revoke_session(root(), token)
        return self._send(200, {"signed_out": True}, headers={
            "Set-Cookie": "%s=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0" % COOKIE})

    def _add_user(self, user):
        if not auth.at_least(user["role"], "admin"):
            return self._send(403, {"error": "Admins only"})
        body = json.loads(self._body() or b"{}")
        created, password = auth.create_user(root(), user["workspace"],
                                             body.get("username", ""),
                                             body.get("role", "viewer"),
                                             body.get("name"))
        self._audit(user, "user_created", {"username": created["username"],
                                           "role": created["role"]})
        return self._send(201, {"user": created, "password": password,
                                "note": "Show this password once; it cannot be retrieved"})

    def _user_action(self, user, username, action):
        if not auth.at_least(user["role"], "admin"):
            return self._send(403, {"error": "Admins only"})
        target = auth.get_user(root(), user["workspace"], username)
        if not target:
            return self._send(404, {"error": "No such user"})
        if action == "password":
            password = auth.reset_password(root(), user["workspace"], username)
            auth.delete_sessions_for(root(), user["workspace"], username=username)
            self._audit(user, "user_password_reset", {"username": username})
            return self._send(200, {"password": password,
                                    "note": "Show this password once; it cannot be retrieved"})
        body = json.loads(self._body() or b"{}")
        if action == "role":
            role = body.get("role")
            if role not in auth.ROLES:
                raise ValueError("role must be admin, reviewer or viewer")
            if (target["role"] == "admin" and role != "admin"
                    and auth.count_admins(root(), user["workspace"]) <= 1):
                raise ValueError("Refusing to demote the last active admin")
            auth.set_role(root(), user["workspace"], username, role)
            self._audit(user, "user_role_changed", {"username": username, "role": role})
            return self._send(200, {"username": username, "role": role})
        disabled = bool(body.get("disabled", True))
        if disabled and target["role"] == "admin" and auth.count_admins(root(), user["workspace"]) <= 1:
            raise ValueError("Refusing to disable the last active admin")
        auth.set_disabled(root(), user["workspace"], username, disabled)
        if disabled:
            auth.delete_sessions_for(root(), user["workspace"], username=username)
        self._audit(user, "user_disabled" if disabled else "user_enabled", {"username": username})
        return self._send(200, {"username": username, "disabled": disabled})

    def _audit(self, user, action, detail):
        try:
            _engine(user["workspace"]).audit.append(
                user["user_id"], action, dict(detail, reviewer=user["name"],
                                              username=user["username"]))
        except Exception as e:
            print("audit append failed:", type(e).__name__, file=sys.stderr, flush=True)

    # --- workspace --------------------------------------------------------
    def _create_workspace(self):
        admin = os.environ.get("EP_ADMIN_TOKEN", "")
        given = self.headers.get("X-Admin-Token", "")
        if not admin or not secrets.compare_digest(admin, given):
            return self._send(403, {"error": "Admin token required"})
        body = json.loads(self._body() or b"{}")
        name = str(body.get("name", ""))
        if not TENANT_RE.match(name):
            raise ValueError("Invalid workspace name (a-z, 0-9, hyphen; max 40)")
        owner = str(body.get("admin_user") or "owner").strip().lower()
        owner_name = str(body.get("admin_name") or "Workspace owner").strip()[:60]
        with LOCK:
            existing = os.path.isdir(tenant_dir(name))
            # Repair path: a workspace from the shared-token version, or one whose
            # users file lost its admin, has nobody who can sign in. An admin-token
            # holder can create (or restore) the owner exactly once.
            active_admins = [u for u in auth.list_users(root(), name)
                             if u["role"] == "admin" and not u["disabled"]]
            if existing and active_admins:
                return self._send(409, {"error": "Workspace exists"})
            try:
                created, password = auth.create_user(root(), name, owner, "admin", owner_name)
            except ValueError as e:
                if "username already exists" not in str(e):
                    raise
                auth.set_role(root(), name, owner, "admin")
                auth.set_disabled(root(), name, owner, False)
                password = auth.reset_password(root(), name, owner)
                created = auth.get_user(root(), name, owner)
            os.makedirs(tenant_dir(name, "policies"), exist_ok=True)
        user = {"workspace": name, "user_id": created["id"], "username": owner,
                "name": owner_name, "role": "admin"}
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), user, ttl_hours * 3600)
        return self._send(200 if existing else 201,
                          {"workspace": name, "token": token, "migrated": existing,
                           "admin_user": owner, "password": password,
                           "expires_in": ttl_hours * 3600,
                           "note": "The password is shown once; the token is a sign-in session"})

    def _change_password(self, user):
        body = json.loads(self._body() or b"{}")
        ok = auth.change_password(root(), user["workspace"], user["username"],
                                  body.get("current_password", ""),
                                  body.get("new_password", ""))
        if not ok:
            return self._send(403, {"error": "Current password is wrong"})
        auth.delete_sessions_for(root(), user["workspace"], username=user["username"])
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), user, ttl_hours * 3600)
        self._audit(user, "password_changed", {})
        return self._send(200, {"changed": True, "session": token}, headers={
            "Set-Cookie": self._cookie(token, ttl_hours * 3600)})

    def _upload_policies(self, t):
        files = parse_multipart(self.headers.get("Content-Type", ""), self._body())
        if not files:
            raise ValueError("No files uploaded")
        d = tenant_dir(t, "policies")
        os.makedirs(d, exist_ok=True)
        for name, _ in files:
            if not name or os.path.splitext(name)[1].lower() not in SUPPORTED:
                raise ValueError(f"Unsupported policy file: {name}")
        for name, data in files:
            with open(os.path.join(d, name), "wb") as f:
                f.write(data)
        return self._send(200, {"saved": [n for n, _ in files]})

    def _review_list(self, t, run_id):
        p = tenant_dir(t, "runs", run_id, "results.json")
        if not os.path.isfile(p):
            return self._send(404, {"error": "Not found"})
        with open(p) as f:
            results = json.load(f)
        state = {i["id"]: i for i in _engine(t).queue.all()}
        out = []
        for r in results:
            rid = r.get("review_id")
            if not r.get("needs_review") or not rid:
                continue
            q = state.get(rid, {})
            out.append({"review_id": rid, "question": r.get("question"),
                        "suggested_answer": r.get("answer"),
                        "confidence": r.get("confidence"),
                        "sources": [c.get("chunk_id") for c in r.get("citations", [])],
                        "status": q.get("status", "pending"),
                        "reviewer": q.get("reviewer"),
                        "final_answer": q.get("final_answer")})
        pending = sum(1 for i in out if i["status"] == "pending")
        finalized = os.path.isfile(tenant_dir(t, "runs", run_id, "final.xlsx"))
        return self._send(200, {"run_id": run_id, "items": out, "pending": pending,
                                "finalized": finalized})

    def _review_decide(self, t, item_id, user):
        rd = tenant_dir(t, "runs")
        if os.path.isdir(rd):
            for rid in os.listdir(rd):  # a finalized export must not drift from the queue
                if os.path.isfile(os.path.join(rd, rid, "final.xlsx")):
                    rp = os.path.join(rd, rid, "results.json")
                    try:
                        with open(rp) as f:
                            ids = {r.get("review_id") for r in json.load(f)}
                    except (OSError, ValueError):
                        continue
                    if item_id in ids:
                        return self._send(409, {"error": "This run is already finalized; decisions are locked"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        if not isinstance(body, dict):
            raise ValueError("Body must be a JSON object")
        status = {"approve": "approved", "reject": "rejected",
                  "edit": "edited"}.get(body.get("decision"))
        if not status:
            raise ValueError("decision must be approve, reject or edit")
        # The reviewer is whoever is signed in. A name in the request body is
        # ignored on purpose: an audit entry must be an identity, not a claim.
        reviewer = user["name"]
        text = None
        if status == "edited":
            text = body.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 5000:
                raise ValueError("edit needs text (max 5000 characters)")
            text = text.strip()
        eng = _engine(t)
        with _tlock(t):
            try:
                item = eng.queue.decide(item_id, status, reviewer, text)
            except KeyError:
                return self._send(404, {"error": "Not found"})
            eng.audit.append(user["user_id"], "review_" + status,
                             {"review_id": item_id, "reviewer": reviewer,
                              "username": user["username"]})
        return self._send(200, {"review_id": item_id, "status": item["status"],
                                "reviewer": reviewer,
                                "final_answer": item["final_answer"]})

    def _finalize(self, t, run_id, user):
        rd = tenant_dir(t, "runs", run_id)
        rp = os.path.join(rd, "results.json")
        if not os.path.isfile(rp):
            return self._send(404, {"error": "Not found"})
        with _tlock(t):
            with open(rp) as f:
                results = json.load(f)
            eng = _engine(t)
            ids = {r.get("review_id") for r in results if r.get("review_id")}
            items = [i for i in eng.queue.all() if i["id"] in ids]
            pending = sum(1 for i in items if i["status"] == "pending")
            if pending:
                return self._send(409, {"error": "Review all flagged items first",
                                        "pending": pending})
            rows = finalize_file(os.path.join(rd, "answers.xlsx"),
                                 os.path.join(rd, "final.xlsx"), items)
            learned = memory.learn(t, rows)
            eng.audit.append(user["user_id"], "finalize",
                             {"run_id": run_id, "learned": learned,
                              "reviewer": user["name"], "username": user["username"]})
        return self._send(200, {"run_id": run_id, "questions": len(rows),
                                "learned": learned,
                                "download": f"/api/files/{run_id}/final.xlsx"})

    def _metrics(self, t):
        rd = tenant_dir(t, "runs")
        runs = finalized = 0
        if os.path.isdir(rd):
            for rid in os.listdir(rd):
                if os.path.isfile(os.path.join(rd, rid, "results.json")):
                    runs += 1
                if os.path.isfile(os.path.join(rd, rid, "final.xlsx")):
                    finalized += 1
        with LOCK:
            counters = dict(STATS)
        counters["uptime_seconds"] = int(time.time() - counters.pop("started"))
        counters["backups_kept"] = len(backup.archives())
        return self._send(200, {
            "process": counters,
            "workspace": {"name": t, "runs_on_disk": runs, "finalized_runs": finalized,
                          "members": len(auth.list_users(root(), t))},
        })

    def _audit_export(self, t):
        """The workspace audit log with its integrity result, for a customer request."""
        log = _engine(t).audit
        entries = deque(maxlen=1000)
        total = 0
        try:
            intact, bad = log.verify()
            with open(log.path) as f:
                for line in f:
                    if line.strip():
                        total += 1
                        entries.append(json.loads(line))
        except (OSError, ValueError):
            return self._send(500, {"error": "Audit log unreadable"})
        return self._send(200, {"workspace": t, "integrity": intact,
                                "first_bad_entry": bad or None, "total": total,
                                "returned": len(entries), "entries": list(entries)})

    def _health(self):
        checks = {}
        ok = True
        try:
            os.makedirs(root(), exist_ok=True)
            probe = os.path.join(root(), ".health-" + secrets.token_hex(4))
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            checks["data_writable"] = True
        except OSError as e:
            checks["data_writable"] = False
            ok = False
            checks["data_error"] = type(e).__name__
        try:
            home = _cli.HOME
            os.makedirs(home, exist_ok=True)
            probe = os.path.join(home, ".health-" + secrets.token_hex(4))
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            checks["engine_writable"] = True
        except OSError:
            checks["engine_writable"] = False
            ok = False
        try:
            auth.list_users(root(), "__health__")
            checks["users_readable"] = True
        except Exception:
            checks["users_readable"] = False
            ok = False
        sessions = auth.sessions_state(root())
        checks["sessions"] = sessions
        if sessions == "corrupt":
            ok = False
        stores = auth.stores_state(root())
        checks["user_stores"] = stores
        if stores != "ok":
            ok = False
        checks["ai_check"] = _verify_mod.provider()["mode"]
        return self._send(200 if ok else 503, {"ok": ok, "checks": checks,
                                              "version": self.server_version})

    def _workspace(self, t, user):
        """What the console shows: documents on file and recent runs."""
        pd = tenant_dir(t, "policies")
        policies = sorted(os.listdir(pd)) if os.path.isdir(pd) else []
        entries = []
        rd = tenant_dir(t, "runs")
        if os.path.isdir(rd):
            # Run ids are random hex, so directory order means nothing: sort by the
            # time the run finished and only then keep the newest 25.
            for rid in os.listdir(rd):
                if not re.fullmatch(r"[0-9a-f]{32}", rid):
                    continue
                rp = os.path.join(rd, rid, "results.json")
                if not os.path.isfile(rp):
                    continue
                try:
                    with open(rp) as f:
                        results = json.load(f)
                except (ValueError, OSError):
                    continue
                entries.append({"run_id": rid, "created": os.path.getmtime(rp),
                                "questions": len(results),
                                "needs_review": sum(1 for r in results if r.get("needs_review")),
                                "verify_failed": sum(1 for r in results if str(r.get("verification", ""))
                                                     .startswith(("fail:", "error:"))),
                                "verify_passed": sum(1 for r in results
                                                     if r.get("verification") == "pass"),
                                "finalized": os.path.isfile(os.path.join(rd, rid, "final.xlsx"))})
        entries.sort(key=lambda r: r["created"], reverse=True)
        runs = entries[:25]
        info = _verify_mod.provider()
        return self._send(200, {"workspace": t, "policies": policies, "runs": runs,
                                "user": self._public(user),
                                "ai_check": {"provider": info["effective"], "mode": info["mode"],
                                             "local_only": info["local_only"], "error": info["error"]}})

    def _run(self, t):
        files = parse_multipart(self.headers.get("Content-Type", ""), self._body())
        if len(files) != 1:
            raise ValueError("Upload exactly one questionnaire file")
        name, data = files[0]
        ext = os.path.splitext(name)[1].lower()
        if ext not in Q_EXT:
            raise ValueError("Questionnaire must be .xlsx, .docx or .csv")
        pol = tenant_dir(t, "policies")
        policies = sorted(os.listdir(pol)) if os.path.isdir(pol) else []
        if not policies:
            raise ValueError("Upload policy documents first")
        run_id = uuid.uuid4().hex
        rd = tenant_dir(t, "runs", run_id)
        os.makedirs(rd)
        try:
            qpath = os.path.join(rd, "input" + ext)
            with open(qpath, "wb") as f:
                f.write(data)
            with _tlock(t):
                _verify_mod.reset_stats()
                qs = read_questions(qpath)
                if not qs:
                    raise ValueError("No questions found in the file")
                eng = _engine(t)
                for p in policies:
                    eng.ingest(os.path.join(pol, p))
                results = _answer_all(eng, t, qs)
                write_answers(os.path.join(rd, "answers.xlsx"), results)
            with open(os.path.join(rd, "results.json"), "w") as f:
                json.dump(results, f, default=str)
        except Exception:
            shutil.rmtree(rd, ignore_errors=True)  # a failed run leaves no partial data behind
            raise
        with LOCK:
            STATS["runs"] += 1
            STATS["answers"] += len(results)
        review = sum(1 for r in results if r["needs_review"])
        v = _verify_mod.summarize(results)
        if v["status"] == "failed":
            print("verify degraded:", json.dumps({"mode": v["mode"], "error": v["error"],
                                                  "failures": v["failures"]}),
                  file=sys.stderr, flush=True)
        return self._send(200, {"run_id": run_id, "questions": len(results),
                                "answered": len(results) - review, "needs_review": review,
                                "verify": v,
                                "download": f"/api/files/{run_id}/answers.xlsx"})


def _maintenance_loop():
    """Daily snapshot + retention sweep. Failures are logged, never fatal."""
    interval = int(os.environ.get("EP_BACKUP_INTERVAL", "86400"))
    while True:
        try:
            if os.environ.get("EP_BACKUP_DISABLE") != "1":
                path = backup.snapshot(root(),
                                       keep=int(os.environ.get("EP_BACKUP_KEEP", "7")))
                print("backup written:", os.path.basename(path), file=sys.stderr, flush=True)
            purged = backup.purge_old_runs(root())
            if purged:
                print("retention removed %d run(s)" % len(purged), file=sys.stderr, flush=True)
        except Exception as e:
            print("maintenance failed:", type(e).__name__, file=sys.stderr, flush=True)
        time.sleep(max(300, interval))


def serve(port=8080, host="127.0.0.1"):
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.hits = {}
    srv.hits_lock = threading.Lock()
    srv.daemon_threads = True
    return srv


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    ap.add_argument("--host", default="0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    ap.add_argument("--no-backup", action="store_true")
    a = ap.parse_args()
    if not os.environ.get("EP_ADMIN_TOKEN"):
        raise SystemExit("Set EP_ADMIN_TOKEN first")
    if len(os.environ["EP_ADMIN_TOKEN"]) < 16:
        print("WARNING: EP_ADMIN_TOKEN is shorter than 16 characters", file=sys.stderr, flush=True)
    if not a.no_backup:
        threading.Thread(target=_maintenance_loop, daemon=True).start()
    print(f"Evidence Engine API on http://{a.host}:{a.port}")
    serve(a.port, a.host).serve_forever()


if __name__ == "__main__":
    main()
