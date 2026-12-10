"""Tracing setup for the agent observability lab.

Configures an OpenTelemetry TracerProvider with a custom exporter that
writes spans as JSON Lines to a local file (``traces/spans.jsonl`` by
default). No hosted backend is involved: there is no Jaeger, Tempo,
Langfuse or any other collector in this project.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult

DEFAULT_OUTPUT = Path(__file__).resolve().parent / "traces" / "spans.jsonl"


def span_to_dict(span: ReadableSpan) -> dict:
    """Serialise one finished span to a plain JSON-able dict."""
    duration_ms = (span.end_time - span.start_time) / 1e6 if span.end_time and span.start_time else 0.0
    return {
        "trace_id": format(span.context.trace_id, "032x"),
        "span_id": format(span.context.span_id, "016x"),
        "parent_span_id": (
            format(span.parent.span_id, "016x") if span.parent is not None else None
        ),
        "name": span.name,
        "kind": str(span.kind),
        "start_time_ns": span.start_time,
        "end_time_ns": span.end_time,
        "duration_ms": round(duration_ms, 3),
        "status": str(span.status.status_code),
        "attributes": dict(span.attributes or {}),
        "events": [
            {"name": event.name, "timestamp_ns": event.timestamp, "attributes": dict(event.attributes or {})}
            for event in (span.events or [])
        ],
    }


class JsonFileSpanExporter(SpanExporter):
    """SpanExporter that appends one JSON object per span to a local file."""

    def __init__(self, output_path: str | Path = DEFAULT_OUTPUT):
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, spans):
        try:
            with open(self.output_path, "a", encoding="utf-8") as fh:
                for span in spans:
                    fh.write(json.dumps(span_to_dict(span)) + "\n")
            return SpanExportResult.SUCCESS
        except OSError:
            return SpanExportResult.FAILURE

    def shutdown(self):
        pass

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True


def setup_tracing(output_path: str | Path | None = None) -> trace.Tracer:
    """Install the global TracerProvider (once) and return a tracer.

    Safe to call repeatedly: the provider is only installed the first time.
    """
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        resource = Resource.create(
            {
                "service.name": "agent-observability-lab",
                "service.version": "0.1.0",
            }
        )
        provider = TracerProvider(resource=resource)
        exporter = JsonFileSpanExporter(output_path or os.environ.get("TRACE_OUTPUT", DEFAULT_OUTPUT))
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
    return trace.get_tracer("agent-observability-lab", "0.1.0")


def flush_tracing() -> None:
    """Force-flush the global provider (call at process exit).

    Deliberately does NOT shut the provider down: ``run_agent`` is also
    called from the test suite, and a shut-down provider stops recording
    spans for the rest of the process. ``force_flush`` is enough to make
    sure every span reaches the exporter before the process exits.
    """
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        provider.force_flush()
