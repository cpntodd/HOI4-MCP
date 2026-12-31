"""ID Manager — finds the next available numeric ID for events, focuses, decisions, etc.

Solves the "Duplicate ID silently overwrites" problem by scanning existing files
and returning the next safe number.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import re

from ..clausewitz import definitions
from ..clausewitz.parser import parse_file

_SOURCES = {
    "event": ("events", "Events"),
    "focus": ("common/national_focus", "Focuses"),
    "decision": ("common/decisions", "Decisions"),
    "idea": ("common/ideas", "Ideas"),
    "character": ("common/characters", "Characters"),
    "technology": ("common/technologies", "Technologies"),
}


class IDManager:
    """Manages ID sequences across a mod's files to prevent collisions."""

    def __init__(self, mod_path: str | Path):
        self.mod_path = Path(mod_path)
        if not self.mod_path.exists():
            raise FileNotFoundError(f"Mod path does not exist: {mod_path}")

    def _definitions(self, kind: str) -> Iterator[tuple[str, Path]]:
        """Read declarations, excluding comments, event calls and unrelated IDs."""
        folder = self.mod_path / _SOURCES[kind][0]
        for path in sorted(folder.rglob("*.txt")):
            if kind == "decision" and "categories" in path.relative_to(folder).parts[:-1]:
                continue
            data = parse_file(path, recover_eof=True).data
            if kind == "event":
                for _, entry in definitions.events(data):
                    yield str(entry["id"]), path
            elif kind == "focus":
                for _, entry in definitions.focuses(data, path.stem):
                    yield str(entry["id"]), path
            elif kind in ("decision", "idea"):
                visit = definitions.decisions if kind == "decision" else definitions.ideas
                for _, key, _ in visit(data):
                    yield key, path
            else:
                group = "characters" if kind == "character" else "technologies"
                for key, _ in definitions.members(data.get(group)):
                    yield key, path

    def _next(self, kind: str, pattern: str) -> int:
        suffix = re.compile(pattern)
        return 1 + max((int(match[1]) for key, _ in self._definitions(kind)
                        if (match := suffix.fullmatch(key))), default=0)

    def get_next_event_id(self, namespace: str) -> int:
        return self._next("event", re.escape(namespace) + r"\.(\d+)")

    def get_next_focus_id(self, prefix: str = "") -> int:
        pattern = re.escape(prefix) + r"_(\d+)" if prefix else r"(?:.*_)?(\d+)"
        return self._next("focus", pattern)

    def get_next_decision_id(self) -> int:
        return self._next("decision", r"(?:.*_)?(\d+)")

    def get_next_character_id(self) -> int:
        return self._next("character", r"(?:.*_character_)?(\d+)")

    def check_id_exists(self, id_value: str, id_type: str = "any") -> dict:
        """Return definition locations for an exact ID, independent of the mod cache."""
        locations = []
        for kind, (_, label) in _SOURCES.items():
            if id_type in ("any", kind):
                matches = {p for key, p in self._definitions(kind) if key == id_value}
                locations.extend({"file": str(p.relative_to(self.mod_path)), "type": label}
                                 for p in sorted(matches))
        return {"exists": bool(locations), "id": id_value, "locations": locations}
