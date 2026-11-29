#!/usr/bin/env python3
"""Broken fixture: dies instantly with an import traceback on stderr."""
import this_module_does_not_exist_mcpdoctor  # noqa: F401  (intentional)
