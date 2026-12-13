#!/usr/bin/env python3
"""Bundled auto-dev CLI runner for the ad-intake plugin skill (PLUG-4)."""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
LIB_DIR = str(PLUGIN_ROOT / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

from auto_developer.cli import main

if __name__ == "__main__":
    sys.exit(main())
