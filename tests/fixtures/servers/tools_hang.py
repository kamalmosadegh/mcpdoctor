#!/usr/bin/env python3
"""Answers initialize, then hangs forever on tools/list."""
import json, sys, time
for line in sys.stdin:
    try: msg = json.loads(line)
    except ValueError: continue
    if "id" not in msg: continue
    if msg.get("method") == "initialize":
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"tools-hang","version":"0.1"}}})+"\n"); sys.stdout.flush()
    elif msg.get("method") == "tools/list":
        time.sleep(3600)
