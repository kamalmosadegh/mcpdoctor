#!/usr/bin/env python3
"""Emits ONE 30MB stderr line (no newline), then answers healthily."""
import json, sys
sys.stderr.write("X" * (8 * 1024 * 1024))
sys.stderr.flush()
for line in sys.stdin:
    try: msg = json.loads(line)
    except ValueError: continue
    if "id" not in msg: continue
    if msg.get("method") == "initialize":
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"giant","version":"0.1"}}})+"\n")
    elif msg.get("method") == "tools/list":
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"tools":[]}})+"\n")
    sys.stdout.flush()
