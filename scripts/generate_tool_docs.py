#!/usr/bin/env python3
"""Generate an up-to-date tool inventory from the live FastMCP registry.

Usage:
    python scripts/generate_tool_docs.py          # print Markdown table
    python scripts/generate_tool_docs.py --count  # print only the count
    python scripts/generate_tool_docs.py --json   # print JSON inventory

The output can be used to update README.md and docs/USAGE.md when tools
are added or removed.  Run this script before cutting a release.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure the package is importable even when running from repo root.
REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = REPO_ROOT / "hoi4-mcp-server"
sys.path.insert(0, str(SERVER_DIR / "src"))


def _first_sentence(text: str) -> str:
    """Extract the first sentence from a docstring."""
    if not text:
        return ""
    # Take up to the first period followed by a space or newline.
    text = text.strip()
    for i, ch in enumerate(text):
        if ch == "." and (i + 1 == len(text) or text[i + 1] in (" ", "\n")):
            return text[: i + 1]
    return text


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate HOI4-MCP tool inventory from live server."
    )
    parser.add_argument(
        "--count", action="store_true", help="Print only the tool count."
    )
    parser.add_argument(
        "--json", action="store_true", help="Print JSON inventory."
    )
    args = parser.parse_args()

    from hoi4_mcp.server import create_hoi4_server, ServerConfig

    config = ServerConfig()
    server = create_hoi4_server(config)
    tools = server._tool_manager.list_tools()

    if args.count:
        print(len(tools))
        return

    if args.json:
        inventory = [
            {
                "name": t.name,
                "description": (t.description or "").strip(),
                "summary": _first_sentence(t.description or ""),
            }
            for t in sorted(tools, key=lambda t: t.name)
        ]
        print(json.dumps(inventory, indent=2))
        return

    # Markdown table (default)
    print("| Tool | Description |")
    print("|------|-------------|")
    for t in sorted(tools, key=lambda t: t.name):
        desc = _first_sentence(t.description or "") or "(no description)"
        print(f"| `{t.name}` | {desc} |")


if __name__ == "__main__":
    main()
