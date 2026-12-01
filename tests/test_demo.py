import http.cookiejar
import json
import os
import shutil
import tempfile
import threading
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

    def test_demo_autologin_lands_in_seeded_workspace(self):
        opener = self.opener()
        status, body, _, final_url = self.req(opener, "/demo")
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


if __name__ == "__main__":
    unittest.main()
