#!/usr/bin/env python3
"""Broken fixture: prints a startup log line to STDOUT, then behaves
like the healthy server. Stdout is the JSON-RPC channel, so the log
line corrupts the handshake for strict clients."""
import os
import sys

print("fixture server starting up, loading plugins...", flush=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from healthy_server import main  # noqa: E402

if __name__ == "__main__":
    main()
