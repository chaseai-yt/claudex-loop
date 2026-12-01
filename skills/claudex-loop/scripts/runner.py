#!/usr/bin/env python3
"""Moved: the runner now lives in the council skill. This stub forwards old paths and hooks to it."""
from pathlib import Path
import runpy
import sys

TARGET = Path(__file__).resolve().parents[2] / "council" / "scripts" / "runner.py"
if not TARGET.is_file():
    sys.exit("claudex-loop: the council skill is not installed beside this one; install it, then retry.")
sys.argv[0] = str(TARGET)
runpy.run_path(str(TARGET), run_name="__main__")
