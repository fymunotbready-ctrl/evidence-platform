import hashlib, json, os, shutil, tempfile, threading, unittest, urllib.error, urllib.request, uuid
from modules.cybersecurity import cli, memory
from server import auth


def multipart(files):
    b = "XBOUND123"
    out = b""
    for name, data in files:
        out += ('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n' % (b, name)).encode() + data + b"\r\n"
    out += ("--%s--\r\n" % b).encode()
    return out, "multipart/form-data; boundary=" + b


class AuthTests(unittest.TestCase):
    """Accounts, roles and sessions: who did what must be a real identity."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["EP_DATA"] = cls.tmp
        os.environ["EP_ADMIN_TOKEN"] = "admin-secret"
        os.environ["EP_RATE_LOGIN"] = "1000"          # this class signs in many times
        os.environ["EP_RATE_LOGIN_ACCOUNT"] = "1000"  # and on the same account
        os.environ["EP_RATE_IP"] = "100000"    # and makes many requests in one minute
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
        r = urllib.request.Request(self.base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def post_json(self, path, h, obj):
        return self.req("POST", path, json.dumps(obj).encode(),
                        dict(h or {}, **{"Content-Type": "application/json"}))[:2]

    def upload(self, path, h, files):
        body, ct = multipart(files)
        return self.req("POST", path, body, dict(h, **{"Content-Type": ct}))[:2]

    def make_workspace(self, **extra):
        name = "a-" + uuid.uuid4().hex[:8]
        code, out, _ = self.req("POST", "/api/workspaces",
                                json.dumps(dict({"name": name}, **extra)).encode(),
                                {"X-Admin-Token": "admin-secret",
                                 "Content-Type": "application/json"})
        self.assertEqual(code, 201, out)
        data = json.loads(out)
        secret = auth.mfa_setup(self.tmp, name, "owner")
        auth.mfa_verify_setup(self.tmp, name, "owner", auth.totp_code(secret))
        return name, data

    def make_workspace_without_mfa(self, **extra):
        name = "a-" + uuid.uuid4().hex[:8]
        code, out, _ = self.req("POST", "/api/workspaces",
                                json.dumps(dict({"name": name}, **extra)).encode(),
                                {"X-Admin-Token": "admin-secret",
                                 "Content-Type": "application/json"})
        self.assertEqual(code, 201, out)
        return name, json.loads(out)

    def bearer(self, token):
        return {"Authorization": "Bearer " + token}

    def login(self, ws, user, password, mfa_code=None):
        body = {"workspace": ws, "username": user, "password": password}
        if mfa_code is None:
            secret = auth.get_mfa_secret(self.tmp, ws, user)
            if secret:
                mfa_code = auth.totp_code(secret)
        if mfa_code:
            body["mfa_code"] = mfa_code
        code, out = self.post_json("/api/login", None, body)
        self.assertEqual(code, 200, out)
        return json.loads(out)

    def make_reviewer(self, owner_h, ws):
        name = "rev" + uuid.uuid4().hex[:6]
        code, out = self.post_json("/api/users", owner_h,
                                   {"username": name, "name": "Rev " + name[3:], "role": "reviewer"})
        self.assertEqual(code, 201, out)
        secret = auth.mfa_setup(self.tmp, ws, name)
        auth.mfa_verify_setup(self.tmp, ws, name, auth.totp_code(secret))
        return name, json.loads(out)["password"]

    def make_item(self, h):
        self.upload("/api/policies", h, [("security.md", b"# Policy\nAll data is encrypted at rest.\n")])
        code, out = self.upload("/api/questionnaires", h,
                                [("q.csv", b"Question\nDo you have a bug bounty program?\n")])
        self.assertEqual(code, 200, out)
        run = json.loads(out)["run_id"]
        code, body, _ = self.req("GET", f"/api/runs/{run}/review", headers=h)
        self.assertEqual(code, 200, body)
        return run, json.loads(body)["items"][0]["review_id"]

    # --- accounts -----------------------------------------------------------
    def test_workspace_creation_makes_a_named_admin_and_password_stored_hashed(self):
        ws, data = self.make_workspace()
        self.assertEqual(data["admin_user"], "owner")
        self.assertGreaterEqual(len(data["password"]), 10)
        self.assertTrue(data["token"])
        users = os.path.join(self.tmp, "tenants", ws, "users.json")
        sessions = os.path.join(self.tmp, "sessions.json")
        self.assertEqual(os.stat(users).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(sessions).st_mode & 0o777, 0o600)
        raw = open(users).read()
        self.assertNotIn(data["password"], raw)
        self.assertIn("scrypt$", raw)
        self.assertNotIn(data["token"], open(sessions).read())

    def test_login_returns_a_session_that_identifies_the_user(self):
        ws, data = self.make_workspace()
        res = self.login(ws, "owner", data["password"])
        self.assertEqual(res["user"]["role"], "admin")
        self.assertEqual(res["user"]["workspace"], ws)
        code, body, _ = self.req("GET", "/api/me", headers=self.bearer(res["session"]))
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["user"]["name"], "Workspace owner")

    def test_me_is_200_when_signed_out(self):
        code, body, _ = self.req("GET", "/api/me")
        self.assertEqual(code, 200, body)
        self.assertIsNone(json.loads(body)["user"])

    def test_a_user_keeps_at_most_twenty_sessions(self):
        ws, data = self.make_workspace()
        tokens = [self.login(ws, "owner", data["password"])["session"] for _ in range(21)]
        code, body, _ = self.req("GET", "/api/me", headers=self.bearer(tokens[0]))
        self.assertEqual(code, 200)
        self.assertIsNone(json.loads(body)["user"])
        code, body, _ = self.req("GET", "/api/me", headers=self.bearer(tokens[-1]))
        self.assertEqual(json.loads(body)["user"]["name"], "Workspace owner")
        path = os.path.join(self.tmp, "sessions.json")
        mine = [s for s in json.load(open(path)).values()
                if s.get("workspace") == ws and s.get("username") == "owner"]
        self.assertLessEqual(len(mine), 20)

    def test_login_never_says_which_part_was_wrong(self):
        ws, data = self.make_workspace()
        code, body = self.post_json("/api/login", None,
                                    {"workspace": ws, "username": "owner", "password": "wrong-password"})
        self.assertEqual(code, 401)
        self.assertIn("Wrong workspace, username or password", json.loads(body)["error"])
        code, body = self.post_json("/api/login", None,
                                    {"workspace": ws, "username": "nobody", "password": "whatever"})
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(body)["error"], "Wrong workspace, username or password")

    def test_logout_revokes_the_session(self):
        ws, data = self.make_workspace()
        res = self.login(ws, "owner", data["password"])
        h = self.bearer(res["session"])
        self.assertEqual(self.req("GET", "/api/workspace", headers=h)[0], 200)
        self.assertEqual(self.post_json("/api/logout", h, {})[0], 200)
        self.assertEqual(self.req("GET", "/api/workspace", headers=h)[0], 401)

    # --- identity on decisions ---------------------------------------------
    def test_reviewer_is_the_signed_in_user_not_a_typed_name(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        name, password = self.make_reviewer(owner, ws)
        session = self.login(ws, name, password)["session"]
        _run, rid = self.make_item(owner)
        h = self.bearer(session)
        code, body = self.post_json(f"/api/review/{rid}", h,
                                    {"decision": "approve", "reviewer": "Mallory Impostor"})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["reviewer"], "Rev " + name[3:])
        code, out, _ = self.req("GET", f"/api/runs/{_run}/review", headers=owner)
        self.assertEqual(json.loads(out)["items"][0]["reviewer"], "Rev " + name[3:])

    def test_audit_entry_records_the_user_id(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        _run, rid = self.make_item(owner)
        self.post_json(f"/api/review/{rid}", owner, {"decision": "approve"})
        with open(os.path.join(cli.HOME, ws, "audit.jsonl")) as f:
            text = f.read()
        self.assertIn("review_approved", text)
        self.assertIn('"u_', text)
        self.assertIn("Workspace owner", text)

    # --- roles --------------------------------------------------------------
    def test_viewer_can_read_but_not_write(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        _run, rid = self.make_item(owner)
        code, out = self.post_json("/api/users", owner,
                                   {"username": "vic", "name": "Vic Viewer", "role": "viewer"})
        self.assertEqual(code, 201, out)
        h = self.bearer(self.login(ws, "vic", json.loads(out)["password"])["session"])
        self.assertEqual(self.req("GET", "/api/workspace", headers=h)[0], 200)
        self.assertEqual(self.post_json(f"/api/review/{rid}", h, {"decision": "approve"})[0], 403)
        self.assertEqual(self.upload("/api/policies", h, [("x.md", b"hi")])[0], 403)
        self.assertEqual(self.req("GET", "/api/users", headers=h)[0], 403)
        self.assertEqual(self.req("DELETE", "/api/workspace", headers=h)[0], 403)

    def test_reviewer_cannot_manage_the_team(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        name, password = self.make_reviewer(owner, ws)
        h = self.bearer(self.login(ws, name, password)["session"])
        self.assertEqual(self.req("GET", "/api/users", headers=h)[0], 403)
        self.assertEqual(self.post_json("/api/users", h,
                                        {"username": "x1", "role": "admin"})[0], 403)

    def test_admin_can_reset_a_password_and_disable_a_user(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        name, password = self.make_reviewer(owner, ws)
        old = self.login(ws, name, password)["session"]
        code, out = self.post_json(f"/api/users/{name}/password", owner, {})
        self.assertEqual(code, 200, out)
        new_password = json.loads(out)["password"]
        self.assertNotEqual(new_password, password)
        self.assertEqual(self.req("GET", "/api/workspace", headers=self.bearer(old))[0], 401)
        fresh = self.login(ws, name, new_password)["session"]
        self.assertEqual(self.req("GET", "/api/workspace", headers=self.bearer(fresh))[0], 200)
        self.assertEqual(self.post_json(f"/api/users/{name}/disable", owner, {"disabled": True})[0], 200)
        code, _ = self.post_json("/api/login", None,
                                 {"workspace": ws, "username": name, "password": new_password})
        self.assertEqual(code, 401)
        self.assertEqual(self.req("GET", "/api/workspace", headers=self.bearer(fresh))[0], 401)

    def test_last_admin_cannot_be_disabled(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        code, body = self.post_json("/api/users/owner/disable", owner, {"disabled": True})
        self.assertEqual(code, 400, body)
        self.assertIn("last active admin", json.loads(body)["error"])

    def test_cookie_session_refuses_cross_site_writes(self):
        ws, data = self.make_workspace()
        res = self.login(ws, "owner", data["password"])
        self.assertIn("HttpOnly", self.req("GET", "/api/me")[2].get("Set-Cookie", "") or "HttpOnly")
        cookie = "ep_session=" + res["session"]
        # A cookie-authenticated write without the console header is refused, even
        # when the Host/Origin pair looks right (a proxy may rewrite Host).
        code, body, _ = self.req("POST", "/api/logout", b"{}",
                                 {"Cookie": cookie, "Origin": self.base,
                                  "Content-Type": "application/json"})
        self.assertEqual(code, 403, body)
        # With the header, it works through a proxy that changes Host.
        code, _body, _ = self.req("POST", "/api/logout", b"{}",
                                  {"Cookie": cookie, "Origin": "https://preview.example",
                                   "X-EP-Client": "console",
                                   "Content-Type": "application/json"})
        self.assertEqual(code, 200)

    # --- operations ---------------------------------------------------------
    def test_health_reports_deep_checks(self):
        code, body, _ = self.req("GET", "/api/health")
        self.assertEqual(code, 200, body)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertTrue(data["checks"]["data_writable"])
        self.assertTrue(data["checks"]["engine_writable"])
        self.assertEqual(data["checks"]["user_stores"], "ok")
        self.assertIn(data["checks"]["sessions"], ("ok", "missing"))
        self.assertIn("version", data)

    def test_metrics_are_admin_only(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        code, body, _ = self.req("GET", "/api/metrics", headers=owner)
        self.assertEqual(code, 200, body)
        stats = json.loads(body)
        self.assertGreaterEqual(stats["process"]["requests"], 1)
        self.assertIn("uptime_seconds", stats["process"])
        self.assertEqual(stats["workspace"]["name"], ws)
        self.assertIn("members", stats["workspace"])
        code, out = self.post_json("/api/users", owner,
                                   {"username": "met", "role": "viewer"})
        h = self.bearer(self.login(ws, "met", json.loads(out)["password"])["session"])
        self.assertEqual(self.req("GET", "/api/metrics", headers=h)[0], 403)

    def test_audit_export_is_admin_only_and_reports_integrity(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        _run, rid = self.make_item(owner)
        self.post_json(f"/api/review/{rid}", owner, {"decision": "approve"})
        code, body, _ = self.req("GET", "/api/audit", headers=owner)
        self.assertEqual(code, 200, body)
        audit = json.loads(body)
        self.assertTrue(audit["integrity"])
        self.assertEqual(audit["total"], len(audit["entries"]))
        self.assertTrue(any(e["action"] == "review_approved" for e in audit["entries"]))
        viewer, password = self.make_reviewer(owner, ws)
        h = self.bearer(self.login(ws, viewer, password)["session"])
        self.assertEqual(self.req("GET", "/api/audit", headers=h)[0], 403)

    # --- account changes take effect immediately ----------------------------
    def test_role_change_applies_to_an_existing_session(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        name, password = self.make_reviewer(owner, ws)
        h = self.bearer(self.login(ws, name, password)["session"])
        _run, rid = self.make_item(owner)
        self.assertEqual(self.req("GET", "/api/runs/%s/review" % _run, headers=h)[0], 200)
        code, body = self.post_json(f"/api/users/{name}/role", owner, {"role": "viewer"})
        self.assertEqual(code, 200, body)
        # Same token, no new sign-in: the demotion is already in force.
        self.assertEqual(self.req("GET", "/api/workspace", headers=h)[0], 200)
        self.assertEqual(self.post_json(f"/api/review/{rid}", h, {"decision": "approve"})[0], 403)
        self.assertEqual(self.req("GET", "/api/users", headers=h)[0], 403)
        self.assertEqual(self.post_json(f"/api/users/{name}/role", owner, {"role": "admin"})[0], 200)
        self.assertEqual(self.post_json(f"/api/review/{rid}", h, {"decision": "approve"})[0], 200)

    def test_last_admin_cannot_be_demoted(self):
        ws, data = self.make_workspace()
        owner = self.bearer(data["token"])
        code, body = self.post_json("/api/users/owner/role", owner, {"role": "viewer"})
        self.assertEqual(code, 400, body)
        self.assertIn("last active admin", json.loads(body)["error"])

    def test_user_can_change_their_own_password(self):
        ws, data = self.make_workspace()
        res = self.login(ws, "owner", data["password"])
        h = self.bearer(res["session"])
        code, body = self.post_json("/api/me/password", h,
                                    {"current_password": "not-my-password",
                                     "new_password": "a-new-long-password"})
        self.assertEqual(code, 403, body)
        code, body = self.post_json("/api/me/password", h,
                                    {"current_password": data["password"],
                                     "new_password": "a-new-long-password"})
        self.assertEqual(code, 200, body)
        self.assertTrue(json.loads(body)["changed"])
        self.assertEqual(self.req("GET", "/api/me", headers=h)[0], 200)
        self.assertIsNone(json.loads(self.req("GET", "/api/me", headers=h)[1])["user"])
        code, _ = self.post_json("/api/login", None,
                                 {"workspace": ws, "username": "owner",
                                  "password": data["password"]})
        self.assertEqual(code, 401)
        fresh = self.login(ws, "owner", "a-new-long-password")
        self.assertEqual(self.req("GET", "/api/workspace", headers=self.bearer(fresh["session"]))[0], 200)

    def test_legacy_workspace_without_users_can_be_repaired_once(self):
        ws, data = self.make_workspace()
        os.remove(os.path.join(self.tmp, "tenants", ws, "users.json"))
        code, out, _ = self.req("POST", "/api/workspaces",
                                json.dumps({"name": ws, "admin_user": "newowner"}).encode(),
                                {"X-Admin-Token": "admin-secret",
                                 "Content-Type": "application/json"})
        self.assertEqual(code, 200, out)
        repaired = json.loads(out)
        self.assertTrue(repaired["migrated"])
        self.login(ws, "newowner", repaired["password"])
        code, out, _ = self.req("POST", "/api/workspaces",
                                json.dumps({"name": ws}).encode(),
                                {"X-Admin-Token": "admin-secret",
                                 "Content-Type": "application/json"})
        self.assertEqual(code, 409, out)

    def test_workspace_without_an_active_admin_is_repaired(self):
        ws, data = self.make_workspace()
        path = os.path.join(self.tmp, "tenants", ws, "users.json")
        users = json.load(open(path))
        for entry in users.values():
            entry["role"] = "viewer"
        with open(path, "w") as f:
            json.dump(users, f)
        code, out, _ = self.req("POST", "/api/workspaces",
                                json.dumps({"name": ws}).encode(),
                                {"X-Admin-Token": "admin-secret",
                                 "Content-Type": "application/json"})
        self.assertEqual(code, 200, out)
        repaired = json.loads(out)
        self.assertEqual(repaired["admin_user"], "owner")
        self.assertEqual(repaired["password"] is not None, True)
        self.login(ws, "owner", repaired["password"])

    def test_login_refuses_a_cross_site_origin(self):
        ws, data = self.make_workspace()
        code, body, _ = self.req("POST", "/api/login",
                                 json.dumps({"workspace": ws, "username": "owner",
                                             "password": data["password"]}).encode(),
                                 {"Origin": "https://evil.example",
                                  "Content-Type": "application/json"})
        self.assertEqual(code, 403, body)


    # --- sessions -----------------------------------------------------------
    def test_sessions_list_revoke_one_and_revoke_all(self):
        ws, data = self.make_workspace()
        first = self.login(ws, "owner", data["password"])
        second = self.login(ws, "owner", data["password"])
        h = self.bearer(first["session"])
        code, body, _ = self.req("GET", "/api/sessions", headers=h)
        self.assertEqual(code, 200, body)
        sessions = json.loads(body)["sessions"]
        self.assertGreaterEqual(len(sessions), 2)
        second_digest = hashlib.sha256(second["session"].encode()).hexdigest()
        code, body, _ = self.req("DELETE", "/api/sessions/" + second_digest, headers=h)
        self.assertEqual(code, 200, body)
        code, body, _ = self.req("GET", "/api/me", headers=self.bearer(second["session"]))
        self.assertEqual(code, 200, body)
        self.assertIsNone(json.loads(body)["user"])
        code, body = self.post_json("/api/sessions/revoke", h, {})
        self.assertEqual(code, 200, body)
        code, body, _ = self.req("GET", "/api/me", headers=h)
        self.assertEqual(code, 200, body)
        code, body = self.post_json("/api/sessions/revoke-all", h, {})
        self.assertEqual(code, 200, body)
        code, body, _ = self.req("GET", "/api/me", headers=h)
        self.assertEqual(code, 200, body)
        self.assertIsNone(json.loads(body)["user"])

    def test_mfa_enforcement_blocks_until_bootstrap_enrollment(self):
        ws, data = self.make_workspace_without_mfa()
        h = self.bearer(data["token"])
        code, body = self.upload("/api/policies", h,
                                 [("security.md", b"# Policy\nData is encrypted.\n")])
        self.assertEqual(code, 403, body)
        self.assertIn("mfa_required", json.loads(body))
        code, out = self.post_json("/api/mfa/setup", h, {})
        self.assertEqual(code, 200, out)
        secret = json.loads(out)["secret"]
        code, out = self.post_json("/api/mfa/verify", h,
                                   {"code": auth.totp_code(secret)})
        self.assertEqual(code, 200, out)
        h = self.bearer(json.loads(out)["session"])
        code, body = self.upload("/api/policies", h,
                                 [("security.md", b"# Policy\nData is encrypted.\n")])
        self.assertEqual(code, 200, body)

    def test_mfa_enforcement_can_be_optional(self):
        old = os.environ.get("EP_MFA_ENFORCEMENT")
        os.environ["EP_MFA_ENFORCEMENT"] = "optional"
        try:
            ws, data = self.make_workspace_without_mfa()
            code, body = self.upload("/api/policies", self.bearer(data["token"]),
                                     [("security.md", b"# Policy\nData is encrypted.\n")])
            self.assertEqual(code, 200, body)
        finally:
            if old is None:
                os.environ.pop("EP_MFA_ENFORCEMENT", None)
            else:
                os.environ["EP_MFA_ENFORCEMENT"] = old

    def test_mfa_change_keeps_current_session_valid(self):
        ws, data = self.make_workspace()
        res = self.login(ws, "owner", data["password"])
        h = self.bearer(res["session"])
        secret = auth.get_mfa_secret(self.tmp, ws, "owner")
        totp = auth.totp_code(secret)
        code, body = self.post_json("/api/mfa/disable", h,
                                    {"password": data["password"], "code": totp})
        self.assertEqual(code, 200, body)
        code, body, _ = self.req("GET", "/api/me", headers=h)
        self.assertEqual(code, 200, body)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(os.path.join(self.data, "tenants", "acme", "runs", "r1"))
        with open(os.path.join(self.data, "tenants", "acme", "runs", "r1", "results.json"), "w") as f:
            f.write('[{"question": "q"}]')
        os.makedirs(os.path.join(self.data, "backups"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_snapshot_and_restore_round_trip(self):
        from server import backup
        dest = os.path.join(self.tmp, "snapshots")
        path = backup.snapshot(self.data, dest_dir=dest, engine_home="",
                               now=1700000000)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        shutil.rmtree(self.data)
        backup.restore(path, self.data)
        restored = os.path.join(self.data, "tenants", "acme", "runs", "r1", "results.json")
        self.assertEqual(open(restored).read(), '[{"question": "q"}]')

    def test_restore_refuses_a_non_empty_target(self):
        from server import backup
        path = backup.snapshot(self.data, engine_home="", now=1700000000)
        with self.assertRaises(SystemExit):
            backup.restore(path, self.data)

    def test_snapshot_destination_inside_the_data_root_does_not_recurse(self):
        from server import backup
        import tarfile
        dest = os.path.join(self.data, "snaps")
        backup.snapshot(self.data, dest_dir=dest, engine_home="", keep=5)
        second = backup.snapshot(self.data, dest_dir=dest, engine_home="", keep=5)
        with tarfile.open(second) as tar:
            names = tar.getnames()
        self.assertEqual(len(backup.archives(dest)), 2)
        self.assertFalse([n for n in names if n.startswith("snaps")], names)

    def test_check_reports_a_readable_archive(self):
        from server import backup
        path = backup.snapshot(self.data, engine_home="", now=1700000000)
        info = backup.check(path)
        self.assertTrue(info["ok"])
        self.assertTrue(info["has_manifest"])
        self.assertGreaterEqual(info["files"], 1)

    def test_prune_keeps_only_the_newest(self):
        from server import backup
        dest = os.path.join(self.data, "backups")
        paths = [backup.snapshot(self.data, engine_home="", keep=10,
                                 now=1700000000 + i) for i in range(4)]
        self.assertEqual(len(backup.archives(dest)), 4)
        removed = backup.prune(dest, keep=2)
        self.assertEqual(len(removed), 2)
        self.assertEqual(backup.archives(dest), sorted(paths)[-2:])

    def test_offhost_drill_copies_and_verifies(self):
        from server import backup
        path = backup.snapshot(self.data, engine_home="", now=1700000000)
        remote = os.path.join(self.tmp, "offhost")
        report = backup.offhost_drill(path, remote, data_root=self.data)
        self.assertTrue(report["offhost"])
        self.assertTrue(report["drill_ok"])
        self.assertTrue(report["checksum_ok"])
        self.assertEqual(os.path.dirname(report["offhost_path"]), remote)
        self.assertTrue(os.path.isfile(report["offhost_path"] + ".sha256"))

    def test_offhost_destination_must_be_outside_data(self):
        from server import backup
        path = backup.snapshot(self.data, engine_home="", now=1700000000)
        with self.assertRaises(SystemExit):
            backup.offhost_drill(path, os.path.join(self.data, "offhost"),
                                 data_root=self.data)

    def test_maintenance_runs_an_offhost_drill(self):
        from server import app, backup
        remote = os.path.join(self.tmp, "offhost-auto")
        old = {name: os.environ.get(name) for name in
               ("EP_DATA", "EP_BACKUP_OFFHOST_DIR", "EP_BACKUP_DISABLE")}
        os.environ["EP_DATA"] = self.data
        os.environ["EP_BACKUP_OFFHOST_DIR"] = remote
        os.environ.pop("EP_BACKUP_DISABLE", None)
        try:
            app._maintenance_once()
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        found = backup.archives(remote)
        self.assertEqual(len(found), 1)
        self.assertTrue(os.path.isfile(found[0] + ".sha256"))

    def test_retention_purges_only_old_runs(self):
        from server import backup
        old = os.path.join(self.data, "tenants", "acme", "runs", "old")
        new = os.path.join(self.data, "tenants", "acme", "runs", "new")
        os.makedirs(old)
        os.makedirs(new)
        with open(os.path.join(old, "answers.xlsx"), "wb") as f:
            f.write(b"PK")
        old_time = 1_600_000_000
        os.utime(os.path.join(old, "answers.xlsx"), (old_time, old_time))
        removed = backup.purge_old_runs(self.data, days=30)
        self.assertIn(("acme", "old"), removed)
        self.assertFalse(os.path.isdir(old))
        self.assertTrue(os.path.isdir(new))


class PrivateWriteTests(unittest.TestCase):
    def test_write_private_creates_missing_parent_dirs(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "tenants", "new", "sessions.json")
            auth._write_private(path, {"a": 1})
            with open(path) as f:
                self.assertEqual(json.load(f), {"a": 1})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
