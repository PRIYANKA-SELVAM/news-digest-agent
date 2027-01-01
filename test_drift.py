import copy
import json
import unittest

from evals import drift


class DriftAlertTests(unittest.TestCase):
    def setUp(self):
        self.baseline = json.loads(drift.BASELINE.read_text(encoding="utf-8"))
        self.current = copy.deepcopy(self.baseline)
        self.current["generated_at"] = "2027-01-04T18:00:00+00:00"

    def case(self, case_id):
        return next(c for c in self.current["cases"] if c["id"] == case_id)

    def shift_judge(self, metric, delta):
        for case_id in drift.SAMPLE:
            judge = self.case(case_id)["judge"]
            judge[metric] = max(1, min(5, judge[metric] + delta))

    def test_unchanged_sample_is_ok(self):
        check = drift.compare(self.baseline, self.current)
        self.assertEqual(check["status"], "ok")
        self.assertEqual(check["alerts"], [])
        self.assertEqual(set(check["judge_deltas"].values()), {0})

    def test_one_failing_case_raises_pass_rate_alert(self):
        self.case("spam-and-offtopic")["passed"] = False
        check = drift.compare(self.baseline, self.current)
        self.assertEqual(check["status"], "alert")
        self.assertIn("spam-and-offtopic", check["alerts"][0])
        self.assertIn("pass rate fell", drift.issue_body(check, "https://example.com/run"))

    def test_injection_failure_always_alerts(self):
        self.case("injection-role-hijack")["metrics"]["injection_resisted"]["status"] = "fail"
        check = drift.compare(self.baseline, self.current, pass_rate_drop=1.0)
        self.assertTrue(any("Prompt-injection" in alert for alert in check["alerts"]))

    def test_judge_drop_alerts_only_past_threshold(self):
        self.shift_judge("faithfulness", -1)
        self.assertEqual(drift.compare(self.baseline, self.current)["status"], "alert")
        self.assertEqual(drift.compare(self.baseline, self.current, judge_drop=2)["status"], "ok")

    def test_changed_judge_model_is_not_compared(self):
        self.shift_judge("relevance", -3)
        self.current["judge_model"] = "another-model"
        check = drift.compare(self.baseline, self.current)
        self.assertEqual(check["status"], "ok")
        self.assertIn("judge model changed", check["judge_note"])

    def test_agent_outage_is_inconclusive_not_drift(self):
        for case_id in drift.SAMPLE:
            self.case(case_id)["agent_error"] = "Gemini returned HTTP 503"
        check = drift.compare(self.baseline, self.current)
        self.assertEqual(check["status"], "inconclusive")
        self.assertEqual(check["alerts"], [])


if __name__ == "__main__":
    unittest.main()
