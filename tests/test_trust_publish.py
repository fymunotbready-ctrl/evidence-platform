import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid

from modules.cybersecurity import cli, memory


def multipart(files):
    b = "TBOUND123"
    out = b""
    for name, data in files:
        out += ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
                "Content-Type: application/octet-stream\r\n\r\n" % (b, name)).encode() + data + b"\r\n"
    out += ("--%s--\r\n" % b).encode()
    return out, "multipart/form-data; boundary=" + b


class TrustPublishTests(unittest.TestCase):
    """M6: a public trust answer needs an approval, an admin and a confirmation."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["EP_DATA"] = cls.tmp
        os.environ["EP_ADMIN_TOKEN"] = "admin-secret"
        os.environ.pop("EP_LLM_URL", None)
        cls.old_mem, cls.old_home = memory.ROOT, cli.HOME
        memory.ROOT = os.path.join(cls.tmp, "memory")
        cli.HOME = os.path.join(cls.tmp, "engine")
        os.makedirs(cli.HOME, exist_ok=True)
        from server import app
        cls.httpd = app.serve(0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        memory.ROOT, cli.HOME = cls.old_mem, cls.old_home
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, method, path, body=None, headers=None):
        r = urllib.request.Request(self.base + path, data=body, method=method,
                                   headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def workspace(self):
        name = "tp-" + uuid.uuid4().hex[:8]
        code, out = self.req("POST", "/api/workspaces", json.dumps({"name": name}).encode(),
                             {"X-Admin-Token": "admin-secret",
                              "Content-Type": "application/json"})
        self.assertEqual(code, 201, out)
        data = json.loads(out)
        from server import auth
        secret = auth.mfa_setup(self.tmp, name, "owner")
        auth.mfa_verify_setup(self.tmp, name, "owner", auth.totp_code(secret))
        return {"Authorization": "Bearer " + data["token"]}, name

    def upload(self, path, h, files):
        body, ct = multipart(files)
        return self.req("POST", path, body, dict(h, **{"Content-Type": ct}))

    def post_json(self, path, h, obj):
        headers = dict(h or {})
        headers["Content-Type"] = "application/json"
        return self.req("POST", path, json.dumps(obj).encode(), headers)

    def make_run(self):
        h, ws = self.workspace()
        self.upload("/api/policies", h,
                    [("security.md", b"# Policy\nAll customer data is encrypted at rest with AES-256.\n")])
        code, out = self.upload("/api/questionnaires", h,
                                [("q.csv", b"Question\nDo you encrypt data at rest?\n"
                                           b"Do you have a bug bounty program?\n")])
        self.assertEqual(code, 200, out)
        return h, ws, json.loads(out)["run_id"]

    def item(self, h, run_id):
        code, out = self.req("GET", f"/api/runs/{run_id}/review", headers=h)
        self.assertEqual(code, 200, out)
        items = json.loads(out)["items"]
        self.assertEqual(len(items), 1, items)
        return items[0]

    def approve(self, h, run_id):
        review_id = self.item(h, run_id)["review_id"]
        code, out = self.post_json(f"/api/review/{review_id}", h, {"decision": "approve"})
        self.assertEqual(code, 200, out)
        return review_id

    def publish(self, h, ws, review_id, confirm="publish"):
        return self.post_json(f"/api/trust/{ws}/publish", h,
                              {"review_id": review_id, "confirm": confirm})

    def unpublish(self, h, ws, review_id):
        return self.post_json(f"/api/trust/{ws}/unpublish", h,
                              {"review_id": review_id, "confirm": "unpublish"})

    def public_list(self, ws):
        code, out = self.req("GET", "/api/published/" + ws)
        self.assertEqual(code, 200, out)
        return json.loads(out)["published"]

    def add_user(self, owner_h, ws, role, prefix):
        name = prefix + uuid.uuid4().hex[:6]
        code, out = self.post_json("/api/users", owner_h,
                                   {"username": name, "name": prefix.title() + " " + name[2:],
                                    "role": role})
        self.assertEqual(code, 201, out)
        password = json.loads(out)["password"]
        from server import auth
        secret = auth.mfa_setup(self.tmp, ws, name)
        auth.mfa_verify_setup(self.tmp, ws, name, auth.totp_code(secret))
        body = {"workspace": ws, "username": name, "password": password,
                "mfa_code": auth.totp_code(auth.get_mfa_secret(self.tmp, ws, name))}
        code, out = self.req("POST", "/api/login", json.dumps(body).encode(),
                             {"Content-Type": "application/json"})
        self.assertEqual(code, 200, out)
        return {"Authorization": "Bearer " + json.loads(out)["session"]}

    # --- the confirm step ----------------------------------------------------
    def test_publishing_needs_the_word_publish(self):
        h, ws, run_id = self.make_run()
        review_id = self.approve(h, run_id)
        code, out = self.post_json(f"/api/trust/{ws}/publish", h,
                                   {"review_id": review_id})
        self.assertEqual(code, 400, out)
        self.assertIn(b"confirm", out)
        self.assertEqual(self.publish(h, ws, review_id, confirm=True)[0], 400)
        self.assertEqual(self.publish(h, ws, review_id, confirm="unpublish")[0], 400)
        self.assertEqual(self.public_list(ws), [])

    def test_unpublishing_needs_the_word_unpublish(self):
        h, ws, run_id = self.make_run()
        review_id = self.approve(h, run_id)
        self.assertEqual(self.publish(h, ws, review_id)[0], 200)
        code, out = self.post_json(f"/api/trust/{ws}/unpublish", h,
                                   {"review_id": review_id, "confirm": "publish"})
        self.assertEqual(code, 400, out)
        self.assertEqual(len(self.public_list(ws)), 1)

    # --- the admin-only control ---------------------------------------------
    def test_a_reviewer_cannot_publish(self):
        h, ws, run_id = self.make_run()
        review_id = self.approve(h, run_id)
        rev = self.add_user(h, ws, "reviewer", "rev")
        self.assertEqual(self.publish(rev, ws, review_id)[0], 403)
        self.assertEqual(self.public_list(ws), [])
        # the reviewer can still read the review queue
        self.assertEqual(self.req("GET", f"/api/runs/{run_id}/review", headers=rev)[0], 200)

    def test_a_viewer_cannot_publish(self):
        h, ws, run_id = self.make_run()
        review_id = self.approve(h, run_id)
        viewer = self.add_user(h, ws, "viewer", "vi")
        self.assertEqual(self.publish(viewer, ws, review_id)[0], 403)
        self.assertEqual(self.public_list(ws), [])

    # --- only an approved answer is eligible --------------------------------
    def test_a_pending_answer_cannot_be_published(self):
        h, ws, run_id = self.make_run()
        review_id = self.item(h, run_id)["review_id"]
        code, out = self.publish(h, ws, review_id)
        self.assertEqual(code, 400, out)
        self.assertIn(b"approved", out)
        self.assertEqual(self.public_list(ws), [])

    def test_a_rejected_answer_cannot_be_published(self):
        h, ws, run_id = self.make_run()
        review_id = self.item(h, run_id)["review_id"]
        self.assertEqual(self.post_json(f"/api/review/{review_id}", h,
                                        {"decision": "reject"})[0], 200)
        self.assertEqual(self.publish(h, ws, review_id)[0], 400)
        self.assertEqual(self.public_list(ws), [])

    # --- publish and unpublish round trip -----------------------------------
    def test_admin_publishes_and_unpublishes(self):
        h, ws, run_id = self.make_run()
        review_id = self.approve(h, run_id)
        code, out = self.publish(h, ws, review_id)
        self.assertEqual(code, 200, out)
        res = json.loads(out)
        self.assertTrue(res["published"])
        self.assertEqual(res["review_id"], review_id)
        self.assertEqual(res["trust_url"], "/trust/" + ws)

        listed = self.public_list(ws)
        self.assertEqual(len(listed), 1, listed)
        self.assertIn("bug bounty", listed[0]["question"])
        self.assertIn("source", listed[0])
        self.assertNotIn("review_id", listed[0])
        self.assertEqual(self.item(h, run_id)["published"], True)

        # publishing twice is not an error and does not duplicate the answer
        self.assertEqual(self.publish(h, ws, review_id)[0], 200)
        self.assertEqual(len(self.public_list(ws)), 1)

        code, out = self.unpublish(h, ws, review_id)
        self.assertEqual(code, 200, out)
        self.assertFalse(json.loads(out)["published"])
        self.assertEqual(self.public_list(ws), [])
        self.assertEqual(self.item(h, run_id)["published"], False)

        # unpublishing twice is a no-op, not an error
        self.assertEqual(self.unpublish(h, ws, review_id)[0], 200)

    def test_published_answer_is_the_reviewed_answer(self):
        h, ws, run_id = self.make_run()
        review_id = self.item(h, run_id)["review_id"]
        code, out = self.post_json(f"/api/review/{review_id}", h,
                                   {"decision": "edit", "text": "No public bug bounty yet."})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.publish(h, ws, review_id)[0], 200)
        listed = self.public_list(ws)
        self.assertEqual(len(listed), 1, listed)
        self.assertEqual(listed[0]["answer"], "No public bug bounty yet.")

    # --- isolation ----------------------------------------------------------
    def test_another_workspace_cannot_publish_this_review(self):
        h, ws, run_id = self.make_run()
        review_id = self.approve(h, run_id)
        other_h, other_ws = self.workspace()
        self.assertEqual(self.publish(other_h, other_ws, review_id)[0], 404)
        self.assertEqual(self.publish(h, other_ws, review_id)[0], 404)
        self.assertEqual(self.public_list(ws), [])

    def test_unknown_and_malformed_ids_are_rejected(self):
        h, ws, _run_id = self.make_run()
        self.assertEqual(self.publish(h, ws, "deadbeef")[0], 404)
        self.assertEqual(self.publish(h, ws, "not-hex")[0], 400)
        self.assertEqual(self.publish(h, ws, "")[0], 400)

    # --- the audit trail ----------------------------------------------------
    def test_publish_and_unpublish_are_audited(self):
        h, ws, run_id = self.make_run()
        review_id = self.approve(h, run_id)
        self.assertEqual(self.publish(h, ws, review_id)[0], 200)
        self.assertEqual(self.unpublish(h, ws, review_id)[0], 200)
        code, out = self.req("GET", "/api/audit", headers=h)
        self.assertEqual(code, 200, out)
        entries = json.loads(out)["entries"]
        actions = [e["action"] for e in entries]
        self.assertIn("trust.publish", actions)
        self.assertIn("trust.unpublish", actions)
        pub = [e for e in entries if e["action"] == "trust.publish"][-1]
        self.assertEqual(pub["detail"]["review_id"], review_id)
        self.assertEqual(pub["detail"]["run_id"], run_id)
        self.assertEqual(pub["detail"]["reviewer"], "Workspace owner")
