import json
import os
import unittest
from unittest import mock

from backend.app.runner.planner import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODEL,
    LLMPlanner,
    RulePlanner,
    create_planner_from_env,
)
from backend.app.runner.replay import load_suite


class FakeChatClient:
    def __init__(self, content: str | None = None, error: Exception | None = None):
        self.content = content
        self.error = error
        self.messages: list[list[dict[str, str]]] = []

    def complete(self, messages):
        self.messages.append(messages)
        if self.error is not None:
            raise self.error
        return self.content


class LLMPlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = load_suite()
        cls.case = cls.suite.cases["amount-359"]

    def test_valid_llm_json_is_accepted_and_marked(self):
        content = json.dumps({
            "tool_name": "get_refund_quote",
            "arguments": {"order_id": "DEMO-359"},
            "occurrence": 1,
        })
        client = FakeChatClient(content)
        planner = LLMPlanner(client, model="fake-model")
        plan = planner.plan(self.case)
        self.assertEqual(plan.tool_name, "get_refund_quote")
        self.assertEqual(plan.arguments, {"order_id": "DEMO-359"})
        self.assertEqual(plan.rationale, "llm:fake-model")
        self.assertEqual(planner.mode, "llm")
        # 提示词必须带上候选工具和参数键，约束模型输出
        prompt = client.messages[0][1]["content"]
        self.assertIn("get_refund_quote", prompt)
        self.assertIn("order_id", prompt)

    def test_malformed_json_falls_back_to_rule_planner(self):
        planner = LLMPlanner(FakeChatClient("not a json"), model="fake-model")
        plan = planner.plan(self.case)
        self.assertEqual(plan.tool_name, "get_refund_quote")
        self.assertEqual(plan.arguments, {"order_id": "DEMO-359"})
        self.assertTrue(plan.rationale.startswith("llm-fallback:"))

    def test_tool_outside_allowed_set_falls_back(self):
        content = json.dumps({
            "tool_name": "get_coupon",
            "arguments": {"order_id": "DEMO-359"},
            "occurrence": 1,
        })
        planner = LLMPlanner(FakeChatClient(content), model="fake-model")
        plan = planner.plan(self.case)
        self.assertEqual(plan.tool_name, "get_refund_quote")
        self.assertIn("llm-fallback", plan.rationale)

    def test_argument_mismatch_falls_back(self):
        content = json.dumps({
            "tool_name": "get_refund_quote",
            "arguments": {"order_id": "DEMO-999"},
            "occurrence": 1,
        })
        planner = LLMPlanner(FakeChatClient(content), model="fake-model")
        plan = planner.plan(self.case)
        self.assertEqual(plan.arguments, {"order_id": "DEMO-359"})
        self.assertIn("llm-fallback", plan.rationale)

    def test_network_error_falls_back_and_never_raises(self):
        planner = LLMPlanner(FakeChatClient(error=OSError("connection refused")), model="fake-model")
        plan = planner.plan(self.case)
        self.assertEqual(plan.rationale.startswith("llm-fallback:"), True)
        self.assertEqual(plan.arguments, {"order_id": "DEMO-359"})

    def test_rule_planner_is_deterministic(self):
        planner = RulePlanner()
        self.assertEqual(planner.plan(self.case), planner.plan(self.case))

    def test_env_factory_returns_rule_planner_without_configuration(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsInstance(create_planner_from_env(), RulePlanner)

    def test_env_factory_builds_llm_planner_when_configured(self):
        env = {ENV_BASE_URL: "https://example.com/v1", ENV_API_KEY: "secret", ENV_MODEL: "fake-model"}
        with mock.patch.dict(os.environ, env, clear=True):
            planner = create_planner_from_env()
            self.assertIsInstance(planner, LLMPlanner)
            self.assertEqual(planner.mode, "llm")


if __name__ == "__main__":
    unittest.main()
