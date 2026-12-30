"""Trace summary and CSV export tests."""

import csv
import io

from agent_ops import traces as traces_mod


def _record(tool, duration_ms, status="ok", session="default"):
    return {"kind": "trace", "tool": tool, "duration_ms": duration_ms,
            "status": status, "session": session,
            "timestamp": "2026-11-30T00:00:00+00:00"}


def test_summarise_per_tool_stats():
    records = [
        _record("search", 100), _record("search", 300),
        _record("build", 4000, "error"), _record("build", 2000),
    ]
    out = traces_mod.summarise(records)
    assert out["total_calls"] == 4
    assert out["tools"]["search"] == {
        "calls": 2, "avg_duration_ms": 200.0, "max_duration_ms": 300,
        "errors": 0}
    assert out["tools"]["build"]["errors"] == 1
    assert out["tools"]["build"]["avg_duration_ms"] == 3000.0
    assert out["tools"]["build"]["max_duration_ms"] == 4000


def test_summarise_slowest_tool_is_highest_average():
    records = [_record("fast", 10), _record("slow", 5000), _record("slow", 100)]
    assert traces_mod.summarise(records)["slowest_tool"] == "slow"


def test_summarise_empty_store():
    out = traces_mod.summarise([])
    assert out == {"total_calls": 0, "tools": {}, "slowest_tool": None}


def test_summarise_ignores_non_trace_records():
    records = [_record("search", 100),
               {"kind": "cost", "model": "gpt-4o", "cost": 1.0}]
    assert traces_mod.summarise(records)["total_calls"] == 1


def test_filter_traces_by_tool_status_and_slow():
    records = [
        _record("search", 350, "ok", session="dev"),
        _record("build", 4200, "error", session="ci"),
        _record("build", 1000, "ok", session="ci"),
        {"kind": "cost", "model": "gpt-4o", "cost": 1.0},
    ]
    assert len(traces_mod.filter_traces(records)) == 3
    assert len(traces_mod.filter_traces(records, tool="build")) == 2
    assert len(traces_mod.filter_traces(records, status="error")) == 1
    assert len(traces_mod.filter_traces(records, slow=1000)) == 1
    assert len(traces_mod.filter_traces(records, session="ci")) == 2
    assert len(traces_mod.filter_traces(records, session="dev")) == 1
    combined = traces_mod.filter_traces(
        records, tool="build", status="error", slow=1000, session="ci")
    assert len(combined) == 1 and combined[0]["duration_ms"] == 4200


def test_to_csv_writes_header_and_rows():
    records = [
        _record("search", 350, "ok", session="s1"),
        _record("build,v2", 4200, "error", session="s2"),
    ]
    rows = list(csv.reader(io.StringIO(traces_mod.to_csv(records))))
    assert rows[0] == ["timestamp", "session", "tool", "duration_ms", "status"]
    assert rows[1] == ["2026-11-30T00:00:00+00:00", "s1", "search", "350", "ok"]
    assert rows[2] == ["2026-11-30T00:00:00+00:00", "s2", "build,v2", "4200", "error"]


def test_to_csv_empty_records_writes_only_header():
    rows = list(csv.reader(io.StringIO(traces_mod.to_csv([]))))
    assert rows == [["timestamp", "session", "tool", "duration_ms", "status"]]


def test_summarise_top_ranks_by_average_and_preserves_totals():
    records = [_record("fast", 1000), _record("fast", 0),
               _record("slow", 800), _record("slow", 600, "error"),
               _record("tie", 700)]
    full = traces_mod.summarise(records)
    ranked = traces_mod.summarise(records, top=2)
    assert list(ranked["tools"]) == ["slow", "tie"]
    assert ranked["tools"]["slow"] == {
        "calls": 2, "avg_duration_ms": 700.0, "max_duration_ms": 800,
        "errors": 1}
    assert ranked["total_calls"] == full["total_calls"] == 5
    assert ranked["slowest_tool"] == full["slowest_tool"] == "slow"
    assert traces_mod.summarise([], top=3) == traces_mod.summarise([])
    assert list(traces_mod.summarise(records, top=9)["tools"]) == ["slow", "tie", "fast"]
