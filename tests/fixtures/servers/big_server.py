#!/usr/bin/env python3
"""Healthy stdio MCP server with 8 tools and long descriptions.

Used to exercise the tool-definition tax report on a fatter server.
"""
import json
import sys

_LONG = (
    "This tool performs a thorough, multi-step operation with detailed "
    "validation of every argument, rich structured output including "
    "diagnostics, provenance information and timing data, and extensive "
    "documentation of edge cases, failure modes and retry behaviour."
)

TOOLS = [
    {"name": f"tool_{i}", "description": f"{_LONG} (variant {i})",
     "inputSchema": {"type": "object",
                     "properties": {"query": {"type": "string"},
                                    "limit": {"type": "integer", "default": 10},
                                    "verbose": {"type": "boolean", "default": False}},
                     "required": ["query"]}}
    for i in range(8)
]


def _send(payload):
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "id" not in msg:
            continue
        method = msg.get("method")
        if method == "initialize":
            _send({"jsonrpc": "2.0", "id": msg["id"], "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "serverInfo": {"name": "fixture-big", "version": "0.9.0"},
            }})
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": TOOLS}})
        else:
            _send({"jsonrpc": "2.0", "id": msg["id"], "error": {
                "code": -32601, "message": f"method not found: {method}"}})


if __name__ == "__main__":
    main()
