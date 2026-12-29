"""Prompt versioning: pure functions over prompt records.

A prompt record is ``{"kind": "prompt", "name": ..., "version": N,
"text": ..., "tag": ...}``. Versions auto-increment per name; a rollback
is just a new version whose text copies an old one.
"""

import difflib
import re
from itertools import groupby


def next_version(records, name: str) -> int:
    """The version number the next save for ``name`` gets."""
    versions = [int(r.get("version", 0)) for r in records
                if r.get("kind") == "prompt" and r.get("name") == name]
    return (max(versions) + 1) if versions else 1


def get_version(records, name: str, version: int):
    """Return the record for ``name`` at ``version``, or None."""
    for r in records:
        if (r.get("kind") == "prompt" and r.get("name") == name
                and int(r.get("version", 0)) == version):
            return r
    return None


def latest(records, name: str):
    """Return the newest record for ``name``, or None."""
    matches = [r for r in records
               if r.get("kind") == "prompt" and r.get("name") == name]
    if not matches:
        return None
    return max(matches, key=lambda r: int(r.get("version", 0)))


def list_names(records, name=None, session=None) -> list:
    """One row per prompt name: latest version and last-updated time."""
    rows = {}
    latest_sessions = {}
    for r in records:
        if r.get("kind") != "prompt":
            continue
        if name and r.get("name") != name:
            continue
        key = r.get("name")
        version = int(r.get("version", 0))
        if key not in rows or version > rows[key]["latest_version"]:
            rows[key] = {
                "name": key,
                "latest_version": version,
                "updated": r.get("timestamp", ""),
                "tag": r.get("tag"),
            }
            latest_sessions[key] = r.get("session", "default")
    return [
        rows[k]
        for k in sorted(rows)
        if session is None or latest_sessions[k] == session
    ]


def export_versions(records, *, all_versions=False, session=None, tag=None) -> list:
    """Filter the latest version per name, or each version when exporting history."""
    versions = sorted(
        (r for r in records if r.get("kind") == "prompt"),
        key=lambda r: (r["name"], -int(r["version"])),
    )
    if not all_versions:
        versions = [next(group) for _, group in groupby(versions, key=lambda r: r["name"])]
    return [r for r in versions
            if (session is None or r.get("session", "default") == session)
            and (tag is None or r.get("tag") == tag)]


def to_markdown(versions) -> str:
    """Keep each prompt verbatim, including any code fences in its text."""
    sections = []
    for record in versions:
        name = " ".join(record["name"].splitlines())
        text = record["text"]
        longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
        fence = "`" * max(3, longest + 1)
        if not text.endswith("\n"):
            text += "\n"
        sections.append(f"## {name} v{record['version']}\n\n{fence}\n{text}{fence}\n")
    return "\n".join(sections)


def diff_text(old_text: str, new_text: str, name: str, old_version: int,
              new_version: int) -> str:
    """Unified diff between two versions' text (empty string if identical)."""
    lines = difflib.unified_diff(
        [line + "\n" for line in old_text.splitlines()],
        [line + "\n" for line in new_text.splitlines()],
        fromfile=f"{name} v{old_version}",
        tofile=f"{name} v{new_version}",
    )
    return "".join(lines)
