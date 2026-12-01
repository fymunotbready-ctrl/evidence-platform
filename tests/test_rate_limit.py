import json, os, shutil, tempfile, threading, unittest, urllib.error, urllib.request
from modules.cybersecurity import cli, memory
from server import auth

KEYS = ("EP_DATA", "EP_ADMIN_TOKEN", "EP_LLM_URL", "EP_RATE_IP", "EP_RATE_TENANT",
        "EP_RATE_LOGIN")


class RateLimitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = {k: os.environ.get(k) for k in KEYS}
        os.environ["EP_DATA"] = self.tmp
        os.environ["EP_ADMIN_TOKEN"] = "admin-secret"
        os.environ.pop("EP_LLM_URL", None)
        self.old_mem, self.old_home = memory.ROOT, cli.HOME
        memory.ROOT = os.path.join(self.tmp, "memory")
        cli.HOME = os.path.join(self.tmp, "engine")
        os.makedirs(cli.HOME, exist_ok=True)
        from server import app
        self.httpd = app.serve(0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        memory.ROOT, cli.HOME = self.old_mem, self.old_home
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, method, path, body=None, headers=None):
        r = urllib.request.Request(self.base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def workspace(self):
        code, out = self.req("POST", "/api/workspaces", json.dumps({"name": "rl-test"}).encode(),
                             {"X-Admin-Token": "admin-secret", "Content-Type": "application/json"})
        self.assertEqual(code, 201, out)
        data = json.loads(out)
        secret = auth.mfa_setup(self.tmp, "rl-test", "owner")
        auth.mfa_verify_setup(self.tmp, "rl-test", "owner", auth.totp_code(secret))
        return data["token"]

    def test_ip_limit(self):
        os.environ["EP_RATE_IP"] = "5"
        codes = [self.req("GET", "/api/health")[0] for _ in range(6)]
        self.assertEqual(codes, [200] * 5 + [429])

    def test_tenant_limit(self):
        os.environ["EP_RATE_IP"] = "1000"
        os.environ["EP_RATE_TENANT"] = "3"
        h = {"Authorization": "Bearer " + self.workspace()}
        codes = [self.req("GET", "/api/files/" + "0" * 32 + "/answers.xlsx", headers=h)[0] for _ in range(4)]
        self.assertEqual(codes, [404, 404, 404, 429])

    def test_invalid_sessions_are_throttled_by_the_ip_limit(self):
        # A bad token is always 401; volume is what gets limited, by IP.
        os.environ["EP_RATE_IP"] = "3"
        h = {"Authorization": "Bearer nope"}
        codes = [self.req("GET", "/api/runs/" + "0" * 32 + "/review", headers=h)[0] for _ in range(4)]
        self.assertEqual(codes, [401, 401, 401, 429])

    def test_permission_denials_do_not_lock_the_address(self):
        os.environ["EP_RATE_IP"] = "1000"
        token = self.workspace()
        owner = {"Authorization": "Bearer " + token}
        viewer = self.req("POST", "/api/users", json.dumps({"username": "vw", "role": "viewer"}).encode(),
                          dict(owner, **{"Content-Type": "application/json"}))
        self.assertEqual(viewer[0], 201, viewer[1])
        code, out = self.req("POST", "/api/login",
                             json.dumps({"workspace": "rl-test", "username": "vw",
                                         "password": json.loads(viewer[1])["password"]}).encode(),
                             {"Content-Type": "application/json"})
        self.assertEqual(code, 200, out)
        vh = {"Authorization": "Bearer " + json.loads(out)["session"]}
        codes = [self.req("POST", "/api/policies", headers=vh)[0] for _ in range(25)]
        self.assertEqual(codes, [403] * 25)
        self.assertEqual(self.req("GET", "/api/workspace", headers=vh)[0], 200)

    def test_sign_in_is_capped_per_account(self):
        os.environ["EP_RATE_IP"] = "1000"
        os.environ["EP_RATE_LOGIN"] = "1000"
        os.environ["EP_RATE_LOGIN_ACCOUNT"] = "3"
        self.workspace()
        body = json.dumps({"workspace": "rl-test", "username": "owner",
                           "password": "wrong-password"}).encode()
        codes = [self.req("POST", "/api/login", body,
                          {"Content-Type": "application/json"})[0] for _ in range(4)]
        self.assertEqual(codes, [401, 401, 401, 429])
        ok = self.req("POST", "/api/login", body, {"Content-Type": "application/json"})[0]
        self.assertEqual(ok, 429)  # still locked, even for the right password later

    def test_log_has_no_secrets(self):
        token = self.workspace()
        self.req("GET", "/api/health?token=SECRETQUERY", headers={"Authorization": "Bearer " + token})
        self.req("GET", "/api/health")
        with open(os.path.join(self.tmp, "access.log")) as f:
            log = f.read()
        self.assertIn("/api/health", log)
        self.assertIn("rl-test", log)
        self.assertNotIn(token, log)
        self.assertNotIn("SECRETQUERY", log)


if __name__ == "__main__":
    unittest.main()
