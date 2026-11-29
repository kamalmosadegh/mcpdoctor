#!/usr/bin/env python3
"""Broken fixture: answers the handshake with non-JSON garbage, then exits."""
import sys

sys.stdin.readline()  # swallow the initialize request
print("HELLO THIS IS NOT JSON AT ALL", flush=True)
