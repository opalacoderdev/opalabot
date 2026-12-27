"""MCP server for YouTube transcripts: list a video's transcripts, read one, search it.

The tools are the functions in ``transcripts.TOOLS``; this file only registers
them. See README.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import transcripts  # noqa: E402  (needs the path above when started from elsewhere)

if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("youtube")
    for function in transcripts.TOOLS:
        mcp.tool()(function)
    mcp.run()
