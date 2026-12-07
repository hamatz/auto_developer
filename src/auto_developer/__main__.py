"""Entry point for `python -m auto_developer`."""

from __future__ import annotations

import sys

from auto_developer.cli import main

if __name__ == "__main__":
    sys.exit(main())
