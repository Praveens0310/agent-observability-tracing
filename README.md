# Agent Observability Tracing — OpenTelemetry Lab

Tracing for a small agent workflow, built with OpenTelemetry (Python).
This repo closes the **observability / tracing** gap: it shows an agent
run as a root trace with one span per step, exported locally and
summarised from the exported file.

## What it does

A standalone support agent answers a question in three steps, each its
own span under a root `agent.run` span:

| Span | Step |
| --- | --- |
| `agent.run` | Root span for the whole workflow |
| `agent.retrieve_context` | Keyword retrieval over a tiny in-memory knowledge base (`data/kb.json`, 5 articles) |
| `agent.lookup_ticket` | Tool call: ticket lookup over a small synthetic JSON store (`data/tickets.json`, 3 tickets) |
| `agent.generate_response` | Response generation |

Each span records attributes — step name, input size (query/ticket-id
characters), output size, and latency in ms — and at least one span
event (`context.retrieved`, `ticket.found` / `ticket.missing`,
`response.generated`).

Spans are exported by a custom `JsonFileSpanExporter`
(`tracing_setup.py`) that appends one JSON object per span to
`traces/spans.jsonl` (via a `BatchSpanProcessor`). `summarize_traces.py`
reads that file and reports per-step span counts, mean and p95
latencies, and the total number of distinct traces.

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # opentelemetry-api, opentelemetry-sdk, pytest
python agent.py "How do I reset my password?" T-1001
python summarize_traces.py
pytest -v
```

## Honest limits

- **Local lab only.** Spans go to a local JSON file. There is **no hosted
  observability backend** — no Jaeger, Tempo, Langfuse, or any collector —
  and no dashboard.
- **No production deployment.** Nothing here runs as a service; it is a
  command-line demo.
- **The "generate" step is a local deterministic function, not a live LLM
  call.** `generate_response()` fills a fixed template from the retrieved
  context and the ticket record. No model is called, no API key is used,
  and no network request is made.
- **Synthetic data only.** The knowledge base (5 articles) and the ticket
  store (3 tickets) are hand-written fixtures, not real user data.
- Latencies are sub-millisecond for the in-memory steps, so the numbers
  are useful for learning the shape of a trace summary, not for
  performance claims.

## Files

- `agent.py` — the three-step agent workflow and its spans
- `tracing_setup.py` — TracerProvider setup + `JsonFileSpanExporter`
- `summarize_traces.py` — per-step counts, mean/p95 latency, trace count
- `data/kb.json`, `data/tickets.json` — synthetic knowledge base and tickets
- `tests/test_agent.py` — pytest suite (span creation, exporter, summary)
