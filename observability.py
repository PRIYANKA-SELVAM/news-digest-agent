"""Render the static Observability page from saved traces and drift checks."""
import json
from html import escape
from pathlib import Path
from statistics import median

import digest
import telemetry

DRIFT_FILE = Path(__file__).with_name("evals") / "results" / "drift-history.json"
WINDOW = 30


def seconds(ms):
    return "-" if ms is None else f"{ms / 1000:.1f} s" if ms >= 1000 else f"{ms:.0f} ms"


def usd(value):
    return "-" if value is None else f"${value:.5f}"


def outcome(run):
    if run["status"] == "ERROR":
        return "fail", f"failed: {run.get('error') or 'error'}"
    if run.get("fallback"):
        return "na", f"headlines only: {run.get('fallback_reason') or 'fallback'}"
    return "pass", "AI digest"


def bars(values, label, unit_fn, failed=()):
    """Inline SVG bar chart, oldest to newest. Missing values are drawn as gaps."""
    present = [v for v in values if v is not None]
    if not present:
        return f'<p class="muted">No {escape(label)} data yet.</p>'
    top = max(present) or 1
    width, height = max(len(values) * 14, 140), 70
    parts = [f'<svg class="trend" viewBox="0 0 {width} {height + 4}" role="img" aria-label="{escape(label)}, oldest to newest" preserveAspectRatio="none">']
    for i, value in enumerate(values):
        if value is None:
            continue
        h = max(2, value / top * height)
        cls = "bar fail" if i in failed else "bar"
        parts.append(f'<rect class="{cls}" x="{i * 14 + 2}" y="{height - h + 2:.1f}" width="10" height="{h:.1f}" rx="2"><title>{escape(unit_fn(value))}</title></rect>')
    parts.append("</svg>")
    return "".join(parts) + f'<p class="muted">{escape(label)} · latest {escape(unit_fn(present[-1]))} · max {escape(unit_fn(top))}</p>'


def render(runs, drift):
    recent = runs[-WINDOW:]
    ai_runs = [r for r in recent if r.get("model_calls")]
    lines = digest.hero(
        "Agent observability",
        "How the digest agent is running",
        f"OpenTelemetry traces from the last {len(recent)} runs · "
        '<a href="../index.html">Digest</a> · <a href="../evals/">Eval report</a> · '
        f'<a href="{digest.RAI_URL}">Responsible AI</a>',
    )
    lines.append("<main>")
    if not recent:
        lines.append('<p class="note">No runs have been recorded yet. Traces appear here after the next digest run.</p>')
    else:
        ok = sum(r["status"] != "ERROR" for r in recent)
        tokens = [(r.get("input_tokens") or 0) + (r.get("output_tokens") or 0) for r in ai_runs if r.get("input_tokens") is not None]
        costs = [r["cost_paid_list_usd"] for r in ai_runs if r.get("cost_paid_list_usd") is not None]
        latencies = [r["model_latency_ms"] for r in ai_runs if r.get("model_latency_ms") is not None]
        tiles = [
            (f"{ok}/{len(recent)}", "runs completed"),
            (f"{sum(r['status'] != 'ERROR' and not r.get('fallback') for r in recent)}/{len(recent)}", "runs with an AI digest"),
            (seconds(median(r["duration_ms"] for r in recent)), "median run time"),
            (seconds(median(latencies)) if latencies else "-", "median Gemini latency"),
            (f"{round(sum(tokens) / len(tokens)):,}" if tokens else "-", "avg tokens per run"),
            (usd(sum(costs) / len(costs)) if costs else "-", "est. cost per run at paid list price ($0 on free tier)"),
        ]
        lines.append('<div class="stats">')
        lines.extend(f'<div class="stat"><b>{escape(v)}</b><span>{escape(k)}</span></div>' for v, k in tiles)
        lines.append("</div>")

        failed = {i for i, r in enumerate(recent) if r["status"] == "ERROR" or r.get("fallback")}
        lines.append('<section class="panel"><h2>Trends</h2>')
        lines.append("<h3>Run time</h3>" + bars([r["duration_ms"] for r in recent], "Run time", seconds, failed))
        lines.append("<h3>Gemini latency</h3>" + bars([r.get("model_latency_ms") for r in recent], "Gemini latency", seconds))
        lines.append("<h3>Tokens per run</h3>" + bars(
            [((r.get("input_tokens") or 0) + (r.get("output_tokens") or 0)) if r.get("input_tokens") is not None else None for r in recent],
            "Tokens", lambda v: f"{v:,.0f} tokens"))
        lines.append('<p class="muted">Pink bars are runs that failed or fell back to headlines only.</p></section>')

        lines.append('<section class="panel"><h2>Recent runs</h2><table><tr><th>Started (UTC)</th><th>Trigger</th><th>Result</th>'
                     "<th>Total</th><th>Fetch</th><th>Gemini</th><th>Validate</th><th>Publish</th><th>Tokens in / out</th><th>Est. cost</th><th>Retries</th></tr>")
        for run in reversed(recent[-20:]):
            cls, text = outcome(run)
            steps = run.get("steps_ms", {})
            tokens = "-" if run.get("input_tokens") is None else f"{run['input_tokens']:,} / {run.get('output_tokens') or 0:,}"
            lines.append(
                f"<tr><td>{escape(run['start'][:16].replace('T', ' '))}</td><td>{escape(str(run.get('trigger')))}</td>"
                f'<td><span class="badge {cls}">{escape(text)}</span></td><td>{seconds(run["duration_ms"])}</td>'
                f"<td>{seconds(steps.get('feeds.fetch'))}</td><td>{seconds(run.get('model_latency_ms'))}</td>"
                f"<td>{seconds(steps.get('output.validate'))}</td><td>{seconds(steps.get('site.publish'))}</td>"
                f"<td>{escape(tokens)}</td><td>{usd(run.get('cost_paid_list_usd'))}</td><td>{run.get('retries', 0)}</td></tr>"
            )
        lines.append("</table></section>")

    lines.append('<section class="panel"><h2>Quality drift checks</h2>')
    if drift:
        lines.append("<table><tr><th>Checked (UTC)</th><th>Result</th><th>Pass rate vs baseline</th><th>Judge change vs baseline</th><th>Alert</th></tr>")
        for check in reversed(drift[-10:]):
            status = check.get("status", "ok")
            cls = {"ok": "pass", "alert": "fail"}.get(status, "na")
            deltas = check.get("judge_deltas") or {}
            judge = ", ".join(f"{k} {v:+.2f}" for k, v in deltas.items()) if deltas else escape(check.get("judge_note") or "not compared")
            issue = f'<a href="{escape(check["issue_url"])}">issue</a>' if check.get("issue_url") else "-"
            rate = check.get("pass_rate")
            base = check.get("baseline_pass_rate")
            rate_text = "-" if rate is None else f"{rate:.0%} vs {base:.0%}"
            lines.append(
                f"<tr><td>{escape(check['checked_at'][:16].replace('T', ' '))}</td><td><span class=\"badge {cls}\">{escape(status)}</span></td>"
                f"<td>{escape(rate_text)}</td><td>{judge}</td><td>{issue}</td></tr>"
            )
        lines.append("</table>")
    else:
        lines.append('<p class="muted">No drift checks yet. The weekly check runs a small eval sample and compares it with the stored baseline.</p>')
    lines.append("</section>")

    lines.append(
        '<section class="panel"><h2>What is collected</h2><ul>'
        "<li>One trace per digest run with spans for fetching feeds, each Gemini call, validating the model output and writing the pages.</li>"
        "<li>Timings, counts, model name, token usage from Gemini's usage metadata, retries, fallback reason, and an estimated cost at Google's paid-tier list price. The free tier is $0.</li>"
        "<li>No API keys, prompts, feed text, summaries or personal data. Traces are kept for the last 120 runs in "
        '<a href="https://github.com/PRIYANKA-SELVAM/news-digest-agent/blob/main/data/telemetry-runs.json">data/telemetry-runs.json</a>.</li>'
        "<li>Deploy steps to GitHub Pages and Azure happen in a later workflow job and are not part of these traces; see the Actions run log.</li>"
        "</ul></section>"
    )
    lines.append("</main>")
    return digest.page("News digest agent - observability", lines)


def load_drift(path=DRIFT_FILE):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))["checks"]
    except (OSError, ValueError, KeyError):
        return []


def write_page(site_dir=Path("site"), runs_path=telemetry.RUNS_FILE, drift_path=DRIFT_FILE):
    out = Path(site_dir) / "observability" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(telemetry.load_runs(runs_path), load_drift(drift_path)), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(f"Wrote {write_page()}")
