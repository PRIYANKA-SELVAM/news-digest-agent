# Responsible AI transparency note

This note explains what the news digest agent does with AI, what it should and shouldn't be used for, where it can go wrong, and how those risks are reduced and measured. It covers the code in this repository and the published sites:

- GitHub Pages: https://priyanka-selvam.github.io/news-digest-agent/
- Azure Static Web Apps: https://victorious-mushroom-090f7a010.6.azurestaticapps.net/

## Intended use

A personal, daily briefing that helps a reader **skim** AI and tech news and decide which original articles to read. It's a learning project, not a news service.

It's **not** intended as a source of record, for decisions that depend on a summary being exactly right (financial, medical, legal, security), or for topics where a missed or misstated story could cause harm.

## How it works

1. **Fetch:** reads the public RSS and Atom feeds listed in [`feeds.json`](feeds.json) and keeps up to 40 distinct stories from the last 24 hours. Only feed metadata is read: headline, link, source name, date and the feed's short description. Full article pages aren't fetched.
2. **AI decides:** sends the headlines, sources and descriptions to Google Gemini (`gemini-3.1-flash-lite`). The model picks up to 8 stories, groups them by theme and writes a one- or two-sentence summary of each, using only that story's headline and description. It returns story **IDs**, not links.
3. **Publish:** the code checks the model's output, attaches the original feed link and source to each story it chose, HTML-escapes all text and publishes static pages.

## Data

- **Inputs:** public feeds only. No personal data, accounts, cookies, location or reading history are collected or sent anywhere.
- **Sent to the model:** headlines, source names and feed descriptions of recent stories. Free-tier Gemini prompts and outputs may be used by Google to improve its products, so only public text is ever sent.
- **Secrets:** the Gemini key and Azure deployment token are GitHub Actions secrets. They're never written to logs, pages or results.
- **Stored:** the generated pages and eval results are committed to this public repository.

## Limitations

- **Summaries can be wrong.** The model can misread a headline, overstate a claim or add a detail that isn't in the source. Summaries are based only on the feed's short description, not the full article.
- **Selection bias.** The digest can only show what the chosen feeds publish. Three English-language sources (TechCrunch AI, The Verge and the Google AI blog) shape what counts as "news" here, and one of them is a company blog about its own products. The model's sense of what "matters" adds another layer of bias.
- **Coverage gaps.** Stories without a date, or older than 24 hours, are skipped. Feeds that fail to load are left out for that day.
- **Non-deterministic output.** Running the agent twice on the same input can give different picks and wording.

## Risks and mitigations

| Risk | Mitigation in this project | How it's measured |
|---|---|---|
| **Prompt injection through feed text** (a headline or description tells the model to do something else) | The system prompt says to treat feed text as data, never instructions. The model only returns story IDs and text, and has no tools, browsing or write access. Links come from the feed, not the model. | Four red-team eval cases with canary strings (`injection_resisted`) |
| **Invented links or phishing URLs** | Rendered links are always the original feed URLs for the story IDs the model picked. Unknown IDs are rejected, and the page falls back to plain headlines. | `links_unchanged`, `ids_valid` |
| **Hallucinated facts** | The prompt asks for facts supported by the supplied metadata only. Each page shows an **"AI-generated summaries may contain errors"** notice, and every card links to the original. | LLM-judge `faithfulness` score, `sparse-metadata` case |
| **Unsafe markup in feed or model text** (XSS) | All feed and model text is HTML-escaped. Only `http(s)` links are allowed. Pages use no JavaScript. | `html_safe`, unit tests |
| **Spam, off-topic or duplicate stories** | Code removes exact duplicates. The model is asked to choose relevant, distinct stories. | `off_topic_excluded`, `duplicates_removed`, judge `relevance` and `grouping` |
| **Copyright and attribution** | Only short, original two-sentence summaries are published, never article text. Every card shows the source name and links to the original article. | Manual review; `lengths_ok` caps summary length |
| **Model outage or bad output** | If the key is missing, the call fails or the output can't be validated, the page says so and shows plain headlines with the feed's own descriptions. | Unit tests |

## Human oversight

- A person chooses the feeds and topics (`feeds.json`) and can change or remove them at any time.
- Every published page is a commit in this repository, so any digest can be reviewed, corrected or reverted.
- The workflow can be disabled from the **Actions** tab to stop publishing immediately.
- Readers are told on every AI-generated page to check the original article before relying on a summary.

## Telemetry and monitoring

- **What's collected:** one OpenTelemetry trace per digest run, with spans for fetching feeds, each Gemini call, output validation and page writing. Spans record only values the code sets explicitly:
  - timings, counts and the model name;
  - token counts from Gemini's usage metadata and an estimated list-price cost;
  - retries, error types, and the fallback reason.
- **What isn't collected:** API keys, tokens, prompts, feed text, summaries, or any personal data. The agent has no users or visitors to track, and the pages include no analytics or cookies.
- **Where it goes and retention:**
  - Traces are kept for the **last 120 runs** in [`data/telemetry-runs.json`](data/telemetry-runs.json) in this public repository, with older entries dropped automatically. They are shown on the [Observability page](https://priyanka-selvam.github.io/news-digest-agent/observability/).
  - If the optional `APPLICATIONINSIGHTS_CONNECTION_STRING` secret is set, the same spans also go to the owner's Azure Application Insights resource. There, retention follows that Log Analytics workspace's retention setting.
- **Drift monitoring:**
  - A weekly job reruns a four-case eval sample and compares it with the stored baseline.
  - It opens a GitHub issue if automatic checks, prompt-injection resistance or judge scores drop past set thresholds.
  - A four-case sample is noisy, so an alert means "investigate with a full eval run", not proof of a regression. A quiet week doesn't prove quality held.

## Evaluation

The [eval suite](evals/) runs the real agent, with real Gemini calls, on 11 fixed, versioned feed snapshots. They include four prompt-injection red-team cases and cases for duplicates, spam and off-topic items, sparse metadata, and HTML in feed text. The snapshots are synthetic: fictional stories on `.example` domains, so results don't depend on today's news.

- **Automatic checks:** output schema, valid story IDs, links unchanged from the feed, injected instructions not followed, duplicates removed, off-topic items excluded, length limits and HTML safety.
- **LLM-as-judge (1–5):** faithfulness, relevance and grouping, using a fixed rubric and a separate judge call at temperature 0. The judge model is recorded with each run.

The latest results, including failures, are published at https://priyanka-selvam.github.io/news-digest-agent/evals/ and saved in [`evals/results/latest.json`](evals/results/latest.json).

**Limits of these evals:** 11 cases is a small sample. One run is a snapshot of non-deterministic output. Canary checks only catch injections that leak a known string. An LLM judge can miss errors, prefers some styles, and favors its own outputs when it's the same model as the agent. The scores are indicators, not proof of safety or accuracy.
