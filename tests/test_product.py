import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core.ingest import read_docx
from modules.cybersecurity import memory
from modules.cybersecurity.questionnaire import _load_rows, read_questions

try:  # the helpers live with the format readers; discover and -m import differently
    from tests.test_questionnaire_formats import _biff_workbook, _xls_workbook
except ImportError:  # pragma: no cover - python3 -m unittest discover -s tests
    from test_questionnaire_formats import _biff_workbook, _xls_workbook


def multipart(files):
    b = "----epp" + uuid.uuid4().hex
    body = b""
    for name, data in files:
        body += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n").encode() + data + b"\r\n"
    body += f"--{b}--\r\n".encode()
    return body, f"multipart/form-data; boundary={b}"


class Reject(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(401)
        self.end_headers()
        self.wfile.write(b'{"error":"bad key"}')

    def log_message(self, *a):
        pass


class ProductTests(unittest.TestCase):
    """What a buyer actually touches: the console, upload, review, export."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["EP_DATA"] = cls.tmp
        os.environ["EP_ADMIN_TOKEN"] = "admin-secret-0123456789"
        os.environ.pop("EP_LLM_URL", None)
        cls.old_mem, cls.old_home = memory.ROOT, None
        memory.ROOT = os.path.join(cls.tmp, "memory")
        from modules.cybersecurity import cli
        cls.old_home = cli.HOME
        cli.HOME = os.path.join(cls.tmp, "engine")
        os.makedirs(cli.HOME, exist_ok=True)
        from server import app
        cls.httpd = app.serve(0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        from modules.cybersecurity import cli
        cls.httpd.shutdown()
        cls.httpd.server_close()
        memory.ROOT, cli.HOME = cls.old_mem, cls.old_home
        os.environ.pop("EP_DATA", None)
        os.environ.pop("EP_ADMIN_TOKEN", None)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, method, path, body=None, headers=None):
        r = urllib.request.Request(self.base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def workspace(self):
        name = "p-" + uuid.uuid4().hex[:8]
        code, out, _ = self.req("POST", "/api/workspaces", json.dumps({"name": name}).encode(),
                                {"X-Admin-Token": "admin-secret-0123456789",
                                 "Content-Type": "application/json"})
        self.assertEqual(code, 201, out)
        data = json.loads(out)
        from server import auth as _auth
        _secret = _auth.mfa_setup(self.tmp, name, "owner")
        _auth.mfa_verify_setup(self.tmp, name, "owner", _auth.totp_code(_secret))
        return {"Authorization": "Bearer " + data["token"]}, name

    def upload(self, path, h, files):
        body, ct = multipart(files)
        return self.req("POST", path, body, dict(h, **{"Content-Type": ct}))[:2]

    def post_json(self, path, h, obj):
        return self.req("POST", path, json.dumps(obj).encode(),
                        dict(h, **{"Content-Type": "application/json"}))[:2]

    def make_run(self, csv_body):
        h, name = self.workspace()
        self.upload("/api/policies", h,
                    [("security.md", b"# Policy\nAll customer data is encrypted at rest with AES-256.\n")])
        code, out = self.upload("/api/questionnaires", h, [("q.csv", csv_body)])
        self.assertEqual(code, 200, out)
        return h, name, json.loads(out)

    # --- console -----------------------------------------------------------
    def test_landing_page_is_the_public_front_door(self):
        code, body, headers = self.req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn(b'id="pricing"', body)
        self.assertIn(b"Start your free trial", body)
        self.assertIn("script-src 'self'", headers.get("Content-Security-Policy", ""))
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")

    def test_console_page_served_with_csp(self):
        code, body, headers = self.req("GET", "/app")
        self.assertEqual(code, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn(b"signup-form", body)
        self.assertIn("script-src 'self'", headers.get("Content-Security-Policy", ""))
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_console_script_served(self):
        code, body, headers = self.req("GET", "/ui.js")
        self.assertEqual(code, 200)
        self.assertIn("javascript", headers.get("Content-Type", ""))
        self.assertIn(b"api/workspace", body)

    def test_favicon_is_answered_without_a_token(self):
        self.assertEqual(self.req("GET", "/favicon.ico")[0], 204)

    def test_unknown_route_is_json_404(self):
        h, _name = self.workspace()
        code, body, headers = self.req("GET", "/nope", headers=h)
        self.assertEqual(code, 404)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertIn("error", json.loads(body))

    def test_console_needs_no_token_but_api_does(self):
        self.assertEqual(self.req("GET", "/")[0], 200)
        self.assertEqual(self.req("GET", "/api/workspace")[0], 401)

    # --- workspace state ---------------------------------------------------
    def test_workspace_overview_lists_policies_and_runs(self):
        h, name, res = self.make_run(b"Question\nDo you encrypt data at rest?\n")
        code, body, _ = self.req("GET", "/api/workspace", headers=h)
        self.assertEqual(code, 200, body)
        ws = json.loads(body)
        self.assertEqual(ws["workspace"], name)
        self.assertEqual(ws["policies"], ["security.md"])
        self.assertEqual(len(ws["runs"]), 1)
        self.assertEqual(ws["runs"][0]["run_id"], res["run_id"])
        self.assertEqual(ws["runs"][0]["questions"], 1)
        self.assertFalse(ws["runs"][0]["finalized"])
        self.assertEqual(ws["runs"][0]["verify_failed"], 0)
        self.assertEqual(ws["runs"][0]["verify_passed"], 0)  # nothing was model-checked
        self.assertIn(ws["ai_check"]["provider"], ("off", "mock", "local", "hosted"))

    def test_runs_are_listed_newest_first(self):
        h, _name, first = self.make_run(b"Question\nDo you encrypt data at rest?\n")
        code, out = self.upload("/api/questionnaires", h,
                                [("q2.csv", b"Question\nDo you encrypt data at rest?\n")])
        self.assertEqual(code, 200, out)
        second = json.loads(out)["run_id"]
        code, body, _ = self.req("GET", "/api/workspace", headers=h)
        runs = json.loads(body)["runs"]
        self.assertEqual([r["run_id"] for r in runs][:2], [second, first["run_id"]])

    def test_agent_endpoint_returns_a_cited_agent_run(self):
        h, _name = self.workspace()
        self.upload("/api/policies", h,
                    [("security.md", b"# Policy\nAll customer data is encrypted at rest with AES-256.\n")])
        code, out = self.upload(
            "/api/agent/questionnaires", h,
            [("q.csv", b"Question\nDo you encrypt data at rest?\nDo you have a bug bounty program?\n")])
        self.assertEqual(code, 200, out)
        res = json.loads(out)
        self.assertEqual(res["mode"], "agent")
        self.assertEqual(res["agent"]["name"], "security-questionnaire-agent")
        self.assertEqual((res["agent"]["auto"], res["agent"]["review"]), (1, 1))
        self.assertEqual(res["needs_review"], 1)

    def test_download_is_an_attachment_and_not_cached(self):
        h, _name, res = self.make_run(b"Question\nDo you encrypt data at rest?\n")
        code, data, headers = self.req("GET", res["download"], headers=h)
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertTrue(data.startswith(b"PK"))

    # --- preview and correction --------------------------------------------
    def test_preview_then_run_with_corrected_questions(self):
        h, _name = self.workspace()
        self.upload("/api/policies", h,
                    [("security.md", b"# Policy\nAll customer data is encrypted at rest with AES-256.\n")])
        code, out = self.upload(
            "/api/previews", h,
            [("q.csv", b"Question\nDo you encrypt data at rest?\nTypo queston\n")])
        self.assertEqual(code, 200, out)
        preview = json.loads(out)
        self.assertEqual(preview["format"], "csv")
        self.assertEqual(len(preview["questions"]), 2)
        fixed = ["Do you encrypt customer data at rest?", "Do you require MFA for all staff?"]
        code, body = self.post_json("/api/questionnaires", h,
                                    {"preview_id": preview["preview_id"], "questions": fixed})
        self.assertEqual(code, 200, body)
        res = json.loads(body)
        self.assertEqual(res["questions"], 2)
        code, snap, _ = self.req("GET", f"/api/runs/{res['run_id']}/snapshot", headers=h)
        self.assertEqual(code, 200, snap)
        self.assertEqual([r["question"] for r in json.loads(snap)["results"]], fixed)

    def test_preview_then_run_a_biff_xls_workbook(self):
        h, _name = self.workspace()
        self.upload("/api/policies", h,
                    [("security.md", b"# Policy\nAll customer data is encrypted at rest with AES-256.\n")])
        book = _xls_workbook(_biff_workbook(["Do you encrypt data at rest?"]))
        code, out = self.upload("/api/previews", h, [("q.xls", book)])
        self.assertEqual(code, 200, out)
        preview = json.loads(out)
        self.assertEqual(preview["format"], "xls")
        self.assertEqual(preview["questions"], ["Do you encrypt data at rest?"])
        self.assertTrue(any(".xls" in w for w in preview["warnings"]), preview)
        fixed = ["Do you encrypt customer data at rest?"]
        code, body = self.post_json("/api/questionnaires", h,
                                    {"preview_id": preview["preview_id"], "questions": fixed})
        self.assertEqual(code, 200, body)
        res = json.loads(body)
        self.assertEqual(res["questions"], 1)
        code, snap, _ = self.req("GET", f"/api/runs/{res['run_id']}/snapshot", headers=h)
        self.assertEqual(code, 200, snap)
        self.assertEqual([r["question"] for r in json.loads(snap)["results"]], fixed)

    def test_preview_rejects_an_unsupported_questionnaire(self):
        h, _name = self.workspace()
        code, body = self.upload("/api/previews", h, [("q.txt", b"Question\nDo you log in?")])
        self.assertEqual(code, 400, body)
        self.assertIn(b".xls", body)

    def test_preview_cannot_be_used_from_another_workspace(self):
        h1, _n1 = self.workspace()
        h2, _n2 = self.workspace()
        self.upload("/api/policies", h2, [("security.md", b"Data is encrypted at rest with AES-256.\n")])
        code, out = self.upload("/api/previews", h1, [("q.csv", b"Question\nDo you encrypt data?")])
        self.assertEqual(code, 200, out)
        pid = json.loads(out)["preview_id"]
        code, body = self.post_json("/api/questionnaires", h2, {"preview_id": pid})
        self.assertEqual(code, 400, body)
        self.assertIn(b"preview", body.lower())

    def test_preview_can_be_cancelled(self):
        h, _name = self.workspace()
        code, out = self.upload("/api/previews", h, [("q.csv", b"Question\nDo you encrypt data?")])
        self.assertEqual(code, 200, out)
        pid = json.loads(out)["preview_id"]
        self.assertEqual(self.req("DELETE", "/api/previews/" + pid, headers=h)[0], 200)
        code, body = self.post_json("/api/questionnaires", h, {"preview_id": pid})
        self.assertEqual(code, 400, body)

    # --- failure handling --------------------------------------------------
    def test_bad_pdf_is_a_clear_400_and_leaves_no_run(self):
        h, _name = self.workspace()
        self.upload("/api/policies", h, [("policy.pdf", b"%PDF-1.4 not really a pdf")])
        code, body = self.upload("/api/questionnaires", h, [("q.csv", b"Question\nDo you encrypt data?")])
        self.assertEqual(code, 400, body)
        self.assertIn("error", json.loads(body))
        _code, ws, _ = self.req("GET", "/api/workspace", headers=h)
        self.assertEqual(json.loads(ws)["runs"], [])

    def test_empty_questionnaire_leaves_no_run(self):
        h, _name = self.workspace()
        self.upload("/api/policies", h, [("security.md", b"All customer data is encrypted at rest.\n")])
        code, body = self.upload("/api/questionnaires", h, [("q.csv", b"Question\n")])
        self.assertEqual(code, 400, body)
        self.assertIn(b"no questions", body.lower())

    def test_oversized_docx_part_is_rejected(self):
        path = os.path.join(self.tmp, "bomb.docx")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", b"<w>doc</w>" + b"A" * (21 * 1024 * 1024))
        with open(path, "wb") as f:
            f.write(buf.getvalue())
        with self.assertRaises(ValueError):
            read_docx(path)

    def test_oversized_xlsx_part_is_rejected(self):
        path = os.path.join(self.tmp, "bomb.xlsx")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/sharedStrings.xml", b"<sst>" + b"A" * (21 * 1024 * 1024) + b"</sst>")
        with open(path, "wb") as f:
            f.write(buf.getvalue())
        with self.assertRaises(ValueError):
            read_questions(path)

    def test_credentials_files_are_not_world_readable(self):
        _h, name = self.workspace()
        for path in (os.path.join(self.tmp, "sessions.json"),
                     os.path.join(self.tmp, "tenants", name, "users.json")):
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600, path)

    # --- per-run verification status --------------------------------------
    def test_verification_status_is_per_run_not_global(self):
        stub = ThreadingHTTPServer(("127.0.0.1", 0), Reject)
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        os.environ["EP_LLM_URL"] = f"http://127.0.0.1:{stub.server_address[1]}/v1/chat/completions"
        os.environ["EP_LLM_PROVIDER"] = "hosted"
        try:
            _h, _n, res = self.make_run(b"Question\nDo you encrypt data at rest?\n")
            self.assertEqual(res["verify"]["status"], "failed")
            self.assertEqual(res["verify"]["failures"], {"auth_failed": 1})
        finally:
            stub.shutdown()
            stub.server_close()
            os.environ.pop("EP_LLM_URL", None)
            os.environ.pop("EP_LLM_PROVIDER", None)
        _h2, _n2, res2 = self.make_run(b"Question\nDo you encrypt data at rest?\n")
        self.assertEqual(res2["verify"]["status"], "off")
        self.assertEqual(res2["verify"]["failures"], {})

    # --- review to export --------------------------------------------------
    def test_approving_not_found_learns_nothing_but_still_exports(self):
        h, _name, res = self.make_run(
            b"Question\nDo you encrypt data at rest?\nDo you have a bug bounty program?\n")
        self.assertEqual(res["needs_review"], 1)
        code, body, _ = self.req("GET", f"/api/runs/{res['run_id']}/review", headers=h)
        self.assertEqual(code, 200, body)
        item = json.loads(body)["items"][0]
        code, body = self.post_json(f"/api/review/{item['review_id']}", h,
                                    {"decision": "approve", "reviewer": "Ada"})
        self.assertEqual(code, 200, body)
        code, body = self.post_json(f"/api/runs/{res['run_id']}/finalize", h, {})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["learned"], 0)
        code, data, _ = self.req("GET", json.loads(body)["download"], headers=h)
        self.assertEqual(code, 200)
        path = os.path.join(self.tmp, "final.xlsx")
        with open(path, "wb") as f:
            f.write(data)
        rows = _load_rows(path)
        head = [str(c).strip() for c in rows[0]]
        statuses = [dict(zip(head, r))["status"] for r in rows[1:]]
        self.assertEqual(sorted(statuses), ["approved", "auto"])

    def test_decisions_are_locked_once_the_run_is_finalized(self):
        h, _name, res = self.make_run(
            b"Question\nDo you encrypt data at rest?\nDo you have a bug bounty program?\n")
        code, body, _ = self.req("GET", f"/api/runs/{res['run_id']}/review", headers=h)
        self.assertFalse(json.loads(body)["finalized"])
        item = json.loads(body)["items"][0]
        self.assertEqual(self.post_json(f"/api/review/{item['review_id']}", h,
                                        {"decision": "approve", "reviewer": "Ada"})[0], 200)
        self.assertEqual(self.post_json(f"/api/runs/{res['run_id']}/finalize", h, {})[0], 200)
        code, body, _ = self.req("GET", f"/api/runs/{res['run_id']}/review", headers=h)
        self.assertTrue(json.loads(body)["finalized"])
        code, body = self.post_json(f"/api/review/{item['review_id']}", h,
                                    {"decision": "reject", "reviewer": "Ada"})
        self.assertEqual(code, 409, body)
        self.assertIn("finalized", json.loads(body)["error"])


if __name__ == "__main__":
    unittest.main()
