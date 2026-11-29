#!/usr/bin/env python3
"""Broken fixture: answers initialize with a JSON-RPC error object."""
import json
import sys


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
        if msg.get("method") == "initialize":
            _send({"jsonrpc": "2.0", "id": msg["id"], "error": {
                "code": -32000, "message": "API key invalid"}})
        else:
            _send({"jsonrpc": "2.0", "id": msg["id"], "error": {
                "code": -32601, "message": "method not found"}})


if __name__ == "__main__":
    main()
