import http.cookiejar
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from modules.cybersecurity import memory


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["EP_DATA"] = cls.tmp
        os.environ["EP_ADMIN_TOKEN"] = "demo-admin-secret-0123456789"
        os.environ["EP_DEMO"] = "1"
        os.environ.pop("EP_LLM_URL", None)
        cls.old_mem = memory.ROOT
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
        memory.ROOT = cls.old_mem
        cli.HOME = cls.old_home
        for key in ("EP_DATA", "EP_ADMIN_TOKEN", "EP_DEMO"):
            os.environ.pop(key, None)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def opener(self):
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def req(self, opener, path):
        request = urllib.request.Request(self.base + path)
        try:
            with opener.open(request, timeout=30) as response:
                return response.status, response.read(), dict(response.headers), response.geturl()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers), exc.geturl()

    def test_landing_page_is_served_at_root(self):
        status, body, headers, _ = self.req(self.opener(), "/")
        self.assertEqual(status, 200)
        self.assertIn("Try the live demo", body.decode())
        self.assertIn('href="/demo"', body.decode())
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("script-src 'self'", headers.get("Content-Security-Policy", ""))

    def test_landing_sells_pricing_and_a_free_trial(self):
        status, body, _, _ = self.req(self.opener(), "/")
        self.assertEqual(status, 200)
        page = body.decode()
        self.assertIn('id="pricing"', page)
        self.assertIn("Start your free trial", page)
        self.assertIn('href="/app"', page)
        from server import billing
        limits = billing.limits("team")
        self.assertIn("%d questions a month" % limits["questions"], page)
        self.assertIn("%d seats" % limits["seats"], page)
        self.assertNotIn("{{", page)

    def test_landing_escapes_an_operator_price(self):
        os.environ["EP_DISPLAY_PRICE_TEAM"] = '<b>"79"</b> per month'
        try:
            status, body, _, _ = self.req(self.opener(), "/")
        finally:
            os.environ.pop("EP_DISPLAY_PRICE_TEAM", None)
        self.assertEqual(status, 200)
        page = body.decode()
        self.assertIn("&lt;b&gt;&quot;79&quot;&lt;/b&gt; per month", page)
        self.assertNotIn('<b>"79"</b>', page)

    def test_demo_autologin_lands_in_seeded_workspace(self):
        opener = self.opener()
        started = time.monotonic()
        status, body, _, final_url = self.req(opener, "/demo")
        self.assertLess(time.monotonic() - started, 30,
                        "the public demo must seed and answer in under 30 seconds")
        self.assertEqual(status, 200, body)
        self.assertTrue(final_url.endswith("/app"), final_url)
        self.assertIn(b"Evidence Platform", body)

        status, body, _, _ = self.req(opener, "/api/workspace")
        self.assertEqual(status, 200, body)
        workspace = json.loads(body)
        self.assertEqual(workspace["workspace"], "demo")
        self.assertTrue(workspace["user"]["demo"])
        self.assertIn("security_policy.md", workspace["policies"])
        self.assertEqual(len(workspace["runs"]), 1)
        self.assertGreaterEqual(workspace["runs"][0]["needs_review"], 1)

        run_id = workspace["runs"][0]["run_id"]
        status, body, _, _ = self.req(opener, f"/api/runs/{run_id}/review")
        self.assertEqual(status, 200, body)
        review = json.loads(body)
        self.assertGreaterEqual(review["pending"], 1)
        self.assertGreaterEqual(len(review["items"]), 1)

    def test_demo_reset_query_is_understood(self):
        opener = self.opener()
        status, body, _, final_url = self.req(opener, "/demo?reset=1")
        self.assertEqual(status, 200, body)
        self.assertTrue(final_url.endswith("/app"), final_url)

    def test_demo_route_is_disabled_without_the_flag(self):
        os.environ["EP_DEMO"] = "0"
        try:
            status, body, _, _ = self.req(self.opener(), "/demo")
            self.assertEqual(status, 404, body)
        finally:
            os.environ["EP_DEMO"] = "1"


class DemoSafetyTests(unittest.TestCase):
    """Enabling demo mode must never adopt and delete a real workspace named demo."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_data = os.environ.get("EP_DATA")
        os.environ["EP_DATA"] = self.tmp

    def tearDown(self):
        if self.old_data is None:
            os.environ.pop("EP_DATA", None)
        else:
            os.environ["EP_DATA"] = self.old_data
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unmanaged_demo_workspace_is_refused_and_kept(self):
        from server import app, auth

        auth.create_user(self.tmp, "demo", "owner", "admin", "Real Owner")
        policy_dir = os.path.join(self.tmp, "tenants", "demo", "policies")
        os.makedirs(policy_dir, exist_ok=True)
        policy = os.path.join(policy_dir, "real_policy.md")
        with open(policy, "w") as f:
            f.write("# Real policy\nDo not delete this.\n")

        with self.assertRaises(PermissionError):
            app._demo_seed()
        with self.assertRaises(PermissionError):
            app._demo_seed(force=True)
        with self.assertRaises(PermissionError):
            app._demo_reset_locked()

        self.assertTrue(os.path.isfile(auth.users_path(self.tmp, "demo")))
        self.assertTrue(os.path.isfile(policy))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "tenants", "demo",
                                                     app.DEMO_MARKER)))

    def test_legacy_demo_marker_is_adopted(self):
        from server import app

        run_id = "a" * 32
        run_dir = os.path.join(self.tmp, "tenants", "demo", "runs", run_id)
        os.makedirs(run_dir, exist_ok=True)
        with open(os.path.join(run_dir, "results.json"), "w") as f:
            f.write("[]")
        with open(os.path.join(self.tmp, "tenants", "demo", app.DEMO_MARKER), "w") as f:
            json.dump({"run_id": run_id, "seeded_at": 1}, f)

        app._demo_guard()  # must not raise


if __name__ == "__main__":
    unittest.main()
