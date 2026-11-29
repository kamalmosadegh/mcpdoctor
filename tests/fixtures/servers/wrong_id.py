#!/usr/bin/env python3
"""Answers initialize with a MISMATCHED id (999), then exits."""
import json, sys
sys.stdin.readline()
sys.stdout.write(json.dumps({"jsonrpc":"2.0","id":999,"result":{"protocolVersion":"2024-11-05","capabilities":{},"serverInfo":{"name":"wrong-id","version":"0.1"}}})+"\n"); sys.stdout.flush()
