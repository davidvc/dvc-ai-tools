#!/usr/bin/env python3
"""Isolated CLI launcher safe under `python3 -I` (never imports from CWD)."""

from __future__ import annotations

import sys
from pathlib import Path

_PACKAGE_ROOT = str(Path(__file__).resolve().parent)
if _PACKAGE_ROOT not in sys.path:
    sys.path.insert(0, _PACKAGE_ROOT)

from ai_review.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
