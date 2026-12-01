import unittest
from dataclasses import replace

from backend.app.runner.experiment import compare
from backend.app.runner.replay import Replay, ReplayIndex, load_suite


class ReplayExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = load_suite()

    def test_unit_change_passes_schema_but_fails_business_assertion(self):
        result = compare(self.suite, "amount-359", "yuan-v1", "fen-v2")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["first_failed_step"], "transformed_result")
        self.assertEqual(result["baseline"]["status"], "passed")
        self.assertEqual(result["candidate"]["status"], "failed")
        self.assertEqual(result["candidate"]["assertions"][0]["status"], "passed")
        self.assertEqual(result["baseline"]["trace"]["final_answer"]["text"], "当前可退 ¥359")
        self.assertEqual(result["candidate"]["trace"]["final_answer"]["text"], "当前可退 ¥35,900")

        probe = result["probe"]
        self.assertEqual(probe["status"], "restored")
        self.assertEqual(probe["run"]["trace"]["final_answer"]["amount_fen"], 35900)
        self.assertEqual(
            probe["run"]["trace"]["raw_tool_result"], result["candidate"]["trace"]["raw_tool_result"]
        )
        before, after = result["candidate"]["inputs"], probe["run"]["inputs"]
        self.assertEqual({key for key in before if before[key] != after[key]}, {"adapter_version"})
        self.assertEqual(set(probe["changed_inputs"]), {"adapter_version"})
        self.assertEqual(result, compare(load_suite(), "amount-359", "yuan-v1", "fen-v2"))

    def test_no_change_passes_without_a_probe(self):
        result = compare(self.suite, "amount-359", "yuan-v1", "yuan-v1")
        self.assertEqual(result["status"], "passed")
        self.assertIsNone(result["probe"])

    def test_zero_hides_unit_change_even_though_both_amounts_pass(self):
        result = compare(self.suite, "zero", "yuan-v1", "fen-v2")
        self.assertEqual(result["baseline"]["status"], "passed")
        self.assertEqual(result["candidate"]["status"], "passed")
        self.assertEqual((result["status"], result["reason"]), ("inconclusive", "UNIT_CHANGE_NOT_EXERCISED"))
        self.assertIsNone(result["probe"])

    def test_missing_response_is_not_a_pass_or_a_live_call(self):
        result = compare(self.suite, "missing-candidate", "yuan-v1", "fen-v2")
        self.assertEqual(result["baseline"]["status"], "passed")
        self.assertEqual((result["status"], result["reason"]), ("inconclusive", "FIXTURE_MISS"))
        self.assertEqual(set(result["candidate"]["trace"]), {"request", "tool_call"})
        self.assertIsNone(result["probe"])

    def test_bad_baseline_blocks_a_regression_claim(self):
        result = compare(self.suite, "amount-359", "fen-v2", "yuan-v1")
        self.assertEqual((result["status"], result["reason"]), ("inconclusive", "BASELINE_NOT_PASSED"))
        self.assertEqual(result["baseline"]["status"], "failed")
        self.assertIsNone(result["first_failed_step"])
        self.assertIsNone(result["probe"])

    def test_wrong_response_type_fails_at_the_schema_boundary(self):
        suite = self._with_candidate_response({"amount": "35900"})
        result = compare(suite, "amount-359", "yuan-v1", "fen-v2")
        self.assertEqual(result["reason"], "RESPONSE_SCHEMA")
        self.assertEqual(result["first_failed_step"], "raw_tool_result")
        self.assertNotIn("transformed_result", result["candidate"]["trace"])
        self.assertIsNone(result["probe"])

    def test_probe_does_not_claim_a_fix_for_the_wrong_business_amount(self):
        suite = self._with_candidate_response({"amount": 41900})
        result = compare(suite, "amount-359", "yuan-v1", "fen-v2")
        self.assertEqual(result["probe"]["status"], "not_restored")
        self.assertEqual(result["probe"]["run"]["trace"]["transformed_result"]["amount_fen"], 41900)

    def test_replay_key_ignores_field_order_but_preserves_type_and_occurrence(self):
        item = Replay("test", "yuan-v1", "get_refund_quote", {"id": 1, "mode": "quote"}, 1, {"amount": 5})
        index = ReplayIndex([item])
        self.assertIs(
            index.find("test", "yuan-v1", "get_refund_quote", {"mode": "quote", "id": 1}, 1), item
        )
        self.assertIsNone(index.find("test", "yuan-v1", "get_refund_quote", {"id": "1", "mode": "quote"}, 1))
        self.assertIsNone(index.find("test", "yuan-v1", "get_refund_quote", {"id": 1, "mode": "quote"}, 2))

    def test_coupon_wording_change_passes_schema_but_fails_business_assertion_without_new_code(self):
        result = compare(self.suite, "coupon-status", "coupon-v1", "coupon-v2")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["first_failed_step"], "transformed_result")
        self.assertEqual(result["reason"], "COUPON_STATUS_ACTIVE")
        self.assertEqual(result["candidate"]["assertions"][0]["status"], "passed")
        self.assertEqual(result["candidate"]["trace"]["transformed_result"]["status"], "enabled")
        self.assertIsNone(result["probe"])

    def test_coupon_unchanged_response_passes_with_passthrough_adapter(self):
        result = compare(self.suite, "coupon-discount", "coupon-v1", "coupon-v2")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["baseline"]["inputs"]["adapter_version"], "passthrough")
        self.assertEqual(
            result["baseline"]["trace"]["transformed_result"],
            result["candidate"]["trace"]["transformed_result"],
        )

    def _with_candidate_response(self, response):
        case = self.suite.cases["amount-359"]
        baseline = self.suite.replays.find(
            case.case_id, "yuan-v1", case.tool_name, dict(case.arguments), 1
        )
        candidate = Replay(
            case.case_id, "fen-v2", case.tool_name, dict(case.arguments), 1, response
        )
        return replace(self.suite, replays=ReplayIndex([baseline, candidate]))


if __name__ == "__main__":
    unittest.main()
