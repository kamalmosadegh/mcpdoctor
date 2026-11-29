#!/usr/bin/env python3
"""Double-fork: parent exits 0 at once; grandchild holds the pipes and sleeps 3s."""
import os, sys, time
pid = os.fork()
if pid > 0:
    os._exit(0)
os.setsid()
time.sleep(3)
os._exit(0)
