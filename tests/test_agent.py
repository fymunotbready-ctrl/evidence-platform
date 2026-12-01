import os
import shutil
import tempfile
import unittest

from core import agent
from core.pipeline import Engine


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = {k: os.environ.get(k) for k in
                    ("EP_LLM_URL", "EP_LLM_PROVIDER", "EP_LLM_LOCAL_ONLY")}
        for key in self.old:
            os.environ.pop(key, None)
        policy = os.path.join(self.tmp, "security.md")
        with open(policy, "w") as f:
            f.write("# Encryption\nAll customer data is encrypted at rest with AES-256.\n")
        self.engine = Engine(os.path.join(self.tmp, "engine"), "acme")
        self.engine.ingest(policy)

    def tearDown(self):
        for key, value in self.old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_supported_question_is_cited_and_auto_routed(self):
        result = agent.run(self.engine, ["Do you encrypt customer data at rest?"])[0]
        self.assertIn("AES-256", result["answer"])
        self.assertTrue(result["citations"])
        self.assertEqual(result["automation"], "auto")
        self.assertEqual(result["agent"]["name"], agent.AGENT_NAME)
        stages = [step["stage"] for step in result["agent"]["trace"]]
        self.assertEqual(stages, ["plan", "retrieve", "draft", "critique", "route"])
        self.assertEqual(result["agent"]["trace"][-1]["status"], "auto")
        self.assertFalse(result["needs_review"])

    def test_unsupported_question_is_queued_for_review(self):
        result = agent.run(self.engine, ["Do you have a public bug bounty program?"])[0]
        self.assertEqual(result["automation"], "review")
        self.assertFalse(result["citations"])
        self.assertIn("no supporting evidence", result["agent"]["reason"])
        self.assertTrue(result["needs_review"])
        self.assertEqual(len(self.engine.queue.pending()), 1)

    def test_llm_draft_keeps_the_citation(self):
        result = agent.run(
            self.engine,
            ["Do you encrypt customer data at rest?"],
            llm=lambda _q, _p: "Yes, customer data is encrypted at rest with AES-256.",
        )[0]
        self.assertEqual(result["answer"],
                         "Yes, customer data is encrypted at rest with AES-256.")
        self.assertTrue(result["citations"])
        draft = [s for s in result["agent"]["trace"] if s["stage"] == "draft"][0]
        self.assertEqual(draft["detail"], "grounded LLM draft")

    def test_mock_provider_can_draft_without_network(self):
        from core import verify

        os.environ["EP_LLM_PROVIDER"] = "mock"
        out = verify.complete("Question: Do you encrypt data at rest?\n"
                              "Evidence: All customer data is encrypted at rest with AES-256.\n")
        self.assertIn("AES-256", out)

    def test_empty_llm_draft_falls_back_to_extraction(self):
        result = agent.run(
            self.engine,
            ["Do you encrypt customer data at rest?"],
            llm=lambda _q, _p: "",
        )[0]
        self.assertIn("AES-256", result["answer"])
        draft = [s for s in result["agent"]["trace"] if s["stage"] == "draft"][0]
        self.assertEqual(draft["detail"], "extractive draft")


if __name__ == "__main__":
    unittest.main()
