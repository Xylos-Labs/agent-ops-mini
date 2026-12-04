"""File store: one JSON object per line (JSONL).

Every record has ``kind`` ("cost", "prompt" or "trace"), ``id`` and
``timestamp``; the rest of the fields depend on the kind. No server, no
database, no API key. The file is the ops log.
"""

import json
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return secrets.token_hex(4)


def load_all(store_path: Path) -> list:
    """Return all records in file order. Missing file means no records.

    Lines that are not a JSON object (e.g. a write cut short by a crash) are
    skipped with a warning on stderr, so one bad line cannot break every command.
    """
    if not store_path.exists():
        return []
    records = []
    lines = store_path.read_text(encoding="utf-8").splitlines()
    for lineno, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            record = None
        if not isinstance(record, dict):
            print(f"warning: skipping unreadable line {lineno} in {store_path}",
                  file=sys.stderr)
            continue
        records.append(record)
    return records


def _ends_mid_line(store_path: Path) -> bool:
    """True if the file exists, is non-empty and does not end with a newline."""
    try:
        with store_path.open("rb") as f:
            f.seek(-1, 2)
            return f.read(1) != b"\n"
    except OSError:  # missing or empty file
        return False


def append_record(store_path: Path, kind: str, **fields) -> dict:
    """Append one record of the given kind and return it."""
    record = {"id": _new_id(), "timestamp": _now_iso(), "kind": kind}
    record.update(fields)
    store_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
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
