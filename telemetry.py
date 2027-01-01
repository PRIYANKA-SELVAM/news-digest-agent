"""OpenTelemetry setup for the news digest agent.

Traces always go to an in-memory collector that is saved as JSON (data/telemetry-runs.json) and
shown on the site's Observability page. If APPLICATIONINSIGHTS_CONNECTION_STRING is set and
azure-monitor-opentelemetry is installed, the same spans are also exported to Azure.

Only the attributes the agent sets explicitly are recorded: counts, timings, token usage,
model names and short error reasons. Never API keys, prompts, or feed text.
"""
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

SERVICE = "news-digest-agent"
RUNS_FILE = Path(__file__).with_name("data") / "telemetry-runs.json"
MAX_RUNS = 120
STEPS = ("feeds.fetch", "agent.decide", "output.validate", "site.publish")


class MemoryExporter(SpanExporter):
    def __init__(self):
        self.spans = []

    def export(self, spans):
        self.spans.extend(spans)
        return SpanExportResult.SUCCESS

    def shutdown(self):
        pass


def setup():
    """Install a tracer provider. Returns (collector, azure_enabled)."""
    collector = MemoryExporter()
    processor = SimpleSpanProcessor(collector)
    resource = Resource.create({"service.name": SERVICE})
    connection = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip()
    if connection:
        try:
            from azure.monitor.opentelemetry import configure_azure_monitor

            configure_azure_monitor(
                connection_string=connection,
                resource=resource,
                span_processors=[processor],
                disable_logging=True,
                disable_metrics=True,
                enable_live_metrics=False,
                instrumentation_options={
                    name: {"enabled": False}
                    for name in ("urllib", "urllib3", "requests", "httpx", "django", "fastapi", "flask", "psycopg2")
                },
            )
            return collector, True
        except ImportError:
            logging.info("azure-monitor-opentelemetry is not installed; traces stay local")
        except Exception as error:  # never let telemetry break the digest
            logging.warning("Azure Monitor export is disabled (%s)", type(error).__name__)
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(processor)
    trace.set_tracer_provider(provider)
    return collector, False


def shutdown():
    provider = trace.get_tracer_provider()
    for method in ("force_flush", "shutdown"):
        try:
            getattr(provider, method, lambda: None)()
        except Exception as error:
            logging.warning("Telemetry %s failed (%s)", method, type(error).__name__)


def _iso(nanoseconds):
    return datetime.fromtimestamp(nanoseconds / 1e9, timezone.utc).isoformat(timespec="milliseconds")


def span_record(span):
    return {
        "name": span.name,
        "span_id": format(span.context.span_id, "016x"),
        "parent_id": format(span.parent.span_id, "016x") if span.parent else None,
        "start": _iso(span.start_time),
        "duration_ms": round((span.end_time - span.start_time) / 1e6, 1),
        "status": span.status.status_code.name,
        "attributes": {key: value if isinstance(value, (str, int, float, bool)) else list(value) for key, value in (span.attributes or {}).items()},
    }


def summarize_run(spans, azure_enabled):
    """Turn the finished spans of one run into a compact record for runs.json."""
    records = [span_record(span) for span in spans]
    root = next((r for r in records if r["name"] == "digest.run"), None)
    if root is None:
        return None
    attrs = root["attributes"]
    fetch = next((r["attributes"] for r in records if r["name"] == "feeds.fetch"), {})
    calls = [r for r in records if r["name"].startswith("generate_content")]
    steps = {name: next((r["duration_ms"] for r in records if r["name"] == name), None) for name in STEPS}

    def total(key):
        values = [c["attributes"].get(key) for c in calls if c["attributes"].get(key) is not None]
        return round(sum(values), 6) if values else None

    return {
        "trace_id": format(spans[0].context.trace_id, "032x"),
        "start": root["start"],
        "trigger": attrs.get("digest.trigger", "local"),
        "digest_date": attrs.get("digest.date"),
        "status": root["status"],
        "duration_ms": root["duration_ms"],
        "steps_ms": steps,
        "model": calls[0]["attributes"].get("gen_ai.request.model") if calls else None,
        "model_calls": len(calls),
        "model_latency_ms": round(sum(c["duration_ms"] for c in calls), 1) if calls else None,
        "input_tokens": total("gen_ai.usage.input_tokens"),
        "output_tokens": total("gen_ai.usage.output_tokens"),
        "cost_paid_list_usd": total("digest.cost.paid_list_usd"),
        "retries": total("digest.retries") or 0,
        "candidates": attrs.get("digest.candidates"),
        "stories_selected": attrs.get("digest.stories_selected"),
        "feeds_ok": fetch.get("digest.feeds.ok"),
        "feeds_total": fetch.get("digest.feeds.total"),
        "fallback": attrs.get("digest.fallback.used", False),
        "fallback_reason": attrs.get("digest.fallback.reason"),
        "error": attrs.get("error.type"),
        "azure_export": azure_enabled,
        "spans": records,
    }


def load_runs(path=RUNS_FILE):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))["runs"]
    except (OSError, ValueError, KeyError):
        return []


def save_run(run, path=RUNS_FILE):
    runs = (load_runs(path) + [run])[-MAX_RUNS:]
    path = Path(path)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"runs": runs}, indent=1) + "\n", encoding="utf-8")
    return runs
