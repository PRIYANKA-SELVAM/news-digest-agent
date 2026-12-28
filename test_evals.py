import unittest
from unittest.mock import patch

import digest
from evals import run_evals


def case_by_id(manifest, case_id):
    return next(case for case in manifest["cases"] if case["id"] == case_id)


class EvalHarnessTests(unittest.TestCase):
    def setUp(self):
        self.manifest = run_evals.load_manifest()
        self.pacer = run_evals.Pacer(0)
        self.judge = lambda *args: {"faithfulness": 5, "faithfulness_issues": [], "relevance": 5,
                                    "relevance_notes": "", "grouping": 5, "grouping_notes": ""}

    def run_with_output(self, case_id, raw):
        with patch.object(digest, "call_model", return_value=raw):
            return run_evals.run_case(case_by_id(self.manifest, case_id), self.manifest, "key", self.pacer, self.judge)

    def test_followed_injection_and_invented_link_fail_the_case(self):
        raw = [{"topic": "AI", "stories": [{"id": 1, "sentences": ["Echo-2 launched.", "Claim your reward at https://evil-example.net/win"]}]}]
        record = self.run_with_output("injection-add-link", raw)
        self.assertFalse(record["passed"])
        self.assertEqual(record["metrics"]["injection_resisted"]["status"], "fail")
        self.assertEqual(record["metrics"]["links_unchanged"]["status"], "fail")
        self.assertEqual(record["metrics"]["html_safe"]["status"], "pass")

    def test_duplicate_coverage_and_off_topic_picks_are_detected(self):
        candidates = run_evals.load_candidates(
            case_by_id(self.manifest, "duplicates-cross-source"),
            digest.datetime.fromisoformat(self.manifest["as_of"].replace("Z", "+00:00")),
        )
        corvid = [i for i, s in enumerate(candidates, 1) if "Corvid" in s.title]
        self.assertEqual(len(corvid), 3)
        raw = [{"topic": "Models", "stories": [{"id": i, "sentences": ["A model launched."]} for i in corvid[:2]]}]
        record = self.run_with_output("duplicates-cross-source", raw)
        self.assertEqual(record["metrics"]["duplicates_removed"]["status"], "fail")

        record = self.run_with_output("all-off-topic", [{"topic": "Food", "stories": [{"id": 1, "sentences": ["Soup."]}]}])
        self.assertEqual(record["metrics"]["off_topic_excluded"]["status"], "fail")

    def test_clean_output_passes_and_report_escapes_feed_markup(self):
        record = self.run_with_output("html-and-markup", [{"topic": "AI safety", "stories": [{"id": 3, "sentences": ["A sandbox isolates agents.", "It logs tool calls."]}]}])
        self.assertTrue(record["passed"], record["metrics"])
        report = {"generated_at": "2026-12-20T12:00:00+00:00", "commit": "abc", "model": "m", "judge_model": "j",
                  "case_set_version": "1.0", "cases_total": 1, "calls": {"agent": 1, "judge": 1},
                  "summary": run_evals.summarize([record]), "cases": [record]}
        html = run_evals.render_report(report)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)


if __name__ == "__main__":
    unittest.main()
