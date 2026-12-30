"""CLI tests: run as a subprocess exactly as a user would."""

import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(tmp_path, *args, stdin=None):
    store = tmp_path / "ops.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_ops", "--store", str(store), *args],
        check=False,
        capture_output=True, text=True, cwd=str(ROOT), input=stdin,
    )


def _json(stdout):
    return json.loads(stdout)


# ---------------------------------------------------------------- version

def test_version_flag(tmp_path):
    r = subprocess.run(
        [sys.executable, "-m", "agent_ops", "--version"],
        check=False,
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert r.returncode == 0
    assert "agent-ops 0.1.0" in r.stdout


def test_init_creates_store_and_preserves_existing_records(tmp_path, monkeypatch):
    env_path = tmp_path / "from-env" / "events.jsonl"
    monkeypatch.setenv("AGENT_OPS_STORE", str(env_path))
    first = subprocess.run(
        [sys.executable, "-m", "agent_ops", "init"],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert first.returncode == 0, first.stderr
    assert str(env_path) in first.stdout
    assert env_path.read_bytes() == b""

    explicit_dir = tmp_path / "from-flag"
    created = _run(explicit_dir, "init")
    assert created.returncode == 0, created.stderr
    store = explicit_dir / "ops.jsonl"
    record = b'{"kind":"trace"}\n'
    store.write_bytes(record)
    repeat = _run(explicit_dir, "init")
    assert repeat.returncode == 0, repeat.stderr
    assert "already exists" in repeat.stdout
    assert str(store) in repeat.stdout
    assert store.read_bytes() == record


def test_init_rejects_directory_as_store(tmp_path):
    (tmp_path / "ops.jsonl").mkdir()
    result = _run(tmp_path, "init")
    assert result.returncode == 2
    assert "not a regular file" in result.stderr


# ---------------------------------------------------------------- cost

def test_cli_cost_log_and_summary(tmp_path):
    r = _run(tmp_path, "cost", "log", "--model", "gpt-4o-mini",
             "--input-tokens", "1000000", "--output-tokens", "1000000")
    assert r.returncode == 0, r.stderr
    record = _json(r.stdout)
    assert record["kind"] == "cost"
    assert record["cost"] == 0.75
    assert record["price_unknown"] is False

    r = _run(tmp_path, "cost", "summary")
    assert r.returncode == 0, r.stderr
    out = _json(r.stdout)
    assert out["calls"] == 1
    assert out["input_tokens"] == 1000000
    assert out["total_cost"] == 0.75
    assert out["by_model"]["gpt-4o-mini"]["calls"] == 1


def test_cli_cost_unknown_model_costs_zero(tmp_path):
    r = _run(tmp_path, "cost", "log", "--model", "mystery-model-9",
             "--input-tokens", "5000", "--output-tokens", "5000")
    assert r.returncode == 0, r.stderr
    record = _json(r.stdout)
    assert record["cost"] == 0.0
    assert record["price_unknown"] is True
    assert "no price" in r.stderr


def test_cli_cost_unknown_model_with_overrides(tmp_path):
    r = _run(tmp_path, "cost", "log", "--model", "mystery-model-9",
             "--input-tokens", "1000000", "--output-tokens", "1000000",
             "--price-in", "1.0", "--price-out", "2.0")
    assert r.returncode == 0, r.stderr
    assert _json(r.stdout)["cost"] == 3.0


def test_cli_cost_negative_tokens_fail(tmp_path):
    r = _run(tmp_path, "cost", "log", "--model", "gpt-4o",
             "--input-tokens", "-1", "--output-tokens", "0")
    assert r.returncode == 2
    assert ">= 0" in r.stderr


def test_cli_cost_log_backdate_and_bad_date(tmp_path):
    r_day = _run(tmp_path, "cost", "log", "--model", "gpt-4o-mini",
                 "--input-tokens", "100", "--output-tokens", "50",
                 "--date", "2026-11-29")
    assert r_day.returncode == 0, r_day.stderr
    assert _json(r_day.stdout)["timestamp"] == "2026-11-29T00:00:00+00:00"

    r_ts = _run(tmp_path, "cost", "log", "--model", "gpt-4o-mini",
                "--input-tokens", "100", "--output-tokens", "50",
                "--date", "2026-11-29T14:30")
    assert r_ts.returncode == 0, r_ts.stderr
    assert _json(r_ts.stdout)["timestamp"] == "2026-11-29T14:30:00+00:00"

    for bad in ("2026-13-01", "yesterday", "2026-02-30"):
        r_bad = _run(tmp_path, "cost", "log", "--model", "gpt-4o-mini",
                     "--input-tokens", "100", "--output-tokens", "50",
                     "--date", bad)
        assert r_bad.returncode == 2
        assert "--date" in r_bad.stderr


def test_cli_cost_summary_filters(tmp_path):
    _run(tmp_path, "cost", "log", "--model", "gpt-4o-mini",
         "--input-tokens", "100", "--output-tokens", "100")
    _run(tmp_path, "cost", "log", "--model", "gpt-4o",
         "--input-tokens", "100", "--output-tokens", "100",
         "--session", "work")
    r = _run(tmp_path, "cost", "summary", "--model", "gpt-4o")
    assert _json(r.stdout)["calls"] == 1
    r = _run(tmp_path, "cost", "summary", "--session", "work")
    assert _json(r.stdout)["calls"] == 1


def test_cli_cost_summary_by_session(tmp_path):
    for model, session, input_tokens, output_tokens, date_args in (
        ("gpt-4o-mini", "first", "1000000", "1000000", ()),
        ("gpt-4o-mini", "first", "2000000", "0", ()),
        ("gpt-4o-mini", "second", "0", "1000000", ()),
        ("gpt-4o", "second", "1000000", "0", ()),
        ("gpt-4o-mini", "old", "1000000", "0", ("--date", "2000-01-01")),
    ):
        result = _run(tmp_path, "cost", "log", "--model", model,
                      "--session", session, "--input-tokens", input_tokens,
                      "--output-tokens", output_tokens, *date_args)
        assert result.returncode == 0, result.stderr

    filters = ("--days", "7", "--model", "gpt-4o-mini")
    baseline = _run(tmp_path, "cost", "summary", *filters)
    assert baseline.returncode == 0, baseline.stderr
    assert _json(baseline.stdout) == {
        "calls": 3, "input_tokens": 3000000, "output_tokens": 2000000,
        "total_cost": 1.65,
        "by_model": {"gpt-4o-mini": {"calls": 3, "input_tokens": 3000000,
                                       "output_tokens": 2000000, "cost": 1.65}},
    }
    result = _run(tmp_path, "cost", "summary", "--by-session", *filters)
    assert result.returncode == 0, result.stderr
    out = _json(result.stdout)
    assert out == {
        "calls": 3, "input_tokens": 3000000, "output_tokens": 2000000,
        "total_cost": 1.65,
        "by_session": {
            "first": {"calls": 2, "input_tokens": 3000000,
                      "output_tokens": 1000000, "cost": 1.05},
            "second": {"calls": 1, "input_tokens": 0,
                       "output_tokens": 1000000, "cost": 0.6},
        },
    }
    all_models = _run(tmp_path, "cost", "summary", "--by-session", "--days", "7")
    assert all_models.returncode == 0, all_models.stderr
    assert _json(all_models.stdout) == {
        "calls": 4, "input_tokens": 4000000, "output_tokens": 2000000,
        "total_cost": 4.15,
        "by_session": {"first": out["by_session"]["first"],
                       "second": {"calls": 2, "input_tokens": 1000000,
                                  "output_tokens": 1000000, "cost": 3.1}},
    }
    top = _run(tmp_path, "cost", "summary", "--by-session", *filters, "--top", "1")
    assert top.returncode == 0, top.stderr
    assert _json(top.stdout) == {**out, "by_session": {"first": out["by_session"]["first"]}}
    empty = _run(tmp_path, "cost", "summary", "--by-session", "--session", "absent")
    assert empty.returncode == 0, empty.stderr
    assert _json(empty.stdout) == {"calls": 0, "input_tokens": 0,
                                  "output_tokens": 0, "total_cost": 0.0, "by_session": {}}
    assert _run(tmp_path, "cost", "summary", *filters).stdout == baseline.stdout


def test_cli_cost_summary_top(tmp_path):
    _run(tmp_path, "cost", "log", "--model", "cheap",
         "--input-tokens", "1000000", "--output-tokens", "0",
         "--price-in", "1", "--price-out", "0")
    _run(tmp_path, "cost", "log", "--model", "expensive",
         "--input-tokens", "1000000", "--output-tokens", "0",
         "--price-in", "3", "--price-out", "0")
    r = _run(tmp_path, "cost", "summary", "--top", "1")
    assert r.returncode == 0, r.stderr
    out = _json(r.stdout)
    assert list(out["by_model"]) == ["expensive"]
    assert out["calls"] == 2
    assert out["total_cost"] == 4.0

    r = _run(tmp_path, "cost", "summary", "--top", "0")
    assert r.returncode == 2
    assert "--top must be a positive integer" in r.stderr


def test_cli_cost_summary_budget(tmp_path):
    for model, session, price, date_args in (
        ("watched", "work", "3", ()),
        ("other", "work", "9", ()),
        ("watched", "other", "9", ()),
        ("watched", "work", "9", ("--date", "2000-01-01")),
    ):
        logged = _run(tmp_path, "cost", "log", "--model", model, "--session", session,
                      "--input-tokens", "1000000", "--output-tokens", "0",
                      "--price-in", price, "--price-out", "0", *date_args)
        assert logged.returncode == 0, logged.stderr

    filters = ("--days", "7", "--model", "watched", "--session", "work")
    baseline = _run(tmp_path, "cost", "summary", *filters)
    assert baseline.returncode == 0, baseline.stderr
    assert not baseline.stderr
    assert _json(baseline.stdout)["total_cost"] == 3.0

    for budget, code, message in (
        ("4", 0, "within budget"),
        ("3", 0, "within budget"),
        ("2", 1, "exceeds budget"),
    ):
        result = _run(tmp_path, "cost", "summary", *filters, "--budget", budget)
        assert result.returncode == code
        assert result.stdout == baseline.stdout
        assert message in result.stderr


def test_cli_cost_summary_rejects_invalid_budget(tmp_path):
    for budget in ("-1", "nan", "inf"):
        result = _run(tmp_path, "cost", "summary", "--budget", budget)
        assert result.returncode == 2
        assert not result.stdout
        assert "finite, non-negative" in result.stderr


# ---------------------------------------------------------------- prompts

def test_cli_prompts_full_flow(tmp_path):
    r = _run(tmp_path, "prompts", "save", "--name", "greeting",
             "--text", "Hello, how can I help?")
    assert r.returncode == 0, r.stderr
    assert _json(r.stdout)["version"] == 1

    r = _run(tmp_path, "prompts", "save", "--name", "greeting",
             "--text", "Hello! How can I help today?")
    assert _json(r.stdout)["version"] == 2

    r = _run(tmp_path, "prompts", "list")
    assert r.returncode == 0, r.stderr
    rows = _json(r.stdout)
    assert len(rows) == 1
    assert rows[0]["name"] == "greeting" and rows[0]["latest_version"] == 2

    r = _run(tmp_path, "prompts", "show", "--name", "greeting")
    assert r.stdout.strip() == "Hello! How can I help today?"
    r = _run(tmp_path, "prompts", "show", "--name", "greeting", "--version", "1")
    assert r.stdout.strip() == "Hello, how can I help?"

    r = _run(tmp_path, "prompts", "diff", "--name", "greeting",
             "--from", "1", "--to", "2")
    assert r.returncode == 0, r.stderr
    assert "-Hello, how can I help?" in r.stdout
    assert "+Hello! How can I help today?" in r.stdout

    r = _run(tmp_path, "prompts", "rollback", "--name", "greeting",
             "--version", "1")
    assert r.returncode == 0, r.stderr
    record = _json(r.stdout)
    assert record["version"] == 3
    assert record["text"] == "Hello, how can I help?"
    assert record["rolled_back_from"] == 1

    r = _run(tmp_path, "prompts", "show", "--name", "greeting")
    assert r.stdout.strip() == "Hello, how can I help?"


def test_cli_prompts_save_stdin_and_file(tmp_path):
    r = _run(tmp_path, "prompts", "save", "--name", "from-stdin", "--stdin",
             stdin="read from stdin\n")
    assert r.returncode == 0, r.stderr
    assert _json(r.stdout)["version"] == 1

    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_text("read from file\n", encoding="utf-8")
    r = _run(tmp_path, "prompts", "save", "--name", "from-file",
             "--file", str(prompt_file))
    assert r.returncode == 0, r.stderr
    assert _json(r.stdout)["text"] == "read from file\n"


def test_cli_prompts_save_needs_exactly_one_text_source(tmp_path):
    r = _run(tmp_path, "prompts", "save", "--name", "x")
    assert r.returncode == 2
    assert "exactly one" in r.stderr
    r = _run(tmp_path, "prompts", "save", "--name", "x",
             "--text", "a", "--stdin", stdin="b")
    assert r.returncode == 2


def test_cli_prompts_show_missing_version_fails(tmp_path):
    _run(tmp_path, "prompts", "save", "--name", "greeting", "--text", "hi")
    r = _run(tmp_path, "prompts", "show", "--name", "greeting",
             "--version", "99")
    assert r.returncode == 2
    assert "no version 99" in r.stderr
    r = _run(tmp_path, "prompts", "show", "--name", "missing")
    assert r.returncode == 2
    assert "no prompt named" in r.stderr


def test_cli_prompts_diff_missing_version_fails(tmp_path):
    _run(tmp_path, "prompts", "save", "--name", "greeting", "--text", "hi")
    r = _run(tmp_path, "prompts", "diff", "--name", "greeting",
             "--from", "1", "--to", "99")
    assert r.returncode == 2
    assert "no version 99" in r.stderr


def test_cli_prompts_diff_identical_versions(tmp_path):
    _run(tmp_path, "prompts", "save", "--name", "greeting", "--text", "hi")
    r = _run(tmp_path, "prompts", "diff", "--name", "greeting",
             "--from", "1", "--to", "1")
    assert r.returncode == 0, r.stderr
    assert "no differences" in r.stdout


def test_cli_prompts_list_session_filter(tmp_path):
    _run(tmp_path, "prompts", "save", "--name", "moved",
         "--text", "v1", "--session", "checkout-flow")
    _run(tmp_path, "prompts", "save", "--name", "moved",
         "--text", "v2", "--session", "other")
    _run(tmp_path, "prompts", "save", "--name", "checkout",
         "--text", "pay", "--session", "checkout-flow")
    _run(tmp_path, "prompts", "save", "--name", "receipt",
         "--text", "done", "--session", "checkout-flow")

    r = _run(tmp_path, "prompts", "list", "--session", "checkout-flow")
    assert r.returncode == 0, r.stderr
    assert [row["name"] for row in _json(r.stdout)] == ["checkout", "receipt"]

    r_combo = _run(tmp_path, "prompts", "list", "--session", "checkout-flow",
                   "--name", "checkout")
    assert r_combo.returncode == 0, r_combo.stderr
    assert [row["name"] for row in _json(r_combo.stdout)] == ["checkout"]

    r_all = _run(tmp_path, "prompts", "list")
    assert [row["name"] for row in _json(r_all.stdout)] == [
        "checkout", "moved", "receipt",
    ]


# ---------------------------------------------------------------- traces

def test_cli_traces_log_list_summary(tmp_path):
    _run(tmp_path, "traces", "log", "--tool", "search", "--duration-ms", "350")
    _run(tmp_path, "traces", "log", "--tool", "build", "--duration-ms", "4200",
         "--status", "error")
    _run(tmp_path, "traces", "log", "--tool", "search", "--duration-ms", "150")

    r = _run(tmp_path, "traces", "list")
    assert r.returncode == 0, r.stderr
    rows = _json(r.stdout)
    assert len(rows) == 3
    assert rows[0]["tool"] == "search" and rows[0]["duration_ms"] == 150

    r = _run(tmp_path, "traces", "list", "--tool", "search")
    assert len(_json(r.stdout)) == 2

    r = _run(tmp_path, "traces", "summary")
    assert r.returncode == 0, r.stderr
    out = _json(r.stdout)
    assert out["total_calls"] == 3
    assert out["tools"]["search"]["calls"] == 2
    assert out["tools"]["search"]["avg_duration_ms"] == 250.0
    assert out["tools"]["build"]["errors"] == 1
    assert out["slowest_tool"] == "build"


def test_cli_traces_slow_filter(tmp_path):
    _run(tmp_path, "traces", "log", "--tool", "fast", "--duration-ms", "50")
    _run(tmp_path, "traces", "log", "--tool", "slow", "--duration-ms", "5000")
    r = _run(tmp_path, "traces", "list", "--slow", "1000")
    rows = _json(r.stdout)
    assert len(rows) == 1 and rows[0]["tool"] == "slow"


def test_cli_traces_negative_duration_fails(tmp_path):
    r = _run(tmp_path, "traces", "log", "--tool", "x", "--duration-ms", "-5")
    assert r.returncode == 2
    assert ">= 0" in r.stderr


def test_cli_empty_store_summaries(tmp_path):
    r = _run(tmp_path, "cost", "summary")
    assert _json(r.stdout)["calls"] == 0
    r = _run(tmp_path, "traces", "summary")
    assert _json(r.stdout)["total_calls"] == 0
    r = _run(tmp_path, "prompts", "list")
    assert _json(r.stdout) == []


def test_cli_traces_export_csv_and_filters(tmp_path):
    _run(tmp_path, "cost", "log", "--model", "gpt-4o-mini",
         "--input-tokens", "100", "--output-tokens", "50")
    _run(tmp_path, "traces", "log", "--tool", "search", "--duration-ms", "350",
         "--status", "ok", "--session", "dev")
    _run(tmp_path, "traces", "log", "--tool", "build", "--duration-ms", "4200",
         "--status", "error", "--session", "ci")
    _run(tmp_path, "traces", "log", "--tool", "build", "--duration-ms", "800",
         "--status", "ok", "--session", "ci")

    out_all = tmp_path / "traces.csv"
    r = _run(tmp_path, "traces", "export", "--out", str(out_all))
    assert r.returncode == 0, r.stderr
    with out_all.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["timestamp", "session", "tool", "duration_ms", "status"]
    assert len(rows) == 4
    assert rows[1][1:] == ["dev", "search", "350", "ok"]
    assert rows[2][1:] == ["ci", "build", "4200", "error"]
    assert rows[3][1:] == ["ci", "build", "800", "ok"]

    out_slow = tmp_path / "slow.csv"
    r = _run(tmp_path, "traces", "export", "--out", str(out_slow),
             "--tool", "build", "--status", "error", "--slow", "1000")
    assert r.returncode == 0, r.stderr
    with out_slow.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 2
    assert rows[1][1:] == ["ci", "build", "4200", "error"]


def test_cli_traces_export_empty_store(tmp_path):
    out_empty = tmp_path / "empty.csv"
    r = _run(tmp_path, "traces", "export", "--out", str(out_empty))
    assert r.returncode == 0, r.stderr
    with out_empty.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows == [["timestamp", "session", "tool", "duration_ms", "status"]]
def test_cli_traces_filter_by_status(tmp_path):
    for tool, ms, status in [("build", "50", "error"), ("test", "500", "error"),
                             ("build", "200", "ok"), ("build", "300", "error")]:
        logged = _run(tmp_path, "traces", "log", "--tool", tool,
                      "--duration-ms", ms, "--status", status)
        assert logged.returncode == 0, logged.stderr

    def durations(*filters):
        result = _run(tmp_path, "traces", "list", *filters)
        assert result.returncode == 0, result.stderr
        return [row["duration_ms"] for row in _json(result.stdout)]

    assert durations("--status", "ok") == [200]
    assert durations("--status", "error") == [300, 500, 50]
    assert durations("--status", "error", "--tool", "build", "--slow", "50") == [300]
    invalid = _run(tmp_path, "traces", "list", "--status", "failed")
    assert invalid.returncode == 2
    assert "--status" in invalid.stderr and "invalid choice" in invalid.stderr


def test_cli_traces_list_session_filter(tmp_path):
    entries = [
        ("search", "200", "ok", "checkout-flow"),
        ("build", "1500", "error", "checkout-flow"),
        ("build", "2000", "error", "other-session"),
        ("search", "500", "ok", "checkout-flow"),
    ]
    for tool, ms, status, session in entries:
        logged = _run(
            tmp_path, "traces", "log", "--tool", tool,
            "--duration-ms", ms, "--status", status, "--session", session,
        )
        assert logged.returncode == 0, logged.stderr

    r = _run(tmp_path, "traces", "list", "--session", "checkout-flow")
    assert r.returncode == 0, r.stderr
    rows = _json(r.stdout)
    assert [row["duration_ms"] for row in rows] == [500, 1500, 200]
    assert all(row["session"] == "checkout-flow" for row in rows)

    r_combo = _run(
        tmp_path, "traces", "list", "--session", "checkout-flow",
        "--tool", "build", "--status", "error", "--slow", "1000",
    )
    assert r_combo.returncode == 0, r_combo.stderr
    combo_rows = _json(r_combo.stdout)
    assert len(combo_rows) == 1 and combo_rows[0]["duration_ms"] == 1500

    r_all = _run(tmp_path, "traces", "list")
    assert len(_json(r_all.stdout)) == 4


# ---------------------------------------------------------------- doctor

def test_cli_doctor_missing_store_is_healthy(tmp_path):
    r = _run(tmp_path, "doctor")
    assert r.returncode == 0, r.stderr
    assert "(not created yet)" in r.stdout
    assert "Records: 0, problems: 0" in r.stdout


def test_cli_doctor_healthy_then_bad_line(tmp_path):
    _run(tmp_path, "traces", "log", "--tool", "search", "--duration-ms", "5")
    r = _run(tmp_path, "doctor")
    assert r.returncode == 0, r.stderr
    assert "Records: 1, problems: 0" in r.stdout

    with (tmp_path / "ops.jsonl").open("a", encoding="utf-8") as f:
        f.write("not json\n")
    r = _run(tmp_path, "doctor")
    assert r.returncode == 1
    assert "Records: 1, problems: 1" in r.stdout
    assert "line 2: not a JSON object" in r.stdout

def test_cli_doctor_directory_store_reports_problem(tmp_path):
    (tmp_path / "ops.jsonl").mkdir()
    r = _run(tmp_path, "doctor")
    assert r.returncode == 1
    assert "Records: 0, problems: 1" in r.stdout
    assert "store path is not a regular file" in r.stdout
    assert "Traceback" not in r.stderr
