"""Prompt versioning tests: versions, lookup, list, diff."""

from agent_ops import prompts as prompts_mod


def _record(name, version, text, tag=None, session="default"):
    return {"kind": "prompt", "name": name, "version": version,
            "text": text, "tag": tag, "session": session,
            "timestamp": "2026-11-30T00:00:00+00:00"}


def test_next_version_starts_at_one_and_increments():
    assert prompts_mod.next_version([], "greeting") == 1
    records = [_record("greeting", 1, "hi"), _record("greeting", 2, "hello")]
    assert prompts_mod.next_version(records, "greeting") == 3
    assert prompts_mod.next_version(records, "other") == 1


def test_latest_and_get_version():
    records = [_record("greeting", 1, "hi"), _record("greeting", 2, "hello")]
    assert prompts_mod.latest(records, "greeting")["version"] == 2
    assert prompts_mod.get_version(records, "greeting", 1)["text"] == "hi"
    assert prompts_mod.get_version(records, "greeting", 99) is None
    assert prompts_mod.latest(records, "missing") is None


def test_list_names_shows_latest_version_only():
    records = [
        _record("greeting", 1, "hi"),
        _record("greeting", 2, "hello"),
        _record("farewell", 1, "bye"),
    ]
    rows = prompts_mod.list_names(records)
    assert [r["name"] for r in rows] == ["farewell", "greeting"]
    assert rows[1]["latest_version"] == 2
    assert rows[0]["latest_version"] == 1


def test_list_names_filters_by_name():
    records = [_record("greeting", 1, "hi"), _record("farewell", 1, "bye")]
    rows = prompts_mod.list_names(records, name="greeting")
    assert len(rows) == 1 and rows[0]["name"] == "greeting"


def test_list_names_filters_by_latest_version_session():
    records = [
        _record("greeting", 1, "hi", session="checkout-flow"),
        _record("greeting", 2, "hello", session="other"),
        _record("checkout", 1, "pay", session="checkout-flow"),
        _record("summary", 1, "sum", session="checkout-flow"),
    ]
    rows = prompts_mod.list_names(records, session="checkout-flow")
    assert [r["name"] for r in rows] == ["checkout", "summary"]

    rows_both = prompts_mod.list_names(
        records, name="checkout", session="checkout-flow")
    assert [r["name"] for r in rows_both] == ["checkout"]


def test_export_versions_orders_numerically_and_ignores_other_records():
    older = _record("greeting", 2, "hi")
    newer = _record("greeting", 10, "hello")
    records = [older, {"kind": "trace"}, newer]
    assert prompts_mod.export_versions(records) == [newer]
    assert prompts_mod.export_versions(records, all_versions=True) == [newer, older]


def test_diff_text_marks_changed_lines():
    diff = prompts_mod.diff_text("Hello, how can I help?\n",
                                 "Hello! How can I help today?\n",
                                 "greeting", 1, 2)
    assert "-Hello, how can I help?" in diff
    assert "+Hello! How can I help today?" in diff
    assert "greeting v1" in diff and "greeting v2" in diff


def test_diff_text_identical_is_empty():
    assert prompts_mod.diff_text("same\n", "same\n", "greeting", 1, 2) == ""
