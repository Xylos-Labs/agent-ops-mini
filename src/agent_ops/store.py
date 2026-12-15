"""File store: one JSON object per line (JSONL).

Every record has ``kind`` ("cost", "prompt" or "trace"), ``id`` and
``timestamp``; the rest of the fields depend on the kind. No server, no
database, no API key. The file is the ops log.
"""

import errno
import json
import os
import secrets
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return secrets.token_hex(4)


def _read_lines(store_path: Path):
    """Yield (line number, record) for each non-blank line; record is None if unreadable."""
    if not store_path.exists():
        return
    lines = store_path.read_text(encoding="utf-8").splitlines()
    for lineno, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            record = None
        yield lineno, record if isinstance(record, dict) else None


def load_all(store_path: Path) -> list:
    """Return all records in file order. Missing file means no records.

    Lines that are not a JSON object (e.g. a write cut short by a crash) are
    skipped with a warning on stderr, so one bad line cannot break every command.
    """
    records = []
    for lineno, record in _read_lines(store_path):
        if record is None:
            print(f"warning: skipping unreadable line {lineno} in {store_path}",
                  file=sys.stderr)
            continue
        records.append(record)
    return records


# Fields every record needs, and the extra fields each kind needs.
REQUIRED_FIELDS = ("id", "timestamp", "kind")
KIND_FIELDS = {
    "cost": ("model", "cost"),
    "prompt": ("name", "version", "text"),
    "trace": ("tool", "duration_ms"),
}


def _record_problem(record: dict):
    """Return why a parsed record is broken, or None if it looks healthy."""
    missing = [f for f in REQUIRED_FIELDS if f not in record]
    kind = record.get("kind")
    if kind is not None and kind not in KIND_FIELDS:
        return f"unknown kind {kind!r}"
    missing += [f for f in KIND_FIELDS.get(kind, ()) if f not in record]
    if missing:
        return "missing field(s): " + ", ".join(missing)
    try:
        ts = datetime.fromisoformat(str(record["timestamp"]))
    except ValueError:
        return f"invalid timestamp {record['timestamp']!r}"
    if ts.tzinfo is None:  # would break --days filtering
        return f"timestamp has no timezone {record['timestamp']!r}"
    return None


def check_store(store_path: Path) -> dict:
    """Health report: record count and a (line, reason) entry per bad line.

    A missing file is healthy and empty. A path that exists but is not a
    regular file (for example a directory) is reported as one problem
    instead of raising, so doctor never crashes on the store it checks.
    """
    if store_path.exists() and not store_path.is_file():
        return {"exists": True, "records": 0,
                "problems": [{"line": None,
                              "reason": "store path is not a regular file"}]}
    records, problems = 0, []
    for lineno, record in _read_lines(store_path):
        if record is None:
            problems.append({"line": lineno, "reason": "not a JSON object"})
            continue
        records += 1
        reason = _record_problem(record)
        if reason:
            problems.append({"line": lineno, "reason": reason})
    return {"exists": store_path.exists(), "records": records, "problems": problems}


def _ends_mid_line(store_path: Path) -> bool:
    """True if the file exists, is non-empty and does not end with a newline."""
    try:
        with store_path.open("rb") as f:
            f.seek(-1, 2)
            return f.read(1) != b"\n"
    except OSError:  # missing or empty file
        return False


@contextmanager
def write_lock(store_path: Path):
    """Hold an exclusive lock for writing to ``store_path``.

    The lock is taken on a sidecar ``<store>.lock`` file, never on the store
    itself, so readers (``load_all``) are never blocked. Uses ``fcntl.flock``
    on Linux/macOS and ``msvcrt.locking`` on Windows. The lock is advisory:
    it only excludes other writers that also call ``write_lock``.
    """
    lock_path = store_path.with_name(store_path.name + ".lock")
    with lock_path.open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError as exc:  # LK_LOCK gives up after ~10s; keep waiting
                    if exc.errno != errno.EDEADLK:
                        raise
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


def append_record(store_path: Path, kind: str, **fields) -> dict:
    """Append one record of the given kind and return it."""
    record = {"id": _new_id(), "timestamp": _now_iso(), "kind": kind}
    record.update(fields)
    store_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with write_lock(store_path):
        if _ends_mid_line(store_path):
            line = "\n" + line  # don't glue the new record onto a truncated line
        with store_path.open("a", encoding="utf-8") as f:
            f.write(line)
    return record


def recent(records: list, days) -> list:
    """Keep records from the last ``days`` days (None means all)."""
    if days is None:
        return list(records)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    kept = []
    for r in records:
        try:
            ts = datetime.fromisoformat(str(r.get("timestamp", "")))
        except ValueError:
            continue
        if ts >= cutoff:
            kept.append(r)
    return kept
