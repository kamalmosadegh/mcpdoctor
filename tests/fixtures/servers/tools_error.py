#!/usr/bin/env python3
"""Answers initialize, returns a JSON-RPC error for tools/list."""
import json, sys
for line in sys.stdin:
    try: msg = json.loads(line)
    except ValueError: continue
    if "id" not in msg: continue
    if msg.get("method") == "initialize":
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"tools-error","version":"0.1"}}})+"\n")
    else:
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"error":{"code":-32603,"message":"tool registry exploded"}})+"\n")
    sys.stdout.flush()
