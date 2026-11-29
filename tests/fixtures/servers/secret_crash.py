#!/usr/bin/env python3
"""Crashes echoing its env secret AND its argv to stderr (leaky server)."""
import os, sys
key = os.environ.get("MY_API_KEY", "")
sys.stderr.write(f"FATAL: auth failed for key {key}; argv was {sys.argv}\n")
sys.exit(1)
