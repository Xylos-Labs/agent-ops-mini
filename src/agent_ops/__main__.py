"""CLI: cost / prompts / traces.

Usage:
  python -m agent_ops cost log --model gpt-4o --input-tokens 1000 --output-tokens 200
  python -m agent_ops cost summary --days 7
  python -m agent_ops prompts save --name greeting --text "Hello!"
  python -m agent_ops prompts show --name greeting
  python -m agent_ops prompts diff --name greeting --from 1 --to 2
  python -m agent_ops traces log --tool search --duration-ms 350 --status ok
  python -m agent_ops traces summary
  python -m agent_ops traces export --out traces.csv
  python -m agent_ops doctor

Store: one JSONL file, default ~/.agent-ops/ops.jsonl.
Override with --store PATH or AGENT_OPS_STORE.
"""

import argparse
import csv
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from . import cost as cost_mod
from . import prompts as prompts_mod
from . import store as store_mod
from . import traces as traces_mod

DEFAULT_STORE = Path.home() / ".agent-ops" / "ops.jsonl"


def _store_path(args) -> Path:
    env = os.environ.get("AGENT_OPS_STORE", "").strip()
    if getattr(args, "store", None):
        return Path(args.store)
    if env:
        return Path(env)
    return DEFAULT_STORE


def _print_json(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _error(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 2


def cmd_init(args) -> int:
    """Create the configured store without replacing existing records."""
    path = _store_path(args)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=False)
    except FileExistsError:
        if not path.is_file():
            return _error(f"not a regular file: {path}")
        print(f"Store already exists at {path}")
    except OSError as exc:
        return _error(str(exc))
    else:
        print(f"Store ready at {path}")
    return 0


# ---------------------------------------------------------------- cost

_DATE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)?$"
)


def _parse_utc_date(raw: str) -> str:
    """Parse YYYY-MM-DD or YYYY-MM-DDTHH:MM (UTC) into an ISO 8601 UTC string."""
    value = raw.strip()
    if not _DATE_RE.fullmatch(value):
        raise ValueError(f"invalid date {raw!r}")
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat()


def cmd_cost_log(args) -> int:
    if args.input_tokens < 0 or args.output_tokens < 0:
        return _error("token counts must be >= 0")
    extra = {}
    if args.date is not None:
        try:
            extra["timestamp"] = _parse_utc_date(args.date)
        except ValueError:
            return _error(
                f"invalid --date {args.date!r}: expected YYYY-MM-DD or YYYY-MM-DDTHH:MM"
            )
    cost, price_in, price_out, known = cost_mod.compute_cost(
        args.model, args.input_tokens, args.output_tokens,
        price_in=args.price_in, price_out=args.price_out,
    )
    record = store_mod.append_record(
        _store_path(args), "cost",
        model=args.model,
        session=args.session or "default",
        input_tokens=args.input_tokens,
        output_tokens=args.output_tokens,
        price_in=price_in,
        price_out=price_out,
        cost=cost,
        price_unknown=not known,
        **extra,
    )
    _print_json(record)
    if not known:
        print(f"note: no price for model {args.model!r}; cost recorded as 0.00 "
              f"(use --price-in/--price-out to override)", file=sys.stderr)
    return 0


def cmd_cost_export(args) -> int:
    store = _store_path(args)
    out_path = Path(args.out)
    try:
        if out_path.resolve() == store.resolve() or (
            store.exists() and out_path.exists() and out_path.samefile(store)
        ):
            return _error("cannot export over the active store")
        costs = cost_mod.filter_costs(
            store_mod.load_all(store), days=args.days, model=args.model, session=args.session)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            columns = ("timestamp", "session", "model", "input_tokens", "output_tokens")
            writer.writerow((*columns, "cost_usd"))
            for record in costs:
                writer.writerow([record.get(key, "") for key in (*columns, "cost")])
    except OSError as exc:
        return _error(f"cannot export costs: {exc}")
    _print_json({"exported": len(costs), "out": str(out_path)})
    return 0


def cmd_cost_summary(args) -> int:
    if args.top is not None and args.top < 1:
        return _error("--top must be a positive integer")
    if args.budget is not None and (not math.isfinite(args.budget) or args.budget < 0):
        return _error("--budget must be a finite, non-negative USD amount")
    records = store_mod.load_all(_store_path(args))
    summary = cost_mod.summarise(
        records, days=args.days, model=args.model, session=args.session, top=args.top)
    _print_json(summary)
    if args.budget is None:
        return 0

    total = summary["total_cost"]
    if total > args.budget:
        print(f"warning: total cost ${total:.6f} exceeds budget ${args.budget:.6f} "
              f"by ${total - args.budget:.6f}", file=sys.stderr)
        return 1
    print(f"within budget: total cost ${total:.6f}, budget ${args.budget:.6f}",
          file=sys.stderr)
    return 0


# ---------------------------------------------------------------- prompts

def _prompt_text(args) -> str:
    """Resolve the prompt text from --text, --file or --stdin."""
    if args.text is not None:
        return args.text
    if args.file is not None:
        try:
            return Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot read {args.file}: {exc}", file=sys.stderr)
            raise SystemExit(2)
    return sys.stdin.read()


def cmd_prompts_save(args) -> int:
    given = [args.text is not None, args.file is not None, args.stdin]
    if sum(given) != 1:
        return _error("give the prompt text with exactly one of "
                      "--text, --file, --stdin")
    try:
        text = _prompt_text(args)
    except SystemExit as exc:
        return int(exc.code or 2)
    text = text or ""
    if not text.strip():
        return _error("prompt text must not be empty")
    store_path = _store_path(args)
    records = store_mod.load_all(store_path)
    version = prompts_mod.next_version(records, args.name)
    record = store_mod.append_record(
        store_path, "prompt",
        name=args.name, version=version, text=text,
        tag=args.tag, session=args.session or "default",
    )
    _print_json(record)
    return 0


def cmd_prompts_list(args) -> int:
    records = store_mod.load_all(_store_path(args))
    _print_json(prompts_mod.list_names(records, name=args.name, session=args.session))
    return 0


def cmd_prompts_show(args) -> int:
    records = store_mod.load_all(_store_path(args))
    if args.version is not None:
        record = prompts_mod.get_version(records, args.name, args.version)
        if record is None:
            return _error(f"no version {args.version} of prompt {args.name!r}")
    else:
        record = prompts_mod.latest(records, args.name)
        if record is None:
            return _error(f"no prompt named {args.name!r}")
    print(record["text"])
    return 0


def cmd_prompts_diff(args) -> int:
    records = store_mod.load_all(_store_path(args))
    old = prompts_mod.get_version(records, args.name, args.from_version)
    if old is None:
        return _error(f"no version {args.from_version} of prompt {args.name!r}")
    new = prompts_mod.get_version(records, args.name, args.to_version)
    if new is None:
        return _error(f"no version {args.to_version} of prompt {args.name!r}")
    diff = prompts_mod.diff_text(
        old["text"], new["text"], args.name, args.from_version, args.to_version)
    if diff:
        print(diff, end="")
    else:
        print(f"(no differences between v{args.from_version} and v{args.to_version})")
    return 0


def cmd_prompts_rollback(args) -> int:
    store_path = _store_path(args)
    records = store_mod.load_all(store_path)
    old = prompts_mod.get_version(records, args.name, args.version)
    if old is None:
        return _error(f"no version {args.version} of prompt {args.name!r}")
    version = prompts_mod.next_version(records, args.name)
    record = store_mod.append_record(
        store_path, "prompt",
        name=args.name, version=version, text=old["text"],
        tag=old.get("tag"), session=old.get("session", "default"),
        rolled_back_from=args.version,
    )
    _print_json(record)
    return 0


# ---------------------------------------------------------------- traces

def cmd_traces_log(args) -> int:
    if args.duration_ms < 0:
        return _error("--duration-ms must be >= 0")
    record = store_mod.append_record(
        _store_path(args), "trace",
        tool=args.tool,
        duration_ms=args.duration_ms,
        status=args.status,
        session=args.session or "default",
    )
    _print_json(record)
    return 0


def cmd_traces_list(args) -> int:
    records = traces_mod.filter_traces(
        store_mod.load_all(_store_path(args)),
        tool=args.tool,
        status=args.status,
        slow=args.slow,
        session=args.session,
    )
    _print_json(records[::-1])
    return 0


def cmd_traces_summary(args) -> int:
    records = store_mod.load_all(_store_path(args))
    _print_json(traces_mod.summarise(records, days=args.days))
    return 0


def cmd_traces_export(args) -> int:
    records = store_mod.load_all(_store_path(args))
    traces = traces_mod.filter_traces(
        records, tool=args.tool, status=args.status, slow=args.slow,
    )
    out_path = Path(args.out)
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(traces_mod.to_csv(traces), encoding="utf-8")
    except OSError as exc:
        return _error(f"cannot write {args.out}: {exc}")
    _print_json({"exported": len(traces), "out": str(out_path)})
    return 0


# ---------------------------------------------------------------- doctor

def cmd_doctor(args) -> int:
    store_path = _store_path(args)
    report = store_mod.check_store(store_path)
    note = "" if report["exists"] else " (not created yet)"
    print(f"Store: {store_path}{note}")
    print(f"Records: {report['records']}, problems: {len(report['problems'])}")
    for p in report["problems"]:
        where = f"line {p['line']}: " if p["line"] is not None else ""
        print(f"  {where}{p['reason']}")
    return 1 if report["problems"] else 0


# ---------------------------------------------------------------- parser

def _add_days(parser) -> None:
    parser.add_argument("--days", type=int, default=None,
                        help="Only include records from the last N days")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-ops",
        description="Tiny observability toolkit for coding agents: "
                    "cost, prompts, traces.",
    )
    parser.add_argument("--store", default=None,
                        help="Path to the JSONL store (default ~/.agent-ops/ops.jsonl)")
    parser.add_argument("--version", action="version",
                        version=f"agent-ops {__version__}")
    groups = parser.add_subparsers(dest="group", required=True)

    init_p = groups.add_parser("init", help="Create an empty store.")
    init_p.set_defaults(func=cmd_init)

    # cost
    cost_p = groups.add_parser("cost", help="Track LLM token usage and cost.")
    cost_sub = cost_p.add_subparsers(dest="command", required=True)
    p = cost_sub.add_parser("log", help="Record one LLM call.")
    p.add_argument("--model", required=True)
    p.add_argument("--input-tokens", type=int, required=True)
    p.add_argument("--output-tokens", type=int, required=True)
    p.add_argument("--session", default="default")
    p.add_argument("--price-in", type=float, default=None,
                   help="Override input price per 1M tokens (USD)")
    p.add_argument("--price-out", type=float, default=None,
                   help="Override output price per 1M tokens (USD)")
    p.add_argument("--date", default=None,
                   help="Backdate the call (YYYY-MM-DD or YYYY-MM-DDTHH:MM, UTC)")
    p.set_defaults(func=cmd_cost_log)
    p = cost_sub.add_parser("summary", help="Totals by model.")
    _add_days(p)
    p.add_argument("--model", default=None)
    p.add_argument("--session", default=None)
    p.add_argument("--top", type=int, default=None,
                   help="Show only the N most expensive models, sorted highest first.")
    p.add_argument("--budget", type=float, metavar="USD",
                   help="Warn and exit with status 1 if filtered spend exceeds this amount.")
    p.set_defaults(func=cmd_cost_summary)
    p = cost_sub.add_parser("export", help="Write individual cost records to CSV.")
    _add_days(p)
    p.add_argument("--model", default=None)
    p.add_argument("--session", default=None)
    p.add_argument("--out", required=True, metavar="PATH")
    p.set_defaults(func=cmd_cost_export)

    # prompts
    pr_p = groups.add_parser("prompts", help="Version prompts.")
    pr_sub = pr_p.add_subparsers(dest="command", required=True)
    p = pr_sub.add_parser("save", help="Save a new prompt version.")
    p.add_argument("--name", required=True)
    p.add_argument("--text", default=None)
    p.add_argument("--file", default=None, help="Read the text from a file")
    p.add_argument("--stdin", action="store_true",
                   help="Read the text from stdin")
    p.add_argument("--tag", default=None)
    p.add_argument("--session", default="default")
    p.set_defaults(func=cmd_prompts_save)
    p = pr_sub.add_parser("list", help="List prompt names and latest versions.")
    p.add_argument("--name", default=None)
    p.add_argument("--session", default=None,
                   help="Only prompts whose latest version has this session")
    p.set_defaults(func=cmd_prompts_list)
    p = pr_sub.add_parser("show", help="Print a prompt version's text.")
    p.add_argument("--name", required=True)
    p.add_argument("--version", type=int, default=None)
    p.set_defaults(func=cmd_prompts_show)
    p = pr_sub.add_parser("diff", help="Diff two versions of a prompt.")
    p.add_argument("--name", required=True)
    p.add_argument("--from", dest="from_version", type=int, required=True)
    p.add_argument("--to", dest="to_version", type=int, required=True)
    p.set_defaults(func=cmd_prompts_diff)
    p = pr_sub.add_parser("rollback",
                          help="Save a new version copying an old version.")
    p.add_argument("--name", required=True)
    p.add_argument("--version", type=int, required=True)
    p.set_defaults(func=cmd_prompts_rollback)

    # traces
    tr_p = groups.add_parser("traces", help="Trace tool calls.")
    tr_sub = tr_p.add_subparsers(dest="command", required=True)
    p = tr_sub.add_parser("log", help="Record one tool call.")
    p.add_argument("--tool", required=True)
    p.add_argument("--duration-ms", type=int, required=True)
    p.add_argument("--status", choices=["ok", "error"], default="ok")
    p.add_argument("--session", default="default")
    p.set_defaults(func=cmd_traces_log)
    p = tr_sub.add_parser("list", help="List tool calls, newest first.")
    p.add_argument("--tool", default=None)
    p.add_argument("--status", choices=["ok", "error"],
                   help="Only calls with this status")
    p.add_argument("--slow", type=int, default=None,
                   help="Only calls slower than this many ms")
    p.add_argument("--session", default=None,
                   help="Only calls from this session")
    p.set_defaults(func=cmd_traces_list)
    p = tr_sub.add_parser("summary", help="Per-tool counts and durations.")
    _add_days(p)
    p.set_defaults(func=cmd_traces_summary)
    p = tr_sub.add_parser("export", help="Export trace records to a CSV file.")
    p.add_argument("--out", required=True, help="Output CSV file path")
    p.add_argument("--tool", default=None)
    p.add_argument("--status", choices=["ok", "error"], default=None)
    p.add_argument("--slow", type=int, default=None,
                   help="Only calls slower than this many ms")
    p.set_defaults(func=cmd_traces_export)

    # doctor
    p = groups.add_parser("doctor", help="Check the store for unreadable or broken records.")
    p.set_defaults(func=cmd_doctor)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
