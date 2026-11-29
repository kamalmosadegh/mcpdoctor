#!/usr/bin/env python3
"""Broken fixture: crashes because a required env var is unset.

The KeyError traceback on stderr names the variable, exactly like real
servers that read os.environ[...] at import time.
"""
import os

API_KEY = os.environ["MCPDOCTOR_TEST_SECRET_KEY"]  # noqa: F841 (intentional)
