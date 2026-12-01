import unittest

from backend.app.runner.graph import _AGENT_GRAPH, build_agent_graph, execute_run
from backend.app.runner.planner import RulePlanner
from backend.app.runner.replay import load_suite


class AgentGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = load_suite()
        cls.graph_view = _AGENT_GRAPH.get_graph()

    def test_graph_has_four_business_nodes(self):
        nodes = set(self.graph_view.nodes.keys())
        self.assertEqual(nodes, {"__start__", "plan", "tool", "transform", "respond", "__end__"})

    def test_graph_edges_include_conditional_short_circuit(self):
        edges = {(edge.source, edge.target) for edge in self.graph_view.edges}
        self.assertIn(("__start__", "plan"), edges)
        self.assertIn(("plan", "tool"), edges)
        # tool 的条件边：通过则转换，失败/缺回放则直接结束
        self.assertIn(("tool", "transform"), edges)
        self.assertIn(("tool", "__end__"), edges)
        self.assertIn(("transform", "respond"), edges)
        self.assertIn(("respond", "__end__"), edges)

    def test_rule_planner_is_deterministic_and_uses_case_declaration(self):
        planner = RulePlanner()
        case = self.suite.cases["amount-359"]
        first = planner.plan(case)
        second = planner.plan(case)
        self.assertEqual(first, second)
        self.assertEqual(first.tool_name, "get_refund_quote")
        self.assertEqual(first.arguments, {"order_id": "DEMO-359"})

    def test_graph_can_be_rebuilt_with_another_planner(self):
        # 证明 Planner 是可替换接缝：换实现不改图结构
        rebuilt = build_agent_graph(RulePlanner())
        self.assertEqual(
            set(rebuilt.get_graph().nodes.keys()),
            set(self.graph_view.nodes.keys()),
        )

    def test_missing_fixture_short_circuits_before_transform(self):
        case = self.suite.cases["missing-candidate"]
        run = execute_run(self.suite, case, "fen-v2", "legacy-yuan")
        self.assertEqual(set(run.trace), {"request", "tool_call"})
        self.assertEqual(run.first_failure.code, "FIXTURE_MISS")
        self.assertEqual(run.first_failure.status, "inconclusive")


if __name__ == "__main__":
    unittest.main()
