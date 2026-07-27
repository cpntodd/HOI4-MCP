# REC-004 — CI test to catch tool count drift between code and documentation.
"""
tests/test_tool_counts.py — Assert that the documented tool count matches
the live FastMCP tool registry.

When you add a new @server.tool(), update EXPECTED_TOOL_COUNT and the
tool tables in README.md and docs/USAGE.md. The doc-gen script at
scripts/generate_tool_docs.py can help.
"""

import pytest
from hoi4_mcp.server import create_hoi4_server, ServerConfig

# ---------------------------------------------------------------------------
# Keep this constant in sync with the number of @server.tool() decorators
# in src/hoi4_mcp/server.py.  Run this test to detect drift.
# ---------------------------------------------------------------------------
EXPECTED_TOOL_COUNT = 19


def test_tool_count_matches_documented():
    """The live tool count must equal EXPECTED_TOOL_COUNT.

    If this fails, either:
      - A tool was added/removed → update EXPECTED_TOOL_COUNT and docs.
      - A tool registration is broken → check the @server.tool() decorator.
    """
    config = ServerConfig()
    server = create_hoi4_server(config)
    tools = server._tool_manager.list_tools()
    actual = len(tools)

    tool_names = sorted(t.name for t in tools)
    assert actual == EXPECTED_TOOL_COUNT, (
        f"Tool count drift detected: {actual} registered, "
        f"{EXPECTED_TOOL_COUNT} documented.\n"
        f"Registered tools: {tool_names}\n"
        f"Update EXPECTED_TOOL_COUNT in this test AND the tool tables "
        f"in README.md and docs/USAGE.md (or run scripts/generate_tool_docs.py)."
    )


def test_no_duplicate_tool_names():
    """Every tool should have a unique name."""
    config = ServerConfig()
    server = create_hoi4_server(config)
    tools = server._tool_manager.list_tools()
    names = [t.name for t in tools]
    duplicates = [n for n in names if names.count(n) > 1]
    assert len(duplicates) == 0, f"Duplicate tool names: {set(duplicates)}"


def test_all_tools_have_descriptions():
    """Every tool must have a non-empty description for the MCP handshake."""
    config = ServerConfig()
    server = create_hoi4_server(config)
    tools = server._tool_manager.list_tools()
    empty = [t.name for t in tools if not (t.description or "").strip()]
    assert len(empty) == 0, f"Tools without descriptions: {empty}"
