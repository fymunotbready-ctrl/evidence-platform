"""Evidence Engine web API (standard library only).

Run: EP_ADMIN_TOKEN=... python3 -m server.app --port 8080

Every request is authenticated as a named user of one workspace. A session
(browser cookie or bearer token) carries the identity; approve/reject/edit is
recorded against that identity, so a reviewer cannot type someone else's name.
"""
import hashlib
import io
import json
import os
import zipfile
import re
import secrets
import shutil
import sys
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from core import agent as _agent_mod
from core.ingest import SUPPORTED
from server import auth, backup, billing, drive, ui
from modules.cybersecurity import memory
from modules.cybersecurity import cli as _cli
from modules.cybersecurity.cli import _engine, _answer_all
from core import verify as _verify_mod
from modules.cybersecurity.questionnaire import read_questions, write_answers, finalize as finalize_file

TENANT_RE = re.compile(r"^[a-z0-9-]{1,40}$")
MAX_BODY = 20 * 1024 * 1024
Q_EXT = (".xlsx", ".xls", ".docx", ".csv", ".pdf")
LOCK = threading.Lock()
LOGLOCK = threading.Lock()
DEMO_TENANT = "demo"
DEMO_USER = "demo"
DEMO_MARKER = "demo_seed.json"
DEMO_MANAGED_BY = "evidence-platform-demo"
_DEMO_LOCK = threading.Lock()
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


def demo_enabled():
    """Public demo routes are opt-in: they bypass sign-in for the demo tenant."""
    return os.environ.get("EP_DEMO", "").strip().lower() in ("1", "true", "yes", "on")


_DEMO_POLICIES = {
    "security_policy.md": """# Encryption
All customer data is encrypted at rest with AES-256 and in transit with TLS 1.2 or higher.

# Access control
Access follows least privilege and is reviewed quarterly. Multi-factor authentication is required for all employees and contractors.

# Backups
Production database backups run daily, are encrypted, and are retained for 30 days.

# Incident response
Security incidents are triaged within one hour, and affected customers are notified within 72 hours.

# Hosting
Production is hosted in AWS eu-west-1 in a single-tenant account.

# Vendors
Subprocessors are reviewed annually and listed on the public trust page.
""",
    "access_control.md": """# Accounts
Accounts are unique to one person. Shared accounts are not permitted.

# Reviews
Privileged access is reviewed every quarter by the workspace owner.

# Offboarding
Access is revoked within one business day of an employee leaving the company.
""",
}

_DEMO_QUESTIONS = [
    "Do you encrypt customer data at rest?",
    "Is multi-factor authentication required for employees?",
    "How long are backups retained?",
    "Do you notify customers after a security incident?",
    "Where is production hosted?",
    "Do you have a public bug bounty program?",
    "Are you SOC 2 Type II certified?",
]


def _demo_marker_path():
    return tenant_dir(DEMO_TENANT, DEMO_MARKER)


def _demo_meta():
    path = _demo_marker_path()
    try:
        with open(path) as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def _demo_owned():
    """Only a marker written by demo mode may be reset or replaced."""
    meta = _demo_meta()
    if meta.get("managed_by") == DEMO_MANAGED_BY:
        return True
    # Adopt markers written before the ownership field was added, but only
    # when the run they point at actually exists.
    run_id = meta.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        return False
    return os.path.isfile(tenant_dir(DEMO_TENANT, "runs", run_id, "results.json"))


def _demo_guard():
    """Refuse to touch a workspace named demo unless demo mode created it."""
    if os.path.isdir(tenant_dir(DEMO_TENANT)) and not _demo_owned():
        raise PermissionError(
            "Workspace 'demo' exists but was not created by demo mode; "
            "refusing to overwrite it. Use a dedicated EP_DATA directory.")


def _demo_reset_locked():
    """Remove the demo tenant. The caller holds _DEMO_LOCK."""
    _demo_guard()
    auth.delete_sessions_for(root(), DEMO_TENANT)
    shutil.rmtree(tenant_dir(DEMO_TENANT), ignore_errors=True)
    shutil.rmtree(os.path.join(_cli.HOME, DEMO_TENANT), ignore_errors=True)
    try:
        os.remove(memory._path(DEMO_TENANT))
    except OSError:
        pass
    try:
        os.remove(auth.users_path(root(), DEMO_TENANT))
    except OSError:
        pass


def _demo_seed(force=False):
    """Create a small, repeatable demo tenant with a run waiting for review."""
    with _DEMO_LOCK:
        _demo_guard()
        marker = _demo_marker_path()
        if not force and os.path.isfile(marker):
            meta = _demo_meta()
            try:
                hours = float(os.environ.get("EP_DEMO_RESET_HOURS", "24"))
            except ValueError:
                hours = 24.0
            age = time.time() - float(meta.get("seeded_at") or 0)
            if (meta.get("managed_by") == DEMO_MANAGED_BY and meta.get("run_id")
                    and (hours <= 0 or age < hours * 3600)):
                return meta["run_id"]

        os.makedirs(root(), exist_ok=True)
        _demo_reset_locked()
        os.makedirs(tenant_dir(DEMO_TENANT), exist_ok=True)
        billing.ensure(root(), DEMO_TENANT)
        # Claim the workspace before creating files. If seeding fails halfway,
        # the next request can safely reset its own partial data.
        with open(marker, "w") as f:
            json.dump({"managed_by": DEMO_MANAGED_BY, "seeded_at": 0,
                       "run_id": ""}, f)
        user = auth.get_user(root(), DEMO_TENANT, DEMO_USER)
        if not user:
            auth.create_user(root(), DEMO_TENANT, DEMO_USER, "reviewer",
                             "Demo Reviewer", auth.new_password())
        else:
            if user.get("disabled"):
                auth.set_disabled(root(), DEMO_TENANT, DEMO_USER, False)
            if user.get("role") != "reviewer":
                auth.set_role(root(), DEMO_TENANT, DEMO_USER, "reviewer")
        # The demo session is issued directly, so enroll the account to satisfy
        # the normal MFA gate on reviewer actions.
        if not auth.mfa_enrolled(root(), DEMO_TENANT, DEMO_USER):
            secret = auth.mfa_setup(root(), DEMO_TENANT, DEMO_USER)
            auth.mfa_verify_setup(root(), DEMO_TENANT, DEMO_USER,
                                  auth.totp_code(secret))

        policy_dir = tenant_dir(DEMO_TENANT, "policies")
        os.makedirs(policy_dir, exist_ok=True)
        for name, text in _DEMO_POLICIES.items():
            with open(os.path.join(policy_dir, name), "w") as f:
                f.write(text)

        eng = _engine(DEMO_TENANT)
        for name in sorted(_DEMO_POLICIES):
            eng.ingest(os.path.join(policy_dir, name))
        results = []
        for question in _DEMO_QUESTIONS:
            result = eng.ask(question)
            try:
                from modules.cybersecurity import frameworks as _fw
                result["frameworks"] = _fw.tag(result["question"], result["answer"])
            except Exception:
                result["frameworks"] = []
            results.append(result)

        run_id = uuid.uuid4().hex
        rd = tenant_dir(DEMO_TENANT, "runs", run_id)
        os.makedirs(rd, exist_ok=True)
        write_answers(os.path.join(rd, "answers.xlsx"), results)
        with open(os.path.join(rd, "results.json"), "w") as f:
            json.dump(results, f, default=str)
        with open(marker, "w") as f:
            json.dump({"managed_by": DEMO_MANAGED_BY, "run_id": run_id,
                       "seeded_at": time.time()}, f)
        eng.audit.append("system", "demo_seed", {"run_id": run_id,
                                                 "questions": len(results)})
        return run_id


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


def _source_stem(rd):
    """The questionnaire's name without its extension, for the Drive export."""
    try:
        with open(os.path.join(rd, "meta.json")) as f:
            name = str(json.load(f).get("name") or "")
    except (OSError, ValueError, AttributeError):
        name = ""
    # The export name is read by the customer, so it keeps the source name as it
    # was written (spaces and the em dash included). drive.safe_name() only
    # strips path-like parts; the upload rule that replaces characters would
    # turn "q — 2026" into "q___2026".
    stem = os.path.splitext(drive.safe_name(name))[0]
    return stem or "questionnaire"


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


def base_url_is_https():
    """True when EP_BASE_URL is configured with an https origin."""
    return (os.environ.get("EP_BASE_URL") or "").strip().lower().startswith("https://")


def request_is_https(headers=None):
    """Whether a request should be treated as HTTPS.

    EP_BASE_URL makes the secure-cookie decision explicit for deployments
    behind a proxy or in local tests; X-Forwarded-Proto remains supported.
    """
    if base_url_is_https():
        return True
    headers = headers or {}
    return str(headers.get("X-Forwarded-Proto") or "").lower() == "https"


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
        if self._is_https():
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
            tok = authz[7:].strip()
            if tok.startswith("epk_"):
                user = self._resolve_api_key(tok)
            else:
                user = auth.resolve_session(root(), tok)
        if user is None:
            token = self._cookie_token()
            if not token:
                try:
                    q = parse_qs(urlparse(self.path).query)
                    token = (q.get("token") or [None])[0]
                except Exception:
                    token = None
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
        if auth.requires_mfa(user["role"], user) and not auth.mfa_enrolled(
                root(), user["workspace"], user["username"]):
            self._send(403, {"error": "MFA enrollment is required for this role",
                             "mfa_required": True, "mfa_setup": "/api/mfa/setup",
                             "enforcement": auth.mfa_enforcement()})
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

    def _is_https(self):
        return request_is_https(self.headers)

    def _cookie(self, token, max_age):
        bits = ["%s=%s" % (COOKIE, token), "Path=/", "HttpOnly",
                "SameSite=Strict", "Max-Age=%d" % max_age]
        if self._is_https():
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
        if self.path.startswith("/scim/v2/"):
            return self._do_SCIM("GET")
        try:
            return self._do_GET()
        except PermissionError as e:
            return self._send(403, {"error": str(e)})
        except Exception as e:
            return self._fail(e)

    def _do_SCIM(self, method):
        # path: /scim/v2/{workspace}/...
        parts = self.path.split("?", 1)[0].strip("/").split("/")
        # parts: scim, v2, workspace, ...
        if len(parts) < 4:
            return self._send(404, {"error": "Not found"})
        workspace = parts[2]
        if not TENANT_RE.match(workspace):
            return self._send(404, {"error": "Not found"})
        subpath = "/" + "/".join(parts[3:])
        # auth via scim token
        authz = self.headers.get("Authorization", "")
        tok = authz[7:].strip() if authz.startswith("Bearer ") else None
        import server.scim as SCIM
        expected = SCIM.get_token(root(), workspace)
        if not expected or not tok or not secrets.compare_digest(expected, tok):
            return self._send(401, {"error": "Invalid SCIM token"})
        body = None
        if method in ("POST", "PATCH", "PUT"):
            try:
                body = json.loads(self._body() or b"{}")
            except ValueError:
                return self._send(400, {"error": "Body must be JSON"})
        norm = "/scim/v2" + "/" + "/".join(parts[3:])
        status, obj = SCIM.handle(root(), workspace, method, norm, body, tok)
        if status == 204:
            return self._send(204, raw=b"")
        return self._send(status, obj)

    def _do_GET(self):
        if self.path.startswith("/trust/") or self.path.startswith("/api/trust/"):
            return self._trust(self.path)
        if self.path.startswith("/api/published/"):
            ws = self.path[len("/api/published/"):].split("?")[0].strip("/")
            if TENANT_RE.match(ws):
                return self._published_list(ws)
        _vr = self.path.split("?", 1)[0]
        for _prefix in ("/value/", "/value-report/", "/report/"):
            if _vr.startswith(_prefix):
                ws = _vr[len(_prefix):].strip("/")
                if TENANT_RE.match(ws):
                    return self._value_page(ws)

        route = self.path.split("?", 1)[0]
        if route == "/demo":
            return self._demo_start()
        if route == "/samples.zip":
            return self._samples_zip()
        if route == "/app":
            return self._send(200, raw=ui.PAGE.encode(), ctype="text/html; charset=utf-8",
                              headers={"Content-Security-Policy": ui.CSP})
        if route == "/privacy":
            return self._send(200, raw=ui.privacy().encode(), ctype="text/html; charset=utf-8",
                              headers={"Content-Security-Policy": ui.CSP})
        if route == "/terms":
            return self._send(200, raw=ui.terms().encode(), ctype="text/html; charset=utf-8",
                              headers={"Content-Security-Policy": ui.CSP})
        if route in ("/", "/index.html"):
            # The public front door is the marketing page in every deployment;
            # the console lives at /app so a stranger can read pricing and start
            # a free trial without an admin.
            return self._send(200, raw=ui.landing(demo=demo_enabled()).encode(),
                              ctype="text/html; charset=utf-8",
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
        if self.path.startswith("/api/sso/oidc/"):
            if self.path.startswith("/api/sso/oidc/start"):
                return self._sso_oidc_start()
            if self.path.startswith("/api/sso/oidc/callback"):
                return self._sso_oidc_callback()
            return self._send(404, {"error": "Not found"})
        user = self._auth()
        if not user:
            return self._send(401, {"error": "Sign in first"})
        t = user["workspace"]
        if self.path == "/api/billing":
            return self._billing_get(t, user)
        if self.path == "/api/workspace":
            return self._workspace(t, user)
        if self.path == "/api/policies/changes":
            return self._policy_changes(t)
        if self.path == "/api/connectors":
            import server.connectors as C
            return self._send(200, {"connectors": C.list_connectors()})
        if self.path == "/api/connectors/google/status":
            if not self._need("reviewer"):
                return
            return self._google_status(t)
        if self.path.startswith("/api/connectors/google/files"):
            if not self._need("reviewer"):
                return
            return self._google_files(t)
        if self.path == "/api/api-keys":
            if not self._need("admin"):
                return
            return self._api_keys_list(self._tenant())
        if self.path == "/api/webhooks":
            if not self._need("admin"):
                return
            return self._webhooks_list(self._tenant())
        if self.path == "/api/sso/config":
            if not self._need("admin"):
                return
            return self._sso_config_get(self._tenant())
        if self.path == "/api/scim/token":
            if not self._need("admin"):
                return
            return self._scim_token_get(self._tenant())
        if self.path == "/api/federation":
            if not self._need("admin"):
                return
            return self._federation_get(self._tenant())
        if self.path == "/api/approvals":
            if not self._need("admin"):
                return
            return self._approvals_get(self._tenant())
        if self.path == "/api/llm/config":
            if not self._need("admin"):
                return
            return self._llm_config_get(self._tenant())
        rd = re.fullmatch(r"/api/runs/([0-9a-f]{32})/diff/([0-9a-f]{32})", self.path)
        if rd:
            return self._run_diff(t, rd.group(1), rd.group(2))
        if self.path == "/api/mfa/status":
            user = self._auth()
            if not user:
                return self._send(401, {"error": "Sign in first"})
            return self._send(200, auth.mfa_status(root(), user["workspace"],
                                                   user["username"], user["role"]) or {})
        if self.path == "/api/mfa/policy":
            return self._send(200, {
                "enforcement": auth.mfa_enforcement(),
                "privileged_roles": list(auth.PRIVILEGED_ROLES),
                "bootstrap": {"setup": "/api/mfa/setup",
                              "verify": "/api/mfa/verify"}})
        if self.path == "/api/sessions":
            user = self._auth()
            if not user:
                return self._send(401, {"error": "Sign in first"})
            if auth.at_least(user["role"], "admin"):
                sessions = auth.list_sessions(root(), user["workspace"])
            else:
                sessions = auth.list_sessions(root(), user["workspace"], user["username"])
            return self._send(200, {"sessions": sessions})
        _MFA_RECOVERY_GET = {"/api/mfa/recovery-codes", "/api/mfa/recovery_codes",
                             "/api/mfa/recovery", "/api/mfa/backup-codes",
                             "/api/mfa/backup_codes", "/api/mfa/recovery-codes/status",
                             "/api/mfa/recovery_codes/status", "/api/mfa/recovery/status"}
        if self.path in _MFA_RECOVERY_GET:
            user = self._auth()
            if not user:
                return self._send(401, {"error": "Sign in first"})
            return self._mfa_recovery_status(user)
        if self.path == "/api/users":
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._send(200, {"users": auth.list_users(root(), t)})
        if self.path == "/api/metrics":
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._metrics(t)
        if self.path.split("?", 1)[0] in ("/api/value", "/api/value-report", "/api/value_report", "/api/report"):
            return self._value_report(t)
        if self.path == "/api/audit":
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._audit_export(t)
        rv = re.fullmatch(r"/api/runs/([0-9a-f]{32})/review", self.path.split("?", 1)[0])
        if rv:
            return self._review_list(t, rv.group(1))
        rm = re.fullmatch(r"/api/runs/([0-9a-f]{32})/meta", self.path.split("?", 1)[0])
        if rm:
            return self._run_meta_get(t, rm.group(1))
        sn = re.fullmatch(r"/api/runs/([0-9a-f]{32})/snapshot", self.path)
        if sn:
            return self._run_snapshot(t, sn.group(1))
        sq = re.fullmatch(r"/api/runs/([0-9a-f]{32})/sme-questions", self.path)
        if sq:
            return self._sme_questions_get(t, sq.group(1))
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
        if self.path.startswith("/scim/v2/"):
            return self._do_SCIM("POST")
        return self._do_POST()

    def _do_POST(self):
        try:
            if self.path == "/api/stripe/webhook":
                return self._stripe_webhook()
            if self.path == "/api/login":
                return self._login()
            if self.path == "/api/workspaces":
                return self._create_workspace()
            if self.path == "/api/access-request":
                return self._access_request()
            if self.path.split("?", 1)[0] == "/api/concierge/run":
                return self._concierge_run()
            if self.path == "/api/signup":
                return self._signup()
            if self.path in ("/api/password-reset/request", "/api/auth/password-reset/request"):
                return self._password_reset_request()
            if self.path in ("/api/password-reset/confirm", "/api/auth/password-reset/confirm", "/api/password-reset"):
                return self._password_reset_confirm()
            if self.path == "/api/sso/header/login":
                return self._sso_header_login()
            user = self._auth()
            if not user:
                return self._send(401, {"error": "Sign in first"})
            if self._csrf_blocked():
                return
            t = user["workspace"]
            if self.path == "/api/connectors/google/connect":
                if not self._need("reviewer"):
                    return
                return self._google_connect(t, user)
            if self.path == "/api/billing/checkout":
                if not self._need("admin"):
                    return
                return self._billing_checkout(t, user)
            if self.path == "/api/billing/portal":
                if not self._need("admin"):
                    return
                return self._billing_portal(t, user)
            if self.path == "/api/logout":
                return self._logout(user)
            if self.path == "/api/sessions/revoke":
                return self._sessions_revoke(user)
            if self.path == "/api/sessions/revoke-all":
                return self._sessions_revoke(user, all_sessions=True)
            if self.path == "/api/me/password":
                return self._change_password(user)
            if self.path == "/api/mfa/setup":
                return self._mfa_setup(user)
            if self.path == "/api/mfa/verify":
                return self._mfa_verify(user)
            if self.path == "/api/mfa/disable":
                return self._mfa_disable(user)
            _MFA_RECOVERY_POST = {"/api/mfa/recovery-codes", "/api/mfa/recovery_codes",
                                  "/api/mfa/recovery", "/api/mfa/backup-codes",
                                  "/api/mfa/backup_codes", "/api/mfa/recovery-codes/generate",
                                  "/api/mfa/recovery_codes/generate", "/api/mfa/recovery/generate",
                                  "/api/mfa/backup-codes/generate", "/api/mfa/backup_codes/generate",
                                  "/api/mfa/recovery-codes/regenerate", "/api/mfa/recovery/regenerate"}
            if self.path in _MFA_RECOVERY_POST:
                return self._mfa_recovery_generate(user)
            if self.path == "/api/policies":
                if not self._need("reviewer"):
                    return
                return self._upload_policies(t)
            if self.path == "/api/policies/accept":
                if not self._need("reviewer"):
                    return
                return self._accept_policies(t)
            if self.path == "/api/connectors/import":
                if not self._need("reviewer"):
                    return
                return self._connector_import(t)
            if self.path == "/api/connectors/push":
                if not self._need("reviewer"):
                    return
                return self._connector_push(t)
            if self.path == "/api/sso/config":
                if not self._need("admin"):
                    return
                return self._sso_config_set(self._tenant())
            if self.path == "/api/scim/token":
                if not self._need("admin"):
                    return
                return self._scim_token_rotate(self._tenant())
            if self.path == "/api/federation":
                if not self._need("admin"):
                    return
                return self._federation_set(self._tenant())
            if self.path == "/api/approvals":
                if not self._need("admin"):
                    return
                return self._approvals_set(self._tenant())
            tp = re.fullmatch(r"/api/trust/([a-z0-9][a-z0-9-]{0,39})/(publish|unpublish)",
                              self.path.split("?", 1)[0])
            if tp:
                if not self._need("admin"):
                    return
                return self._trust_publish(tp.group(1), tp.group(2), user)
            if self.path == "/api/llm/config":
                if not self._need("admin"):
                    return
                return self._llm_config_set(self._tenant())
            sq = re.fullmatch(r"/api/runs/([0-9a-f]{32})/sme-questions", self.path)
            if sq:
                if not self._need("reviewer"):
                    return
                return self._sme_questions_set(self._tenant(), sq.group(1))
            if self.path == "/api/api-keys":
                if not self._need("admin"):
                    return
                return self._api_keys_create(self._tenant())
            if self.path == "/api/webhooks":
                if not self._need("admin"):
                    return
                return self._webhooks_create(self._tenant())
            if self.path == "/api/previews":
                if not self._need("reviewer"):
                    return
                return self._preview_create(t)
            if self.path == "/api/agent/questionnaires":
                if not self._need("reviewer"):
                    return
                return self._run(t, agent=True)
            if self.path == "/api/questionnaires":
                if not self._need("reviewer"):
                    return
                return self._run(t)
            fz = re.fullmatch(r"/api/runs/([0-9a-f]{32})/finalize", self.path)
            if fz:
                if not self._need("reviewer"):
                    return
                return self._finalize(t, fz.group(1), user)
            ba = re.fullmatch(r"/api/runs/([0-9a-f]{32})/review/bulk-approve", self.path.split("?", 1)[0])
            if ba:
                if not self._need("reviewer"):
                    return
                return self._review_bulk_approve(t, ba.group(1), user)
            mm = re.fullmatch(r"/api/runs/([0-9a-f]{32})/meta", self.path.split("?", 1)[0])
            if mm:
                if not self._need("reviewer"):
                    return
                return self._run_meta_set(t, mm.group(1), user)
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
        except billing.QuotaExceeded as e:
            return self._send(402, {"error": str(e), "plan": e.plan, "kind": e.kind,
                                    "upgrade": "/api/billing/checkout"})
        except PermissionError as e:
            return self._send(403, {"error": str(e)})
        except drive.DriveError as e:
            # A Drive failure is the caller's to fix: reconnect or pick another file.
            return self._send(400, {"error": str(e)})
        except (ValueError, RuntimeError) as e:
            return self._send(400, {"error": str(e)})
        except KeyError:
            return self._send(404, {"error": "Not found"})
        except Exception as e:
            return self._fail(e)

    def do_PATCH(self):
        self._begin()
        if self._limited():
            return
        if self.path.startswith("/scim/v2/"):
            return self._do_SCIM("PATCH")
        self._send(405, {"error": "Method not allowed"})

    def do_DELETE(self):
        self._begin()
        if self._limited():
            return
        if self.path.startswith("/scim/v2/"):
            return self._do_SCIM("DELETE")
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
        if self.path == "/api/connectors/google":
            if not self._need("reviewer"):
                return
            return self._google_disconnect(user["workspace"], user)
        ak = re.fullmatch(r"/api/api-keys/([A-Za-z0-9_-]+)", self.path)
        if ak:
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._api_keys_delete(user["workspace"], ak.group(1))
        wh = re.fullmatch(r"/api/webhooks/([A-Za-z0-9_-]+)", self.path)
        if wh:
            if not auth.at_least(user["role"], "admin"):
                return self._send(403, {"error": "Admins only"})
            return self._webhooks_delete(user["workspace"], wh.group(1))
        pv = re.fullmatch(r"/api/previews/([0-9a-f]{32})", self.path)
        if pv:
            if not self._need("reviewer"):
                return
            return self._preview_delete(user["workspace"], pv.group(1))
        _MFA_RECOVERY_DEL = {"/api/mfa/recovery-codes", "/api/mfa/recovery_codes",
                             "/api/mfa/recovery", "/api/mfa/backup-codes",
                             "/api/mfa/backup_codes"}
        if self.path in _MFA_RECOVERY_DEL:
            return self._mfa_recovery_invalidate(user)
        m = re.fullmatch(r"/api/sessions/([0-9a-f]{64})", self.path)
        if m:
            return self._sessions_revoke_one(user, m.group(1))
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
    def _resolve_api_key(self, token):
        import hashlib
        digest = hashlib.sha256(token.encode()).hexdigest()
        path = os.path.join(root(), "api_keys.json")
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        rec = data.get(digest)
        if not rec:
            return None
        # resolve user account
        u = auth.get_user(root(), rec["workspace"], rec["username"])
        if not u or u["disabled"]:
            return None
        return {"workspace": rec["workspace"], "user_id": u["id"],
                "username": u["username"], "name": u["name"], "role": rec.get("role", u["role"])}

    def _public(self, user):
        return {"username": user["username"], "name": user["name"],
                "role": user["role"], "workspace": user["workspace"],
                "demo": bool(demo_enabled() and user["workspace"] == DEMO_TENANT)}

    def _demo_start(self):
        """Create or reuse the seeded demo workspace and sign the visitor in."""
        if not demo_enabled():
            return self._send(404, {"error": "Not found"})
        if not _allow(self.server, "demo:" + self._ip(),
                      int(os.environ.get("EP_RATE_DEMO", "120")), 3600):
            return self._send(429, {"error": "Too many demo starts; try again later"})
        query = parse_qs(urlparse(self.path).query)
        force = str((query.get("reset") or [""])[0]).lower() in ("1", "true", "yes", "on")
        _demo_seed(force=force)
        user = auth.get_user(root(), DEMO_TENANT, DEMO_USER)
        if not user or user.get("disabled"):
            raise RuntimeError("Demo workspace is unavailable")
        user = dict(user)
        user["workspace"] = DEMO_TENANT
        user["user_id"] = user["id"]
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), user, ttl_hours * 3600)
        return self._send(303, raw=b"", ctype="text/plain; charset=utf-8", headers={
            "Location": "/app",
            "Set-Cookie": self._cookie(token, ttl_hours * 3600)})

    def _samples_zip(self):
        """Serve a zip of the bundled sample questionnaire + sample policies."""
        samples_dir = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "samples")
        if not os.path.isdir(samples_dir):
            return self._send(404, {"error": "Samples not available"})
        buf = io.BytesIO()
        names = ["security_policy.md", "questionnaire.csv", "my_questionnaire.csv"]
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in names:
                p = os.path.join(samples_dir, name)
                if os.path.isfile(p):
                    zf.write(p, arcname=name)
        data = buf.getvalue()
        if not data:
            return self._send(404, {"error": "Samples not available"})
        return self._send(200, raw=data, ctype="application/zip",
                          headers={"Content-Disposition":
                                   'attachment; filename="evidence-samples.zip"'})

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
        mfa_code = str(body.get("mfa_code") or body.get("totp") or body.get("recovery_code")
                      or body.get("recovery") or body.get("backup_code") or body.get("backup") or "").strip()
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
        # MFA gate: password alone is not enough for an enrolled account.
        u = auth.get_user(root(), ws, user["username"])
        used_recovery = False
        if u and u.get("mfa_enabled"):
            secret = auth.get_mfa_secret(root(), ws, user["username"])
            ok_mfa = bool(mfa_code) and auth.verify_totp(secret, mfa_code)
            used_recovery = False
            if not ok_mfa and mfa_code:
                used_recovery = auth.consume_recovery_code(root(), ws, user["username"], mfa_code)
                ok_mfa = used_recovery
            if not ok_mfa:
                return self._send(401, {"error": "MFA code required or invalid",
                                        "mfa_required": True})
        if used_recovery:
            self._audit(user, "mfa_recovery_code_used", {})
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
        if not self._billing_exempt(user["workspace"]):
            if billing.trial_expired(root(), user["workspace"]):
                plan = billing.active_plan(root(), user["workspace"])
                return self._send(402, {"error":
                                        "Your free trial has ended. Upgrade in Billing to add users.",
                                        "plan": plan, "kind": "seats"})
            used = len(auth.list_users(root(), user["workspace"]))
            plan = billing.active_plan(root(), user["workspace"])
            cap = billing.allowance(root(), user["workspace"])["seats"]
            if used >= cap:
                return self._send(402, {"error":
                                        "Your %s plan includes %d seats. Upgrade in Billing to add more."
                                        % (plan.title(), cap),
                                        "plan": plan, "kind": "seats"})
        body = json.loads(self._body() or b"{}")
        created, password = auth.create_user(root(), user["workspace"],
                                             body.get("username", ""),
                                             body.get("role", "viewer"),
                                             body.get("name"), None,
                                             body.get("email"))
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

    def _sessions_revoke(self, user, all_sessions=False):
        # POST /api/sessions/revoke signs out other sessions; the /revoke-all
        # alias also ends the caller's session.  One-off revocation is DELETE.
        keep = None if all_sessions else self._session_digest()
        count = auth.revoke_sessions(root(), user["workspace"],
                                     user["username"], keep_digest=keep)
        return self._send(200, {"revoked": count})

    def _session_digest(self):
        token = self._cookie_token()
        authz = self.headers.get("Authorization", "")
        if authz.startswith("Bearer "):
            token = authz[7:].strip()
        return hashlib.sha256(token.encode()).hexdigest() if token else None

    def _sessions_revoke_one(self, user, digest):
        target = auth.get_session(root(), user["workspace"], digest)
        if not target or (target.get("username") != user["username"]
                          and not auth.at_least(user["role"], "admin")):
            return self._send(404, {"error": "Session not found"})
        if not auth.revoke_session_digest(root(), digest):
            return self._send(404, {"error": "Session not found"})
        return self._send(200, {"revoked": 1})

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
        billing.ensure(root(), name)
        user = {"workspace": name, "user_id": created["id"], "username": owner,
                "name": owner_name, "role": "admin"}
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), user, ttl_hours * 3600)
        return self._send(200 if existing else 201,
                          {"workspace": name, "token": token, "migrated": existing,
                           "admin_user": owner, "password": password,
                           "expires_in": ttl_hours * 3600,
                           "note": "The password is shown once; the token is a sign-in session"})

    def _signup(self):
        """Self-serve workspace creation: no admin token, rate-limited per IP."""
        ip = self._ip()
        if not _allow(self.server, "signup:" + ip, int(os.environ.get("EP_RATE_SIGNUP", "5")), 3600):
            return self._send(429, {"error": "Too many signups from this address; wait"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        name = str(body.get("workspace") or body.get("name") or "").strip().lower()
        if not TENANT_RE.match(name):
            raise ValueError("Invalid workspace name (a-z, 0-9, hyphen; max 40)")
        if os.path.isdir(tenant_dir(name)) and auth.list_users(root(), name):
            return self._send(409, {"error": "Workspace exists; sign in instead"})
        username = str(body.get("username") or "owner").strip().lower()
        owner_name = str(body.get("name_display") or body.get("display_name") or username).strip()[:60]
        password = body.get("password")
        if password is None:
            password = auth.new_password()
        if not isinstance(password, str) or len(password) < 10:
            raise ValueError("password must be at least 10 characters")
        with LOCK:
            active = [u for u in auth.list_users(root(), name)
                      if u["role"] == "admin" and not u["disabled"]]
            if active:
                return self._send(409, {"error": "Workspace exists; sign in instead"})
            created, issued = auth.create_user(root(), name, username, "admin", owner_name, password,
                                              body.get("email") if isinstance(body, dict) else None)
            os.makedirs(tenant_dir(name, "policies"), exist_ok=True)
            # Seed a starter policy so the first run reaches "aha".
            starter = tenant_dir(name, "policies", "security_policy.md")
            if not os.path.exists(starter):
                with open(starter, "w") as f:
                    f.write("# Security Policy (starter)\n\n"
                            "All customer data is encrypted at rest with AES-256 and in transit with TLS 1.2+.\n"
                            "Access is role-based; MFA is required for all employees.\n"
                            "Production runs in AWS eu-west-1 in a single-tenant account.\n"
                            "Database backups run daily and are retained for 30 days.\n"
                            "We do not operate a public bug bounty program.\n")
        billing.ensure(root(), name)
        user = {"workspace": name, "user_id": created["id"], "username": username,
                "name": owner_name, "role": "admin"}
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), user, ttl_hours * 3600)
        self._audit(user, "signup", {"username": username})
        return self._send(201, {"workspace": name, "username": username,
                                "password": issued if password is None else None,
                                "session": token, "user": self._public(user),
                                "note": "Save your password; it cannot be retrieved"},
                          headers={"Set-Cookie": self._cookie(token, ttl_hours * 3600)})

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

    def _mfa_setup(self, user):
        import urllib.parse
        secret = auth.mfa_setup(root(), user["workspace"], user["username"])
        issuer = "EvidencePlatform"
        account = "%s:%s" % (user["workspace"], user["username"])
        otpauth = ("otpauth://totp/%s?secret=%s&issuer=%s&algorithm=SHA1&digits=6&period=30"
                   % (urllib.parse.quote(account), secret, urllib.parse.quote(issuer)))
        return self._send(200, {"secret": secret, "otpauth_uri": otpauth})

    def _mfa_verify(self, user):
        body = json.loads(self._body() or b"{}")
        ok = auth.mfa_verify_setup(root(), user["workspace"], user["username"],
                                  body.get("code") or body.get("mfa_code") or "")
        if not ok:
            return self._send(400, {"error": "Invalid MFA code"})
        auth.revoke_sessions(root(), user["workspace"], user["username"],
                            keep_digest=self._session_digest())
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        new_token = auth.issue_session(root(), user, ttl_hours * 3600)
        self._audit(user, "mfa_enabled", {})
        return self._send(200, {"enabled": True, "session": new_token}, headers={
            "Set-Cookie": self._cookie(new_token, ttl_hours * 3600)})

    def _mfa_disable(self, user):
        body = json.loads(self._body() or b"{}")
        ok = auth.mfa_disable(root(), user["workspace"], user["username"],
                              body.get("password") or body.get("current_password") or "",
                              body.get("code") or body.get("mfa_code") or "")
        if not ok:
            return self._send(400, {"error": "Could not disable MFA (check password and code)"})
        auth.revoke_sessions(root(), user["workspace"], user["username"],
                            keep_digest=self._session_digest())
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        new_token = auth.issue_session(root(), user, ttl_hours * 3600)
        self._audit(user, "mfa_disabled", {})
        return self._send(200, {"disabled": True, "session": new_token}, headers={
            "Set-Cookie": self._cookie(new_token, ttl_hours * 3600)})

    def _mfa_recovery_generate(self, user):
        ip = self._ip()
        if not _allow(self.server, "mfa-recovery-gen-ip:" + ip,
                      int(os.environ.get("EP_RATE_MFA_RECOVERY_IP",
                          os.environ.get("EP_RATE_MFA_RECOVERY",
                          os.environ.get("EP_RATE_MFA_RECOVERY_GENERATE", "10")))), 900):
            return self._send(429, {"error": "Too many MFA recovery requests; wait 15 minutes"})
        if not _allow(self.server, "mfa-recovery-gen-user:" + user["workspace"] + ":" + user["username"],
                      int(os.environ.get("EP_RATE_MFA_RECOVERY_USER",
                          os.environ.get("EP_RATE_MFA_RECOVERY_ACCOUNT",
                          os.environ.get("EP_RATE_MFA_RECOVERY", "5")))), 900):
            return self._send(429, {"error": "Too many MFA recovery requests; wait 15 minutes"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        # Re-authentication is mandatory for issuing new recovery codes.
        pw = body.get("password") or body.get("current_password") or ""
        users = auth._read_json(auth.users_path(root(), user["workspace"]), {})
        rec = users.get(user["username"])
        if not pw or not rec or not auth.check_password(pw, rec.get("pw")):
            return self._send(403, {"error": "Current password is required"})
        secret = auth.get_mfa_secret(root(), user["workspace"], user["username"])
        if secret:
            code = body.get("code") or body.get("mfa_code") or ""
            if not code or not auth.verify_totp(secret, code):
                return self._send(403, {"error": "MFA code is required"})
        elif auth.mfa_enrolled(root(), user["workspace"], user["username"]):
            return self._send(403, {"error": "MFA is required"})
        action = str(body.get("action") or body.get("op") or "").lower()
        if action in ("invalidate", "clear", "delete", "revoke", "reset"):
            return self._mfa_recovery_invalidate(user, body)
        if "invalidate" in body or "clear" in body or "revoke" in body:
            return self._mfa_recovery_invalidate(user, body)
        count = body.get("count", body.get("n", body.get("num", 10)))
        codes = auth.generate_recovery_codes(root(), user["workspace"],
                                            user["username"], count=count)
        self._audit(user, "mfa_recovery_codes_generated",
                    {"count": len(codes)})
        return self._send(200, {"codes": codes, "recovery_codes": codes,
                                "backup_codes": codes, "count": len(codes)})

    def _mfa_recovery_status(self, user):
        n = auth.recovery_codes_remaining(root(), user["workspace"], user["username"])
        return self._send(200, {"count": n, "recovery_codes": n,
                                "recovery_codes_remaining": n,
                                "recovery_codes_count": n, "backup_codes": n,
                                "backup_codes_remaining": n})

    def _mfa_recovery_invalidate(self, user, body=None):
        ip = self._ip()
        if not _allow(self.server, "mfa-recovery-inv-ip:" + ip,
                      int(os.environ.get("EP_RATE_MFA_RECOVERY_IP",
                          os.environ.get("EP_RATE_MFA_RECOVERY",
                          os.environ.get("EP_RATE_MFA_RECOVERY_INVALIDATE", "10")))), 900):
            return self._send(429, {"error": "Too many MFA recovery requests; wait 15 minutes"})
        if body is None:
            try:
                body = json.loads(self._body() or b"{}")
            except ValueError:
                body = {}
        if not isinstance(body, dict):
            body = {}
        pw = body.get("password") or body.get("current_password") or ""
        users = auth._read_json(auth.users_path(root(), user["workspace"]), {})
        rec = users.get(user["username"])
        if not pw or not rec or not auth.check_password(pw, rec.get("pw")):
            return self._send(403, {"error": "Current password is required"})
        auth.invalidate_recovery_codes(root(), user["workspace"], user["username"])
        self._audit(user, "mfa_recovery_codes_invalidated", {})
        return self._send(200, {"invalidated": True, "count": 0,
                                "recovery_codes": 0, "backup_codes": 0})

    def _send_email(self, to, subject, body):
        host = os.environ.get("EP_SMTP_HOST")
        if not host:
            return False
        import smtplib
        from email.message import EmailMessage
        port = int(os.environ.get("EP_SMTP_PORT", "587"))
        user = os.environ.get("EP_SMTP_USER")
        password = os.environ.get("EP_SMTP_PASS")
        sender = os.environ.get("EP_SMTP_FROM") or user or "noreply@localhost"
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        try:
            if os.environ.get("EP_SMTP_SSL") == "1":
                with smtplib.SMTP_SSL(host, port, timeout=15) as s:
                    if user and password:
                        s.login(user, password)
                    s.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=15) as s:
                    if os.environ.get("EP_SMTP_TLS", "1") != "0":
                        s.starttls()
                    if user and password:
                        s.login(user, password)
                    s.send_message(msg)
            return True
        except Exception as e:
            print("email send failed:", type(e).__name__, file=sys.stderr, flush=True)
            return False

    def _password_reset_request(self):
        ip = self._ip()
        if not _allow(self.server, "reset-req:" + ip,
                      int(os.environ.get("EP_RATE_PASSWORD_RESET",
                          os.environ.get("EP_RATE_RESET",
                          os.environ.get("EP_RATE_PASSWORD_RESET_IP", "5")))), 900):
            return self._send(429, {"error": "Too many reset requests; wait 15 minutes"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        if not isinstance(body, dict):
            body = {}
        ws = str(body.get("workspace") or "").strip()
        username = str(body.get("username") or "").strip().lower()
        email = body.get("email")
        if not isinstance(email, str):
            email = None
        if not TENANT_RE.match(ws):
            return self._send(200, {"requested": True})
        # resolve username from email when provided
        if not username and email:
            username = auth.find_user_by_email(root(), ws, email) or ""
        # Throttle by the requested account identifier (resolved username, or
        # the supplied email/username when no account matches) so the response
        # cannot be used to enumerate which accounts exist: an unknown
        # identifier consumes the same budget as a real one.
        acct_id = username or (email.strip().lower() if isinstance(email, str) else "")
        if acct_id:
            account_key = "reset-req-acct:%s:%s" % (ws, acct_id)
            if not _allow(self.server, account_key,
                          int(os.environ.get("EP_RATE_PASSWORD_RESET_ACCOUNT",
                              os.environ.get("EP_RATE_RESET_ACCOUNT",
                              os.environ.get("EP_RATE_PASSWORD_RESET_USER", "3")))), 900):
                return self._send(429, {"error": "Too many reset requests for this account; wait 15 minutes"})
        token = None
        if username:
            token = auth.create_password_reset(root(), ws, username)
        recipient = None
        if token and username:
            u = auth.get_user(root(), ws, username)
            recipient = (u or {}).get("email") or (email if isinstance(email, str) else None)
        if token and recipient:
            base = os.environ.get("EP_PUBLIC_URL") or ""
            link = (base.rstrip("/") + "/?reset_token=" + token) if base else token
            self._send_email(recipient, "Password reset",
                            "Use this token to reset your password (valid 1 hour):\n\n" + token +
                            "\n\nOr open: " + link)
        resp = {"requested": True}
        # Only in explicitly enabled dev mode: returning the token lets a local
        # flow complete without SMTP. Never by default, even when SMTP is unset,
        # so a misconfigured production never leaks a reset token.
        if token and os.environ.get("EP_PASSWORD_RESET_DEV") == "1":
            resp["token"] = token
        return self._send(200, resp)

    def _password_reset_confirm(self):
        ip = self._ip()
        if not _allow(self.server, "reset-confirm:" + ip,
                      int(os.environ.get("EP_RATE_PASSWORD_RESET_CONFIRM",
                          os.environ.get("EP_RATE_RESET_CONFIRM",
                          os.environ.get("EP_RATE_PASSWORD_RESET_CONFIRM_IP", "10")))), 900):
            return self._send(429, {"error": "Too many reset attempts; wait 15 minutes"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        if not isinstance(body, dict):
            body = {}
        token = str(body.get("token") or body.get("reset_token") or "").strip()
        new_password = body.get("new_password") or body.get("password")
        if new_password is not None and not isinstance(new_password, str):
            new_password = str(new_password)
        if not token or not new_password:
            return self._send(400, {"error": "token and new_password are required"})
        ok = auth.confirm_password_reset(root(), token, new_password)
        if not ok:
            return self._send(400, {"error": "Invalid or expired reset token"})
        return self._send(200, {"reset": True})

    def _policy_hashes(self, t):
        import hashlib
        d = tenant_dir(t, "policies")
        stored = {}
        hp = os.path.join(d, ".hashes.json")
        if os.path.isfile(hp):
            try:
                with open(hp) as f:
                    stored = json.load(f)
            except (ValueError, OSError):
                stored = {}
        cur = {}
        for name in self._policy_files(t):
            p = os.path.join(d, name)
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
            cur[name] = h.hexdigest()
        return stored, cur

    def _policy_changes(self, t):
        stored, cur = self._policy_hashes(t)
        new = sorted(n for n in cur if n not in stored)
        deleted = sorted(n for n in stored if n not in cur)
        changed = sorted(n for n in cur if n in stored and stored[n] != cur[n])
        unchanged = sorted(n for n in cur if n in stored and stored[n] == cur[n])
        return self._send(200, {"new": new, "changed": changed,
                                "deleted": deleted, "unchanged": unchanged})

    def _accept_policies(self, t):
        _stored, cur = self._policy_hashes(t)
        d = tenant_dir(t, "policies")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, ".hashes.json"), "w") as f:
            json.dump(cur, f, sort_keys=True)
        return self._send(200, {"accepted": len(cur)})

    def _run_diff(self, t, a, b):
        def load(rid):
            p = tenant_dir(t, "runs", rid, "results.json")
            if not os.path.isfile(p):
                return None
            with open(p) as f:
                return json.load(f)
        ra, rb = load(a), load(b)
        if ra is None or rb is None:
            return self._send(404, {"error": "Run not found"})
        # Match by question text (normalized).
        def key(r):
            return " ".join(str(r.get("question", "")).lower().split())
        mb = {key(r): r for r in rb}
        out = []
        for r in ra:
            o = mb.get(key(r))
            if o is None:
                out.append({"question": r.get("question"), "change": "removed",
                            "before": r.get("answer"), "after": None})
                continue
            if (str(r.get("answer", "")) != str(o.get("answer", ""))
                    or r.get("needs_review") != o.get("needs_review")
                    or r.get("verification") != o.get("verification")):
                out.append({"question": r.get("question"), "change": "changed",
                            "before": r.get("answer"), "after": o.get("answer"),
                            "before_status": r.get("verification"),
                            "after_status": o.get("verification")})
        for r in rb:
            if key(r) not in {key(x) for x in ra}:
                out.append({"question": r.get("question"), "change": "added",
                            "before": None, "after": r.get("answer")})
        return self._send(200, {"from": a, "to": b, "changes": out,
                                "total": len(out)})

    def _sso_config_get(self, t):
        p = tenant_dir(t, "sso.json")
        cfg = {}
        if os.path.isfile(p):
            try:
                with open(p) as f:
                    cfg = json.load(f)
            except (ValueError, OSError):
                cfg = {}
        return self._send(200, {"config": cfg})

    def _sso_config_set(self, t):
        body = json.loads(self._body() or b"{}")
        # store only safe fields
        cfg = {k: body.get(k) for k in ("mode", "issuer", "client_id", "redirect_uri", "enabled")
               if body.get(k) is not None}
        p = tenant_dir(t, "sso.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump(cfg, f, sort_keys=True)
        return self._send(200, {"config": cfg})

    def _scim_token_get(self, t):
        import server.scim as SCIM
        tok = SCIM.get_token(root(), t)
        return self._send(200, {"token": tok, "configured": bool(tok)})

    def _scim_token_rotate(self, t):
        import server.scim as SCIM
        tok = SCIM.set_token(root(), t)
        return self._send(200, {"token": tok})

    def _sso_header_login(self):
        if os.environ.get("EP_TRUST_SSO_HEADER") != "1":
            return self._send(403, {"error": "Trusted-header SSO disabled (set EP_TRUST_SSO_HEADER=1)"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        ws = str(body.get("workspace", "")).strip()
        if not TENANT_RE.match(ws):
            raise ValueError("Invalid workspace")
        remote = (self.headers.get("X-Remote-User") or self.headers.get("Remote-User") or "").strip()
        if not remote:
            return self._send(401, {"error": "No remote user header"})
        username = remote.lower().split("@", 1)[0]
        if not auth.USER_RE.match(username):
            username = "user-" + username[:20]
        user = auth.get_user(root(), ws, username)
        if not user:
            created, _pw = auth.create_user(root(), ws, username, "reviewer", remote, None, remote if "@" in remote else None)
            user = created
        if user.get("disabled"):
            return self._send(403, {"error": "Account disabled"})
        u = {"workspace": ws, "user_id": user["id"], "username": username,
             "name": user.get("name", username), "role": user.get("role", "reviewer")}
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), u, ttl_hours * 3600)
        return self._send(200, {"session": token, "user": self._public(u)},
                          headers={"Set-Cookie": self._cookie(token, ttl_hours * 3600)})

    def _oidc_cfg(self, t):
        p = tenant_dir(t, "sso.json")
        cfg = {}
        if os.path.isfile(p):
            try:
                with open(p) as f:
                    cfg = json.load(f)
            except (ValueError, OSError):
                cfg = {}
        return cfg

    def _raw_cookie(self, name, value, max_age, secure=False):
        bits = ["%s=%s" % (name, value), "Path=/", "HttpOnly",
                "SameSite=Lax", "Max-Age=%d" % max_age]
        if secure or self._is_https():
            bits.append("Secure")
        return "; ".join(bits)

    def _redirect(self, location, cookies=None):
        self.send_response(302)
        self.send_header("Location", location)
        for c in (cookies or []):
            self.send_header("Set-Cookie", c)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _cookie_value(self, name):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return None

    def _oidc_discovery(self, issuer):
        url = issuer.rstrip("/") + "/.well-known/openid-configuration"
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                return json.load(r)
        except Exception:
            return {}

    def _sso_oidc_start(self):
        from urllib.parse import urlencode, urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        ws = (qs.get("workspace", [""])[0] or "").strip()
        if not TENANT_RE.match(ws):
            return self._send(400, {"error": "Invalid workspace"})
        cfg = self._oidc_cfg(ws)
        if cfg.get("mode") != "oidc" or not cfg.get("enabled"):
            return self._send(400, {"error": "OIDC SSO not enabled for this workspace"})
        issuer = (cfg.get("issuer") or "").strip()
        client_id = (cfg.get("client_id") or "").strip()
        if not issuer or not client_id:
            return self._send(400, {"error": "OIDC issuer and client_id required"})
        redirect_uri = (cfg.get("redirect_uri") or "").strip()
        if not redirect_uri:
            host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
            scheme = "https" if self._is_https() else "http"
            redirect_uri = "%s://%s/api/sso/oidc/callback" % (scheme, host.split(",")[0].strip())
        disc = self._oidc_discovery(issuer)
        auth_ep = disc.get("authorization_endpoint") or (issuer.rstrip("/") + "/authorize")
        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(24)
        import base64 as _b64
        verifier = secrets.token_urlsafe(64)
        challenge = _b64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        url = auth_ep + "?" + urlencode(params)
        secure = self._is_https()
        cookies = [
            self._raw_cookie("ep_oidc_state", state, 600, secure),
            self._raw_cookie("ep_oidc_ws", ws, 600, secure),
            self._raw_cookie("ep_oidc_nonce", nonce, 600, secure),
            self._raw_cookie("ep_oidc_cv", verifier, 600, secure),
            self._raw_cookie("ep_oidc_ru", redirect_uri, 600, secure),
        ]
        return self._redirect(url, cookies)

    def _sso_oidc_callback(self):
        import urllib.request
        from urllib.parse import urlparse, parse_qs, urlencode
        qs = parse_qs(urlparse(self.path).query)
        error = qs.get("error", [None])[0]
        if error:
            desc = qs.get("error_description", [error])[0]
            return self._redirect("/?sso_error=" + urllib.parse.quote(desc))
        code = qs.get("code", [None])[0]
        state = qs.get("state", [None])[0]
        if not code or not state:
            return self._send(400, {"error": "Missing code or state"})
        st = self._cookie_value("ep_oidc_state")
        ws = self._cookie_value("ep_oidc_ws")
        nonce = self._cookie_value("ep_oidc_nonce")
        verifier = self._cookie_value("ep_oidc_cv")
        redirect_uri = self._cookie_value("ep_oidc_ru")
        if not st or not secrets.compare_digest(st, state) or not ws or not TENANT_RE.match(ws):
            return self._send(400, {"error": "Invalid or expired SSO state"})
        cfg = self._oidc_cfg(ws)
        if cfg.get("mode") != "oidc" or not cfg.get("enabled"):
            return self._send(400, {"error": "OIDC SSO not enabled"})
        issuer = (cfg.get("issuer") or "").strip()
        client_id = (cfg.get("client_id") or "").strip()
        client_secret = (cfg.get("client_secret") or "").strip()
        if not redirect_uri:
            host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
            scheme = "https" if self._is_https() else "http"
            redirect_uri = "%s://%s/api/sso/oidc/callback" % (scheme, host.split(",")[0].strip())
        disc = self._oidc_discovery(issuer)
        token_ep = disc.get("token_endpoint") or (issuer.rstrip("/") + "/token")
        userinfo_ep = disc.get("userinfo_endpoint") or (issuer.rstrip("/") + "/userinfo")
        # exchange code
        body = {"grant_type": "authorization_code", "code": code,
                "redirect_uri": redirect_uri, "client_id": client_id,
                "code_verifier": verifier or ""}
        if client_secret:
            body["client_secret"] = client_secret
        try:
            data = urllib.parse.urlencode(body).encode()
            req = urllib.request.Request(token_ep, data=data,
                                        headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=15) as r:
                tokens = json.load(r)
        except Exception as e:
            return self._redirect("/?sso_error=" + urllib.parse.quote("Token exchange failed"))
        access_token = tokens.get("access_token")
        if not access_token:
            return self._redirect("/?sso_error=" + urllib.parse.quote("No access token"))
        # Optional nonce check against the (unverified) id_token payload. We do
        # not trust it for identity; userinfo is authoritative. A mismatch still
        # aborts the flow.
        idt = tokens.get("id_token")
        if idt and idt.count(".") == 2 and nonce:
            try:
                import base64 as _b64
                seg = idt.split(".")[1]
                seg += "=" * (-len(seg) % 4)
                payload = json.loads(_b64.urlsafe_b64decode(seg))
                if payload.get("nonce") is not None and not secrets.compare_digest(
                        str(payload.get("nonce")), str(nonce)):
                    return self._redirect("/?sso_error=" + urllib.parse.quote("OIDC nonce mismatch"))
            except Exception:
                pass
        # userinfo (authoritative)
        info = {}
        try:
            req = urllib.request.Request(userinfo_ep, headers={"Authorization": "Bearer " + access_token})
            with urllib.request.urlopen(req, timeout=15) as r:
                info = json.load(r)
        except Exception:
            info = {}
        if not info:
            return self._redirect("/?sso_error=" + urllib.parse.quote("No user info"))
        # map user
        import re as _re
        email = info.get("email")
        subject = str(info.get("sub") or info.get("id") or email or "user")
        if email:
            base = str(email).split("@", 1)[0]
        else:
            base = subject
        base = _re.sub(r"[^a-z0-9._-]", "", str(base).lower())
        if not base or not base[0].isalnum():
            base = "user-" + base
        base = base[:32]
        if not auth.USER_RE.match(base):
            base = "user-" + secrets.token_hex(4)
        username = base
        user = auth.get_user(root(), ws, username)
        if not user:
            try:
                created, _pw = auth.create_user(root(), ws, username, "reviewer",
                                                info.get("name") or (email or username), None, email)
                user = created
            except Exception:
                # username collision: append suffix
                username = (base[:24] + "-" + secrets.token_hex(3))[:32]
                created, _pw = auth.create_user(root(), ws, username, "reviewer",
                                                info.get("name") or (email or username), None, email)
                user = created
        if user.get("disabled"):
            return self._redirect("/?sso_error=" + urllib.parse.quote("Account disabled"))
        u = {"workspace": ws, "user_id": user["id"], "username": username,
             "name": user.get("name", username), "role": user.get("role", "reviewer")}
        ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
        token = auth.issue_session(root(), u, ttl_hours * 3600)
        secure = self._is_https()
        cookies = [self._cookie(token, ttl_hours * 3600)]
        # clear oidc cookies
        for name in ("ep_oidc_state", "ep_oidc_ws", "ep_oidc_nonce", "ep_oidc_cv", "ep_oidc_ru"):
            cookies.append(self._raw_cookie(name, "", 0, secure))
        return self._redirect("/", cookies)

    def _required_approvals(self, t):
        p = tenant_dir(t, "approvals.json")
        try:
            with open(p) as f:
                return max(1, int(json.load(f).get("required", 1)))
        except (OSError, ValueError):
            return 1

    def _llm_config_get(self, t):
        p = tenant_dir(t, "llm.json")
        cfg = {}
        if os.path.isfile(p):
            try:
                with open(p) as f:
                    cfg = json.load(f)
            except (ValueError, OSError):
                cfg = {}
        return self._send(200, {"config": cfg})

    def _llm_config_set(self, t):
        body = json.loads(self._body() or b"{}")
        cfg = {k: body.get(k) for k in ("provider", "url", "model", "key", "local_only")
               if body.get(k) is not None}
        p = tenant_dir(t, "llm.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump(cfg, f, sort_keys=True)
        os.chmod(p, 0o600)
        return self._send(200, {"config": cfg})

    def _approvals_get(self, t):
        return self._send(200, {"required": self._required_approvals(t)})

    def _approvals_set(self, t):
        body = json.loads(self._body() or b"{}")
        n = int(body.get("required", 1))
        n = max(1, min(10, n))
        p = tenant_dir(t, "approvals.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump({"required": n}, f)
        return self._send(200, {"required": n})

    def _api_keys_list(self, t):
        path = os.path.join(root(), "api_keys.json")
        data = {}
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        out = []
        for digest, rec in data.items():
            if rec.get("workspace") != t:
                continue
            out.append({"id": rec["id"], "name": rec["name"], "role": rec["role"],
                        "username": rec["username"], "created": rec.get("created")})
        return self._send(200, {"keys": out})

    def _api_keys_create(self, t):
        import hashlib, secrets
        body = json.loads(self._body() or b"{}")
        name = str(body.get("name") or "api-key").strip()[:60]
        role = body.get("role", "reviewer")
        if role not in ("admin", "reviewer", "viewer"):
            raise ValueError("role must be admin, reviewer or viewer")
        username = str(body.get("username") or self._auth()["username"]).strip().lower()
        key = "epk_" + secrets.token_urlsafe(32)
        digest = hashlib.sha256(key.encode()).hexdigest()
        kid = secrets.token_hex(6)
        rec = {"id": kid, "name": name, "role": role, "username": username,
               "workspace": t, "created": int(time.time())}
        path = os.path.join(root(), "api_keys.json")
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        data[digest] = rec
        with open(path, "w") as f:
            json.dump(data, f, sort_keys=True)
        os.chmod(path, 0o600)
        return self._send(201, {"id": kid, "key": key, "note": "Shown once; store it safely"})

    def _api_keys_delete(self, t, kid):
        path = os.path.join(root(), "api_keys.json")
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return self._send(404, {"error": "Not found"})
        removed = False
        for digest in list(data):
            if data[digest].get("workspace") == t and data[digest].get("id") == kid:
                del data[digest]
                removed = True
        with open(path, "w") as f:
            json.dump(data, f, sort_keys=True)
        if not removed:
            return self._send(404, {"error": "Not found"})
        return self._send(200, {"deleted": kid})

    def _webhooks_list(self, t):
        p = tenant_dir(t, "webhooks.json")
        data = []
        if os.path.isfile(p):
            try:
                with open(p) as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = []
        out = []
        for h in data:
            out.append({"id": h.get("id"), "url": h.get("url"),
                        "events": h.get("events"), "created": h.get("created"),
                        "has_secret": bool(h.get("secret"))})
        return self._send(200, {"webhooks": out})

    def _webhooks_create(self, t):
        body = json.loads(self._body() or b"{}")
        url = str(body.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("url must be http(s)")
        events = body.get("events") or ["finalize"]
        import secrets
        wid = secrets.token_hex(6)
        secret = secrets.token_hex(32)
        hook = {"id": wid, "url": url, "events": events, "created": int(time.time()),
                "secret": secret}
        p = tenant_dir(t, "webhooks.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        existing = []
        if os.path.isfile(p):
            try:
                with open(p) as f:
                    existing = json.load(f)
            except (OSError, ValueError):
                existing = []
        existing.append(hook)
        with open(p, "w") as f:
            json.dump(existing, f, indent=2)
        os.chmod(p, 0o600)
        return self._send(201, {"id": wid, "url": url, "events": events,
                                "secret": secret,
                                "note": "Shown once; use it to verify X-EP-Signature"})

    def _webhooks_delete(self, t, wid):
        p = tenant_dir(t, "webhooks.json")
        if not os.path.isfile(p):
            return self._send(404, {"error": "Not found"})
        try:
            with open(p) as f:
                existing = json.load(f)
        except (OSError, ValueError):
            return self._send(404, {"error": "Not found"})
        new = [h for h in existing if h.get("id") != wid]
        if len(new) == len(existing):
            return self._send(404, {"error": "Not found"})
        with open(p, "w") as f:
            json.dump(new, f, indent=2)
        return self._send(200, {"deleted": wid})

    def _fire_webhooks(self, t, event, payload):
        p = tenant_dir(t, "webhooks.json")
        if not os.path.isfile(p):
            return
        try:
            with open(p) as f:
                hooks = json.load(f)
        except (OSError, ValueError):
            return
        import threading
        for h in hooks:
            if event not in (h.get("events") or []):
                continue
            threading.Thread(target=self._deliver_webhook,
                             args=(t, h, event, payload), daemon=True).start()

    def _deliver_webhook(self, t, hook, event, payload):
        import hmac, hashlib, urllib.request, time as _t
        url = hook.get("url")
        secret = hook.get("secret") or ""
        body = json.dumps({"event": event, "data": payload}).encode()
        ts = str(int(_t.time()))
        mac = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "EvidencePlatform-Webhook/1",
            "X-EP-Event": event,
            "X-EP-Timestamp": ts,
            "X-EP-Signature": "sha256=" + mac,
            "X-EP-Delivery": secrets.token_hex(8),
        }
        ok = False
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    if 200 <= getattr(resp, "status", 200) < 300:
                        ok = True
                        break
            except Exception:
                pass
            _t.sleep(2 ** attempt)
        if not ok:
            try:
                dl = tenant_dir(t, "webhook_failures.json")
                existing = []
                if os.path.isfile(dl):
                    try:
                        with open(dl) as f:
                            existing = json.load(f)
                    except (OSError, ValueError):
                        existing = []
                existing.append({"hook_id": hook.get("id"), "url": url,
                                "event": event, "failed_at": int(_t.time()),
                                "attempts": 3})
                existing = existing[-100:]
                with open(dl, "w") as f:
                    json.dump(existing, f)
                try:
                    os.chmod(dl, 0o600)
                except OSError:
                    pass
            except Exception:
                pass

    def _federation_get(self, t):
        import modules.cybersecurity.federated as FED
        return self._send(200, {"enabled": FED.enabled(t)})

    def _federation_set(self, t):
        body = json.loads(self._body() or b"{}")
        import modules.cybersecurity.federated as FED
        FED.set_enabled(t, bool(body.get("enabled")))
        return self._send(200, {"enabled": FED.enabled(t)})

    def _connector_import(self, t):
        import server.connectors as C
        body = json.loads(self._body() or b"{}")
        if body.get("connector") == "google_drive":
            return self._google_drive_import(t, body.get("params") or {})
        qs = C.pull(body.get("connector"), body.get("params"))
        return self._send(200, {"questions": qs, "count": len(qs)})

    def _google_drive_import(self, t, params):
        """Import Drive files through the same paths as a local upload.

        A policy document is validated and saved into tenants/<t>/policies/
        like _upload_policies(); a questionnaire opens the editable preview, so
        nothing is answered straight from Drive. Every import is audited with the
        Drive file ids and never with file contents.
        """
        import server.connectors as C
        import server.google_oauth as G
        if not G.configured():
            return self._send(501, {"error": "Google Drive is not configured"})
        user = self._auth()
        stored = G.load(root(), t)
        if not stored:
            return self._send(400, {"error": "Google Drive is not connected; connect it first"})
        files = C.pull("google_drive", params, G.access_token(root(), t))
        if not files:
            raise ValueError("No files found in Google Drive")
        kind = str(params.get("kind") or "").strip().lower()
        policies, questionnaires = [], []
        for f in files:
            ext = os.path.splitext(f["name"])[1].lower()
            if kind == "policy":
                policies.append(f)
            elif kind == "questionnaire":
                questionnaires.append(f)
            elif ext in Q_EXT:
                questionnaires.append(f)
            else:
                policies.append(f)
        # Validate everything before writing, so a rejected file leaves nothing.
        for f in policies:
            name = safe_name(f["name"])
            if not name or os.path.splitext(name)[1].lower() not in SUPPORTED:
                raise ValueError("Unsupported policy file: %s" % f["name"])
        if len(questionnaires) > 1:
            raise ValueError("Import one questionnaire at a time")
        out = {"connector": "google_drive"}
        if policies:
            d = tenant_dir(t, "policies")
            os.makedirs(d, exist_ok=True)
            for f in policies:
                try:
                    import core.atrest as _atrest
                    _data = _atrest.encrypt(f["data"])
                except Exception:
                    _data = f["data"]
                with open(os.path.join(d, safe_name(f["name"])), "wb") as fh:
                    fh.write(_data)
            out["saved"] = [safe_name(f["name"]) for f in policies]
        if questionnaires:
            f = questionnaires[0]
            out.update(self._preview_from_bytes(t, safe_name(f["name"]), f["data"]))
        self._audit(user, "drive.import", {
            "kind": kind or "auto",
            "file_ids": [f.get("drive_id") for f in files],
            "saved": len(policies), "preview": bool(questionnaires)})
        return self._send(200, out)

    def _connector_push(self, t):
        import server.connectors as C
        body = json.loads(self._body() or b"{}")
        if body.get("connector") == "google_drive":
            return self._google_drive_push(t, body.get("params") or {}, self._auth())
        res = C.push(body.get("connector"), body.get("params"), body.get("answers", []))
        return self._send(200, res)

    def _google_drive_push(self, t, params, user):
        """Upload a finalized run's export to Drive as a new file.

        The finalized workbook is the only thing that leaves the workspace, so a
        run still waiting on review is a 409: nothing is uploaded and no export
        is sent back to the customer automatically. The audit entry carries the
        run id, file id and Drive file name, never the workbook contents.
        """
        import server.drive as D
        import server.google_oauth as G
        if not G.configured():
            return self._send(501, {"error": "Google Drive is not configured"})
        if not G.load(root(), t):
            return self._send(400, {"error": "Google Drive is not connected; connect it first"})
        run_id = str(params.get("run_id") or "").strip()
        if not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError("Choose a finalized run to export to Google Drive")
        rd = tenant_dir(t, "runs", run_id)
        if not os.path.isfile(os.path.join(rd, "results.json")):
            return self._send(404, {"error": "Not found"})
        final = os.path.join(rd, "final.xlsx")
        if not os.path.isfile(final):
            return self._send(409, {"error": "Finalize the run before exporting it to Google Drive"})
        with open(final, "rb") as f:
            data = f.read()
        folder_id = str(params.get("folder_id") or "").strip() or None
        up = D.upload(G.access_token(root(), t),
                      "%s — answers.xlsx" % _source_stem(rd), data, folder_id)
        self._audit(user, "drive.push", {"run_id": run_id,
                                        "file_id": up["file_id"],
                                        "name": up["name"]})
        return self._send(200, {"uploaded": True, "file_id": up["file_id"],
                                "name": up["name"]})

    # --- Google Drive connector ---------------------------------------------
    def _google_not_configured(self):
        import server.google_oauth as G
        if G.configured():
            return False
        self._send(501, {"error": "Google Drive is not configured"})
        return True

    def _google_status(self, t):
        """The connection plus the consent URL the console's Connect opens.

        The URL carries only the public client id and the redirect a code comes
        back to; no token is ever returned here.
        """
        import server.google_oauth as G
        if self._google_not_configured():
            return
        out = G.status(root(), t)
        out["redirect"] = self._google_redirect()
        out["auth_url"] = G.auth_url(out["redirect"])
        return self._send(200, out)

    def _google_redirect(self):
        uri = (os.environ.get("EP_GOOGLE_REDIRECT_URI") or "").strip()
        if uri:
            return uri
        host = (self.headers.get("Host") or "").split(",")[0].strip()
        scheme = "https" if self._is_https() else "http"
        return "%s://%s/app" % (scheme, host) if host else ""

    def _google_files(self, t):
        """The files in one Drive folder, for the console's file browser."""
        import server.drive as D
        import server.google_oauth as G
        if self._google_not_configured():
            return
        if not G.load(root(), t):
            return self._send(400, {"error": "Google Drive is not connected; connect it first"})
        qs = parse_qs(urlparse(self.path).query)
        folder_id = (qs.get("folder_id") or [""])[0].strip()
        page = (qs.get("page_token") or [""])[0].strip() or None
        out = D.list_files(G.access_token(root(), t), folder_id, page_token=page)
        return self._send(200, out)

    def _google_connect(self, t, user):
        import server.google_oauth as G
        if self._google_not_configured():
            return
        body = json.loads(self._body() or b"{}")
        code = str(body.get("code") or "").strip()
        redirect = str(body.get("redirect") or "").strip()
        if not code or not redirect:
            raise ValueError("code and redirect are required")
        token = G.exchange(code, redirect)
        G.save(root(), t, token)
        self._audit(user, "drive.connect", {"account": token.get("account")})
        return self._send(200, G.status(root(), t))

    def _google_disconnect(self, t, user):
        import server.google_oauth as G
        if self._google_not_configured():
            return
        token = G.delete(root(), t)
        if token:
            self._audit(user, "drive.disconnect", {"account": token.get("account")})
        return self._send(200, {"connected": False, "disconnected": bool(token)})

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
            try:
                import core.atrest as _atrest
                data = _atrest.encrypt(data)
            except Exception:
                pass
            with open(os.path.join(d, name), "wb") as f:
                f.write(data)
        try:
            import modules.cybersecurity.memory as _mem
            _mem.mark_stale(t, [n for n, _ in files])
        except Exception:
            pass
        return self._send(200, {"saved": [n for n, _ in files]})

    def _sme_questions_get(self, t, run_id):
        p = tenant_dir(t, "runs", run_id, "results.json")
        if not os.path.isfile(p):
            return self._send(404, {"error": "Not found"})
        with open(p) as f:
            results = json.load(f)
        qs = []
        for r in results:
            if r.get("needs_review") and str(r.get("answer", "")).strip().lower().startswith("not found"):
                qs.append({"question": r.get("question"), "status": "open"})
        # merge saved answers
        sp = tenant_dir(t, "runs", run_id, "sme_answers.json")
        saved = {}
        if os.path.isfile(sp):
            try:
                with open(sp) as f:
                    saved = json.load(f)
            except (ValueError, OSError):
                saved = {}
        for q in qs:
            if q["question"] in saved:
                q["status"] = "answered"
                q["answer"] = saved[q["question"]]
        return self._send(200, {"run_id": run_id, "questions": qs})

    def _sme_questions_set(self, t, run_id):
        body = json.loads(self._body() or b"{}")
        qa = body.get("answers", {})
        sp = tenant_dir(t, "runs", run_id, "sme_answers.json")
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        existing = {}
        if os.path.isfile(sp):
            try:
                with open(sp) as f:
                    existing = json.load(f)
            except (ValueError, OSError):
                existing = {}
        existing.update(qa)
        with open(sp, "w") as f:
            json.dump(existing, f, sort_keys=True)
        # Append answered items as a policy snippet for future runs.
        if qa:
            d = tenant_dir(t, "policies")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "sme_answers.md"), "a") as f:
                for q, a in qa.items():
                    f.write(f"\nQ: {q}\nA: {a}\n")
        return self._send(200, {"saved": len(qa)})

    def _run_snapshot(self, t, run_id):
        p = tenant_dir(t, "runs", run_id, "results.json")
        if not os.path.isfile(p):
            return self._send(404, {"error": "Not found"})
        with open(p) as f:
            results = json.load(f)
        finalized = os.path.isfile(tenant_dir(t, "runs", run_id, "final.xlsx"))
        return self._send(200, {"run_id": run_id, "as_of": time.time(),
                                "finalized": finalized, "results": results})

    def _run_meta_path(self, t, run_id):
        return tenant_dir(t, "runs", run_id, "meta.json")

    def _run_meta_load(self, t, run_id):
        p = self._run_meta_path(t, run_id)
        if not os.path.isfile(p):
            return {}
        try:
            with open(p) as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (ValueError, OSError):
            return {}

    def _run_meta_get(self, t, run_id):
        rp = tenant_dir(t, "runs", run_id, "results.json")
        if not os.path.isfile(rp):
            return self._send(404, {"error": "Not found"})
        return self._send(200, {"run_id": run_id, "meta": self._run_meta_load(t, run_id)})

    def _run_meta_set(self, t, run_id, user):
        rp = tenant_dir(t, "runs", run_id, "results.json")
        if not os.path.isfile(rp):
            return self._send(404, {"error": "Not found"})
        body = json.loads(self._body() or b"{}")
        if not isinstance(body, dict):
            raise ValueError("Body must be a JSON object")
        meta = self._run_meta_load(t, run_id)
        if "due_date" in body:
            meta["due_date"] = body.get("due_date")
        if isinstance(body.get("categories"), dict):
            meta.setdefault("categories", {}).update(body["categories"])
        if isinstance(body.get("assignments"), dict):
            meta.setdefault("assignments", {}).update(body["assignments"])
        if isinstance(body.get("published"), list):
            meta["published"] = body["published"]
        with open(self._run_meta_path(t, run_id), "w") as f:
            json.dump(meta, f, sort_keys=True)
        self._audit(user, "run.meta", {"run_id": run_id})
        return self._send(200, {"run_id": run_id, "meta": meta})

    def _published_list(self, ws):
        # The public trust page lists only answers a named reviewer approved and
        # an admin then chose to publish. A flagged suggestion is never public.
        out = []
        try:
            state = {i["id"]: i for i in _engine(ws).queue.all()}
        except Exception:
            state = {}
        rd = tenant_dir(ws, "runs")
        if os.path.isdir(rd):
            for rid in os.listdir(rd):
                rp = os.path.join(rd, rid, "results.json")
                if not os.path.isfile(rp):
                    continue
                meta = self._run_meta_load(ws, rid)
                published = set(meta.get("published") or [])
                if not published:
                    continue
                try:
                    with open(rp) as f:
                        results = json.load(f)
                except (ValueError, OSError):
                    continue
                for r in results:
                    review_id = r.get("review_id")
                    if review_id not in published:
                        continue
                    item = state.get(review_id) or {}
                    if item.get("status") not in ("approved", "edited"):
                        continue
                    # The reviewer's decision lives in the queue, not in
                    # results.json, so the public page must show the reviewed
                    # text (an edit or approval), never the raw suggestion.
                    out.append({"run_id": rid, "question": r.get("question"),
                                "answer": (item.get("final_answer")
                                           or r.get("final_answer") or r.get("answer")),
                                "source": (r.get("citations") or [{}])[0].get("source")})
        return self._send(200, {"workspace": ws, "published": out})

    def _access_request(self):
        body = json.loads(self._body() or b"{}")
        if not isinstance(body, dict):
            return self._send(400, {"error": "Invalid body"})
        ws = str(body.get("workspace") or "").strip().lower()
        email = str(body.get("email") or "").strip()
        if not ws or not email:
            return self._send(400, {"error": "workspace and email required"})
        import os as _os
        base = os.path.join(root(), "access_requests")
        _os.makedirs(base, exist_ok=True)
        path = os.path.join(base, ws + ".jsonl")
        with open(path, "a") as f:
            f.write(json.dumps({"workspace": ws, "email": email,
                                "doc": body.get("doc"), "ts": time.time()}) + "\n")
        return self._send(200, {"ok": True,
                                "note": "Request recorded; no automated NDA or legal review is performed."})

    def _review_list(self, t, run_id):
        p = tenant_dir(t, "runs", run_id, "results.json")
        if not os.path.isfile(p):
            return self._send(404, {"error": "Not found"})
        with open(p) as f:
            results = json.load(f)
        state = {i["id"]: i for i in _engine(t).queue.all()}
        meta = self._run_meta_load(t, run_id)
        due = meta.get("due_date")
        overdue = False
        if due:
            try:
                overdue = (not os.path.isfile(tenant_dir(t, "runs", run_id, "final.xlsx"))
                           and time.time() > float(due))
            except (ValueError, TypeError):
                overdue = False
        out = []
        for r in results:
            rid = r.get("review_id")
            if not r.get("needs_review") or not rid:
                continue
            q = state.get(rid, {})
            cites = r.get("citations") or []
            first = cites[0] if cites else {}
            out.append({"review_id": rid, "question": r.get("question"),
                        "suggested_answer": r.get("answer"),
                        "confidence": r.get("confidence"),
                        "sources": [c.get("chunk_id") for c in cites],
                        "cited_source": first.get("source"),
                        "cited_passage": first.get("passage"),
                        "agent": r.get("agent"),
                        "automation": r.get("automation"),
                        "status": q.get("status", "pending"),
                        "reviewer": q.get("reviewer"),
                        "final_answer": q.get("final_answer"),
                        "category": (meta.get("categories") or {}).get(rid),
                        "assignee": (meta.get("assignments") or {}).get(rid),
                        "published": rid in set(meta.get("published") or [])})
        pending = sum(1 for i in out if i["status"] == "pending")
        finalized = os.path.isfile(tenant_dir(t, "runs", run_id, "final.xlsx"))
        return self._send(200, {"run_id": run_id, "items": out, "pending": pending,
                                "finalized": finalized, "due_date": due, "overdue": overdue})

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
                item = eng.queue.decide(item_id, status, reviewer, text,
                                       required=self._required_approvals(t))
            except KeyError:
                return self._send(404, {"error": "Not found"})
            eng.audit.append(user["user_id"], "review_" + status,
                             {"review_id": item_id, "reviewer": reviewer,
                              "username": user["username"]})
        return self._send(200, {"review_id": item_id, "status": item["status"],
                                "reviewer": reviewer,
                                "final_answer": item["final_answer"]})

    def _review_bulk_approve(self, t, run_id, user):
        rp = tenant_dir(t, "runs", run_id, "results.json")
        if not os.path.isfile(rp):
            return self._send(404, {"error": "Not found"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        if not isinstance(body, dict):
            raise ValueError("Body must be a JSON object")
        try:
            threshold = float(body.get("min_confidence", 0.8))
        except (TypeError, ValueError):
            raise ValueError("min_confidence must be a number")
        threshold = max(0.0, min(1.0, threshold))
        with open(rp) as f:
            results = json.load(f)
        review_ids = {r.get("review_id") for r in results if r.get("review_id")}
        eng = _engine(t)
        approved = []
        skipped = 0
        with _tlock(t):
            for item in eng.queue.all():
                if item["id"] not in review_ids or item.get("status") != "pending":
                    continue
                try:
                    c = float(item.get("confidence"))
                except (TypeError, ValueError):
                    c = 0.0
                if c < threshold:
                    skipped += 1
                    continue
                try:
                    it = eng.queue.decide(item["id"], "approved", user["name"],
                                          required=self._required_approvals(t))
                except KeyError:
                    continue
                eng.audit.append(user["user_id"], "review_approved",
                                 {"review_id": item["id"], "reviewer": user["name"],
                                  "username": user["username"], "bulk": True})
                approved.append(item["id"])
        return self._send(200, {"run_id": run_id, "approved": approved,
                                "approved_count": len(approved), "skipped": skipped,
                                "min_confidence": threshold})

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
            learned = memory.learn(t, rows, policy_root=tenant_dir(t, "policies"))
            reused = sum(1 for r in results if r.get("reused"))
            fed_learned = 0
            try:
                import modules.cybersecurity.federated as FED
                fed_learned = FED.contribute(t, rows)
            except Exception:
                fed_learned = 0
            eng.audit.append(user["user_id"], "finalize",
                             {"run_id": run_id, "learned": learned,
                              "reused": reused,
                              "federated_learned": fed_learned,
                              "reviewer": user["name"], "username": user["username"]})
            try:
                self._fire_webhooks(t, "finalize", {"run_id": run_id, "questions": len(rows),
                                                    "learned": learned})
            except Exception:
                pass
        return self._send(200, {"run_id": run_id, "questions": len(rows),
                                "learned": learned, "reused": reused,
                                "federated_learned": fed_learned,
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

    def _value_report(self, t):
        rd = tenant_dir(t, "runs")
        runs = 0
        questions = 0
        auto = 0
        reviewed = 0
        finalized = 0
        if os.path.isdir(rd):
            for rid in os.listdir(rd):
                rp = os.path.join(rd, rid, "results.json")
                if not os.path.isfile(rp):
                    continue
                try:
                    with open(rp) as f:
                        results = json.load(f)
                except (ValueError, OSError):
                    continue
                runs += 1
                if os.path.isfile(os.path.join(rd, rid, "final.xlsx")):
                    finalized += 1
                for r in results or []:
                    questions += 1
                    if r.get("needs_review"):
                        reviewed += 1
                    else:
                        auto += 1
        # Estimate: a manual answer takes ~10 minutes; an auto-draft that is
        # accepted as-is saves most of that, a routed draft still saves review time.
        estimated_minutes = auto * 9 + reviewed * 4
        return self._send(200, {
            "workspace": t,
            "runs": runs,
            "finalized_runs": finalized,
            "questions": questions,
            "auto_answered": auto,
            "reviewed": reviewed,
            "estimated_minutes_saved": estimated_minutes,
            "estimated_hours_saved": round(estimated_minutes / 60.0, 1),
            "estimate_note": "Estimate only: assumes ~10 minutes per question answered by hand."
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
        try:
            import server.backup as _backup_mod
            age = _backup_mod.latest_backup_age(root())
            checks["backup_age_seconds"] = None if age is None else round(age, 1)
            if age is not None:
                max_age = int(os.environ.get("EP_BACKUP_MAX_AGE_SECONDS",
                                            os.environ.get("EP_BACKUP_MAX_AGE", "93600")))
                checks["backup_fresh"] = age <= max_age
                if not checks["backup_fresh"]:
                    checks["backup_warning"] = "latest backup is older than threshold"
        except Exception as e:
            checks["backup_check_error"] = type(e).__name__
        checks["user_stores"] = stores
        if stores != "ok":
            ok = False
        checks["ai_check"] = _verify_mod.provider()["mode"]
        return self._send(200 if ok else 503, {"ok": ok, "checks": checks,
                                              "version": self.server_version})

    def _trust_publish(self, ws, action, user):
        """Explicitly add or remove one approved answer on the public trust page.

        Two gates stand between a reviewer and a public answer: the caller must
        be an admin, and the request must repeat the action name in `confirm`.
        That keeps a stray click, a replayed form post or an outsider from
        publishing, and it makes an unpublish just as deliberate as a publish.
        """
        if ws != user["workspace"]:
            return self._send(404, {"error": "Not found"})
        try:
            body = json.loads(self._body() or b"{}")
        except ValueError:
            raise ValueError("Body must be JSON")
        if not isinstance(body, dict):
            raise ValueError("Body must be a JSON object")
        if body.get("confirm") != action:
            raise ValueError("Publishing needs explicit confirmation: send "
                             "\"confirm\": \"%s\"" % action)
        review_id = str(body.get("review_id") or "").strip()
        if not re.fullmatch(r"[0-9a-f]{8}", review_id):
            raise ValueError("review_id must be an 8-character hex id")
        rd = tenant_dir(ws, "runs")
        if not os.path.isdir(rd):
            return self._send(404, {"error": "Not found"})
        for rid in sorted(os.listdir(rd)):
            rp = os.path.join(rd, rid, "results.json")
            if not os.path.isfile(rp):
                continue
            try:
                with open(rp) as f:
                    results = json.load(f)
            except (ValueError, OSError):
                continue
            if not any(r.get("review_id") == review_id for r in results):
                continue
            if action == "publish":
                state = {i["id"]: i for i in _engine(ws).queue.all()}
                if (state.get(review_id) or {}).get("status") not in ("approved", "edited"):
                    return self._send(400, {"error":
                                            "Only an answer a named reviewer approved can be published"})
            with _tlock(ws):
                meta = self._run_meta_load(ws, rid)
                published = [x for x in (meta.get("published") or []) if x != review_id]
                if action == "publish":
                    published.append(review_id)
                meta["published"] = published
                with open(self._run_meta_path(ws, rid), "w") as f:
                    json.dump(meta, f, sort_keys=True)
            self._audit(user, "trust." + action, {"run_id": rid, "review_id": review_id})
            return self._send(200, {
                "review_id": review_id, "run_id": rid, "workspace": ws,
                "published": action == "publish", "trust_url": "/trust/" + ws,
                "note": ("Anyone with the trust link can now read this answer."
                         if action == "publish" else
                         "This answer is no longer on the public trust page.")})
        return self._send(404, {"error": "Not found"})

    def _trust(self, path):
        ws = path.split("/", 3)[-1].split("?")[0].strip("/")
        if not TENANT_RE.match(ws):
            return self._send(404, {"error": "Not found"})
        if path.startswith("/api/trust/"):
            try:
                import modules.cybersecurity.memory as M
                mem = [m for m in M.load(ws) if not m.get("stale")]
            except Exception:
                mem = []
            return self._send(200, {"workspace": ws, "answers": mem})
        # HTML page
        html = ("<!doctype html><html><head><meta charset=utf-8><title>Trust Center - " + ws +
                "</title><style>body{font:15px system-ui;margin:40px auto;max-width:800px;color:#14171a}"
                "h1{font-size:22px}q{display:block;font-weight:600;margin:16px 0 4px}"
                ".a{background:#f7f9fa;padding:10px;border-left:3px solid #1f5f8b;white-space:pre-wrap}</style></head><body>"
                "<h1>Trust Center</h1><p>Public security answers for " + ws + ".</p>"
                "<div id=d>Loading...</div><script>fetch('/api/trust/" + ws + "').then(r=>r.json()).then(d=>{"
                "document.getElementById('d').innerHTML=d.answers.map(a=>'<q>'+a.question+'</q><div class=a>'+a.answer+'</div>').join('');"
                "});</script></body></html>")
        return self._send(200, raw=html.encode(), ctype="text/html; charset=utf-8")

    def _value_page(self, ws):
        html = ("<!doctype html><html><head><meta charset=utf-8><title>Value report - " + ws +
                "</title><style>body{font:15px system-ui;margin:40px auto;max-width:800px;color:#14171a}"
                "h1{font-size:22px} .kpi{display:inline-block;margin:12px 18px 12px 0;padding:12px 16px;"
                "border:1px solid #d9d9d9;border-radius:8px;min-width:120px} .kpi b{display:block;font-size:22px}"
                ".note{color:#666;font-size:13px;margin-top:16px}</style></head><body>"
                "<h1>Value report</h1><p>Workspace: " + ws + "</p><div id=d>Loading...</div>"
                "<script>fetch('/api/value-report').then(r=>r.json()).then(d=>{"
                "var ks=[['Runs',d.runs],['Questions',d.questions],['Auto-answered',d.auto_answered],"
                "['Reviewed',d.reviewed],['Finalized runs',d.finalized_runs],['Est. hours saved',d.estimated_hours_saved]]"
                ".map(function(k){return '<div class=kpi>'+k[0]+'<b>'+k[1]+'</b></div>';}).join('');"
                "document.getElementById('d').innerHTML=ks+'<p class=note>'+d.estimate_note+'</p>';"
                "}).catch(function(){document.getElementById('d').textContent='Sign in to view.';});</script>"
                "</body></html>")
        return self._send(200, raw=html.encode(), ctype="text/html; charset=utf-8")

    def _policy_files(self, t):
        """Policy documents on disk, excluding hidden/dot files (e.g. .hashes.json)."""
        d = tenant_dir(t, "policies")
        if not os.path.isdir(d):
            return []
        return sorted(n for n in os.listdir(d)
                      if not n.startswith(".") and os.path.isfile(os.path.join(d, n)))

    def _workspace(self, t, user):
        """What the console shows: documents on file and recent runs."""
        policies = self._policy_files(t)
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
                try:
                    ttl_days = int(os.environ.get("EP_ANSWER_TTL_DAYS", "90"))
                except ValueError:
                    ttl_days = 90
                age_days = (time.time() - os.path.getmtime(rp)) / 86400.0
                entries.append({"run_id": rid, "created": os.path.getmtime(rp),
                                "questions": len(results),
                                "agent": any(isinstance(r.get("agent"), dict) for r in results),
                                "needs_review": sum(1 for r in results if r.get("needs_review")),
                                "verify_failed": sum(1 for r in results if str(r.get("verification", ""))
                                                     .startswith(("fail:", "error:"))),
                                "verify_passed": sum(1 for r in results
                                                     if r.get("verification") == "pass"),
                                "finalized": os.path.isfile(os.path.join(rd, rid, "final.xlsx")),
                                "stale": age_days > ttl_days})
        entries.sort(key=lambda r: r["created"], reverse=True)
        runs = entries[:25]
        info = _verify_mod.provider()
        return self._send(200, {"workspace": t, "policies": policies, "runs": runs,
                                "user": self._public(user),
                                "ai_check": {"provider": info["effective"], "mode": info["mode"],
                                             "local_only": info["local_only"], "error": info["error"]}})

    # --- billing ----------------------------------------------------------
    def _origin(self):
        public = os.environ.get("EP_PUBLIC_URL")
        if public:
            return public.rstrip("/")
        proto = (self.headers.get("X-Forwarded-Proto") or "http").lower()
        if proto not in ("http", "https"):
            proto = "http"
        return proto + "://" + (self.headers.get("Host") or "localhost")

    def _billing_exempt(self, tenant):
        """The public demo is a visitor sandbox, not a billed workspace."""
        return tenant == DEMO_TENANT and demo_enabled()

    # --- questionnaire preview / correction --------------------------------
    def _preview_create(self, t):
        """Parse an uploaded questionnaire so a human can fix the question list
        before any answer is drafted. Previewing does not spend plan usage."""
        files = parse_multipart(self.headers.get("Content-Type", ""), self._body())
        if len(files) != 1:
            raise ValueError("Upload exactly one questionnaire file")
        name, data = files[0]
        return self._send(200, self._preview_from_bytes(t, name, data))

    def _preview_from_bytes(self, t, name, data):
        """Parse one questionnaire file into a preview a human can correct.

        Returns the preview payload; raises ValueError for an unsupported or
        unreadable file and leaves nothing behind. Shared by the upload route and
        the connectors, so both open the same preview/correction step.
        """
        ext = os.path.splitext(name)[1].lower()
        if ext not in Q_EXT:
            raise ValueError("Questionnaire must be .xlsx, .xls, .docx, .csv or .pdf")
        pid = uuid.uuid4().hex
        pd = tenant_dir(t, "previews", pid)
        os.makedirs(pd)
        try:
            path = os.path.join(pd, "input" + ext)
            with open(path, "wb") as f:
                f.write(data)
            qs = read_questions(path)
            if not qs:
                raise ValueError("No questions found in the file")
            meta = {"name": name, "ext": ext, "questions": qs, "created": time.time()}
            with open(os.path.join(pd, "preview.json"), "w") as f:
                json.dump(meta, f)
        except Exception:
            shutil.rmtree(pd, ignore_errors=True)  # a rejected preview leaves nothing behind
            raise
        self._previews_prune(t)
        warnings = []
        if ext == ".pdf":
            warnings.append("Questions were read from a text-based PDF; check each one.")
        elif ext == ".xls":
            warnings.append("Questions were read from the .xls workbook; check each one.")
        return {"preview_id": pid, "filename": name, "format": ext.lstrip("."),
                "questions": qs, "warnings": warnings}

    def _previews_prune(self, t, keep=3):
        base = tenant_dir(t, "previews")
        if not os.path.isdir(base):
            return
        items = []
        for name in os.listdir(base):
            p = os.path.join(base, name)
            if not re.fullmatch(r"[0-9a-f]{32}", name) or not os.path.isdir(p):
                continue
            try:
                items.append((os.path.getmtime(p), p))
            except OSError:
                continue
        items.sort(reverse=True)
        for _mtime, p in items[keep:]:
            shutil.rmtree(p, ignore_errors=True)

    def _preview_load(self, t, pid):
        """The saved preview for this workspace, or a 400 that asks for a re-upload."""
        if not re.fullmatch(r"[0-9a-f]{32}", pid or ""):
            raise ValueError("Invalid preview id")
        pd = tenant_dir(t, "previews", pid)
        try:
            with open(os.path.join(pd, "preview.json")) as f:
                meta = json.load(f)
        except (OSError, ValueError):
            raise ValueError("Unknown or expired preview; upload the questionnaire again")
        if not isinstance(meta, dict):
            raise ValueError("Unknown or expired preview; upload the questionnaire again")
        ext = str(meta.get("ext") or "").lower()
        if ext not in Q_EXT:
            raise ValueError("Unknown questionnaire format; upload it again")
        path = os.path.join(pd, "input" + ext)
        if not os.path.isfile(path):
            raise ValueError("The preview file is gone; upload the questionnaire again")
        return meta, path

    def _preview_delete(self, t, pid):
        pd = tenant_dir(t, "previews", pid)
        if not os.path.isdir(pd):
            return self._send(404, {"error": "Preview not found"})
        shutil.rmtree(pd, ignore_errors=True)
        return self._send(200, {"deleted": pid})

    def _correct_questions(self, items):
        """Validate the human correction: text only, no empty or overlong rows."""
        if not isinstance(items, list):
            raise ValueError("questions must be a list of strings")
        out = []
        for item in items:
            if not isinstance(item, str):
                raise ValueError("Each question must be text")
            q = re.sub(r"\s+", " ", item).strip()
            if not q:
                continue
            if len(q) > 4000:
                raise ValueError("A question is too long (max 4000 characters)")
            out.append(q)
        if not out:
            raise ValueError("Keep at least one question")
        if len(out) > 2000:
            raise ValueError("Too many questions (max 2000); split the questionnaire")
        return out

    def _billing_get(self, t, user):
        seats = len(auth.list_users(root(), t))
        data = billing.summary(root(), t, seats_used=seats)
        data["demo"] = self._billing_exempt(t)
        if data["demo"]:
            # The public demo is exempt from quotas, so its Trial never locks.
            data["trial_expired"] = data["locked"] = False
            data["limits"] = billing.limits(data["plan"])
        data["plans"] = [{"id": p, "limits": billing.limits(p)} for p in billing.PLANS]
        return self._send(200, data)

    def _billing_checkout(self, t, user):
        body = json.loads(self._body() or b"{}")
        plan = str((body or {}).get("plan") or "").strip().lower()
        origin = self._origin()
        url = billing.create_checkout(root(), t, plan,
                                      origin + "/app?billing=success",
                                      origin + "/app?billing=cancelled")
        self._audit(user, "billing_checkout_started", {"plan": plan})
        return self._send(200, {"url": url, "plan": plan})

    def _billing_portal(self, t, user):
        url = billing.create_portal(root(), t, self._origin() + "/app?billing=portal")
        self._audit(user, "billing_portal_opened", {})
        return self._send(200, {"url": url})

    def _stripe_webhook(self):
        payload = self._body()
        secret = os.environ.get("EP_STRIPE_WEBHOOK_SECRET", "")
        if not billing.verify_webhook(payload, self.headers.get("Stripe-Signature", ""), secret):
            return self._send(400, {"error": "Invalid signature"})
        try:
            event = json.loads(payload or b"{}")
        except ValueError:
            return self._send(400, {"error": "Body must be JSON"})
        change = billing.apply_event(root(), event)
        if change:
            entry = {"user_id": "stripe", "username": "stripe", "name": "Stripe",
                     "workspace": change["workspace"]}
            self._audit(entry, "billing_updated", {"plan": change["plan"],
                                                    "status": change["status"],
                                                    "event": event.get("type")})
        return self._send(200, {"received": True})

    def _agent_llm(self, question, passage):
        try:
            return _agent_mod.draft(question, passage, max_tokens=int(
                os.environ.get("EP_AGENT_MAX_TOKENS", "300")))
        except Exception as e:
            print("agent draft unavailable:", type(e).__name__, file=sys.stderr, flush=True)
            return ""

    def _run(self, t, agent=False):
        ctype = self.headers.get("Content-Type", "") or ""
        corrected = None
        if ctype.startswith("multipart/form-data"):
            files = parse_multipart(ctype, self._body())
            if len(files) != 1:
                raise ValueError("Upload exactly one questionnaire file")
            name, data = files[0]
            ext = os.path.splitext(name)[1].lower()
            if ext not in Q_EXT:
                raise ValueError("Questionnaire must be .xlsx, .xls, .docx, .csv or .pdf")
        else:
            try:
                body = json.loads(self._body() or b"{}")
            except ValueError:
                raise ValueError("Send a questionnaire file or a preview id")
            if not isinstance(body, dict):
                raise ValueError("Send a questionnaire file or a preview id")
            meta, path = self._preview_load(t, str(body.get("preview_id") or "").strip())
            name = safe_name(meta.get("name") or ("questionnaire" + str(meta.get("ext") or "")))
            ext = str(meta.get("ext") or "").lower()
            if ext not in Q_EXT:
                raise ValueError("Unknown questionnaire format; upload it again")
            with open(path, "rb") as f:
                data = f.read()
            if "questions" in body:
                corrected = self._correct_questions(body.get("questions"))
        result = self._execute_run(t, name, data, ext, corrected, agent)
        return self._send(200, result)

    def _execute_run(self, t, name, data, ext, corrected, agent=False):
        policies = self._policy_files(t)
        if not policies:
            raise ValueError("Upload policy documents first")
        run_id = uuid.uuid4().hex
        rd = tenant_dir(t, "runs", run_id)
        os.makedirs(rd)
        try:
            qpath = os.path.join(rd, "input" + ext)
            with open(qpath, "wb") as f:
                f.write(data)
            with open(os.path.join(rd, "meta.json"), "w") as f:
                json.dump({"name": name}, f)
            with _tlock(t):
                _verify_mod.reset_stats()
                llm_cfg = {}
                lp = tenant_dir(t, "llm.json")
                if os.path.isfile(lp):
                    try:
                        with open(lp) as f:
                            llm_cfg = json.load(f)
                    except (ValueError, OSError):
                        llm_cfg = {}
                override_token = _verify_mod.set_llm_override(llm_cfg if llm_cfg else None)
                try:
                    qs = corrected if corrected is not None else read_questions(qpath)
                    if not qs:
                        raise ValueError("No questions found in the file")
                    if not self._billing_exempt(t):
                        billing.check(root(), t, "questions", len(qs))
                        if agent:
                            billing.check(root(), t, "agent_runs", 1)
                    eng = _engine(t)
                    pol = tenant_dir(t, "policies")
                    for p in policies:
                        eng.ingest(os.path.join(pol, p))
                    if agent:
                        info = _verify_mod.provider()
                        llm = (self._agent_llm if not info["error"] and
                               info["effective"] in ("local", "hosted", "mock") else None)
                        results = _agent_mod.run(eng, qs, llm=llm, actor="agent")
                    else:
                        results = _answer_all(eng, t, qs)
                finally:
                    _verify_mod.reset_llm_override(override_token)
                try:
                    thr = float(os.environ.get("EP_ABSTAIN_THRESHOLD", "0.5"))
                except ValueError:
                    thr = 0.5
                for r in results:
                    c = r.get("confidence")
                    if c is not None and (not isinstance(c, (int, float)) or float(c) < thr) and not r.get("needs_review"):
                        r["needs_review"] = True
                        r["abstained"] = True
                    try:
                        from modules.cybersecurity import frameworks as _fw
                        r["frameworks"] = _fw.tag(r["question"], r["answer"])
                    except Exception:
                        r["frameworks"] = []
                write_answers(os.path.join(rd, "answers.xlsx"), results)
                if ext == ".docx":
                    write_answers(os.path.join(rd, "answers.docx"), results,
                                  original=os.path.join(rd, "input" + ext))
            with open(os.path.join(rd, "results.json"), "w") as f:
                json.dump(results, f, default=str)
            if not self._billing_exempt(t):
                billing.record(root(), t, "questions", len(results))
                if agent:
                    billing.record(root(), t, "agent_runs", 1)
        except Exception:
            shutil.rmtree(rd, ignore_errors=True)
            raise
        with LOCK:
            STATS["runs"] += 1
            STATS["answers"] += len(results)
        review = sum(1 for r in results if r["needs_review"])
        reused = sum(1 for r in results if r.get("reused"))
        v = _verify_mod.summarize(results)
        if v["status"] == "failed":
            print("verify degraded:", json.dumps({"mode": v["mode"], "error": v["error"],
                                                  "failures": v["failures"]}),
                  file=sys.stderr, flush=True)
        agent_meta = None
        if agent:
            agent_meta = {"name": _agent_mod.AGENT_NAME,
                          "pipeline": _agent_mod.PIPELINE,
                          "auto": len(results) - review,
                          "review": review}
        download = (f"/api/files/{run_id}/answers.docx" if ext == ".docx"
                    else f"/api/files/{run_id}/answers.xlsx")
        note = ("Answers exported as a clean document; in-place PDF form filling is not supported."
                if ext == ".pdf" else None)
        return {"run_id": run_id, "questions": len(results),
                "answered": len(results) - review, "needs_review": review,
                "reused": reused,
                "mode": "agent" if agent else "standard",
                "agent": agent_meta, "verify": v,
                "download": download, "note": note}


    def _concierge_run(self):
        # Admin-token gated: run a questionnaire in a customer workspace on its behalf.
        admin = os.environ.get("EP_ADMIN_TOKEN", "")
        given = self.headers.get("X-Admin-Token", "")
        if not admin or not secrets.compare_digest(admin, given):
            return self._send(403, {"error": "Admin token required"})
        qs = parse_qs(urlparse(self.path).query)
        workspace = str((qs.get("workspace") or [""])[0]).strip().lower()
        if not TENANT_RE.match(workspace):
            return self._send(400, {"error": "Invalid or missing workspace"})
        agent = str((qs.get("agent") or [""])[0]).lower() in ("1", "true", "yes", "on")
        # Ensure the workspace + an owner exist.
        os.makedirs(tenant_dir(workspace, "policies"), exist_ok=True)
        billing.ensure(root(), workspace)
        owner_user = auth.get_user(root(), workspace, "owner")
        password = None
        if owner_user is None:
            try:
                created, password = auth.create_user(root(), workspace, "owner", "admin",
                                                    "Workspace owner")
                owner_user = created
            except ValueError:
                owner_user = auth.get_user(root(), workspace, "owner")
                if owner_user is None:
                    return self._send(500, {"error": "Could not create workspace owner"})
                password = auth.reset_password(root(), workspace, "owner")
        # A concierge review link must not be blocked by MFA, so use a dedicated
        # reviewer account that is exempt from MFA enrollment.
        reviewer_user = auth.get_user(root(), workspace, "reviewer")
        reviewer_password = None
        if reviewer_user is None:
            try:
                created, reviewer_password = auth.create_user(root(), workspace, "reviewer",
                                                            "reviewer", "Concierge reviewer",
                                                            mfa_exempt=True)
                reviewer_user = created
            except ValueError:
                reviewer_user = auth.get_user(root(), workspace, "reviewer")
                if reviewer_user is None:
                    return self._send(500, {"error": "Could not create reviewer"})
                # ensure exempt flag is set
                try:
                    auth.set_mfa_exempt(root(), workspace, "reviewer", True)
                except Exception:
                    pass
        # Parse the questionnaire file from the request body.
        ctype = self.headers.get("Content-Type", "") or ""
        corrected = None
        if ctype.startswith("multipart/form-data"):
            files = parse_multipart(ctype, self._body())
            if len(files) != 1:
                return self._send(400, {"error": "Upload exactly one questionnaire file"})
            name, data = files[0]
            ext = os.path.splitext(name)[1].lower()
            if ext not in Q_EXT:
                return self._send(400, {"error": "Questionnaire must be .xlsx, .xls, .docx, .csv or .pdf"})
        else:
            try:
                body = json.loads(self._body() or b"{}")
            except ValueError:
                return self._send(400, {"error": "Send a questionnaire file or a preview id"})
            if not isinstance(body, dict):
                return self._send(400, {"error": "Invalid body"})
            meta, path = self._preview_load(workspace, str(body.get("preview_id") or "").strip())
            name = safe_name(meta.get("name") or ("questionnaire" + str(meta.get("ext") or "")))
            ext = str(meta.get("ext") or "").lower()
            if ext not in Q_EXT:
                return self._send(400, {"error": "Unknown questionnaire format"})
            with open(path, "rb") as f:
                data = f.read()
            if "questions" in body:
                corrected = self._correct_questions(body.get("questions"))
        try:
            result = self._execute_run(workspace, name, data, ext, corrected, agent)
        except Exception as e:
            return self._send(400, {"error": str(e)})
        # Issue a short-lived session for the MFA-exempt reviewer so the link is not blocked.
        token = None
        if reviewer_user:
            ttl_hours = int(os.environ.get("EP_SESSION_TTL_HOURS", "12"))
            token = auth.issue_session(root(), {"workspace": workspace,
                                                "user_id": reviewer_user["id"],
                                                "username": reviewer_user["username"],
                                                "name": reviewer_user.get("name") or "Concierge reviewer",
                                                "role": reviewer_user["role"]}, ttl_hours * 3600)
        base = (os.environ.get("EP_BASE_URL") or "").rstrip("/")
        link = base + "/app?run=" + result["run_id"]
        if token:
            link += "&token=" + token
        return self._send(200, {"run_id": result["run_id"],
                                "workspace": workspace,
                                "review_user": "reviewer",
                                "review_password": reviewer_password,
                                "review_link": link,
                                "questions": result["questions"],
                                "needs_review": result["needs_review"],
                                "download": result["download"]})


def _maintenance_once():
    """One snapshot, optional off-host drill, and retention sweep."""
    if os.environ.get("EP_BACKUP_DISABLE") != "1":
        path = backup.snapshot(root(),
                               keep=int(os.environ.get("EP_BACKUP_KEEP", "7")))
        print("backup written:", os.path.basename(path), file=sys.stderr, flush=True)
        offhost = os.environ.get("EP_BACKUP_OFFHOST_DIR")
        if offhost:
            report = backup.offhost_drill(
                path, offhost, data_root=root(),
                keep=int(os.environ.get("EP_BACKUP_OFFHOST_KEEP",
                                        os.environ.get("EP_BACKUP_KEEP", "7"))))
            print("off-host drill ok:", os.path.basename(report["offhost_path"]),
                  file=sys.stderr, flush=True)
    purged = backup.purge_old_runs(root())
    if purged:
        print("retention removed %d run(s)" % len(purged), file=sys.stderr, flush=True)


def _maintenance_loop():
    """Daily snapshot, off-host drill and retention sweep. Failures are logged."""
    interval = int(os.environ.get("EP_BACKUP_INTERVAL", "86400"))
    while True:
        try:
            _maintenance_once()
        except Exception as e:
            print("maintenance failed:", type(e).__name__, file=sys.stderr, flush=True)
        time.sleep(max(300, interval))


def serve(port=8080, host="127.0.0.1"):
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.hits = {}
    srv.hits_lock = threading.Lock()
    srv.daemon_threads = True
    return srv


def config_errors():
    """Return a list of missing required configuration values."""
    errors = []
    if not (os.environ.get("EP_ADMIN_TOKEN") or "").strip():
        errors.append("EP_ADMIN_TOKEN is required and must be set before starting")
    return errors


def validate_config():
    errors = config_errors()
    if errors:
        raise SystemExit("Configuration error:\n" + "\n".join("- " + e for e in errors))
    return True


validate_environment = validate_config
check_config = validate_config


def main():
    import argparse
    validate_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    ap.add_argument("--host", default="0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    ap.add_argument("--no-backup", action="store_true")
    a = ap.parse_args()
    if not os.environ.get("EP_ADMIN_TOKEN"):
        raise SystemExit("Set EP_ADMIN_TOKEN first")
    if len(os.environ["EP_ADMIN_TOKEN"]) < 16:
        print("WARNING: EP_ADMIN_TOKEN is shorter than 16 characters", file=sys.stderr, flush=True)
    _stripe_vars = ("EP_STRIPE_SECRET_KEY", "EP_STRIPE_WEBHOOK_SECRET",
                    "EP_STRIPE_PRICE_TEAM", "EP_STRIPE_PRICE_BUSINESS")
    if any(os.environ.get(v) for v in _stripe_vars) and not all(os.environ.get(v) for v in _stripe_vars):
        print("WARNING: Stripe billing is partially configured (missing: %s); "
              "checkout and the webhook will not work until all four are set."
              % ", ".join(v for v in _stripe_vars if not os.environ.get(v)),
              file=sys.stderr, flush=True)
    if not a.no_backup:
        threading.Thread(target=_maintenance_loop, daemon=True).start()
    print(f"Evidence Engine API on http://{a.host}:{a.port}")
    serve(a.port, a.host).serve_forever()


if __name__ == "__main__":
    main()
