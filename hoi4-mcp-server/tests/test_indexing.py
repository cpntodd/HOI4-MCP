"""Regression cases shared by the mod index and the vanilla SQLite index."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hoi4_mcp.clausewitz.parser import parse_file
from hoi4_mcp.db.vanilla_index import VanillaDBBuilder
from hoi4_mcp.tools.indexer import ModIndexer


@pytest.fixture
def vanilla(tmp_path):
    builder = VanillaDBBuilder(tmp_path, tmp_path / "vanilla.db")
    try:
        yield builder
    finally:
        builder.close()


def write_script(root: Path, directory: str, text: str, encoding: str = "utf-8") -> Path:
    path = root / directory / "example.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


def test_bom_before_comment_preserves_first_block(tmp_path, vanilla):
    write_script(tmp_path, "common/national_focus", """\
# Header
focus_tree = {
    id = demo
    focus = { id = DEMO_start completion_reward = { } }
}
""", encoding="utf-8-sig")
    assert vanilla.index_focuses() == 1
    assert set(ModIndexer(tmp_path).build_index().focuses) == {"DEMO_start"}


def test_bare_operator_does_not_consume_the_next_assignment(tmp_path):
    file = write_script(tmp_path, "common/national_focus", """\
focus_tree = {
    id = demo
    focus = {
        id = DEMO_first
        completion_reward = {
            operators = { members limit = { allowed = yes } }
        }
    }
    focus = { id = DEMO_next completion_reward = { } }
}
""")
    parsed = parse_file(file)
    assert not parsed.errors
    first, second = parsed.data["focus_tree"]["focus"]
    assert first["completion_reward"]["operators"]["limit"] == {"allowed": "yes"}
    assert second["id"] == "DEMO_next"


def test_repeated_trees_and_standalone_definitions(tmp_path, vanilla):
    write_script(tmp_path, "common/national_focus", """\
focus_tree = {
    id = alpha
    shared_focus = DEMO_common
    focus = { id = DEMO_first completion_reward = { } }
    focus = {
        id = DEMO_next
        prerequisite = { focus = DEMO_first }
        mutually_exclusive = { focus = DEMO_other }
        completion_reward = { }
    }
}
focus_tree = { id = beta focus = { id = DEMO_other completion_reward = { } } }
shared_focus = { id = DEMO_common completion_reward = { } }
shared_focus = { id = DEMO_shared completion_reward = { } }
joint_focus = { id = DEMO_joint completion_reward = { } }
""")
    assert vanilla.index_focuses() == 6
    actual = dict(vanilla.conn.execute("SELECT id, tree_id FROM vanilla_focuses"))
    assert actual == {
        "DEMO_first": "alpha", "DEMO_next": "alpha", "DEMO_other": "beta",
        "DEMO_common": "shared_focus", "DEMO_shared": "shared_focus", "DEMO_joint": "joint_focus",
    }
    mod = ModIndexer(tmp_path).build_index()
    assert not mod.errors
    assert set(mod.focus_trees) == {"alpha", "beta"}
    assert {k: v["tree"] for k, v in mod.focuses.items()} == actual
    assert mod.focuses["DEMO_next"]["prerequisite"] == {"focus": "DEMO_first"}
    assert mod.focuses["DEMO_next"]["mutually_exclusive"] == {"focus": "DEMO_other"}


def test_events_use_their_own_namespace_once(tmp_path, vanilla):
    write_script(tmp_path, "events", """\
add_namespace = alpha
add_namespace = beta
country_event = { id = alpha.1 is_triggered_only = yes }
country_event = { id = beta.1 is_triggered_only = yes }
unit_leader_event = { id = alpha.2 is_triggered_only = yes }
operative_leader_event = { id = beta.2 is_triggered_only = yes }
""")
    assert vanilla.index_events() == 4
    rows = vanilla.conn.execute("SELECT id, namespace, type FROM vanilla_events")
    events = {eid: (ns, kind) for eid, ns, kind in rows}
    assert events == {
        "alpha.1": ("alpha", "country_event"),
        "beta.1": ("beta", "country_event"),
        "alpha.2": ("alpha", "unit_leader_event"),
        "beta.2": ("beta", "operative_leader_event"),
    }
    mod = ModIndexer(tmp_path).build_index()
    assert {key: v["type"] for key, v in mod.events.items()} == {
        key: kind for key, (_, kind) in events.items()
    }


def test_event_without_local_namespace_declaration(tmp_path, vanilla):
    write_script(tmp_path, "events", "news_event = { id = elsewhere.3 is_triggered_only = yes }")
    assert vanilla.index_events() == 1
    row = vanilla.conn.execute("SELECT id, namespace FROM vanilla_events").fetchone()
    assert tuple(row) == ("elsewhere.3", "elsewhere")


@pytest.mark.parametrize("wrapped", [True, False])
def test_ideas_are_indexed_by_id_and_category(tmp_path, vanilla, wrapped):
    script = """
country = { DEMO_one = { picture = test modifier = { stability_factor = 0.1 } } }
country = { DEMO_two = { picture = other } }
hidden_ideas = { DEMO_hidden = { } }
"""
    if wrapped:
        script = "ideas = {\n" + script + "}\nideas = { country = { DEMO_more = { } } }"
    write_script(tmp_path, "common/ideas", script)
    expected = {"DEMO_one": "country", "DEMO_two": "country", "DEMO_hidden": "hidden_ideas"}
    if wrapped:
        expected["DEMO_more"] = "country"
    assert vanilla.index_ideas() == len(expected)
    assert dict(vanilla.conn.execute("SELECT id, category FROM vanilla_ideas")) == expected
    row = vanilla.conn.execute("SELECT modifier FROM vanilla_ideas WHERE id='DEMO_one'").fetchone()
    assert json.loads(row[0]) == {"stability_factor": 0.1}
    mod = ModIndexer(tmp_path).build_index()
    assert {key: entry["category"] for key, entry in mod.ideas.items()} == expected
    assert mod.ideas["DEMO_one"]["picture"] == "test"
