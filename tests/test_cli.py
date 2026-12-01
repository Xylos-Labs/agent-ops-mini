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
