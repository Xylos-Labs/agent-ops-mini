"""Tests for the JSONL store."""

import json
import multiprocessing
import threading
import time

from agent_ops import store as store_mod


def _append_many(path, writer, count):
    for i in range(count):
        store_mod.append_record(path, "trace", tool=f"w{writer}", n=i, pad="x" * 500)


def test_concurrent_writers_lose_nothing(tmp_path, capsys):
    path = tmp_path / "ops.jsonl"
    writers, per_writer = 4, 50
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_append_many, args=(path, w, per_writer))
             for w in range(writers)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=60)
        assert p.exitcode == 0
    records = store_mod.load_all(path)
    assert capsys.readouterr().err == ""  # no corrupt lines
    assert len(records) == writers * per_writer
    for w in range(writers):
        assert sorted(r["n"] for r in records if r["tool"] == f"w{w}") == list(range(per_writer))


def test_append_waits_for_write_lock(tmp_path):
    path = tmp_path / "ops.jsonl"
    writer = threading.Thread(target=store_mod.append_record, args=(path, "trace"))
    with store_mod.write_lock(path):
        writer.start()
        time.sleep(0.3)
        assert store_mod.load_all(path) == []  # blocked; reads still work
    writer.join(timeout=10)
    assert len(store_mod.load_all(path)) == 1


def test_load_all_missing_file_is_empty(tmp_path):
    assert store_mod.load_all(tmp_path / "nope.jsonl") == []


def test_load_all_skips_corrupt_lines_with_warning(tmp_path, capsys):
    path = tmp_path / "ops.jsonl"
    path.write_text(
        '{"id": "a", "kind": "cost"}\n'
        "not json\n"
        "\n"
        '[1, 2]\n'
        '{"id": "b", "kind": "trace"}\n'
        '{"id": "c", "kind": "pro',  # write cut short by a crash
        encoding="utf-8",
    )
    records = store_mod.load_all(path)
    assert [r["id"] for r in records] == ["a", "b"]
    err = capsys.readouterr().err
    assert "line 2" in err and "line 4" in err and "line 6" in err
    assert "line 3" not in err  # blank lines are not warned about


def test_append_after_truncated_last_line_is_not_lost(tmp_path):
    path = tmp_path / "ops.jsonl"
    path.write_text('{"id": "c", "kind": "pro', encoding="utf-8")  # no newline
    store_mod.append_record(path, "trace", tool="search")
    records = store_mod.load_all(path)
    assert len(records) == 1 and records[0]["tool"] == "search"


def test_append_after_corrupt_line_still_loads(tmp_path):
    path = tmp_path / "ops.jsonl"
    path.write_text("garbage\n", encoding="utf-8")
    store_mod.append_record(path, "cost", model="gpt-4o")
    records = store_mod.load_all(path)
    assert len(records) == 1 and records[0]["model"] == "gpt-4o"


# ---------------------------------------------------------------- check_store

def _good(kind="trace", **extra):
    base = {"id": "a", "timestamp": "2026-12-01T00:00:00+00:00", "kind": kind}
    fields = {"cost": {"model": "gpt-4o", "cost": 0.1},
              "prompt": {"name": "g", "version": 1, "text": "hi"},
              "trace": {"tool": "search", "duration_ms": 5}}[kind]
    return json.dumps({**base, **fields, **extra})


def test_check_store_missing_file_is_healthy_and_empty(tmp_path):
    report = store_mod.check_store(tmp_path / "nope.jsonl")
    assert report == {"exists": False, "records": 0, "problems": []}


def test_check_store_healthy(tmp_path):
    path = tmp_path / "ops.jsonl"
    path.write_text("\n".join(_good(k) for k in ("cost", "prompt", "trace")) + "\n",
                    encoding="utf-8")
    report = store_mod.check_store(path)
    assert report["records"] == 3 and report["problems"] == []


def test_check_store_reports_each_problem_with_line(tmp_path):
    path = tmp_path / "ops.jsonl"
    no_kind_field = json.loads(_good())
    del no_kind_field["tool"]
    lines = [
        _good(),                                      # 1 ok
        "not json",                                   # 2
        '{"id": "b", "kind": "trace"}',               # 3 missing timestamp + tool...
        _good(kind="trace", timestamp="yesterday"),   # 4
        _good(kind="trace", timestamp="2026-12-01T00:00:00"),  # 5 naive
        json.dumps({**json.loads(_good()), "kind": "weird"}),  # 6
        json.dumps(no_kind_field),                    # 7
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report = store_mod.check_store(path)
    assert report["records"] == 6
    reasons = {p["line"]: p["reason"] for p in report["problems"]}
    assert sorted(reasons) == [2, 3, 4, 5, 6, 7]
    assert reasons[2] == "not a JSON object"
    assert "timestamp" in reasons[3] and "tool" in reasons[3]
    assert "invalid timestamp" in reasons[4]
    assert "no timezone" in reasons[5]
    assert "unknown kind" in reasons[6]
    assert reasons[7] == "missing field(s): tool"

def test_check_store_directory_is_a_problem_not_a_crash(tmp_path):
    path = tmp_path / "ops.jsonl"
    path.mkdir()
    report = store_mod.check_store(path)
    assert report["exists"] is True
    assert report["records"] == 0
    assert report["problems"] == [
        {"line": None, "reason": "store path is not a regular file"}]
