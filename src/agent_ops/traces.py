"""Tool-call tracing: per-tool summary math and CSV export over trace records.

A trace record is ``{"kind": "trace", "tool": ..., "duration_ms": N,
"status": "ok"|"error", "session": ...}``.
"""

import csv
import io

CSV_COLUMNS = ("timestamp", "session", "tool", "duration_ms", "status")


def filter_traces(records, *, tool=None, status=None, slow=None, session=None) -> list:
    """Return trace records matching the optional tool/status/slow/session filters."""
    traces = [r for r in records if r.get("kind") == "trace"]
    if tool is not None:
        traces = [r for r in traces if r.get("tool") == tool]
    if status is not None:
        traces = [r for r in traces if r.get("status") == status]
    if slow is not None:
        traces = [r for r in traces if int(r.get("duration_ms", 0)) > slow]
    if session is not None:
        traces = [r for r in traces if r.get("session") == session]
    return traces


def to_csv(records) -> str:
    """Serialise trace records to CSV with a fixed header row."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for r in records:
        writer.writerow([r.get(col, "") for col in CSV_COLUMNS])
    return buf.getvalue()


def summarise(records, days=None, *, top=None) -> dict:
    """Per-tool counts, avg/max duration and error counts.

    ``slowest_tool`` is the tool with the highest average duration
    (None when there are no trace records). When top is set, only the
    N slowest tools are included; total_calls still counts all filtered calls.
    """
    from . import store as store_mod

    traces = [r for r in records if r.get("kind") == "trace"]
    traces = store_mod.recent(traces, days)
    tools = {}
    for r in traces:
        entry = tools.setdefault(r.get("tool", ""), {
            "calls": 0, "avg_duration_ms": 0.0, "max_duration_ms": 0,
            "errors": 0, "_total_ms": 0,
        })
        entry["calls"] += 1
        entry["_total_ms"] += int(r.get("duration_ms", 0))
        entry["max_duration_ms"] = max(
            entry["max_duration_ms"], int(r.get("duration_ms", 0)))
        if r.get("status") == "error":
            entry["errors"] += 1
    slowest = None
    for tool, entry in tools.items():
        entry["avg_duration_ms"] = round(entry["_total_ms"] / entry["calls"], 2)
        del entry["_total_ms"]
        if slowest is None or entry["avg_duration_ms"] > tools[slowest]["avg_duration_ms"]:
            slowest = tool
    if top is not None:
        ranked = sorted(tools.items(), key=lambda item: item[1]["avg_duration_ms"], reverse=True)
        tools = dict(ranked[:top])
    return {
        "total_calls": len(traces),
        "tools": tools,
        "slowest_tool": slowest,
    }
