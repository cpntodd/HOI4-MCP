"""Synthetic game trees only. No HOI4 install or network required."""
from __future__ import annotations

import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from hoi4_mcp.clausewitz.parser import parse_file
from hoi4_mcp.db.compatibility import audit_index, index_status
from hoi4_mcp.db.vanilla_index import VanillaDBBuilder, VanillaLookup, VANILLA_MODIFIERS
from hoi4_mcp.game_docs import lookup_script_doc, read_docs
from hoi4_mcp.server import create_hoi4_server, ServerConfig
from hoi4_mcp.tools.indexer import ModIndexer


def write(game: Path, rel: str, text: str) -> Path:
    path = game / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8-sig")
    return path


@pytest.fixture
def game(tmp_path: Path) -> Path:
    write(tmp_path, "launcher-settings.json", '{"rawVersion":"1.20", "version":"Build A"}')
    write(tmp_path, "common/national_focus/test.txt", """
        focus_tree = { id = tree focus = { id = alpha prerequisite = { focus = bad } } }
        shared_focus = { id = "beta" }
        # joint_focus = { id = hidden }
    """)
    write(tmp_path, "events/test.txt", """
        country_event = { id = test.1 title = "} #" option = { country_event = { id = test.2 } } }
        unit_leader_event = { id = test.3 }
    """)
    write(tmp_path, "documentation/effects_documentation.md",
          "## Table of Content\n## demo\n* Supported Scopes: COUNTRY\n### Example\nabc\n## old\nA")
    write(tmp_path, "documentation/modifiers_documentation.md",
          '## bonus_factor\n* Percent\n## <span id="a"></span>gain_<Resource>\n'
          '* Amount\n* **Modified types**: fuel, ore')
    return tmp_path


def build(game: Path) -> Path:
    db = game / "test.db"
    with closing(VanillaDBBuilder(game, db)) as builder:
        builder.build_all()
    return db


def test_document_sections_and_templates(game: Path) -> None:
    entry, = lookup_script_doc(game, "DEMO", "effects")["entries"]
    assert entry["line"] == 2 and "abc" in entry["documentation"]
    assert "## old" not in entry["documentation"]
    assert "demo" in lookup_script_doc(game, "dem")["suggestions"]
    assert lookup_script_doc(game, "gain_ore")["entries"][0]["template"] == "gain_<Resource>"
    assert not lookup_script_doc(game, "gain_other")["entries"]
    assert ("effects", "example") not in read_docs(game)
    write(game, "common/ai_strategy/_documentation.md", "### `strategy_demo`\nExample")
    assert lookup_script_doc(game, "strategy_demo", "ai_strategy")["entries"]


def test_modifiers_follow_game_and_legacy_fallback(game: Path) -> None:
    write(game, "common/modifier_definitions/extra.txt", "script_bonus = { precision = 1 }")
    with closing(VanillaLookup(build(game))) as db:
        assert db.lookup_modifier("bonus_factor")
        assert db.lookup_modifier("gain_fuel")
        assert db.lookup_modifier("script_bonus")
        assert not db.lookup_modifier("gain_<Resource>")
        assert not db.lookup_modifier(next(iter(VANILLA_MODIFIERS)))
    (game / "documentation/modifiers_documentation.md").unlink()
    with closing(VanillaLookup(build(game))) as db:
        assert db.lookup_modifier(next(iter(VANILLA_MODIFIERS)))
        assert index_status(game, db.db_path)["modifier_source"] == "builtin_fallback"


def test_patch_changes_and_independent_audit(game: Path) -> None:
    db = build(game)
    report = audit_index(game, db)
    assert report["index"]["status"] == "version_match"
    assert not report["documentation"]["changes"]
    for table in ("focuses", "events"):
        assert report[table]["disk"] == report[table]["indexed"] == 2
        assert not report[table]["missing"] and not report[table]["unexpected"]
    write(game, "launcher-settings.json", '{"rawVersion":"1.20", "version":"Build B"}')
    write(game, "documentation/effects_documentation.md",
          "## demo\n* Supported Scopes: STATE\n## added\nNew")
    (game / "documentation/modifiers_documentation.md").unlink()
    write(game, "events/test.txt", "news_event = { id = test.4 }")
    report = audit_index(game, db, limit=1)
    assert report["index"]["status"] == "stale"
    diff = report["documentation"]["changes"]
    assert diff["effects"]["changed"]["names"] == ["demo"]
    assert diff["effects"]["added"]["names"] == ["added"]
    assert diff["effects"]["removed"]["names"] == ["old"]
    assert diff["modifiers"] == {"status": "unavailable"}
    assert report["events"]["missing"] == 1 and report["events"]["unexpected"] == 2
    assert len(report["events"]["examples_unexpected"]) == 1
    assert index_status(game, build(game))["status"] == "version_match"


def test_missing_legacy_and_interrupted_index(game: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = game / "old.db"
    assert index_status(game, db)["status"] == "missing" and not db.exists()
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE vanilla_focuses (id TEXT)")
    assert index_status(game, db)["status"] == "unverified"
    with closing(VanillaDBBuilder(game, game / "partial.db")) as builder:
        def interrupt() -> int:
            raise RuntimeError("interrupted")
        monkeypatch.setattr(builder, "index_events", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            builder.build_all()
        assert index_status(game, builder.db_path)["status"] == "incomplete"


def test_namespaces_anonymous_blocks_and_source_errors(game: Path) -> None:
    write(game, "common/doctrines/grand_doctrines/a.txt",
          "demo = { milestones = { { a = 1 } { b = 2 } } after = yes }")
    path = write(game, "common/doctrines/subdoctrines/sea/b.txt",
                 "first = { track = demo } broken = { track = demo")
    assert parse_file(path).errors
    write(game, "common/buildings/a.txt", "buildings = { demo = { cost = 42 } } spawn_points = {}")
    write(game, "common/decisions/categories/a.txt", "demo = { visible = { always = yes } }")
    write(game, "common/decisions/a.txt", "demo = { action = { cost = 1 } }")
    with closing(VanillaLookup(build(game))) as db:
        doctrine = db.lookup_definition("grand_doctrine", "demo")["raw"]
        assert doctrine["milestones"]["__anonymous__"] == [{"a": 1}, {"b": 2}]
        assert doctrine["after"] == "yes"
        assert db.lookup_definition("building", "demo")["raw"]["cost"] == 42
        assert not db.lookup_definition("building", "spawn_points")
        assert db.lookup_definition("subdoctrine", "first")["source_errors"]
        assert db.search_definitions("subdoctrine", "bro")[0]["source_errors"]
        assert not db.lookup_decision("visible") and db.lookup_decision("action")
    assert set(ModIndexer(game).build_index().decisions) == {"action"}


def test_server_exposes_stale_status_and_live_docs(game: Path) -> None:
    write(game, "common/factions/templates/a.txt", "demo = { icon = ICON }")
    db = build(game)
    server = create_hoi4_server(ServerConfig(vanilla_path=str(game), vanilla_db_path=str(db)))
    write(game, "launcher-settings.json", '{"rawVersion":"1.21"}')

    async def call(tool_name: str, **kwargs: str) -> dict:
        tool = server._tool_manager.get_tool(tool_name)
        response = await tool.fn(**kwargs)
        return json.loads(response[0].text)

    assert asyncio.run(call("get_server_info"))["index"]["status"] == "stale"
    for query in ({"query": "alpha"}, {"query": "missing"}, {"search": "al"}):
        result = asyncio.run(call("lookup_vanilla", **query))
        assert result["index"]["status"] == "stale"
    assert asyncio.run(call("lookup_script_doc", name="demo"))["entries"]
    assert asyncio.run(call("audit_index"))["events"]["missing"] == 0
    assert asyncio.run(call("lookup_vanilla", query_type="faction_template", query="demo"))["found"]
    assert asyncio.run(call("lookup_vanilla", query_type="faction_template", search="de"))["results"]


def test_server_reports_missing_installation(tmp_path: Path) -> None:
    db = tmp_path / "missing.db"
    server = create_hoi4_server(ServerConfig(vanilla_db_path=str(db)))
    for name, params in (("lookup_vanilla", {"query": "abc"}), ("audit_index", {}),
                         ("lookup_script_doc", {"name": "abc"})):
        tool = server._tool_manager.get_tool(name)
        result = json.loads(asyncio.run(tool.fn(**params))[0].text)
        assert result["success"] is False and result["error_code"]
    assert not db.exists()
