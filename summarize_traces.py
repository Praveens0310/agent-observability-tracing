"""Summarise exported traces.

Reads the JSON Lines span file written by ``JsonFileSpanExporter``
(``traces/spans.jsonl`` by default) and reports, per span name:

* span count
* mean latency (ms)
* p95 latency (ms)

plus the total number of distinct traces (distinct ``trace_id`` values).

Usage:
    python summarize_traces.py [path/to/spans.jsonl]
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "traces" / "spans.jsonl"


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (pct in 0..100). Empty input -> 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, int(-(-pct * len(ordered) // 100)))  # ceil(pct/100 * n)
    return ordered[min(rank, len(ordered)) - 1]


def summarize(spans: list[dict]) -> dict:
    """Compute the summary dict from a list of span dicts."""
    by_step: dict[str, list[float]] = defaultdict(list)
    trace_ids: set[str] = set()
    for span in spans:
        by_step[span.get("name", "unknown")].append(float(span.get("duration_ms", 0.0)))
        if span.get("trace_id"):
            trace_ids.add(span["trace_id"])
    steps = {}
    for name, durations in sorted(by_step.items()):
        steps[name] = {
            "count": len(durations),
            "mean_ms": round(statistics.fmean(durations), 3),
            "p95_ms": round(percentile(durations, 95), 3),
        }
    return {
        "total_spans": len(spans),
        "total_traces": len(trace_ids),
        "steps": steps,
    }


def load_spans(path: str | Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    spans = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                spans.append(json.loads(line))
    return spans


def format_summary(summary: dict) -> str:
    lines = [
        "Trace summary",
        f"  Total spans : {summary['total_spans']}",
        f"  Total traces: {summary['total_traces']}",
        "  Per-step latency (ms):",
    ]
    for name, stats in summary["steps"].items():
        lines.append(
            f"    {name:<28} count={stats['count']:>3}  mean={stats['mean_ms']:>8.3f}  p95={stats['p95_ms']:>8.3f}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    path = Path(argv[1]) if argv and len(argv) > 1 else DEFAULT_PATH
    spans = load_spans(path)
    if not spans:
        print(f"No spans found in {path} (file missing or empty).")
        print("Run `python agent.py` first to generate traces.")
        return 1
    print(format_summary(summarize(spans)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
