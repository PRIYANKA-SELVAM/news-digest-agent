# News digest agent

A small Python agent that reads public AI and tech news feeds and publishes a daily digest as a web page. The same site is published in two places:

- GitHub Pages: **https://priyanka-selvam.github.io/news-digest-agent/**
- Azure Static Web Apps: **https://victorious-mushroom-090f7a010.6.azurestaticapps.net/**

GitHub Actions runs it every morning at **7:47 AM Pacific** (`America/Los_Angeles`), aiming to have the digest ready by 8 AM, including through daylight saving changes. Nothing needs to run on your Mac.

GitHub doesn't guarantee start times for scheduled workflows: runs can start late, sometimes by hours, and can occasionally be dropped when GitHub is busy. Times on the hour are the busiest, so the schedule avoids them. A **backup run at 9:23 AM Pacific** checks whether today's page already exists. If it does, the backup stops before calling Gemini or making a commit; if not, it publishes the digest. To publish right away, open **Actions → Daily news digest → Run workflow**. Manual runs always regenerate today's page, even if it already exists.

## How it works

1. **Fetch:** Read the public RSS and Atom feeds in [`feeds.json`](feeds.json). Keep up to 40 distinct stories from the last 24 hours. The agent reads feed metadata, not full article pages.
2. **AI decides:** Send headlines and short feed excerpts to Gemini. It chooses up to eight stories, groups them by theme, and writes one or two short sentences for each, using only facts from that story's headline and description. The code checks the model's picks and uses the original feed links. If the key is missing or the model fails, the page says so and shows the newest stories instead, each with the first one or two sentences of the feed's own description.
3. **Publish:** The agent writes today's page to `site/YYYY-MM-DD.html` and rebuilds `site/index.html`, which links to every past digest. GitHub Actions commits the `site/` folder to the default branch so the history is kept, then publishes it with GitHub Pages and uploads the same folder to Azure Static Web Apps. The filename is the run's start date in Pacific time, the same date the backup run checks, so retrying a run updates the same page. Each story appears as a card: the headline, a short summary, and a **Read full article →** link to the original, so you can skim the list and click only what interests you. The pages follow your device's light or dark mode, work on phones, and use no external scripts. All feed and AI text is HTML-escaped before it goes on the page.

## Turn it on

1. Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey). Use an eligible Free Tier project **without paid billing enabled** if you want to avoid charges. The default model is [`gemini-3.1-flash-lite`](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite); free-tier availability and quota depend on your account and region. Google may use free-tier prompts and outputs to improve its products, so keep the feeds public and never put private data in the configuration.
2. In this GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret**. Name it `GEMINI_API_KEY`, paste the key into the **Secret** field, and save. Never commit the key. You can skip this step to publish the latest headlines with feed summaries but no AI picks.
3. GitHub Pages must use GitHub Actions as its source. If the site isn't set up yet, open **Settings → Pages**, and under **Build and deployment → Source** choose **GitHub Actions**. You don't need to pick a branch.
4. Optional: to also publish on Azure, create a Free Static Web App with deployment source **Other**, copy its deployment token (**Manage deployment token** in the Azure portal), and save it as the repository secret `AZURE_STATIC_WEB_APPS_API_TOKEN`. Without it, the workflow logs a warning and skips the Azure upload; GitHub Pages still publishes.
5. Open **Actions → Daily news digest → Run workflow** and select the default branch. When it finishes, the run summary shows the site link, and today's page is listed on the site. The workflow must be enabled, and repository rules must allow its `GITHUB_TOKEN` to push digest commits to the default branch. If the push is blocked, the run log will say why.

## Make it yours

Edit the `topics` array in [`feeds.json`](feeds.json) to change what the AI prioritizes. Add or remove objects in `feeds` to change where it looks. Each needs a display `name` and a public RSS or Atom `url`; use the feed URL, not a site's home page. To swap AI providers, replace `generate_json` in [`digest.py`](digest.py) and update the workflow's secret. The provider function returns groups of story IDs and summaries; the rest of the agent can stay the same.

## Evals & Responsible AI

The agent has an eval suite that runs the real pipeline, with real Gemini calls, on 11 fixed feed snapshots in [`evals/`](evals/). These include four prompt-injection red-team cases plus duplicate, spam, off-topic, sparse-metadata and HTML-markup cases.

- **Automatic checks:** schema-valid output, story IDs exist in the input, links unchanged from the feed, injected instructions not followed, duplicates removed, off-topic items excluded, length limits and HTML safety.
- **LLM-as-judge (1–5):** faithfulness, relevance and grouping, using a fixed rubric at temperature 0 with the judge model recorded.

To run them, open **Actions → Agent evals → Run workflow**. You can set a case limit or judge model. The run spaces out calls and retries rate limits to stay inside the free tier, which is about 22 calls for all 11 cases. It commits [`evals/results/latest.json`](evals/results/latest.json) and publishes the report to GitHub Pages and Azure:

- https://priyanka-selvam.github.io/news-digest-agent/evals/
- https://victorious-mushroom-090f7a010.6.azurestaticapps.net/evals/

Locally, with a key set: `GEMINI_API_KEY=... python -m evals.run_evals --limit 3`.

[`RESPONSIBLE_AI.md`](RESPONSIBLE_AI.md) is the transparency note: intended use, data, limitations, risks and mitigations (prompt injection, hallucinated facts, copyright and attribution), human oversight, and what the evals do and don't show. Every AI-generated digest page shows a notice that summaries may contain errors, and each card names its source and links to the original article.

## Try it locally

With Python 3.12 installed, run these commands from the repository:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python digest.py --dry-run
python -m unittest
```

The dry run fetches live feeds and prints today's HTML page, but it does not call the model, write files, or publish. The tests don't need a key or network access.
