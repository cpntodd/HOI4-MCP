"""Read the same Clausewitz definitions for the mod index and vanilla database."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

Block = dict[str, Any]
EVENT_TYPES = {
    "country_event", "news_event", "state_event", "unit_event", "decision_event",
    "unit_leader_event", "operative_leader_event",
}


def blocks(value: Any) -> Iterator[Block]:
    """Repeated keys become lists. Ignore scalar references to blocks defined elsewhere."""
    if isinstance(value, dict):
        yield value
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                yield item


def events(data: Block) -> Iterator[tuple[str, Block]]:
    """Visit event definitions once, independent of the file's namespace declarations."""
    for kind, value in data.items():
        if kind in EVENT_TYPES:
            for event in blocks(value):
                if "id" in event:
                    yield kind, event


def focuses(data: Block, default_tree: str) -> Iterator[tuple[str, Block]]:
    """Use the block kind as the grouping key for standalone shared and joint focuses."""
    for tree in blocks(data.get("focus_tree")):
        for focus in blocks(tree.get("focus")):
            if focus.get("id"):
                yield str(tree.get("id", default_tree)), focus
    for kind in ("shared_focus", "joint_focus"):
        for focus in blocks(data.get(kind)):
            if focus.get("id"):
                yield kind, focus


def ideas(data: Block) -> Iterator[tuple[str, str, Block]]:
    """Read ideas = { category = { id = { ... } } } and bare categories."""
    for wrapper in blocks(data.get("ideas", data)):
        for category, value in wrapper.items():
            for group in blocks(value):
                for key, entry in group.items():
                    for idea in blocks(entry):
                        yield category, key, idea
