#!/usr/bin/env python3
"""Broken fixture: sends the first half of the initialize response, then nothing."""
import json, sys, time
msg = json.loads(sys.stdin.readline())
reply = json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"half","version":"0.1"}}})
sys.stdout.write(reply[:len(reply) // 2])
sys.stdout.flush()
time.sleep(3600)
