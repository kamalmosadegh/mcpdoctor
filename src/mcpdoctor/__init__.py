"""mcpdoctor — diagnose why an MCP server won't connect.

Finds your MCP client configs (Claude Desktop, Claude Code, Cursor,
VS Code, Codex), checks every server entry stage by stage — parse,
schema, command resolution the way a GUI app sees it, and a real
stdio handshake — and prints which step failed, why, and the exact fix.
Read-only: it never modifies your configs.
"""

__version__ = "0.1.1"

__all__ = ["__version__"]
