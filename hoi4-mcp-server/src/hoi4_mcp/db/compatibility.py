"""Offline version checks and an independent audit of the vanilla index."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from ..game_docs import compare_docs, game_version, read_docs, snapshot


def _read_only(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)


def _metadata(conn: sqlite3.Connection, key: str) -> dict[str, Any]:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='index_metadata'").fetchone():
        return {}  # Pre-versioning databases remain usable.
    row = conn.execute("SELECT value FROM index_metadata WHERE key=?", (key,)).fetchone()
    value = json.loads(row[0]) if row else {}
    if not isinstance(value, dict):
        raise ValueError(f"Invalid index metadata for {key}")
    return value


def index_status(game: Path | None, db: Path) -> dict[str, Any]:
    """Fast check for lookups. No script scans or writes on this path."""
    installed = game_version(game)
    info: dict[str, Any] = {"installed": installed, "indexed": {}}
    if not db.is_file():
        return {**info, "status": "missing", "warning": "Run index-vanilla first."}
    try:
        with closing(_read_only(db)) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='vanilla_focuses'").fetchone():
                raise ValueError("Not a vanilla HOI4 index.")
            info.update(_metadata(conn, "build"))
    except (sqlite3.Error, ValueError) as exc:
        return {**info, "status": "unreadable", "warning": str(exc)}
    if info.get("incomplete"):
        return {**info, "status": "incomplete", "warning": "Rebuild the interrupted vanilla index."}
    if not installed or not info["indexed"]:
        return {**info, "status": "unverified",
                "warning": "Cannot compare builds. Configure the game path and rebuild legacy indexes."}
    if installed != info["indexed"]:
        return {**info, "status": "stale",
                "warning": "Installed game differs from index. Run audit_index before reindexing."}
    return {**info, "status": "version_match"}


# This scanner deliberately shares no parser or token stream with the indexer.
# Quoted strings, comments and nested event calls must not count as definitions.
_TOKEN = re.compile(
    r'#[^\n]*|"(?:\\.|[^"\\])*"|\bid\s*=\s*("[^"\n]*"|[\w.\-]+)|(?:(\w+)\s*=\s*)?\{|\}'
)
_CATEGORIES = {
    "focuses": ("common/national_focus", {"focus", "shared_focus", "joint_focus"}),
    "events": ("events", {"country_event", "news_event", "state_event", "unit_event",
                          "operative_leader_event", "unit_leader_event", "decision_event"}),
}


def _scan(folder: Path, types: set[str], allow_tree: bool) -> dict[str, str]:
    if not folder.is_dir():
        raise FileNotFoundError(folder)
    ids = {}
    for path in sorted(folder.rglob("*.txt")):
        try:
            source = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            source = path.read_text(encoding="latin-1")
        stack: list[str | None] = []
        for match in _TOKEN.finditer(source):
            if match[0].startswith(("#", '"')):
                continue
            if match[1]:
                if stack and stack[-1] in types and (
                    len(stack) == 1 or (allow_tree and stack[:-1] == ["focus_tree"])
                ):
                    ids[match[1].strip('"')] = str(path.relative_to(folder))
            elif match[0] == "}":
                if stack:
                    stack.pop()
            else:
                stack.append(match[2])
    return ids


def audit_index(game: Path, db: Path, limit: int = 12) -> dict[str, Any]:
    """Compare unique disk IDs and installed documentation with the last full build."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    report: dict[str, Any] = {"index": index_status(game, db)}
    with closing(_read_only(db)) as conn:
        before = _metadata(conn, "docs")
        current = snapshot(read_docs(game))
        report["documentation"] = {
            "entries": {k: len(v) for k, v in current.items()},
            "baseline": bool(before),
            "changes": compare_docs(before, current, limit),
        }
        for table, (folder, types) in _CATEGORIES.items():
            disk = _scan(game / folder, types, table == "focuses")
            stored = {row[0] for row in conn.execute("SELECT id FROM vanilla_" + table)}
            missing, extra = disk.keys() - stored, stored - disk.keys()
            report[table] = {
                "disk": len(disk), "indexed": len(stored),
                "missing": len(missing), "unexpected": len(extra),
                "examples_missing": {k: disk[k] for k in sorted(missing)[:limit]},
                "examples_unexpected": sorted(extra)[:limit],
            }
    return report
