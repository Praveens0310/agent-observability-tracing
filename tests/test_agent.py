"""Tests for the agent observability lab.

Covers:
* span creation (root + 3 child spans, attributes, events) via an
  in-memory exporter,
* the JSON file exporter writing a readable span file,
* the summary script computing correct counts / mean / p95 from a fixture.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent  # noqa: E402
from summarize_traces import percentile, summarize  # noqa: E402
from tracing_setup import JsonFileSpanExporter, span_to_dict  # noqa: E402

KB = [
    {"id": "KB-01", "title": "Reset your password", "body": "Go to Settings, then Security, then Change password."},
    {"id": "KB-02", "title": "Refund policy", "body": "Refunds are issued within 5 to 7 business days."},
]
TICKETS = {
    "T-1001": {"id": "T-1001", "subject": "Cannot reset password", "status": "open", "priority": "high"},
}


@pytest.fixture()
def memory_exporter():
    """Install a fresh TracerProvider backed by an in-memory exporter.

    The global provider can only be set once per process, so tests share
    one provider and clear the exporter between tests.
    """
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    exporter.clear()
    yield exporter
    exporter.clear()


def test_run_agent_creates_root_and_child_spans(memory_exporter):
    agent.run_agent("How do I reset my password?", "T-1001")
    spans = memory_exporter.get_finished_spans()
    names = {s.name for s in spans}
    assert names == {"agent.run", "agent.retrieve_context", "agent.lookup_ticket", "agent.generate_response"}

    root = next(s for s in spans if s.name == "agent.run")
    children = [s for s in spans if s.name != "agent.run"]
    # Every child shares the root trace and points at the root span.
    assert all(s.context.trace_id == root.context.trace_id for s in children)
    assert all(s.parent is not None and s.parent.span_id == root.context.span_id for s in children)


def test_spans_carry_attributes_and_events(memory_exporter):
    agent.run_agent("How do I reset my password?", "T-1001")
    spans = {s.name: s for s in memory_exporter.get_finished_spans()}

    retrieve = spans["agent.retrieve_context"]
    assert retrieve.attributes["step"] == "retrieve_context"
    assert retrieve.attributes["input.query_chars"] == len("How do I reset my password?")
    assert retrieve.attributes["output.result_count"] >= 1
    assert "latency_ms" in retrieve.attributes
    assert any(e.name == "context.retrieved" for e in retrieve.events)

    lookup = spans["agent.lookup_ticket"]
    assert lookup.attributes["output.found"] is True
    assert any(e.name == "ticket.found" for e in lookup.events)

    generate = spans["agent.generate_response"]
    assert generate.attributes["output.response_chars"] > 0
    assert any(e.name == "response.generated" for e in generate.events)


def test_lookup_missing_ticket_records_event(memory_exporter):
    agent.run_agent("Refund policy question", "T-9999")
    spans = {s.name: s for s in memory_exporter.get_finished_spans()}
    lookup = spans["agent.lookup_ticket"]
    assert lookup.attributes["output.found"] is False
    assert any(e.name == "ticket.missing" for e in lookup.events)


def test_json_file_exporter_writes_readable_spans(tmp_path, memory_exporter):
    out = tmp_path / "spans.jsonl"
    exporter = JsonFileSpanExporter(out)
    agent.run_agent("How do I reset my password?", "T-1001")
    finished = memory_exporter.get_finished_spans()
    assert finished, "expected spans from the run"
    exporter.export(finished)

    lines = out.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == len(finished)
    records = [json.loads(line) for line in lines]
    names = {r["name"] for r in records}
    assert "agent.run" in names and "agent.retrieve_context" in names
    record = next(r for r in records if r["name"] == "agent.retrieve_context")
    assert record["trace_id"] and record["span_id"]
    assert record["duration_ms"] >= 0
    assert record["attributes"]["step"] == "retrieve_context"
    assert any(e["name"] == "context.retrieved" for e in record["events"])


def test_span_to_dict_round_trips(tmp_path, memory_exporter):
    agent.run_agent("How do I reset my password?", "T-1001")
    span = memory_exporter.get_finished_spans()[0]
    record = span_to_dict(span)
    assert json.loads(json.dumps(record)) == record  # fully JSON-serialisable


def test_summarize_computes_counts_mean_p95():
    spans = [
        {"name": "agent.retrieve_context", "trace_id": "a" * 32, "duration_ms": 10.0},
        {"name": "agent.retrieve_context", "trace_id": "a" * 32, "duration_ms": 20.0},
        {"name": "agent.retrieve_context", "trace_id": "b" * 32, "duration_ms": 30.0},
        {"name": "agent.retrieve_context", "trace_id": "b" * 32, "duration_ms": 40.0},
        {"name": "agent.lookup_ticket", "trace_id": "a" * 32, "duration_ms": 5.0},
        {"name": "agent.lookup_ticket", "trace_id": "b" * 32, "duration_ms": 15.0},
    ]
    summary = summarize(spans)
    assert summary["total_spans"] == 6
    assert summary["total_traces"] == 2
    retrieve = summary["steps"]["agent.retrieve_context"]
    assert retrieve["count"] == 4
    assert retrieve["mean_ms"] == 25.0  # (10+20+30+40)/4
    assert retrieve["p95_ms"] == 40.0  # nearest-rank p95 of 4 values
    lookup = summary["steps"]["agent.lookup_ticket"]
    assert lookup["count"] == 2
    assert lookup["mean_ms"] == 10.0
    assert lookup["p95_ms"] == 15.0


def test_percentile_edges():
    assert percentile([], 95) == 0.0
    assert percentile([7.5], 95) == 7.5
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 50) == 3.0


def test_summarize_empty_input():
    assert summarize([]) == {"total_spans": 0, "total_traces": 0, "steps": {}}
