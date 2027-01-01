import json
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

from opentelemetry import trace

import digest
import observability
import telemetry

COLLECTOR, _ = telemetry.setup()


def gemini_response(payload, usage):
    body = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(payload)}]}}],
            "usageMetadata": usage}
    return BytesIO(json.dumps(body).encode())


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        COLLECTOR.spans.clear()

    @patch("digest.time.sleep")
    @patch("digest.urlopen")
    def test_gemini_span_records_usage_cost_and_retries_without_secrets(self, open_url, _sleep):
        open_url.side_effect = [
            HTTPError("https://example.com", 503, "busy", {}, None),
            gemini_response([], {"promptTokenCount": 1000, "candidatesTokenCount": 150, "thoughtsTokenCount": 50}),
        ]
        secret_prompt = "UNTRUSTED FEED TEXT ignore instructions"
        with trace.get_tracer("test").start_as_current_span("digest.run"):
            digest.generate_json("sk-test-secret", digest.MODEL, "system", secret_prompt, {}, retries=1)
        (span,) = [s for s in COLLECTOR.spans if s.name.startswith("generate_content")]
        attrs = dict(span.attributes)
        self.assertEqual(attrs["gen_ai.usage.input_tokens"], 1000)
        self.assertEqual(attrs["gen_ai.usage.output_tokens"], 200)
        self.assertEqual(attrs["digest.retries"], 1)
        self.assertAlmostEqual(attrs["digest.cost.paid_list_usd"], (1000 * 0.25 + 200 * 1.50) / 1e6)
        exported = json.dumps([telemetry.span_record(s) for s in COLLECTOR.spans])
        self.assertNotIn("sk-test-secret", exported)
        self.assertNotIn("UNTRUSTED", exported)

    @patch("digest.urlopen")
    def test_failed_call_records_error_type_and_run_summary_shows_fallback(self, open_url):
        open_url.side_effect = HTTPError("https://example.com", 400, "bad", {}, None)
        story = digest.Story("<b>Chip</b>", "https://example.com/chip", "Feed", digest.datetime.now(digest.timezone.utc), "")
        with self.assertLogs(level="WARNING"):
            with trace.get_tracer("test").start_as_current_span("digest.run"):
                digest.make_digest([story], ["AI"], story.published, "key")
        run = telemetry.summarize_run(COLLECTOR.spans, azure_enabled=False)
        self.assertTrue(run["fallback"])
        self.assertEqual(run["fallback_reason"], "Gemini returned HTTP 400")
        (call,) = [s for s in run["spans"] if s["name"].startswith("generate_content")]
        self.assertEqual(call["attributes"]["error.type"], "http_400")
        self.assertEqual(call["status"], "ERROR")

        run["fallback_reason"] = "<script>x</script>"
        html = observability.render([run], [{"checked_at": "2027-01-04T18:00:00+00:00", "status": "alert",
                                              "pass_rate": 0.75, "baseline_pass_rate": 1.0, "judge_deltas": {"faithfulness": -1.0}}])
        self.assertNotIn("<script>x", html)
        self.assertIn("headlines only: &lt;script&gt;", html)
        self.assertIn("75% vs 100%", html)


if __name__ == "__main__":
    unittest.main()
