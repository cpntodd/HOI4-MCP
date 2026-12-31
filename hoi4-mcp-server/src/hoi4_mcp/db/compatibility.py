"""Offline version checks and an independent audit of the vanilla index."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from .vanilla_index import INDEX_FORMAT, SCRIPT_TYPES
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
    if info.get("index_format") != INDEX_FORMAT:
        return {**info, "status": "outdated",
                "warning": "The indexer has changed. Rebuild the vanilla index."}
    return {**info, "status": "version_match"}


# This scanner deliberately shares no parser or token stream with the indexer.
# Quoted strings, comments and nested event calls must not count as definitions.
_TOKEN = re.compile(r'#[^\n]*|"(?:\\.|[^"\\])*"|[^\s#{}="]+|[{}=]')
_FOCUS = {"focus", "shared_focus", "joint_focus"}
_EVENT = {"country_event", "news_event", "state_event", "unit_event",
          "operative_leader_event", "unit_leader_event", "decision_event"}
_FOLDERS = {
    "focuses": "common/national_focus", "events": "events", "ideas": "common/ideas",
    "decisions": "common/decisions", "characters": "common/characters",
    "technologies": "common/technologies", "countries": "history/countries",
    "modifiers": "common/modifier_definitions",
}


def _is_entry(kind: str, stack: list[str], container: str | None) -> bool:
    if kind == "ideas":
        return (len(stack) == 2 and stack[0] == "ideas") or (
            len(stack) == 1 and stack[0] != "ideas"
        )
    if kind == "decisions":
        return len(stack) == 1
    if kind in ("characters", "technologies"):
        return stack == [kind]
    if kind in SCRIPT_TYPES or kind == "modifiers":
        return stack == ([container] if container else [])
    return False


def _scan(folder: Path, kind: str, container: str | None = None) -> dict[str, str]:
    ids: dict[str, str] = {}
    for path in sorted(folder.rglob("*.txt")):
        rel = path.relative_to(folder)
        if kind == "decisions" and "categories" in rel.parts[:-1]:
            continue
        if kind == "countries":
            tag = path.stem.partition("-")[0].strip()
            if len(tag) == 3 and tag.isalnum():
                ids[tag.upper()] = str(rel)
            continue
        try:
            source = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            source = path.read_text(encoding="latin-1")
        stack: list[str] = []
        prev = key = ""
        for match in _TOKEN.finditer(source):
            token = match[0]
            if token.startswith("#"):
                continue
            if token == "{":
                block = key.strip('"') if prev == "=" else ""
                if block and _is_entry(kind, stack, container):
                    ids[block] = str(rel)
                stack.append(block)
            elif token == "}":
                if stack:
                    stack.pop()
            elif key == "id" and prev == "=" and stack:
                if ((kind == "events" and len(stack) == 1 and stack[0] in _EVENT)
                        or (kind == "focuses" and stack[-1] in _FOCUS
                            and (len(stack) == 1 or stack[:-1] == ["focus_tree"]))):
                    ids[token.strip('"')] = str(rel)
            key, prev = prev, token
    return ids


def _modifier_ids(game: Path) -> dict[str, str]:
    """Cross-check the Markdown independently of the server's section cache."""
    path = game / "documentation/modifiers_documentation.md"
    if not path.is_file():
        return {}
    ids = {}
    name = ""
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("## "):
            name = line[3:].split("</span>")[-1].strip()
            if re.fullmatch(r"[\w.-]+", name):
                ids[name] = path.name
        elif "<" in name and "**Modified types**:" in line:
            for value in line.partition("**Modified types**:")[2].split(","):
                value = value.strip()
                if re.fullmatch(r"[\w.-]+", value) and not value.startswith("null"):
                    ids[re.sub(r"<\w+>", value, name)] = path.name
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
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "index_source_errors" in tables:
            rows = conn.execute("SELECT file, errors FROM index_source_errors ORDER BY file LIMIT ?",
                                (limit,))
            report["source_errors"] = {file: json.loads(errors) for file, errors in rows}
        report["unavailable"] = {}
        report["mismatches"] = 0
        for table in (*_FOLDERS, *SCRIPT_TYPES):
            if table in SCRIPT_TYPES:
                folder, container = SCRIPT_TYPES[table]
                folder = "common/" + folder
                db_table = "vanilla_definitions"
            else:
                folder, container = _FOLDERS[table], None
                db_table = "vanilla_" + table
            if db_table not in tables:
                report["unavailable"][table] = "reindex_required"
                continue
            if table == "modifiers":
                disk = _modifier_ids(game)
                if not disk:
                    report["unavailable"][table] = "no_modifier_documentation"
                    continue
                disk.update(_scan(game / folder, table))
            elif not (game / folder).is_dir():
                report["unavailable"][table] = "missing_folder"
                continue
            else:
                disk = _scan(game / folder, table, container)
            if table in SCRIPT_TYPES:
                rows = conn.execute("SELECT id FROM vanilla_definitions WHERE kind=?", (table,))
            else:
                key = {"countries": "tag", "modifiers": "key"}.get(table, "id")
                rows = conn.execute(f"SELECT {key} FROM {db_table}")
            stored = {row[0] for row in rows}
            missing, extra = disk.keys() - stored, stored - disk.keys()
            report["mismatches"] += len(missing) + len(extra)
            report[table] = {
                "disk": len(disk), "indexed": len(stored),
                "missing": len(missing), "unexpected": len(extra),
                "examples_missing": {k: disk[k] for k in sorted(missing)[:limit]},
                "examples_unexpected": sorted(extra)[:limit],
            }
    return report
