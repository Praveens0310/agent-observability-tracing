"""A small standalone agent workflow, traced with OpenTelemetry.

The workflow answers a support question in three steps, each its own span
under a root ``agent.run`` span:

1. ``agent.retrieve_context`` -- keyword retrieval over a tiny in-memory
   knowledge base (``data/kb.json``).
2. ``agent.lookup_ticket`` -- a tool call: ticket lookup over a small
   synthetic JSON store (``data/tickets.json``).
3. ``agent.generate_response`` -- a LOCAL DETERMINISTIC function that fills
   a response template from the retrieved context and ticket. This is NOT
   a live LLM call: no model, no API key, no network request.

Every step records span attributes (step name, input size, latency in ms)
and the workflow records span events (e.g. ``context.retrieved``,
``ticket.found`` / ``ticket.missing``).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from opentelemetry import trace

from tracing_setup import flush_tracing, setup_tracing

DATA_DIR = Path(__file__).resolve().parent / "data"

tracer = trace.get_tracer("agent-observability-lab", "0.1.0")


def load_json(name: str) -> dict | list:
    with open(DATA_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


def retrieve_context(query: str, kb: list | None = None) -> list[dict]:
    """Keyword retrieval over the in-memory knowledge base.

    Returns the KB entries sharing at least one non-stopword with the query,
    ranked by number of shared words (best first). Empty query -> [].
    """
    start = time.perf_counter()
    kb = kb if kb is not None else load_json("kb.json")
    stopwords = {"the", "a", "an", "is", "my", "how", "do", "i", "to", "for", "of", "on"}
    query_words = {w.strip("?.!,").lower() for w in query.split()} - stopwords
    scored = []
    for entry in kb:
        text_words = {w.strip("?.!,").lower() for w in (entry["title"] + " " + entry["body"]).split()}
        overlap = len(query_words & text_words)
        if overlap:
            scored.append((overlap, entry))
    scored.sort(key=lambda item: item[0], reverse=True)
    results = [entry for _, entry in scored[:3]]
    latency_ms = (time.perf_counter() - start) * 1000.0

    with tracer.start_as_current_span("agent.retrieve_context") as span:
        span.set_attribute("step", "retrieve_context")
        span.set_attribute("input.query", query)
        span.set_attribute("input.query_chars", len(query))
        span.set_attribute("output.result_count", len(results))
        span.set_attribute("latency_ms", round(latency_ms, 3))
        span.add_event(
            "context.retrieved",
            attributes={"result_count": len(results), "top_title": results[0]["title"] if results else ""},
        )
    return results


def lookup_ticket(ticket_id: str, tickets: dict | None = None) -> dict | None:
    """Tool call: look a ticket up by id in the synthetic JSON store."""
    start = time.perf_counter()
    tickets = tickets if tickets is not None else load_json("tickets.json")
    ticket = tickets.get(ticket_id)
    latency_ms = (time.perf_counter() - start) * 1000.0

    with tracer.start_as_current_span("agent.lookup_ticket") as span:
        span.set_attribute("step", "lookup_ticket")
        span.set_attribute("input.ticket_id", ticket_id)
        span.set_attribute("input.ticket_id_chars", len(ticket_id))
        span.set_attribute("output.found", ticket is not None)
        span.set_attribute("latency_ms", round(latency_ms, 3))
        if ticket is not None:
            span.add_event("ticket.found", attributes={"ticket_id": ticket_id, "status": ticket["status"]})
        else:
            span.add_event("ticket.missing", attributes={"ticket_id": ticket_id})
    return ticket


def generate_response(query: str, context: list[dict], ticket: dict | None) -> str:
    """LOCAL DETERMINISTIC response generator (template / rule-based).

    This is deliberately not an LLM call: it fills a fixed template from
    the retrieved context and the ticket record, so the output is fully
    reproducible and the run needs no API key or network access.
    """
    start = time.perf_counter()
    if ticket is not None:
        ticket_line = (
            f"Ticket {ticket['id']} ({ticket['subject']}) is currently "
            f"{ticket['status']}; priority {ticket['priority']}."
        )
    else:
        ticket_line = "No matching ticket was found, so this answer is based on the knowledge base only."
    if context:
        context_line = "Relevant help article: " + context[0]["title"] + " — " + context[0]["body"]
    else:
        context_line = "No help article matched your question."
    response = (
        f"Regarding: {query}\n{ticket_line}\n{context_line}\n"
        "If this does not resolve it, reply and a support agent will pick it up."
    )
    latency_ms = (time.perf_counter() - start) * 1000.0

    with tracer.start_as_current_span("agent.generate_response") as span:
        span.set_attribute("step", "generate_response")
        span.set_attribute("input.query_chars", len(query))
        span.set_attribute("input.context_items", len(context))
        span.set_attribute("output.response_chars", len(response))
        span.set_attribute("latency_ms", round(latency_ms, 3))
        span.add_event("response.generated", attributes={"response_chars": len(response)})
    return response


def run_agent(query: str, ticket_id: str) -> dict:
    """Run the full three-step workflow under one root trace."""
    setup_tracing()
    start = time.perf_counter()
    with tracer.start_as_current_span("agent.run") as root:
        root.set_attribute("step", "run")
        root.set_attribute("input.query", query)
        root.set_attribute("input.ticket_id", ticket_id)
        context = retrieve_context(query)
        ticket = lookup_ticket(ticket_id)
        response = generate_response(query, context, ticket)
        root.set_attribute("output.response_chars", len(response))
        root.set_attribute("latency_ms", round((time.perf_counter() - start) * 1000.0, 3))
    flush_tracing()
    return {"query": query, "ticket_id": ticket_id, "ticket": ticket, "response": response}


if __name__ == "__main__":
    import sys

    query = sys.argv[1] if len(sys.argv) > 1 else "How do I reset my password?"
    ticket_id = sys.argv[2] if len(sys.argv) > 2 else "T-1001"
    result = run_agent(query, ticket_id)
    print(result["response"])
    print(f"\n[trace written to traces/spans.jsonl]")
