#!/usr/bin/env python3
"""Broken fixture: asks a question on stdout, without a newline, and waits."""
import sys, time
sys.stdout.write("Enter API key: ")
sys.stdout.flush()
time.sleep(3600)
