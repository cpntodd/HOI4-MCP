"""Regression tests for definition loss and cross-checks in small synthetic installs."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from hoi4_mcp.db.compatibility import audit_index, index_status
from hoi4_mcp.db.vanilla_index import SCRIPT_TYPES, VanillaDBBuilder, VanillaLookup
from hoi4_mcp.game_docs import lookup_script_doc, read_docs, snapshot
from hoi4_mcp.tools.id_manager import IDManager
from hoi4_mcp.tools.indexer import ModIndexer


def write(root: Path, file: str, text: str) -> None:
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8-sig")


def build(game: Path) -> Path:
    db = game / "test.db"
    with closing(VanillaDBBuilder(game, db)) as builder:
        builder.build_all()
    return db


def test_reopened_decision_category_and_scripted_cost(tmp_path: Path) -> None:
    write(tmp_path, "common/decisions/a.txt", """
        group = { first = { cost = 20 } }
        group = { second = { cost = { base = 3 } } }
    """)
    write(tmp_path, "common/decisions/categories/config.txt", "group = { visible = {} }")
    assert set(ModIndexer(tmp_path).build_index().decisions) == {"first", "second"}
    db = build(tmp_path)
    with closing(VanillaLookup(db)) as lookup:
        assert lookup.lookup_decision("first")["cost"] == 20
        assert json.loads(lookup.lookup_decision("second")["cost"]) == {"base": 3}
    report = audit_index(tmp_path, db)
    assert report["decisions"]["disk"] == 2 and report["mismatches"] == 0


def test_unclosed_idea_wrapper_preserves_data_and_warning(tmp_path: Path) -> None:
    file = "common/ideas/test.txt"
    source = "ideas = { country = { first = {} second = { picture = test } }"
    write(tmp_path, file, source)
    mod = ModIndexer(tmp_path).build_index()
    assert set(mod.ideas) == {"first", "second"} and mod.errors
    db = build(tmp_path)
    with closing(VanillaLookup(db)) as lookup:
        assert lookup.lookup_idea("second")["source_errors"]
    audit = audit_index(tmp_path, db)
    assert audit["ideas"]["disk"] == 2 and not audit["mismatches"]
    assert str(Path(file)) in audit["source_errors"]
    write(tmp_path, file, source + " }")
    assert audit_index(tmp_path, build(tmp_path))["source_errors"] == {}


@pytest.mark.parametrize("name", ["XYZ -Demo", "XYZ- Demo", "XYZ  - Demo", "XYZ"])
def test_country_history_spacing(tmp_path: Path, name: str) -> None:
    write(tmp_path, f"history/countries/{name}.txt", "capital = 42")
    write(tmp_path, "history/countries/not_a_tag.txt", "capital = 11")
    db = build(tmp_path)
    with closing(VanillaLookup(db)) as lookup:
        assert lookup.lookup_country("xyz")["capital"] == 42
        assert lookup.search_countries("XY")[0]["tag"] == "XYZ"
    assert audit_index(tmp_path, db)["countries"]["indexed"] == 1


def test_duplicate_documentation_titles(tmp_path: Path) -> None:
    path = "documentation/modifiers_documentation.md"
    body = """## <span id="demo"></span>gain_<Demo>
* First group
* **Modified types**: red, blue
## gain_<Demo>
* Second group
* **Modified types**: green"""
    write(tmp_path, path, body)
    before = snapshot(read_docs(tmp_path))
    db = build(tmp_path)
    assert len(lookup_script_doc(tmp_path, "gain_<Demo>")["entries"]) == 2
    for suffix, group in (("red", "First"), ("green", "Second")):
        entry, = lookup_script_doc(tmp_path, "gain_" + suffix)["entries"]
        assert group in entry["documentation"]
    assert audit_index(tmp_path, db)["modifiers"]["indexed"] == 3
    write(tmp_path, path, body.replace("red", "purple"))
    assert snapshot(read_docs(tmp_path)) != before
    audit = audit_index(tmp_path, db)
    assert audit["mismatches"] == 2
    assert audit["modifiers"]["examples_unexpected"] == ["gain_red"]
    assert "gain_purple" in audit["modifiers"]["examples_missing"]


def test_repeated_wrappers_and_roles(tmp_path: Path) -> None:
    write(tmp_path, "common/characters/a.txt", """
        characters = { one = { navy_leader = {} } }
        characters = { two = { scientist = {} field_marshal = {} } }
    """)
    write(tmp_path, "common/technologies/a.txt", """
        technologies = { early = { path = { leads_to_tech = late } } }
        technologies = { late = { research_cost = 1.5 } }
    """)
    write(tmp_path, "common/on_actions/a.txt", "on_actions = { day = {} } on_actions = { night = {} }")
    write(tmp_path, "common/scripted_localisation/a.txt",
          "defined_text = { name = hello } defined_text = { name = world }")
    mod = ModIndexer(tmp_path).build_index()
    assert set(mod.characters) == {"one", "two"}
    assert set(mod.technologies) == {"early", "late"}
    assert set(mod.on_actions) == {"day", "night"}
    assert set(mod.scripted_localisation) == {"hello", "world"}
    with closing(VanillaLookup(build(tmp_path))) as lookup:
        assert json.loads(lookup.lookup_character("one")["roles"]) == ["navy_leader"]
        assert set(mod.characters["two"]["roles"]) == {"field_marshal", "scientist"}
        assert lookup.lookup_technology("late")["research_cost"] == 1.5
        assert lookup.lookup_technology("late")["linked_from"] == ["early"]
        assert lookup.lookup_technology("early")["leads_to"] == ["late"]
        assert lookup.search_technologies("lat")[0]["id"] == "late"
        assert not lookup.search_technologies("l_te")
        assert audit_index(tmp_path, lookup.db_path)["mismatches"] == 0


def test_id_tools_only_count_declarations(tmp_path: Path) -> None:
    write(tmp_path, "events/a.txt", """
        # country_event = { id = demo.99 }
        country_event = { id = "demo.10" option = { news_event = { id = demo.50 } } }
    """)
    write(tmp_path, "common/national_focus/a.txt", """
        focus_tree = { id = DEMO_400 focus = { id = DEMO_2 } }
        shared_focus = { id = DEMO_5 }
    """)
    write(tmp_path, "common/decisions/a.txt", "c = { test_7 = {} } # test_10 = {}")
    write(tmp_path, "common/characters/a.txt", "characters = { test_character_5 = {} }")
    write(tmp_path, "common/technologies/a.txt", "technologies = { demo_tech = {} }")
    manager = IDManager(tmp_path)
    assert manager.get_next_event_id("demo") == 11
    assert manager.get_next_focus_id("DEMO") == 6
    assert manager.get_next_decision_id() == 8
    assert manager.get_next_character_id() == 6
    assert manager.check_id_exists("demo.10")["exists"]
    assert not manager.check_id_exists("demo.1", "event")["exists"]
    assert not manager.check_id_exists("demo.50")["exists"]
    assert manager.check_id_exists("demo_tech", "technology")["exists"]


def test_literal_search_includes_source_warning(tmp_path: Path) -> None:
    write(tmp_path, "common/ideas/test.txt", "ideas = { country = { a_b = {} axb = {} }")
    with closing(VanillaLookup(build(tmp_path))) as lookup:
        match, = lookup.search_ideas("A_B")
        assert match["id"] == "a_b" and match["source_errors"]
        assert lookup.search_ideas("%") == []


def test_all_categories_and_indexer_revision(tmp_path: Path) -> None:
    write(tmp_path, "launcher-settings.json", '{"rawVersion":"1.20"}')
    for kind, (folder, container) in SCRIPT_TYPES.items():
        block = f"{kind}_a = {{ foo = yes }}"
        if container:
            block = f"{container} = {{ {block} }}"
        write(tmp_path, f"common/{folder}/one.txt", block)
    db = build(tmp_path)
    audit = audit_index(tmp_path, db)
    assert not audit["mismatches"]
    for kind in SCRIPT_TYPES:
        assert audit[kind]["disk"] == audit[kind]["indexed"] == 1
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("DELETE FROM vanilla_definitions WHERE kind = 'building'")
        conn.execute("UPDATE index_metadata SET value=? WHERE key='build'",
                     (json.dumps({"indexed": {"rawVersion": "1.20"}}),))
        conn.commit()
    assert index_status(tmp_path, db)["status"] == "outdated"
    audit = audit_index(tmp_path, db)
    assert audit["mismatches"] == 1 and audit["building"]["missing"] == 1
    assert "no_modifier_documentation" in audit["unavailable"].values()
