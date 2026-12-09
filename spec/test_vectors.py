#!/usr/bin/env python3
"""Run the golden vectors exactly as documented (AGENTS.md): zero dependencies.

    python3 spec/test_vectors.py
"""
from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

suite = unittest.TestLoader().discover(
    str(ROOT / "openrcsp_sdk" / "tests"), pattern="test_vectors.py",
    top_level_dir=str(ROOT))
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
