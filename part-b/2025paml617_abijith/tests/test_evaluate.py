"""Offline checks for inference configuration and evaluation scoring."""

import json
from unittest import TestCase
from unittest.mock import patch

from eval.evaluate import request_settings, run_case
from registry.registry import Registry


class EvaluateTests(TestCase):
    def setUp(self):
        self.prompt = Registry().get("rerun_readiness", "1.1.0")
        self.expected = {"decision": "hold", "reason_code": "incomplete_evidence"}

    def test_model_options_extend_prompt_defaults(self):
        settings, strip_think = request_settings(
            self.prompt, "qwen3:4b", {"think": False, "options": {"num_ctx": 4096}}
        )
        self.assertEqual(settings["options"]["num_ctx"], 4096)
        self.assertEqual(settings["options"]["seed"], 42)
        self.assertEqual(settings["options"]["num_predict"], self.prompt.default_params["num_predict"])
        self.assertIs(settings["think"], False)
        self.assertIs(strip_think, False)

    @patch("eval.evaluate.requests.post")
    def test_reasoning_repair_keeps_first_pass_failure(self, post):
        post.return_value.json.return_value = {
            "message": {"content": "<think>deliberation</think>" + json.dumps(self.expected)}
        }
        row = run_case(self.prompt, [], self.expected, "deepseek-r1:8b", {}, "http://localhost")
        self.assertFalse(row["first_pass_valid"])
        self.assertTrue(row["valid"])
        self.assertTrue(row["exact_match"])
        self.assertEqual(row["repair"], "strip_think")

    @patch("eval.evaluate.requests.post")
    def test_valid_wrong_output_is_a_miss(self, post):
        wrong = {"decision": "escalate", "reason_code": "unknown_failure"}
        post.return_value.json.return_value = {"message": {"content": json.dumps(wrong)}}
        row = run_case(self.prompt, [], self.expected, "qwen3:4b", {}, "http://localhost")
        self.assertTrue(row["first_pass_valid"])
        self.assertFalse(row["exact_match"])
        self.assertEqual(row["actual"], wrong)
