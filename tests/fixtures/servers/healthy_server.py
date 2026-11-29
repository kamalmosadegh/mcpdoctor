#!/usr/bin/env python3
"""Minimal hand-rolled stdio MCP server (raw JSON-RPC, no SDK).

Answers initialize + tools/list with 2 tools. Used as the healthy fixture.
"""
import json
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "Echo back the input text.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "add",
        "description": "Add two numbers and return the sum.",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
]

SERVER_INFO = {"name": "fixture-healthy", "version": "1.2.3"}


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
            continue  # notification
        method = msg.get("method")
        if method == "initialize":
            _send({"jsonrpc": "2.0", "id": msg["id"], "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "serverInfo": SERVER_INFO,
            }})
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": TOOLS}})
        else:
            _send({"jsonrpc": "2.0", "id": msg["id"], "error": {
                "code": -32601, "message": f"method not found: {method}"}})


if __name__ == "__main__":
    main()
