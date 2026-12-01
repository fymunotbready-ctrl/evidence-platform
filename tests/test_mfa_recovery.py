import json, os, shutil, tempfile, threading, unittest, urllib.error, urllib.request, uuid

from modules.cybersecurity import cli, memory
from server import auth


def _tmp_env():
    tmp = tempfile.mkdtemp()
    os.environ["EP_DATA"] = tmp
    os.environ["EP_ADMIN_TOKEN"] = "admin-secret"
    os.environ["EP_RATE_IP"] = "100000"
    os.environ["EP_RATE_LOGIN"] = "1000"
    os.environ["EP_RATE_LOGIN_ACCOUNT"] = "1000"
    os.environ.pop("EP_LLM_URL", None)
    old_mem, old_home = memory.ROOT, cli.HOME
    memory.ROOT = os.path.join(tmp, "memory")
    cli.HOME = os.path.join(tmp, "engine")
    os.makedirs(cli.HOME, exist_ok=True)
    return tmp, old_mem, old_home


class MfaRecoveryAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.old_mem, self.old_home = _tmp_env()
        self.data = self.tmp
        self.ws = "acme"
        os.makedirs(os.path.join(self.data, "tenants", self.ws), exist_ok=True)
        self.user, self.password = auth.create_user(
            self.data, self.ws, "alice", "admin", password="LongPass123!")
        secret = auth.mfa_setup(self.data, self.ws, "alice")
        auth.mfa_verify_setup(self.data, self.ws, "alice", auth.totp_code(secret))

    def tearDown(self):
        memory.ROOT, cli.HOME = self.old_mem, self.old_home
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_generate_returns_unique_plaintext_and_stores_hashes(self):
        codes = auth.generate_recovery_codes(self.data, self.ws, "alice", count=4)
        self.assertEqual(len(codes), 4)
        self.assertEqual(len(set(codes)), 4)
        self.assertEqual(auth.recovery_codes_remaining(self.data, self.ws, "alice"), 4)
        status = auth.mfa_status(self.data, self.ws, "alice")
        self.assertEqual(status["recovery_codes"], 4)
        self.assertEqual(status["backup_codes_remaining"], 4)
        with open(auth.users_path(self.data, self.ws)) as f:
            raw = f.read()
        for code in codes:
            self.assertNotIn(code, raw)

    def test_consume_is_one_time_and_normalizes_input(self):
        codes = auth.generate_recovery_codes(self.data, self.ws, "alice", n=3)
        self.assertTrue(auth.consume_recovery_code(self.data, self.ws, "alice",
                                                "  " + codes[0].lower() + "  "))
        self.assertEqual(auth.recovery_codes_remaining(self.data, self.ws, "alice"), 2)
        self.assertFalse(auth.consume_recovery_code(self.data, self.ws, "alice", codes[0]))
        self.assertFalse(auth.consume_recovery_code(self.data, self.ws, "alice", "not-a-code"))
        self.assertEqual(auth.recovery_codes_remaining(self.data, self.ws, "alice"), 2)
        self.assertTrue(auth.is_valid_recovery_code(self.data, self.ws, "alice", codes[1]))

    def test_regeneration_replaces_previous_codes(self):
        old = auth.generate_recovery_codes(self.data, self.ws, "alice", count=2)
        new = auth.generate_recovery_codes(self.data, self.ws, "alice", count=3,
                                          num=3)
        self.assertEqual(len(new), 3)
        for code in old:
            self.assertFalse(auth.consume_recovery_code(self.data, self.ws, "alice", code))
        self.assertTrue(auth.consume_recovery_code(self.data, self.ws, "alice", new[0]))
        self.assertFalse(auth.consume_recovery_code(self.data, self.ws, "alice", new[0]))

    def test_invalidation_clears_all_codes(self):
        codes = auth.generate_recovery_codes(self.data, self.ws, "alice", count=2)
        self.assertTrue(auth.invalidate_recovery_codes(self.data, self.ws, "alice"))
        self.assertEqual(auth.recovery_codes_remaining(self.data, self.ws, "alice"), 0)
        for code in codes:
            self.assertFalse(auth.consume_recovery_code(self.data, self.ws, "alice", code))
        self.assertTrue(auth.clear_recovery_codes(self.data, self.ws, "alice"))

    def test_disable_mfa_clears_recovery_codes(self):
        secret = auth.mfa_setup(self.data, self.ws, "alice")
        self.assertTrue(auth.mfa_verify_setup(self.data, self.ws, "alice",
                                             auth.totp_code(secret)))
        auth.generate_recovery_codes(self.data, self.ws, "alice", count=2)
        self.assertTrue(auth.mfa_disable(self.data, self.ws, "alice",
                                         self.password, auth.totp_code(secret)))
        self.assertEqual(auth.recovery_codes_remaining(self.data, self.ws, "alice"), 0)

    def test_aliases_point_to_canonical_functions(self):
        self.assertIs(auth.generate_mfa_recovery_codes, auth.generate_recovery_codes)
        self.assertIs(auth.mfa_consume_recovery_code, auth.consume_recovery_code)
        self.assertIs(auth.backup_codes_remaining, auth.recovery_codes_remaining)


class MfaRecoveryHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.old_mem, cls.old_home = _tmp_env()
        os.environ["EP_RATE_IP"] = "100000"
        from server import app
        cls.httpd = app.serve(0)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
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

    def post_json(self, path, headers, obj):
        data = json.dumps(obj).encode()
        h = dict(headers or {})
        h["Content-Type"] = "application/json"
        return self.req("POST", path, data, h)

    def test_generate_status_and_login_with_recovery_code(self):
        # create workspace
        name = "w-" + uuid.uuid4().hex[:8]
        code, out = self.req("POST", "/api/workspaces",
                             json.dumps({"name": name}).encode(),
                             {"X-Admin-Token": "admin-secret",
                              "Content-Type": "application/json"})
        self.assertEqual(code, 201, out)
        data = json.loads(out)
        ws = name
        password = data["password"]
        from server import auth as _auth
        _secret = _auth.mfa_setup(self.tmp, ws, "owner")
        _auth.mfa_verify_setup(self.tmp, ws, "owner", _auth.totp_code(_secret))

        owner_h = {"Authorization": "Bearer " + data["token"]}

        # enable MFA
        code, out = self.post_json("/api/mfa/setup", owner_h, {})
        self.assertEqual(code, 200, out)
        secret = json.loads(out)["secret"]
        totp = auth.totp_code(secret)
        code, out = self.post_json("/api/mfa/verify", owner_h, {"code": totp})
        self.assertEqual(code, 200, out)
        new_token = json.loads(out).get("session")
        if new_token:
            owner_h = {"Authorization": "Bearer " + new_token}

        # generate recovery codes
        code, out = self.post_json("/api/mfa/recovery-codes", owner_h,
                                   {"password": password, "code": auth.totp_code(secret),
                                    "count": 3})
        self.assertEqual(code, 200, out)
        payload = json.loads(out)
        codes = payload.get("codes") or payload.get("recovery_codes")
        self.assertEqual(len(codes), 3)

        # status
        code, out = self.req("GET", "/api/mfa/recovery-codes", headers=owner_h)
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out).get("count"), 3)

        # login with a recovery code succeeds
        code, out = self.post_json("/api/login", None,
                                   {"workspace": ws, "username": "owner",
                                    "password": password, "recovery_code": codes[0]})
        self.assertEqual(code, 200, out)

        # same code cannot be reused
        code, out = self.post_json("/api/login", None,
                                   {"workspace": ws, "username": "owner",
                                    "password": password, "recovery_code": codes[0]})
        self.assertEqual(code, 401, out)

        # regeneration invalidates old codes
        code, out = self.post_json("/api/mfa/recovery-codes", owner_h,
                                   {"password": password, "code": auth.totp_code(secret),
                                    "action": "regenerate", "count": 2})
        self.assertEqual(code, 200, out)
        new_codes = json.loads(out).get("codes") or json.loads(out).get("recovery_codes")
        self.assertEqual(len(new_codes), 2)
        code, out = self.post_json("/api/login", None,
                                   {"workspace": ws, "username": "owner",
                                    "password": password, "recovery_code": codes[1]})
        self.assertEqual(code, 401, out)
        code, out = self.post_json("/api/login", None,
                                   {"workspace": ws, "username": "owner",
                                    "password": password, "recovery_code": new_codes[0]})
        self.assertEqual(code, 200, out)

        # disable clears codes
        code, out = self.req("GET", "/api/mfa/recovery-codes", headers=owner_h)
        self.assertEqual(code, 200, out)
        totp = auth.totp_code(secret)
        code, out = self.post_json("/api/mfa/disable", owner_h,
                                   {"password": password, "code": totp})
        self.assertEqual(code, 200, out)
        new_token = json.loads(out).get("session")
        if new_token:
            owner_h = {"Authorization": "Bearer " + new_token}
        code, out = self.req("GET", "/api/mfa/recovery-codes", headers=owner_h)
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out).get("count"), 0)


if __name__ == "__main__":
    unittest.main()
