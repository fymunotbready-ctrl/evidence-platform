"""Exercise the hosted LLM drafting path end to end against a local stub server.

The real path is OpenAI-compatible HTTP (core.verify._http_call). Here a
loopback HTTP server stands in for the provider, so the provider gating, request
body, Authorization header, response parsing and the agent's draft -> critique ->
route flow are all the production code.
"""
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core import agent, verify
from core.pipeline import Engine

STUB_DRAFT = "Yes, customer data is encrypted at rest with AES-256."
QUESTION = "Do you encrypt customer data at rest?"
PASSAGE = "All customer data is encrypted at rest with AES-256."


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_a):  # keep test output clean
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        prompt = ((body.get("messages") or [{}])[0].get("content") or "")
        self.server.seen.append({"path": self.path, "body": body,
                                 "authorization": self.headers.get("Authorization")})
        mode = self.server.mode
        if mode == "unauthorized":
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"bad key"}')
            return
        if "You check security questionnaire answers" in prompt:
            content = "YES"
        elif mode == "decline":
            content = "NOT_SUPPORTED"
        else:
            content = STUB_DRAFT
        payload = {"choices": [{"message": {"content": content}}]}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class HostedDraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        keys = ("EP_LLM_URL", "EP_LLM_PROVIDER", "EP_LLM_MODEL", "EP_LLM_KEY",
                "EP_LLM_LOCAL_ONLY", "EP_LLM_RETRIES", "EP_LLM_TIMEOUT")
        self.old = {k: os.environ.get(k) for k in keys}
        for key in keys:
            os.environ.pop(key, None)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.seen = []
        self.server.mode = "draft"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        os.environ["EP_LLM_PROVIDER"] = "hosted"
        os.environ["EP_LLM_URL"] = "http://127.0.0.1:%d/v1/chat/completions" % self.server.server_port
        os.environ["EP_LLM_MODEL"] = "stub-model"
        os.environ["EP_LLM_KEY"] = "stub-key"
        os.environ["EP_LLM_RETRIES"] = "1"
        os.environ["EP_LLM_TIMEOUT"] = "5"

        policy = os.path.join(self.tmp, "security.md")
        with open(policy, "w") as f:
            f.write("# Encryption\nAll customer data is encrypted at rest with AES-256.\n")
        self.engine = Engine(os.path.join(self.tmp, "engine"), "acme")
        self.engine.ingest(policy)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for key, value in self.old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_hosted_completion_uses_the_http_contract(self):
        info = verify.provider()
        self.assertEqual(info["effective"], "hosted")
        self.assertEqual(info["host"], "127.0.0.1")

        self.assertEqual(agent.draft(QUESTION, PASSAGE), STUB_DRAFT)
        seen = self.server.seen[-1]
        self.assertEqual(seen["path"], "/v1/chat/completions")
        self.assertEqual(seen["body"]["model"], "stub-model")
        self.assertEqual(seen["authorization"], "Bearer stub-key")
        self.assertIn(QUESTION, seen["body"]["messages"][0]["content"])
        self.assertIn("AES-256", seen["body"]["messages"][0]["content"])

    def test_agent_auto_answers_with_a_hosted_grounded_draft(self):
        result = agent.run(self.engine, [QUESTION],
                           llm=lambda q, p: agent.draft(q, p))[0]
        self.assertEqual(result["answer"], STUB_DRAFT)
        self.assertTrue(result["citations"])
        self.assertEqual(result["automation"], "auto")
        self.assertFalse(result["needs_review"])
        self.assertTrue(str(result["verification"]).startswith("pass"))
        draft_stage = [s for s in result["agent"]["trace"] if s["stage"] == "draft"][0]
        self.assertEqual(draft_stage["detail"], "grounded LLM draft")
        # Both drafting and the YES/NO critique went over the HTTP path.
        self.assertGreaterEqual(len(self.server.seen), 2)

    def test_not_supported_reply_falls_back_to_extraction(self):
        self.server.mode = "decline"
        result = agent.run(self.engine, [QUESTION],
                           llm=lambda q, p: agent.draft(q, p))[0]
        self.assertNotEqual(result["answer"], STUB_DRAFT)
        self.assertIn("AES-256", result["answer"])
        draft_stage = [s for s in result["agent"]["trace"] if s["stage"] == "draft"][0]
        self.assertEqual(draft_stage["detail"], "extractive draft")

    def test_provider_error_is_reported_not_swallowed_to_auto(self):
        self.server.mode = "unauthorized"
        result = agent.run(self.engine, [QUESTION],
                           llm=lambda q, p: agent.draft(q, p))[0]
        self.assertIn("AES-256", result["answer"])
        self.assertEqual(result["needs_review"], True)
        self.assertEqual(result["automation"], "review")
        self.assertIn("auth_failed", str(result["verification"]))


if __name__ == "__main__":
    unittest.main()
