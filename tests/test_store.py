"""Tests for the JSONL store."""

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
