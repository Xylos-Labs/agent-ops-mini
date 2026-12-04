"""Tests for the JSONL store."""

from agent_ops import store as store_mod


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
