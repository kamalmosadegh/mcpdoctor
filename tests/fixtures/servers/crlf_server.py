#!/usr/bin/env python3
"""Healthy server that speaks with CRLF line endings."""
import json, sys
def send(p):
    sys.stdout.write(json.dumps(p) + "\r\n"); sys.stdout.flush()
for line in sys.stdin:
    try: msg = json.loads(line)
    except ValueError: continue
    if "id" not in msg: continue
    if msg.get("method") == "initialize":
        send({"jsonrpc":"2.0","id":msg["id"],"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"crlf","version":"0.1"}}})
    elif msg.get("method") == "tools/list":
        send({"jsonrpc":"2.0","id":msg["id"],"result":{"tools":[{"name":"t","description":"d","inputSchema":{"type":"object"}}]}})
