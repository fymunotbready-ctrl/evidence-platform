import base64
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server import google_oauth

STORE = {}

# What the fake Drive serves: a policy document, a questionnaire and a file no
# reader accepts, in two folders.
FILES = {
    "d1": {"id": "d1", "name": "security.md", "mime": "text/markdown",
           "body": b"# Policy\nAll customer data is encrypted at rest with AES-256.\n"},
    "d2": {"id": "d2", "name": "q.csv", "mime": "text/csv",
           "body": b"Question\nDo you encrypt data at rest?\n"},
    "d3": {"id": "d3", "name": "diagram.png", "mime": "image/png",
           "body": b"\x89PNG\r\n"},
}
FOLDERS = {"folder-p": ["d1"], "folder-mixed": ["d1", "d3"]}


def _reset():
    STORE.clear()
    STORE.update({"requests": [], "revoked": [], "access": {"access-abc"},
                  "uploads": [], "fail_upload": False})


def _b64(obj):
    raw = json.dumps(obj).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class FakeOAuth(BaseHTTPRequestHandler):
    """A tiny OAuth token/revoke surface; it never talks to Google."""

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"{}", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        u = urllib.parse.urlparse(self.path)
        if u.path == "/upload/drive/v3/files":
            if STORE["fail_upload"]:
                return self._send(500, b'{"error":{"message":"backend failed"}}')
            meta, data = _parse_upload(raw, self.headers.get("Content-Type") or "")
            if meta is None:
                return self._send(400, b'{"error":{"message":"bad upload"}}')
            STORE["uploads"].append({"name": meta.get("name"),
                                     "mime": meta.get("mimeType"),
                                     "parents": meta.get("parents") or [],
                                     "data": data})
            return self._send(200, json.dumps({"id": "new-file-1",
                                               "name": meta.get("name")}).encode())
        form = urllib.parse.parse_qs(raw.decode())
        STORE["requests"].append((u.path, form))
        if u.path == "/token" and form.get("grant_type") == ["refresh_token"]:
            if form.get("refresh_token", [""])[0] != "refresh-abc":
                return self._send(400, b'{"error":"invalid_grant","error_description":"secret-body"}')
            STORE["access"].add("access-2")
            return self._send(200, json.dumps({
                "access_token": "access-2", "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/drive.file",
            }).encode())
        if u.path == "/token":
            if form.get("code", [""])[0] != "good-code":
                # A body that must never reach an error message.
                return self._send(400, b'{"error":"invalid_grant","error_description":"secret-body"}')
            if form.get("grant_type") != ["authorization_code"]:
                return self._send(400, b'{"error":"invalid_request"}')
            return self._send(200, json.dumps({
                "refresh_token": "refresh-abc",
                "access_token": "access-abc",
                "expires_in": 3600,
                "id_token": "x." + _b64({"email": "alice@example.com"}) + ".y",
                "scope": "https://www.googleapis.com/auth/drive.file",
            }).encode())
        if u.path == "/revoke":
            STORE["revoked"].append(form.get("token", [""])[0])
            return self._send(200)
        return self._send(404, b"{}")

    def do_GET(self):
        token = (self.headers.get("Authorization") or "").replace("Bearer ", "", 1)
        if token not in STORE["access"]:
            return self._send(401, b'{"error":{"message":"Invalid Credentials"}}')
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        STORE["requests"].append((u.path, q))
        if u.path == "/drive/v3/files":
            m = re.search(r"'([^']*)' in parents", (q.get("q") or [""])[0])
            ids = FOLDERS.get(m.group(1) if m else None, [])
            return self._send(200, json.dumps({"files": [
                {"id": i, "name": FILES[i]["name"], "mimeType": FILES[i]["mime"],
                 "modifiedTime": "2026-12-03T10:00:00Z"} for i in ids]}).encode())
        m = re.fullmatch(r"/drive/v3/files/([^/]+)", u.path)
        if m:
            f = FILES.get(m.group(1))
            if not f:
                return self._send(404, b'{"error":{"message":"not found"}}')
            if q.get("alt") == ["media"]:
                return self._send(200, f["body"], "application/octet-stream")
            return self._send(200, json.dumps({"id": f["id"], "name": f["name"],
                                               "mimeType": f["mime"]}).encode())
        return self._send(404, b"{}")


def _parse_upload(raw, ctype):
    """Read a Drive multipart/related upload: (metadata dict, file bytes)."""
    m = re.search(r'boundary="?([^";]+)"?', ctype)
    if not m:
        return None, b""
    meta, data = None, b""
    for part in raw.split(b"--" + m.group(1).encode())[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        head, sep, body = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        if body.endswith(b"\r\n"):
            body = body[:-2]
        if b"application/json" in head:
            try:
                meta = json.loads(body)
            except ValueError:
                return None, b""
        else:
            data = body
    return meta, data


def _fake_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOAuth)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


ENV_KEYS = ("EP_GOOGLE_CLIENT_ID", "EP_GOOGLE_CLIENT_SECRET",
            "EP_DRIVE_TOKEN_URL", "EP_DRIVE_REVOKE_URL", "EP_DRIVE_API_BASE")


def _save_env():
    return {k: os.environ.get(k) for k in ENV_KEYS}


def _restore_env(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


class GoogleTokenTests(unittest.TestCase):
    """The token record itself: exchange, storage, isolation, revoke."""

    @classmethod
    def setUpClass(cls):
        cls.fake = _fake_server()
        base = "http://127.0.0.1:%d" % cls.fake.server_address[1]
        cls.saved_env = _save_env()
        os.environ["EP_GOOGLE_CLIENT_ID"] = "client-id"
        os.environ["EP_GOOGLE_CLIENT_SECRET"] = "client-secret"
        os.environ["EP_DRIVE_TOKEN_URL"] = base + "/token"
        os.environ["EP_DRIVE_REVOKE_URL"] = base + "/revoke"

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()
        _restore_env(cls.saved_env)

    def setUp(self):
        _reset()
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_connect_stores_a_private_token_and_masks_the_account(self):
        tok = google_oauth.exchange("good-code", "http://localhost/cb")
        self.assertEqual(tok["refresh_token"], "refresh-abc")
        self.assertEqual(tok["account"], "alice@example.com")
        google_oauth.save(self.tmp, "acme", tok)
        path = google_oauth.token_path(self.tmp, "acme")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        status = google_oauth.status(self.tmp, "acme")
        self.assertTrue(status["connected"])
        self.assertEqual(status["account"], "a***@example.com")
        self.assertEqual(status["scopes"], ["https://www.googleapis.com/auth/drive.file"])
        text = json.dumps(status)
        self.assertNotIn("refresh-abc", text)
        self.assertNotIn("access-abc", text)
        self.assertNotIn("alice@example.com", text)

    def test_exchange_failure_never_leaks_the_response_body(self):
        with self.assertRaises(google_oauth.DriveError) as ctx:
            google_oauth.exchange("bad-code", "http://localhost/cb")
        self.assertNotIn("secret-body", str(ctx.exception))
        self.assertIn("reconnect", str(ctx.exception))

    def test_another_workspace_is_not_connected(self):
        google_oauth.save(self.tmp, "acme",
                          google_oauth.exchange("good-code", "http://localhost/cb"))
        self.assertFalse(google_oauth.status(self.tmp, "other")["connected"])
        self.assertIsNone(google_oauth.load(self.tmp, "other"))

    def test_disconnect_revokes_and_removes_the_token(self):
        google_oauth.save(self.tmp, "acme",
                          google_oauth.exchange("good-code", "http://localhost/cb"))
        gone = google_oauth.delete(self.tmp, "acme")
        self.assertEqual(gone["refresh_token"], "refresh-abc")
        self.assertEqual(STORE["revoked"], ["refresh-abc"])
        self.assertFalse(os.path.exists(google_oauth.token_path(self.tmp, "acme")))
        self.assertFalse(google_oauth.status(self.tmp, "acme")["connected"])
        self.assertIsNone(google_oauth.delete(self.tmp, "acme"))

    def test_disconnect_removes_the_token_even_when_revoke_fails(self):
        google_oauth.save(self.tmp, "acme",
                          google_oauth.exchange("good-code", "http://localhost/cb"))
        old = os.environ["EP_DRIVE_REVOKE_URL"]
        os.environ["EP_DRIVE_REVOKE_URL"] = "http://127.0.0.1:1/revoke"
        try:
            self.assertIsNotNone(google_oauth.delete(self.tmp, "acme"))
        finally:
            os.environ["EP_DRIVE_REVOKE_URL"] = old
        self.assertFalse(os.path.exists(google_oauth.token_path(self.tmp, "acme")))


    def test_expired_access_token_is_refreshed_and_saved(self):
        tok = google_oauth.exchange("good-code", "http://localhost/cb")
        tok["access_token"] = "expired"
        tok["expires_at"] = 1
        google_oauth.save(self.tmp, "acme", tok)
        self.assertEqual(google_oauth.access_token(self.tmp, "acme"), "access-2")
        path = google_oauth.token_path(self.tmp, "acme")
        with open(path) as f:
            stored = json.load(f)
        self.assertEqual(stored["access_token"], "access-2")
        self.assertEqual(stored["refresh_token"], "refresh-abc")
        self.assertGreater(stored["expires_at"], 0)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_a_live_access_token_is_reused_without_a_refresh(self):
        google_oauth.save(self.tmp, "acme",
                          google_oauth.exchange("good-code", "http://localhost/cb"))
        before = [r for r in STORE["requests"] if r[0] == "/token"]
        self.assertEqual(google_oauth.access_token(self.tmp, "acme"), "access-abc")
        self.assertEqual([r for r in STORE["requests"] if r[0] == "/token"], before)

    def test_a_dead_refresh_token_asks_to_reconnect(self):
        tok = google_oauth.exchange("good-code", "http://localhost/cb")
        tok["refresh_token"] = "stale"
        tok["expires_at"] = 1
        google_oauth.save(self.tmp, "acme", tok)
        with self.assertRaises(google_oauth.DriveError) as ctx:
            google_oauth.access_token(self.tmp, "acme")
        self.assertIn("reconnect", str(ctx.exception))
        self.assertNotIn("secret-body", str(ctx.exception))

    def test_no_connection_has_no_access_token(self):
        with self.assertRaises(google_oauth.DriveError) as ctx:
            google_oauth.access_token(self.tmp, "acme")
        self.assertIn("not connected", str(ctx.exception))

    def test_list_connectors_marks_drive_not_configured(self):
        from server import connectors
        old = (os.environ.pop("EP_GOOGLE_CLIENT_ID"),
               os.environ.pop("EP_GOOGLE_CLIENT_SECRET"))
        try:
            listed = {c["id"]: c for c in connectors.list_connectors()}
            self.assertFalse(listed["google_drive"]["configured"])
            self.assertEqual(listed["google_drive"]["required"], ["file_id"])
            self.assertTrue(listed["generic_csv_url"]["configured"])
        finally:
            os.environ["EP_GOOGLE_CLIENT_ID"], os.environ["EP_GOOGLE_CLIENT_SECRET"] = old
        listed = {c["id"]: c for c in connectors.list_connectors()}
        self.assertTrue(listed["google_drive"]["configured"])


class GoogleRoutesTests(unittest.TestCase):
    """The connect/status/disconnect routes over HTTP, against a fake OAuth."""

    @classmethod
    def setUpClass(cls):
        from modules.cybersecurity import cli, memory
        cls.tmp = tempfile.mkdtemp()
        cls.saved_env = _save_env()
        cls.old_env = {k: os.environ.get(k) for k in ("EP_DATA", "EP_ADMIN_TOKEN", "EP_LLM_URL")}
        os.environ["EP_DATA"] = cls.tmp
        os.environ["EP_ADMIN_TOKEN"] = "admin-secret-0123456789"
        os.environ.pop("EP_LLM_URL", None)
        cls.old_mem, cls.old_home = memory.ROOT, cli.HOME
        memory.ROOT = os.path.join(cls.tmp, "memory")
        cli.HOME = os.path.join(cls.tmp, "engine")
        os.makedirs(cli.HOME, exist_ok=True)
        _reset()
        cls.fake = _fake_server()
        base = "http://127.0.0.1:%d" % cls.fake.server_address[1]
        os.environ["EP_GOOGLE_CLIENT_ID"] = "client-id"
        os.environ["EP_GOOGLE_CLIENT_SECRET"] = "client-secret"
        os.environ["EP_DRIVE_TOKEN_URL"] = base + "/token"
        os.environ["EP_DRIVE_REVOKE_URL"] = base + "/revoke"
        os.environ["EP_DRIVE_API_BASE"] = base
        from server import app
        cls.httpd = app.serve(0)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        from modules.cybersecurity import cli, memory
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.fake.shutdown()
        cls.fake.server_close()
        memory.ROOT, cli.HOME = cls.old_mem, cls.old_home
        _restore_env(cls.saved_env)
        for k, v in cls.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        # The fake Drive records uploads per test, so one failing upload in one
        # test cannot leak into the next.
        STORE["uploads"] = []
        STORE["fail_upload"] = False

    def req(self, method, path, body=None, headers=None):
        r = urllib.request.Request(self.base + path, data=body, method=method,
                                   headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def post_json(self, path, h, obj):
        return self.req("POST", path, json.dumps(obj).encode(),
                        dict(h, **{"Content-Type": "application/json"}))

    def workspace(self):
        from server import auth as _auth
        name = "g-" + uuid.uuid4().hex[:8]
        code, out = self.req("POST", "/api/workspaces", json.dumps({"name": name}).encode(),
                             {"X-Admin-Token": "admin-secret-0123456789",
                              "Content-Type": "application/json"})
        self.assertEqual(code, 201, out)
        secret = _auth.mfa_setup(self.tmp, name, "owner")
        _auth.mfa_verify_setup(self.tmp, name, "owner", _auth.totp_code(secret))
        return {"Authorization": "Bearer " + json.loads(out)["token"]}, name

    def test_connect_status_and_disconnect(self):
        h, name = self.workspace()
        code, out = self.req("GET", "/api/connectors/google/status", headers=h)
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["connected"], False)

        code, out = self.post_json("/api/connectors/google/connect", h,
                                   {"code": "good-code", "redirect": "http://localhost/cb"})
        self.assertEqual(code, 200, out)
        body = json.loads(out)
        self.assertTrue(body["connected"])
        self.assertEqual(body["account"], "a***@example.com")
        self.assertNotIn("refresh-abc", out.decode())
        path = google_oauth.token_path(self.tmp, name)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

        code, out = self.req("GET", "/api/connectors/google/status", headers=h)
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["account"], "a***@example.com")

        code, out = self.req("DELETE", "/api/connectors/google", headers=h)
        self.assertEqual(code, 200, out)
        self.assertTrue(json.loads(out)["disconnected"])
        self.assertIn("refresh-abc", STORE["revoked"])
        self.assertFalse(os.path.exists(path))

        code, out = self.req("DELETE", "/api/connectors/google", headers=h)
        self.assertEqual(code, 200, out)
        self.assertFalse(json.loads(out)["disconnected"])

    def connect(self, h):
        code, out = self.post_json("/api/connectors/google/connect", h,
                                   {"code": "good-code", "redirect": "http://localhost/cb"})
        self.assertEqual(code, 200, out)

    def test_import_a_policy_from_drive(self):
        h, name = self.workspace()
        self.connect(h)
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"file_id": "d1", "kind": "policy"}})
        self.assertEqual(code, 200, out)
        body = json.loads(out)
        self.assertEqual(body["saved"], ["security.md"])
        path = os.path.join(self.tmp, "tenants", name, "policies", "security.md")
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as f:
            self.assertIn(b"encrypted at rest", f.read())

    def test_import_a_questionnaire_opens_a_preview(self):
        h, name = self.workspace()
        self.connect(h)
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"file_id": "d2"}})
        self.assertEqual(code, 200, out)
        body = json.loads(out)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", body["preview_id"]), body)
        self.assertEqual(body["filename"], "q.csv")
        self.assertEqual(body["format"], "csv")
        self.assertEqual(body["questions"], ["Do you encrypt data at rest?"])
        pdir = os.path.join(self.tmp, "tenants", name, "previews", body["preview_id"])
        self.assertTrue(os.path.isdir(pdir))

    def test_import_a_folder_of_policies(self):
        h, name = self.workspace()
        self.connect(h)
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"folder_id": "folder-p", "kind": "policy"}})
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["saved"], ["security.md"])

    def test_import_refuses_an_unsupported_policy_file(self):
        h, name = self.workspace()
        self.connect(h)
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"folder_id": "folder-mixed", "kind": "policy"}})
        self.assertEqual(code, 400, out)
        self.assertIn("Unsupported policy file", out.decode())
        pol = os.path.join(self.tmp, "tenants", name, "policies")
        self.assertFalse(os.path.isdir(pol) and os.listdir(pol))

    def test_import_needs_a_connected_drive(self):
        h, _ = self.workspace()
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"file_id": "d1", "kind": "policy"}})
        self.assertEqual(code, 400, out)
        self.assertIn("not connected", out.decode())

    def test_an_expired_access_token_is_refreshed(self):
        h, name = self.workspace()
        self.connect(h)
        path = google_oauth.token_path(self.tmp, name)
        with open(path) as f:
            tok = json.load(f)
        tok["access_token"] = "expired"
        tok["expires_at"] = 1
        google_oauth.save(self.tmp, name, tok)
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"file_id": "d1", "kind": "policy"}})
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["saved"], ["security.md"])
        with open(path) as f:
            self.assertEqual(json.load(f)["access_token"], "access-2")

    def test_a_dead_refresh_token_answers_reconnect(self):
        h, name = self.workspace()
        self.connect(h)
        path = google_oauth.token_path(self.tmp, name)
        with open(path) as f:
            tok = json.load(f)
        tok["refresh_token"] = "stale"
        tok["expires_at"] = 1
        google_oauth.save(self.tmp, name, tok)
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"file_id": "d1", "kind": "policy"}})
        self.assertEqual(code, 400, out)
        self.assertIn("reconnect", out.decode())
        self.assertNotIn("secret-body", out.decode())

    def test_a_bad_code_is_a_clear_error(self):
        h, _ = self.workspace()
        code, out = self.post_json("/api/connectors/google/connect", h,
                                   {"code": "bad-code", "redirect": "http://localhost/cb"})
        self.assertEqual(code, 400, out)
        self.assertNotIn("secret-body", out.decode())
        self.assertIn("reconnect", out.decode())

    def test_connection_is_isolated_between_workspaces(self):
        a, _ = self.workspace()
        b, _ = self.workspace()
        code, out = self.post_json("/api/connectors/google/connect", a,
                                   {"code": "good-code", "redirect": "http://localhost/cb"})
        self.assertEqual(code, 200, out)
        code, out = self.req("GET", "/api/connectors/google/status", headers=b)
        self.assertEqual(code, 200, out)
        self.assertFalse(json.loads(out)["connected"])

    def run_dir(self, name, rid, finalized=True, source="q.csv"):
        """A run on disk, optionally with its finalized workbook."""
        rd = os.path.join(self.tmp, "tenants", name, "runs", rid)
        os.makedirs(rd)
        with open(os.path.join(rd, "results.json"), "w") as f:
            json.dump([{"question": "Do you encrypt data at rest?",
                        "answer": "Yes", "needs_review": False}], f)
        with open(os.path.join(rd, "meta.json"), "w") as f:
            json.dump({"name": source}, f)
        if finalized:
            with open(os.path.join(rd, "final.xlsx"), "wb") as f:
                f.write(b"final-xlsx-bytes")
        return rid

    def test_push_uploads_the_finalized_export(self):
        from server import drive as _drive
        h, name = self.workspace()
        self.connect(h)
        rid = self.run_dir(name, uuid.uuid4().hex)
        code, out = self.post_json("/api/connectors/push", h,
                                    {"connector": "google_drive",
                                     "params": {"run_id": rid, "folder_id": "folder-p"}})
        self.assertEqual(code, 200, out)
        body = json.loads(out)
        self.assertTrue(body["uploaded"])
        self.assertEqual(body["file_id"], "new-file-1")
        self.assertEqual(body["name"], _drive.safe_name("q — answers.xlsx"))
        self.assertEqual(len(STORE["uploads"]), 1)
        up = STORE["uploads"][0]
        self.assertEqual(up["mime"], _drive.XLSX_MIME)
        self.assertEqual(up["data"], b"final-xlsx-bytes")
        self.assertEqual(up["parents"], ["folder-p"])
        self.assertNotIn("final-xlsx-bytes", out.decode())

    def test_push_keeps_the_source_name_in_the_export_name(self):
        # The export name is read by the customer, so a space and an em dash in
        # the questionnaire they sent must survive into the uploaded file name.
        h, name = self.workspace()
        self.connect(h)
        rid = self.run_dir(name, uuid.uuid4().hex,
                           source="Security Questionnaire — 2026.csv")
        code, out = self.post_json("/api/connectors/push", h,
                                    {"connector": "google_drive",
                                     "params": {"run_id": rid}})
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["name"],
                         "Security Questionnaire — 2026 — answers.xlsx")
        self.assertEqual(STORE["uploads"][0]["name"],
                         "Security Questionnaire — 2026 — answers.xlsx")

    def test_the_console_browses_a_drive_folder(self):
        h, _ = self.workspace()
        self.connect(h)
        code, out = self.req("GET", "/api/connectors/google/files?folder_id=folder-p",
                             headers=h)
        self.assertEqual(code, 200, out)
        self.assertEqual([f["name"] for f in json.loads(out)["files"]], ["security.md"])

    def test_the_file_browser_needs_a_connected_drive(self):
        h, _ = self.workspace()
        code, out = self.req("GET", "/api/connectors/google/files?folder_id=folder-p",
                             headers=h)
        self.assertEqual(code, 400, out)
        self.assertIn("not connected", out.decode())

    def test_status_gives_the_console_a_consent_url_and_no_secret(self):
        h, _ = self.workspace()
        code, out = self.req("GET", "/api/connectors/google/status", headers=h)
        self.assertEqual(code, 200, out)
        body = json.loads(out)
        self.assertTrue(body["auth_url"].startswith(
            "https://accounts.google.com/o/oauth2/v2/auth?"))
        self.assertIn("client-id", body["auth_url"])
        self.assertIn("drive.file", body["auth_url"])
        self.assertTrue(body["redirect"].endswith("/app"))
        self.assertNotIn("client-secret", out.decode())

    def test_the_console_page_has_the_drive_panel(self):
        code, out = self.req("GET", "/app")
        self.assertEqual(code, 200)
        html = out.decode()
        for frag in ("drive-box", "drive-connect", "drive-disconnect",
                     "drive-folder", "drive-browse", "drive-policy",
                     "drive-questionnaire"):
            self.assertIn(frag, html)
        code, out = self.req("GET", "/ui.js")
        self.assertEqual(code, 200)
        js = out.decode()
        self.assertIn("/api/connectors/google/status", js)
        self.assertIn("/api/connectors/google/files", js)
        self.assertIn("/api/connectors/google/connect", js)

    def test_push_refuses_a_run_that_is_not_finalized(self):
        h, name = self.workspace()
        self.connect(h)
        rid = self.run_dir(name, uuid.uuid4().hex, finalized=False)
        code, out = self.post_json("/api/connectors/push", h,
                                    {"connector": "google_drive",
                                     "params": {"run_id": rid}})
        self.assertEqual(code, 409, out)
        self.assertIn("Finalize", out.decode())
        self.assertEqual(STORE["uploads"], [])

    def test_push_needs_a_connected_drive(self):
        h, name = self.workspace()
        rid = self.run_dir(name, uuid.uuid4().hex)
        code, out = self.post_json("/api/connectors/push", h,
                                    {"connector": "google_drive",
                                     "params": {"run_id": rid}})
        self.assertEqual(code, 400, out)
        self.assertIn("not connected", out.decode())
        self.assertEqual(STORE["uploads"], [])

    def test_a_failed_upload_never_claims_success(self):
        h, name = self.workspace()
        self.connect(h)
        rid = self.run_dir(name, uuid.uuid4().hex)
        STORE["fail_upload"] = True
        code, out = self.post_json("/api/connectors/push", h,
                                    {"connector": "google_drive",
                                     "params": {"run_id": rid}})
        self.assertEqual(code, 400, out)
        self.assertNotIn('"uploaded"', out.decode())
        self.assertEqual(STORE["uploads"], [])

    def test_end_to_end_drive_flow(self):
        # connect -> import policy -> import questionnaire into a preview ->
        # correct -> run -> finalize -> push, with one .xlsx upload recorded.
        h, name = self.workspace()
        self.connect(h)

        # 1. import a policy document from Drive
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"file_id": "d1", "kind": "policy"}})
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["saved"], ["security.md"])

        # 2. import a questionnaire from Drive opens the editable preview
        code, out = self.post_json("/api/connectors/import", h,
                                   {"connector": "google_drive",
                                    "params": {"file_id": "d2"}})
        self.assertEqual(code, 200, out)
        preview = json.loads(out)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", preview["preview_id"]))
        self.assertEqual(preview["filename"], "q.csv")
        self.assertEqual(preview["questions"], ["Do you encrypt data at rest?"])

        # 3. correct the question list, then run
        fixed = ["Do you encrypt customer data at rest?"]
        code, body = self.post_json("/api/questionnaires", h,
                                    {"preview_id": preview["preview_id"],
                                     "questions": fixed})
        self.assertEqual(code, 200, body)
        run = json.loads(body)
        self.assertEqual(run["questions"], 1)
        rid = run["run_id"]
        code, snap = self.req("GET", f"/api/runs/{rid}/snapshot", headers=h)
        self.assertEqual(code, 200, snap)
        self.assertEqual([r["question"] for r in json.loads(snap)["results"]], fixed)

        # 4. finalize (no pending review items for this auto answer)
        code, out = self.post_json(f"/api/runs/{rid}/finalize", h, {})
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["questions"], 1)
        self.assertTrue(os.path.isfile(
            os.path.join(self.tmp, "tenants", name, "runs", rid, "final.xlsx")))

        # 5. push the finalized workbook back to Drive
        code, out = self.post_json("/api/connectors/push", h,
                                    {"connector": "google_drive",
                                     "params": {"run_id": rid, "folder_id": "folder-p"}})
        self.assertEqual(code, 200, out)
        body = json.loads(out)
        self.assertTrue(body["uploaded"])
        self.assertEqual(body["file_id"], "new-file-1")
        self.assertEqual(body["name"], "q — answers.xlsx")
        self.assertEqual(len(STORE["uploads"]), 1)
        up = STORE["uploads"][0]
        self.assertEqual(up["parents"], ["folder-p"])
        self.assertTrue(up["data"].startswith(b"PK"))

    def test_unconfigured_drive_answers_501(self):
        h, _ = self.workspace()
        old_id = os.environ.pop("EP_GOOGLE_CLIENT_ID")
        old_secret = os.environ.pop("EP_GOOGLE_CLIENT_SECRET")
        try:
            code, out = self.req("GET", "/api/connectors/google/status", headers=h)
            self.assertEqual(code, 501, out)
            code, out = self.post_json("/api/connectors/google/connect", h,
                                       {"code": "good-code", "redirect": "http://localhost/cb"})
            self.assertEqual(code, 501, out)
            code, out = self.req("DELETE", "/api/connectors/google", headers=h)
            self.assertEqual(code, 501, out)
        finally:
            os.environ["EP_GOOGLE_CLIENT_ID"] = old_id
            os.environ["EP_GOOGLE_CLIENT_SECRET"] = old_secret
