"""Read the installed game's Markdown reference without running the game."""

from __future__ import annotations

from collections.abc import Iterator
from difflib import get_close_matches
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from typing import Any

SOURCES = {
    kind: f"documentation/{kind}_documentation.md"
    for kind in ("effects", "triggers", "modifiers", "dynamic_variables",
                 "console_commands", "loc_formatter", "loc_objects")
}
SOURCES.update({
    "ai_strategy": "common/ai_strategy/_documentation.md",
    "script_collection_operator": "documentation/script_collection_operator.md",
})
Section = dict[str, Any]
Sections = dict[tuple[str, str], Section]
Snapshot = dict[str, dict[str, str]]


def game_version(game: Path | None) -> dict[str, str]:
    """Compare both the numeric version and the build string when available."""
    if game is None:
        return {}
    try:
        data = json.loads((game / "launcher-settings.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in ("rawVersion", "version")
            if isinstance(data.get(k), str) and data[k].strip()}


def read_docs(game: Path) -> Sections:
    """Invalidate the cache when Steam changes, adds or removes a source file."""
    files = []
    for kind, rel in SOURCES.items():
        path = game / rel
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        files.append((kind, path, stat.st_mtime_ns, stat.st_size))
    return _parse_docs(tuple(files))


@lru_cache(maxsize=2)
def _parse_docs(files: tuple[tuple[str, Path, int, int], ...]) -> Sections:
    sections: Sections = {}
    for kind, path, _, _ in files:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        # Keep subheadings such as "### Example" in the body of their entry.
        nested = kind in ("dynamic_variables", "ai_strategy")
        headings = [(i, line.partition(" ")[2].strip()) for i, line in enumerate(lines)
                    if line.startswith("## ") or (nested and line.startswith("### "))]
        for pos, (i, title) in enumerate(headings):
            if kind == "ai_strategy" and not title.startswith("`"):
                continue
            name = re.sub(r"</?span\b[^>]*>", "", title).strip().strip("`")
            if kind == "script_collection_operator":
                name = name.partition(" = ")[0]
            if not re.fullmatch(r"[\w.<>-]+", name):
                continue
            end = headings[pos + 1][0] if pos + 1 < len(headings) else len(lines)
            body = "\n".join(lines[i + 1:end]).strip()
            entry = {
                "name": name, "kind": kind, "file": str(path), "line": i + 1,
                "documentation": body,
            }
            key = kind, name.casefold()
            # Identical headings can describe different sets of parameter values.
            if key in sections:
                sections[key].setdefault("variants", []).append(entry)
            else:
                sections[key] = entry
    return sections


def _variants(entry: Section) -> Iterator[Section]:
    if "variants" not in entry:
        yield entry
        return
    yield {k: v for k, v in entry.items() if k != "variants"}
    yield from entry["variants"]


def modifiers(sections: Sections) -> Iterator[tuple[str, Section]]:
    """Expand the game's parameterized keys only for its listed Modified types."""
    for (kind, _), group in sections.items():
        if kind == "modifiers":
            yield from _expand_modifiers(group)


def _expand_modifiers(group: Section) -> Iterator[tuple[str, Section]]:
    for entry in _variants(group):
        template = entry["name"]
        if "<" not in template:
            yield template, entry
            continue
        body, _, values = entry["documentation"].partition("**Modified types**:")
        for value in values.split(","):
            value = value.strip()
            if not re.fullmatch(r"[\w.-]+", value) or value.startswith("null"):
                continue
            key = re.sub(r"<\w+>", value, template)
            yield key, {**entry, "name": key, "template": template,
                        "documentation": body.rstrip(" \n*") + f"\n* From {template} ({value})"}


def lookup_script_doc(game: Path, name: str, kind: str = "") -> dict[str, Any]:
    sections = read_docs(game)
    if not sections:
        raise FileNotFoundError(f"No supported Markdown references under {game}")
    name, kind = name.strip().casefold(), kind.strip().casefold()
    if not name or (kind and kind not in SOURCES):
        raise ValueError("Supply a name and optionally one of: " + ", ".join(SOURCES))
    keys = [k for k in sections if not kind or k[0] == kind]
    matches = [v for k in keys if k[1] == name for v in _variants(sections[k])]
    if kind in ("", "modifiers") and ("modifiers", name) not in sections:
        matches.extend(entry for key, entry in modifiers(sections)
                       if key.casefold() == name and "template" in entry)
    suggestions: list[str] = []
    if not matches:
        names = sorted({k[1] for k in keys})
        suggestions = [n for n in names if name in n][:15] or get_close_matches(name, names, n=6)
    return {"game": game_version(game), "entries": matches, "suggestions": suggestions,
            "available_kinds": sorted({k[0] for k in sections})}


def snapshot(sections: Sections) -> Snapshot:
    """Store hashes of section bodies. Ignore line numbers and formatting changes."""
    result: Snapshot = {}
    for (kind, name), entry in sections.items():
        body = "\n".join(" ".join(v["documentation"].split()) for v in _variants(entry))
        result.setdefault(kind, {})[name] = hashlib.sha256(body.encode()).hexdigest()
    return result


def compare_docs(before: Snapshot, after: Snapshot, limit: int = 12) -> dict[str, Any]:
    """A missing document cannot establish that all of its entries were removed."""
    changes: dict[str, Any] = {}
    for kind in sorted(before.keys() | after.keys()):
        if kind not in before or kind not in after:
            changes[kind] = {"status": "no_baseline" if kind in after else "unavailable"}
            continue
        old, new = before[kind], after[kind]
        changed = {k for k in old.keys() & new.keys() if old[k] != new[k]}
        for key, items in (("added", new.keys() - old.keys()),
                           ("removed", old.keys() - new.keys()), ("changed", changed)):
            if items:
                changes.setdefault(kind, {})[key] = {"count": len(items), "names": sorted(items)[:limit]}
    return changes
