#!/usr/bin/env python3
"""Sends a notification BEFORE the initialize response, then behaves."""
import json, sys
for line in sys.stdin:
    try: msg = json.loads(line)
    except ValueError: continue
    if msg.get("method") == "initialize":
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","method":"notifications/message","params":{"level":"info","data":"warming up"}})+"\n")
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"notif-first","version":"0.1"}}})+"\n"); sys.stdout.flush()
    elif "id" in msg and msg.get("method") == "tools/list":
        sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"tools":[]}})+"\n"); sys.stdout.flush()
