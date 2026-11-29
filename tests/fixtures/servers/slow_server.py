#!/usr/bin/env python3
"""Healthy but slow: waits 2.5s before answering initialize."""
import json, sys, time
for line in sys.stdin:
    try: msg = json.loads(line)
    except ValueError: continue
    if "id" not in msg: continue
    if msg.get("method") == "initialize":
        time.sleep(2.5)
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"slow","version":"0.1"}}})+"\n")
    elif msg.get("method") == "tools/list":
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"tools":[]}})+"\n")
    sys.stdout.flush()
