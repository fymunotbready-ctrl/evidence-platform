import hashlib
import hmac
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server import billing


def multipart(files):
    b = "----epb" + uuid.uuid4().hex
    body = b""
    for name, data in files:
        body += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n").encode() + data + b"\r\n"
    body += f"--{b}--\r\n".encode()
    return body, f"multipart/form-data; boundary={b}"


def sign(payload, secret, when=None):
    stamp = int(time.time() if when is None else when)
    mac = hmac.new(secret.encode(), b"%d." % stamp + payload, hashlib.sha256).hexdigest()
    return "t=%d,v1=%s" % (stamp, mac)


class BillingUnitTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.ws = "acme"
        os.makedirs(os.path.join(self.root, "tenants", self.ws))
        billing.ensure(self.root, self.ws)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_new_workspace_starts_on_trial(self):
        state = billing.load(self.root, self.ws)
        self.assertEqual(state["plan"], "trial")
        self.assertEqual(billing.active_plan(self.root, self.ws), "trial")
        self.assertEqual(billing.limits("trial")["seats"], 3)

    def test_quota_blocks_at_the_limit_and_sends_402(self):
        limit = billing.limits("trial")["questions"]
        billing.check(self.root, self.ws, "questions", limit)
        billing.record(self.root, self.ws, "questions", limit)
        with self.assertRaises(billing.QuotaExceeded) as ctx:
            billing.check(self.root, self.ws, "questions", 1)
        self.assertEqual(ctx.exception.status, 402)
        self.assertIn("Upgrade", str(ctx.exception))
        # Agent runs have their own allowance.
        billing.check(self.root, self.ws, "agent_runs", 1)

    def test_canceled_subscription_falls_back_to_trial_limits(self):
        billing.set_plan(self.root, self.ws, "business", customer="cus_1",
                         subscription="sub_1", status="active")
        self.assertEqual(billing.active_plan(self.root, self.ws), "business")
        billing.set_plan(self.root, self.ws, "business", status="canceled")
        self.assertEqual(billing.active_plan(self.root, self.ws), "trial")
        self.assertEqual(billing.load(self.root, self.ws)["plan"], "business")

    def test_plans_can_be_tuned_by_environment(self):
        os.environ["EP_LIMIT_TEAM_QUESTIONS"] = "7"
        try:
            self.assertEqual(billing.limits("team")["questions"], 7)
        finally:
            os.environ.pop("EP_LIMIT_TEAM_QUESTIONS", None)

    def test_usage_is_scoped_to_the_month(self):
        state = billing.load(self.root, self.ws)
        state["usage"] = {"2000-01": {"questions": 99}}
        billing._write(self.root, self.ws, state)
        self.assertEqual(billing.usage(self.root, self.ws)["questions"], 0)
        billing.record(self.root, self.ws, "questions", 2)
        self.assertEqual(billing.usage(self.root, self.ws)["questions"], 2)

    def test_trial_length_comes_from_the_environment(self):
        def fresh():
            root = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, root, True)
            billing.ensure(root, "newco")
            return billing.load(root, "newco")["trial_ends_at"]

        before = int(time.time())
        os.environ["EP_TRIAL_DAYS"] = "3"
        try:
            end = fresh()
        finally:
            os.environ.pop("EP_TRIAL_DAYS", None)
        self.assertAlmostEqual(end - before, 3 * 86400, delta=5)

        os.environ["EP_TRIAL_DAYS"] = "0"
        try:
            root = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, root, True)
            billing.ensure(root, "instant")
            self.assertTrue(billing.trial_expired(root, "instant"))
        finally:
            os.environ.pop("EP_TRIAL_DAYS", None)

    def test_trial_expiry_boundary_locks_questions_and_agent_runs(self):
        end = billing.trial_end(self.root, self.ws)
        self.assertIsNotNone(end)
        # One second before the deadline the free allowance still applies.
        billing.check(self.root, self.ws, "questions", 1, now=end - 1)
        self.assertEqual(billing.allowance(self.root, self.ws, now=end - 1)["questions"], 25)
        self.assertFalse(billing.trial_expired(self.root, self.ws, now=end - 1))
        # At the deadline it is gone.
        self.assertTrue(billing.trial_expired(self.root, self.ws, now=end))
        self.assertEqual(billing.allowance(self.root, self.ws, now=end),
                         {"questions": 0, "seats": 0, "agent_runs": 0})
        for kind in ("questions", "agent_runs"):
            with self.assertRaises(billing.QuotaExceeded) as ctx:
                billing.check(self.root, self.ws, kind, 1, now=end)
            self.assertEqual(ctx.exception.status, 402)
            self.assertIn("free trial ended", str(ctx.exception))

    def test_summary_reports_an_expired_trial(self):
        state = billing.load(self.root, self.ws)
        state["trial_ends_at"] = int(time.time()) - 60
        billing._write(self.root, self.ws, state)
        data = billing.summary(self.root, self.ws, seats_used=1)
        self.assertTrue(data["trial_expired"])
        self.assertTrue(data["locked"])
        self.assertEqual(data["limits"]["questions"], 0)
        self.assertEqual(data["remaining"]["questions"], 0)
        self.assertEqual(data["trial_ends_at"], int(time.time()) - 60)

    def test_paid_subscription_ignores_the_trial_end_date(self):
        state = billing.load(self.root, self.ws)
        state.update(plan="team", status="active", customer="cus_1", subscription="sub_1",
                     trial_ends_at=int(time.time()) - 30 * 86400)
        billing._write(self.root, self.ws, state)
        self.assertFalse(billing.trial_expired(self.root, self.ws))
        self.assertEqual(billing.allowance(self.root, self.ws)["questions"], 500)
        billing.check(self.root, self.ws, "questions", 100)
        data = billing.summary(self.root, self.ws)
        self.assertFalse(data["trial_expired"])
        self.assertFalse(data["locked"])
        self.assertEqual(data["limits"], {"questions": 500, "seats": 10, "agent_runs": 200})

    def test_records_written_before_trial_expiry_still_expire(self):
        state = billing.load(self.root, self.ws)
        state["trial_ends_at"] = None
        state["updated_at"] = int(time.time()) - 20 * 86400
        billing._write(self.root, self.ws, state)
        self.assertTrue(billing.trial_expired(self.root, self.ws))

    def test_checkout_sends_a_server_side_subscription_session(self):
        os.environ["EP_STRIPE_SECRET_KEY"] = "sk_test_123"
        os.environ["EP_STRIPE_PRICE_TEAM"] = "price_team_123"
        seen = {}

        def fake_post(url, data, headers):
            seen.update(url=url, data=data, headers=headers)
            return 200, json.dumps({"id": "cs_test_1", "url": "https://checkout.stripe.test/cs_test_1"}).encode()

        try:
            url = billing.create_checkout(self.root, self.ws, "team",
                                          "https://app.test/app?ok", "https://app.test/app?no",
                                          http_post=fake_post)
        finally:
            os.environ.pop("EP_STRIPE_SECRET_KEY", None)
            os.environ.pop("EP_STRIPE_PRICE_TEAM", None)
        self.assertEqual(url, "https://checkout.stripe.test/cs_test_1")
        self.assertTrue(seen["url"].endswith("/v1/checkout/sessions"))
        self.assertEqual(seen["headers"]["Authorization"], "Bearer sk_test_123")
        self.assertIn("mode=subscription", seen["data"])
        self.assertIn("client_reference_id=" + self.ws, seen["data"])
        self.assertIn("line_items%5B0%5D%5Bprice%5D=price_team_123", seen["data"])

    def test_checkout_omits_customer_creation_in_subscription_mode(self):
        os.environ["EP_STRIPE_SECRET_KEY"] = "sk_test_123"
        os.environ["EP_STRIPE_PRICE_TEAM"] = "price_team_123"
        seen = {}

        def fake_post(url, data, headers):
            seen["data"] = data
            return 200, json.dumps({"id": "cs_1", "url": "https://checkout.stripe.test/cs_1"}).encode()

        try:
            billing.create_checkout(self.root, self.ws, "team",
                                    "https://app.test/app?ok", "https://app.test/app?no",
                                    http_post=fake_post)
        finally:
            os.environ.pop("EP_STRIPE_SECRET_KEY", None)
            os.environ.pop("EP_STRIPE_PRICE_TEAM", None)
        params = urllib.parse.parse_qs(seen["data"])
        self.assertEqual(params["mode"], ["subscription"])
        # Stripe only accepts customer_creation in payment mode.
        self.assertNotIn("customer_creation", params)

    def test_checkout_requires_configuration(self):
        for key in ("EP_STRIPE_SECRET_KEY", "EP_STRIPE_PRICE_TEAM"):
            os.environ.pop(key, None)
        with self.assertRaises(RuntimeError):
            billing.create_checkout(self.root, self.ws, "team", "https://a.test/ok", "https://a.test/no")
        with self.assertRaises(ValueError):
            billing.create_checkout(self.root, self.ws, "free", "https://a.test/ok", "https://a.test/no")

    def test_checkout_refuses_duplicate_active_subscription(self):
        os.environ["EP_STRIPE_SECRET_KEY"] = "sk_test_123"
        os.environ["EP_STRIPE_PRICE_TEAM"] = "price_team_123"
        billing.set_plan(self.root, self.ws, "team", customer="cus_1",
                         subscription="sub_1", status="active")
        try:
            with self.assertRaises(RuntimeError) as ctx:
                billing.create_checkout(self.root, self.ws, "team",
                                        "https://a.test/ok", "https://a.test/no")
            self.assertIn("already has a subscription", str(ctx.exception))
        finally:
            os.environ.pop("EP_STRIPE_SECRET_KEY", None)
            os.environ.pop("EP_STRIPE_PRICE_TEAM", None)

    def test_checkout_allows_resubscribe_after_cancellation(self):
        os.environ["EP_STRIPE_SECRET_KEY"] = "sk_test_123"
        os.environ["EP_STRIPE_PRICE_TEAM"] = "price_team_123"
        billing.set_plan(self.root, self.ws, "team", customer="cus_1",
                         subscription="sub_1", status="canceled")

        def fake_post(url, data, headers):
            return 200, json.dumps({"id": "cs_2", "url": "https://checkout.stripe.test/cs_2"}).encode()

        try:
            url = billing.create_checkout(self.root, self.ws, "team",
                                          "https://a.test/ok", "https://a.test/no",
                                          http_post=fake_post)
        finally:
            os.environ.pop("EP_STRIPE_SECRET_KEY", None)
            os.environ.pop("EP_STRIPE_PRICE_TEAM", None)
        self.assertEqual(url, "https://checkout.stripe.test/cs_2")

    def test_webhook_signature_rejects_tampering_and_stale_requests(self):
        payload = b'{"id":"evt_1"}'
        good = sign(payload, "whsec_test")
        self.assertTrue(billing.verify_webhook(payload, good, "whsec_test"))
        self.assertFalse(billing.verify_webhook(payload + b" ", good, "whsec_test"))
        self.assertFalse(billing.verify_webhook(payload, good, "whsec_other"))
        self.assertFalse(billing.verify_webhook(payload, sign(payload, "whsec_test", when=time.time() - 3600),
                                                "whsec_test"))
        self.assertFalse(billing.verify_webhook(payload, "", "whsec_test"))
        self.assertFalse(billing.verify_webhook(payload, good, ""))

    def test_checkout_event_upgrades_the_workspace(self):
        event = {"type": "checkout.session.completed",
                 "data": {"object": {"client_reference_id": self.ws, "customer": "cus_9",
                                     "subscription": "sub_9", "metadata": {"plan": "team"}}}}
        change = billing.apply_event(self.root, event)
        self.assertEqual(change["plan"], "team")
        state = billing.load(self.root, self.ws)
        self.assertEqual(state["stripe_customer"], "cus_9")
        self.assertEqual(state["subscription"], "sub_9")
        self.assertEqual(billing.active_plan(self.root, self.ws), "team")

    def test_checkout_completion_does_not_store_the_session_expiry_as_the_period_end(self):
        session_expiry = int(time.time()) + 86400
        event = {"type": "checkout.session.completed",
                 "data": {"object": {"client_reference_id": self.ws, "customer": "cus_9",
                                     "subscription": "sub_9", "expires_at": session_expiry,
                                     "metadata": {"plan": "team"}}}}
        billing.apply_event(self.root, event)
        state = billing.load(self.root, self.ws)
        self.assertEqual(state["plan"], "team")
        self.assertEqual(state["subscription"], "sub_9")
        self.assertIsNone(state["current_period_end"])

        # The subscription event is the source of truth for the billing period.
        billing.apply_event(self.root, {
            "type": "customer.subscription.updated",
            "data": {"object": {"id": "sub_9", "customer": "cus_9", "status": "active",
                                "current_period_end": 1770000000,
                                "metadata": {"workspace": self.ws, "plan": "team"}}}})
        self.assertEqual(billing.load(self.root, self.ws)["current_period_end"], 1770000000)

    def test_period_end_is_read_from_subscription_items_when_moved_off_the_subscription(self):
        billing.apply_event(self.root, {
            "type": "customer.subscription.updated",
            "data": {"object": {"id": "sub_9", "customer": "cus_9", "status": "active",
                                "items": {"data": [{"current_period_end": 1770001234}]},
                                "metadata": {"workspace": self.ws, "plan": "team"}}}})
        self.assertEqual(billing.load(self.root, self.ws)["current_period_end"], 1770001234)

    def test_deletion_event_downgrades_to_trial(self):
        billing.set_plan(self.root, self.ws, "team", customer="cus_9", subscription="sub_9")
        event = {"type": "customer.subscription.deleted",
                 "data": {"object": {"id": "sub_9", "customer": "cus_9",
                                     "metadata": {"workspace": self.ws, "plan": "team"}}}}
        billing.apply_event(self.root, event)
        state = billing.load(self.root, self.ws)
        self.assertEqual(state["status"], "canceled")
        self.assertEqual(billing.active_plan(self.root, self.ws), "trial")

    def test_unrelated_events_are_ignored(self):
        self.assertIsNone(billing.interpret_event({"type": "invoice.paid", "data": {"object": {}}}))
        self.assertIsNone(billing.interpret_event({"type": "checkout.session.completed",
                                                   "data": {"object": {}}}))


class StripeStub(BaseHTTPRequestHandler):
    calls = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode()
        StripeStub.calls.append({"path": self.path, "body": body,
                                 "auth": self.headers.get("Authorization", "")})
        out = json.dumps({"id": "cs_test_stub", "url": "https://checkout.stripe.test/cs_test_stub"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class BillingApiTests(unittest.TestCase):
    """The endpoints a customer's browser and Stripe's servers actually hit."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.stripe = ThreadingHTTPServer(("127.0.0.1", 0), StripeStub)
        threading.Thread(target=cls.stripe.serve_forever, daemon=True).start()
        env = {
            "EP_DATA": cls.tmp,
            "EP_ADMIN_TOKEN": "admin-secret-0123456789",
            "EP_STRIPE_SECRET_KEY": "sk_test_stub",
            "EP_STRIPE_PRICE_TEAM": "price_team_stub",
            "EP_STRIPE_PRICE_BUSINESS": "price_biz_stub",
            "EP_STRIPE_API": "http://127.0.0.1:%d" % cls.stripe.server_address[1],
            "EP_STRIPE_WEBHOOK_SECRET": "whsec_stub",
            "EP_LIMIT_TRIAL_QUESTIONS": "2",
            "EP_LIMIT_TRIAL_AGENT_RUNS": "1",
        }
        cls.saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        from modules.cybersecurity import memory
        from modules.cybersecurity import cli
        cls.old_mem, cls.old_home = memory.ROOT, cli.HOME
        memory.ROOT = os.path.join(cls.tmp, "memory")
        cli.HOME = os.path.join(cls.tmp, "engine")
        os.makedirs(cli.HOME, exist_ok=True)
        from server import app
        cls.httpd = app.serve(0)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        from modules.cybersecurity import memory
        from modules.cybersecurity import cli
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.stripe.shutdown()
        cls.stripe.server_close()
        memory.ROOT, cli.HOME = cls.old_mem, cls.old_home
        for key, value in cls.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, method, path, body=None, headers=None):
        r = urllib.request.Request(self.base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def workspace(self):
        name = "b-" + uuid.uuid4().hex[:8]
        code, out = self.req("POST", "/api/workspaces", json.dumps({"name": name}).encode(),
                             {"X-Admin-Token": "admin-secret-0123456789",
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
        return self.req("POST", path, json.dumps(obj).encode(),
                        dict(h, **{"Content-Type": "application/json"}))

    def test_billing_summary_and_quota_are_enforced_per_workspace(self):
        h, name = self.workspace()
        code, out = self.req("GET", "/api/billing", headers=h)
        self.assertEqual(code, 200)
        data = json.loads(out)
        self.assertEqual(data["plan"], "trial")
        self.assertEqual(data["limits"]["questions"], 2)

        self.upload("/api/policies", h, [("security.md", b"All customer data is encrypted at rest with AES-256.\n")])
        ok, body = self.upload("/api/questionnaires", h,
                               [("q.csv", b"Question\nDo you encrypt data at rest?\nIs data encrypted in transit?\n")])
        self.assertEqual(ok, 200, body)

        code, out = self.req("GET", "/api/billing", headers=h)
        self.assertEqual(json.loads(out)["usage"]["questions"], 2)

        code, body = self.upload("/api/questionnaires", h,
                                 [("q2.csv", b"Question\nDo you encrypt data at rest?\n")])
        self.assertEqual(code, 402, body)
        payload = json.loads(body)
        self.assertEqual(payload["kind"], "questions")
        self.assertIn("Upgrade", payload["error"])

    def test_seat_limit_blocks_extra_users(self):
        h, _name = self.workspace()
        for i in range(2):
            code, body = self.post_json("/api/users", h,
                                        {"username": "user%d" % i, "role": "viewer"})
            self.assertEqual(code, 201, body)
        code, body = self.post_json("/api/users", h, {"username": "extra", "role": "viewer"})
        self.assertEqual(code, 402, body)
        self.assertEqual(json.loads(body)["kind"], "seats")

    def test_checkout_returns_a_hosted_url_and_webhook_upgrades_the_plan(self):
        h, name = self.workspace()
        StripeStub.calls.clear()
        code, out = self.post_json("/api/billing/checkout", h, {"plan": "team"})
        self.assertEqual(code, 200, out)
        self.assertEqual(json.loads(out)["url"], "https://checkout.stripe.test/cs_test_stub")
        self.assertTrue(StripeStub.calls)
        self.assertIn("client_reference_id=" + name, StripeStub.calls[-1]["body"])
        self.assertNotIn("customer_creation", StripeStub.calls[-1]["body"])

        event = {"type": "checkout.session.completed",
                 "data": {"object": {"client_reference_id": name, "customer": "cus_api",
                                     "subscription": "sub_api",
                                     "metadata": {"plan": "team"}}}}
        payload = json.dumps(event).encode()
        code, out = self.req("POST", "/api/stripe/webhook", payload,
                             {"Content-Type": "application/json",
                              "Stripe-Signature": sign(payload, "whsec_stub")})
        self.assertEqual(code, 200, out)

        code, out = self.req("GET", "/api/billing", headers=h)
        data = json.loads(out)
        self.assertEqual(data["plan"], "team")
        self.assertEqual(data["limits"]["questions"], 500)
        self.assertTrue(data["portal_available"])

    def test_expired_trial_blocks_uploads_and_new_users(self):
        h, name = self.workspace()
        state = billing.load(self.tmp, name)
        state["trial_ends_at"] = int(time.time()) - 1
        billing._write(self.tmp, name, state)
        self.upload("/api/policies", h, [("security.md", b"All customer data is encrypted at rest.\n")])

        code, body = self.upload("/api/questionnaires", h,
                                 [("q.csv", b"Question\nDo you encrypt data at rest?\n")])
        self.assertEqual(code, 402, body)
        payload = json.loads(body)
        self.assertIn("free trial ended", payload["error"])
        self.assertEqual(payload["kind"], "questions")

        code, body = self.post_json("/api/users", h, {"username": "late", "role": "viewer"})
        self.assertEqual(code, 402, body)
        self.assertEqual(json.loads(body)["kind"], "seats")

        code, out = self.req("GET", "/api/billing", headers=h)
        data = json.loads(out)
        self.assertTrue(data["trial_expired"])
        self.assertTrue(data["locked"])

    def test_webhook_rejects_an_unsigned_event(self):
        event = {"type": "checkout.session.completed",
                 "data": {"object": {"client_reference_id": "someone", "metadata": {"plan": "business"}}}}
        code, _ = self.req("POST", "/api/stripe/webhook", json.dumps(event).encode(),
                           {"Content-Type": "application/json"})
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
