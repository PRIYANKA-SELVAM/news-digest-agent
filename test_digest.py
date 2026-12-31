import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import digest


NOW = datetime(2026, 12, 26, 16, tzinfo=timezone.utc)


def story(title, hours_ago, url):
    return digest.Story(title, url, "Test feed", NOW - timedelta(hours=hours_ago), "")


class FeedTests(unittest.TestCase):
    def test_rss_resolves_relative_link_and_cleans_description(self):
        rss = b"""<rss version="2.0"><channel><title>Example</title>
          <item><title>New hardware</title><link>/hardware</link>
          <pubDate>Sat, 26 Dec 2026 08:00:00 -0500</pubDate>
          <description><![CDATA[<p>A <b>new</b> chip</p>]]></description></item>
          <item><title>Undated</title><link>/undated</link></item>
        </channel></rss>"""
        (item,) = digest.parse_feed(rss, "https://example.com/rss", "Example RSS")
        self.assertEqual(item.url, "https://example.com/hardware")
        self.assertEqual(item.published, NOW - timedelta(hours=3))
        self.assertEqual(item.excerpt, "A new chip")

    def test_atom_prefers_published_date_and_uses_alternate_link(self):
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Example</title>
          <entry><title>AI research</title><link rel="self" href="/entry" />
          <link rel="alternate" href="/article" />
          <published>2026-12-26T13:00:00Z</published>
          <updated>2026-12-26T15:00:00Z</updated>
          <summary type="text">A model with size &lt; 1 GB</summary></entry>
        </feed>"""
        (item,) = digest.parse_feed(atom, "https://example.com/atom", "Example Atom")
        self.assertEqual(item.url, "https://example.com/article")
        self.assertEqual(item.published, NOW - timedelta(hours=3))
        self.assertEqual(item.excerpt, "A model with size < 1 GB")

    def test_candidate_selection_keeps_newest_unique_stories_in_window(self):
        newest = story("New chip", 1, "https://example.com/chip#section")
        other = story("Research release", 4, "https://example.com/research")
        candidates = digest.recent_candidates(
            [
                story("Expired", 25, "https://example.com/expired"),
                story("Future", -1, "https://example.com/future"),
                story("new chip", 2, "https://other.example.com/chip"),
                story("Different title", 3, "https://example.com/chip"),
                other,
                newest,
            ],
            NOW,
        )
        self.assertEqual(candidates, [newest, other])


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.stories = [
            story("Newest", 1, "https://example.com/new"),
            story("Model release", 2, "https://example.com/model"),
        ]

    @patch("digest.urlopen")
    def test_model_selects_and_groups_instead_of_echoing_feed_order(self, open_url):
        selection = [{"topic": "AI releases", "stories": [
            {"id": 2, "sentences": ["A model was released", "It can run on a laptop"]}
        ]}]
        response = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": json.dumps(selection)}]},
            }]
        }
        open_url.return_value = BytesIO(json.dumps(response).encode())
        result = digest.make_digest(self.stories, ["AI"], NOW, "test-key")
        self.assertIn("<h2>AI releases</h2>", result)
        self.assertIn("AI-generated summaries may contain errors", result)
        self.assertIn("<h3>Model release</h3>\n<p>A model was released It can run on a laptop</p>", result)
        self.assertIn('<a class="read" href="https://example.com/model"', result)
        self.assertNotIn("Newest", result)
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("X-goog-api-key"), "test-key")
        data = json.loads(request.data)
        self.assertNotIn("tools", data)
        self.assertNotIn("test-key", request.full_url)
        self.assertNotIn(b"test-key", request.data)

    @patch("digest.call_model")
    def test_unknown_model_story_falls_back_to_original_headlines(self, call_model):
        call_model.return_value = [{"topic": "AI", "stories": [
            {"id": 3, "sentences": ["First", "Second"]}
        ]}]
        with self.assertLogs(level="WARNING"):
            result = digest.make_digest(self.stories, ["AI"], NOW, "test-key")
        self.assertIn("Headlines only", result)
        self.assertLess(result.index("Newest"), result.index("Model release"))

    def test_long_or_empty_model_text_is_trimmed_instead_of_rejected(self):
        long_sentence = "A model was released and it matters a lot. " * 10
        groups = digest.select_groups([{"topic": "AI " * 40, "stories": [
            {"id": 2, "sentences": [long_sentence, "  "]},
            {"id": 2, "sentences": ["Duplicate", "Skipped"]},
        ]}], self.stories)
        ((topic, ((item, texts),)),) = groups
        self.assertLessEqual(len(topic), 81)
        self.assertEqual(item.title, "Model release")
        self.assertEqual(len(texts), 1)
        self.assertLessEqual(len(texts[0]), 261)
        self.assertTrue(texts[0].endswith("…"))

    @patch("digest.call_model")
    def test_rejection_warning_explains_the_reason(self, call_model):
        call_model.return_value = [{"topic": "AI", "stories": [{"id": 9, "sentences": ["x"]}]}]
        with self.assertLogs(level="WARNING") as logs:
            digest.make_digest(self.stories, ["AI"], NOW, "test-key")
        self.assertIn("unknown story ID 9 (valid IDs are 1-2)", logs.output[0])

    @patch("digest.urlopen")
    def test_model_quota_failure_does_not_expose_error_details(self, open_url):
        open_url.side_effect = HTTPError("https://example.com", 429, "private detail", {}, None)
        with self.assertLogs(level="WARNING") as logs:
            result = digest.make_digest(self.stories, ["AI"], NOW, "test-key")
        self.assertIn("Headlines only", result)
        self.assertIn("HTTP 429", logs.output[0])
        self.assertNotIn("private detail", logs.output[0])

    @patch("digest.call_model")
    def test_dry_run_never_calls_model_even_with_key(self, call_model):
        result = digest.make_digest(self.stories, ["AI"], NOW, "test-key", dry_run=True)
        self.assertIn("Dry run: latest headlines", result)
        call_model.assert_not_called()


class PageTests(unittest.TestCase):
    def test_fallback_shows_headline_then_feed_summary_then_link(self):
        item = digest.Story(
            "Chip news", "https://example.com/chip", "Feed", NOW,
            "A new chip shipped. It is twice as fast. Prices were not announced.",
        )
        with self.assertLogs(level="WARNING"):
            result = digest.make_digest([item], ["AI"], NOW)
        self.assertIn(
            "<h3>Chip news</h3>\n<p>A new chip shipped. It is twice as fast.</p>\n"
            '<a class="read" href="https://example.com/chip"', result
        )
        self.assertNotIn("Prices", result)

    def test_brief_summary_trims_long_text_and_handles_missing_text(self):
        summary = digest.brief_summary("word " * 100)
        self.assertLessEqual(len(summary), 241)
        self.assertTrue(summary.endswith("…"))
        self.assertIn("didn't include a summary", digest.brief_summary(""))

    @patch("digest.call_model")
    def test_feed_and_model_text_is_escaped(self, call_model):
        evil = digest.Story(
            '<script>alert(1)</script>', 'https://example.com/a?x="><b>', "<i>Feed</i>", NOW, ""
        )
        call_model.return_value = [{"topic": "<img src=x onerror=alert(1)>", "stories": [
            {"id": 1, "sentences": ["<script>bad()</script>", 'Says "hi" & leaves']}
        ]}]
        result = digest.make_digest([evil], ["AI"], NOW, "test-key")
        for raw in ("<script>", "<img", "<i>Feed", '"><b>'):
            self.assertNotIn(raw, result)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", result)
        self.assertIn("Says &quot;hi&quot; &amp; leaves", result)

    def test_page_uses_explicit_digest_date(self):
        stories = [story("Chip", 1, "https://example.com/chip")]
        with self.assertLogs(level="WARNING"):
            result = digest.make_digest(stories, ["AI"], NOW, day=datetime(2026, 12, 25).date())
        self.assertIn("<title>News digest - 2026-12-25</title>", result)
        self.assertIn("Friday, December 25, 2026", result)

    def test_index_lists_dated_pages_newest_first(self):
        with tempfile.TemporaryDirectory() as folder:
            site = Path(folder)
            for name in ("2026-12-25.html", "2026-12-27.html", "index.html", "notes.html"):
                (site / name).write_text("x")
            result = digest.build_index(site)
        self.assertLess(result.index("2026-12-27.html"), result.index("2026-12-25.html"))
        self.assertNotIn("notes.html", result)
        self.assertNotIn('href="index.html"', result)


if __name__ == "__main__":
    unittest.main()
