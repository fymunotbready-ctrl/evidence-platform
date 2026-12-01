import csv
import io
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

from core import verify as v
from modules.cybersecurity.questionnaire import finalize, write_answers

KEYS = ("EP_LLM_URL", "EP_LLM_PROVIDER", "EP_LLM_LOCAL_ONLY", "EP_LLM_KEY",
        "EP_LLM_MODEL", "EP_LLM_TIMEOUT", "EP_LLM_RETRIES")


class _Resp:
    """Minimal urlopen() response usable as a context manager."""

    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code):
    return urllib.error.HTTPError("http://127.0.0.1/v1/chat/completions", code,
                                  "err", {}, io.BytesIO(b""))


class ProviderEnv(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in KEYS}
        for k in KEYS:
            os.environ.pop(k, None)
        v.reset_stats()

    def tearDown(self):
        for k, val in self._saved.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val
        v.reset_stats()


class ModeTests(ProviderEnv):
    def test_default_is_off(self):
        self.assertEqual(v.provider()["effective"], "off")
        self.assertEqual(v.check("Q?", "E."), {"ok": True, "outcome": "off", "reason": "", "status": 0})

    def test_url_infers_hosted(self):
        os.environ["EP_LLM_URL"] = "https://api.example.com/v1/chat/completions"
        self.assertEqual(v.provider()["mode"], "hosted")

    def test_explicit_mock_needs_no_url(self):
        os.environ["EP_LLM_PROVIDER"] = "mock"
        info = v.provider()
        self.assertEqual((info["effective"], info["error"]), ("mock", ""))

    def test_invalid_mode_is_explicit_failure(self):
        os.environ["EP_LLM_PROVIDER"] = "claude"
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no network")):
            res = v.check("Q?", "E.")
        self.assertEqual((res["ok"], res["outcome"], res["reason"]), (False, "error", "invalid_mode"))
        self.assertEqual(v.state()["status"], "failed")
        self.assertEqual(v.state()["failures"], {"invalid_mode": 1})

    def test_local_requires_loopback(self):
        os.environ["EP_LLM_PROVIDER"] = "local"
        os.environ["EP_LLM_URL"] = "https://api.example.com/v1/chat/completions"
        self.assertEqual(v.provider()["error"], "local_requires_loopback")

    def test_local_loopback_accepted(self):
        os.environ["EP_LLM_PROVIDER"] = "local"
        os.environ["EP_LLM_URL"] = "http://127.0.0.1:11434/v1/chat/completions"
        self.assertEqual(v.provider()["error"], "")
        self.assertTrue(v.verify("Q?", "E.", call=lambda p: "YES"))

    def test_local_only_blocks_nonlocal_without_calling_out(self):
        os.environ["EP_LLM_PROVIDER"] = "hosted"
        os.environ["EP_LLM_URL"] = "https://api.example.com/v1/chat/completions"
        os.environ["EP_LLM_LOCAL_ONLY"] = "1"
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network call made")):
            res = v.check("Q?", "E.")
        self.assertEqual((res["outcome"], res["reason"]), ("error", "blocked_nonlocal"))
        st = v.state()
        self.assertEqual((st["status"], st["mode"], st["local_only"]), ("failed", "hosted", True))

    def test_local_mode_with_local_only_allows_loopback(self):
        os.environ["EP_LLM_PROVIDER"] = "local"
        os.environ["EP_LLM_URL"] = "http://localhost:11434/v1/chat/completions"
        os.environ["EP_LLM_LOCAL_ONLY"] = "1"
        self.assertEqual(v.provider()["error"], "")


class HttpFailureTests(ProviderEnv):
    def setUp(self):
        super().setUp()
        os.environ["EP_LLM_URL"] = "https://api.example.com/v1/chat/completions"
        os.environ["EP_LLM_RETRIES"] = "3"

    def test_401_is_auth_failed_and_not_retried(self):
        with mock.patch("urllib.request.urlopen", side_effect=_http_error(401)) as up, \
                mock.patch.object(v, "_sleep") as slept:
            res = v.check("Q?", "E.")
        self.assertEqual((res["ok"], res["outcome"], res["reason"], res["status"]),
                         (False, "error", "auth_failed", 401))
        self.assertEqual(up.call_count, 1)
        slept.assert_not_called()

    def test_404_is_endpoint_not_found_and_not_retried(self):
        with mock.patch("urllib.request.urlopen", side_effect=_http_error(404)) as up, \
                mock.patch.object(v, "_sleep"):
            res = v.check("Q?", "E.")
        self.assertEqual((res["reason"], res["status"]), ("endpoint_not_found", 404))
        self.assertEqual(up.call_count, 1)

    def test_403_is_forbidden(self):
        with mock.patch("urllib.request.urlopen", side_effect=_http_error(403)), \
                mock.patch.object(v, "_sleep"):
            self.assertEqual(v.check("Q?", "E.")["reason"], "forbidden")

    def test_429_retries_then_reports_rate_limited(self):
        with mock.patch("urllib.request.urlopen", side_effect=_http_error(429)) as up, \
                mock.patch.object(v, "_sleep"):
            res = v.check("Q?", "E.")
        self.assertEqual((res["reason"], res["status"]), ("rate_limited", 429))
        self.assertEqual(up.call_count, 3)

    def test_503_then_success_passes(self):
        payload = b'{"choices":[{"message":{"content":"YES"}}]}'
        effects = [_http_error(503), _Resp(payload)]
        with mock.patch("urllib.request.urlopen", side_effect=effects) as up, \
                mock.patch.object(v, "_sleep") as slept:
            res = v.check("Q?", "E.")
        self.assertEqual((res["ok"], res["outcome"]), (True, "pass"))
        self.assertEqual(up.call_count, 2)
        self.assertEqual(slept.call_count, 1)

    def test_timeout_is_reported(self):
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("slow")) as up, \
                mock.patch.object(v, "_sleep"):
            res = v.check("Q?", "E.")
        self.assertEqual((res["reason"], res["status"]), ("timeout", 0))
        self.assertEqual(up.call_count, 3)

    def test_connection_error_is_reported(self):
        err = urllib.error.URLError(ConnectionRefusedError(111, "refused"))
        with mock.patch("urllib.request.urlopen", side_effect=err), \
                mock.patch.object(v, "_sleep"):
            res = v.check("Q?", "E.")
        self.assertEqual(res["reason"], "connection")
        self.assertFalse(res["ok"])

    def test_invalid_json_is_reported(self):
        with mock.patch("urllib.request.urlopen", return_value=_Resp(b"<html>nope</html>")) as up, \
                mock.patch.object(v, "_sleep"):
            res = v.check("Q?", "E.")
        self.assertEqual((res["reason"], res["status"]), ("invalid_response", 200))
        self.assertEqual(up.call_count, 1)

    def test_missing_verdict_is_a_fail_not_a_pass(self):
        body = b'{"choices":[{"message":{"content":"I cannot answer that."}}]}'
        with mock.patch("urllib.request.urlopen", return_value=_Resp(body)):
            res = v.check("Q?", "E.")
        self.assertEqual((res["ok"], res["outcome"], res["reason"]), (False, "fail", "no_verdict"))

    def test_state_counts_failures_by_reason(self):
        with mock.patch("urllib.request.urlopen", side_effect=_http_error(401)):
            v.check("Q1?", "E1.")
            v.check("Q2?", "E2.")
        st = v.state()
        self.assertEqual(st["status"], "failed")
        self.assertEqual(st["failures"], {"auth_failed": 2})
        self.assertEqual(st["provider"], "hosted")


class MockProviderTests(ProviderEnv):
    def test_mock_mode_makes_no_network_call(self):
        os.environ["EP_LLM_PROVIDER"] = "mock"
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network call made")):
            ok = v.verify("Do you encrypt customer data at rest?",
                          "All customer data is encrypted at rest with AES-256.")
            no = v.verify("Do you have a bug bounty program?",
                          "All customer data is encrypted at rest with AES-256.")
        self.assertTrue(ok)
        self.assertFalse(no)
        self.assertEqual(v.state()["status"], "ok")

    def test_off_still_passes_without_calling(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network call made")):
            self.assertTrue(v.verify("Q?", "E."))


class ExportTests(ProviderEnv):
    def _rows(self, path):
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.reader(f))

    def test_answers_export_records_provider_and_local_only(self):
        os.environ["EP_LLM_PROVIDER"] = "mock"
        os.environ["EP_LLM_LOCAL_ONLY"] = "1"
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "answers.csv")
            write_answers(p, [{"question": "Q?", "answer": "A.", "confidence": 0.9,
                               "citations": [{"chunk_id": "p.md#1"}], "needs_review": False,
                               "verification": "pass"}])
            rows = self._rows(p)
        head, row = rows[0], rows[1]
        self.assertEqual(head[-3:], ["provider_mode", "local_only", "frameworks"])
        self.assertEqual(row[-3:], ["mock", "yes", ""])

    def test_finalize_keeps_provider_columns_from_run(self):
        os.environ["EP_LLM_PROVIDER"] = "mock"
        os.environ["EP_LLM_LOCAL_ONLY"] = "1"
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "answers.csv"), os.path.join(d, "final.csv")
            write_answers(src, [{"question": "Q?", "answer": "A.", "confidence": 0.9,
                                 "citations": [{"chunk_id": "p.md#1"}], "needs_review": False,
                                 "verification": "pass"}])
            os.environ["EP_LLM_PROVIDER"] = "hosted"
            os.environ.pop("EP_LLM_LOCAL_ONLY", None)
            rows = finalize(src, dst, [])
            out = self._rows(dst)
        self.assertEqual(rows[0][4:], ["pass", "mock", "yes", "", ""])  # last is frameworks
        self.assertEqual(out[0][-5:], ["verification", "provider_mode", "local_only", "reviewer", "frameworks"])
        self.assertEqual(out[1][-5:], ["pass", "mock", "yes", "", ""])

    def test_failed_check_marks_the_answer_for_review(self):
        from core.answer import answer
        from core.pipeline import Engine

        with tempfile.TemporaryDirectory() as d:
            eng = Engine(d, "acme")
            path = os.path.join(d, "policy.md")
            with open(path, "w") as f:
                f.write("All customer data is encrypted at rest with AES-256.\n")
            eng.ingest(path)
            os.environ["EP_LLM_URL"] = "https://api.example.com/v1/chat/completions"
            with mock.patch("urllib.request.urlopen", side_effect=_http_error(401)):
                res = answer("Do you encrypt data at rest?", eng.index)
        self.assertEqual(res["verification"], "error:auth_failed")
        self.assertTrue(res["needs_review"])
        self.assertEqual(res["confidence"], 0.5)


if __name__ == "__main__":
    unittest.main()
