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


def members(value: Any) -> Iterator[tuple[str, Block]]:
    """Yield named child blocks, even when a container or key occurs repeatedly."""
    for group in blocks(value):
        for key, entries in group.items():
            if key != "__anonymous__":
                for entry in blocks(entries):
                    yield key, entry


def decisions(data: Block) -> Iterator[tuple[str, str, Block]]:
    """Decision files may reopen the same category several times."""
    for category, group in members(data):
        for key, entry in members(group):
            yield category, key, entry


def roles(character: Block) -> list[str]:
    kinds = ("country_leader", "advisor", "corps_commander", "field_marshal",
             "navy_leader", "scientist", "operative")
    return [kind for kind in kinds if kind in character]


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
        for kind in ("focus", "shared_focus", "joint_focus"):
            for focus in blocks(tree.get(kind)):
                if focus.get("id"):
                    yield str(tree.get("id", default_tree)), focus
    for kind in ("focus", "shared_focus", "joint_focus"):
        for focus in blocks(data.get(kind)):
            if focus.get("id"):
                yield kind, focus


def ideas(data: Block) -> Iterator[tuple[str, str, Block]]:
    """Read ideas = { category = { id = { ... } } } and bare categories."""
    for wrapper in blocks(data.get("ideas", data)):
        for category, group in members(wrapper):
            for key, idea in members(group):
                yield category, key, idea
