"""MCP server for Google Docs, Sheets and Slides: find, read and edit them.

The tools are the functions in ``workspace.TOOLS``; this file only registers
them and handles ``--auth``. See README.md for the one-time setup.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import workspace  # noqa: E402  (needs the path above when started from elsewhere)

if __name__ == "__main__":
    if "--auth" in sys.argv[1:]:
        workspace.authorize()
    else:
        from mcp.server.fastmcp import FastMCP

        mcp = FastMCP("google_workspace")
        for function in workspace.TOOLS:
            mcp.tool()(function)
        mcp.run()
