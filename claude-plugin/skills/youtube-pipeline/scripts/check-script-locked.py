#!/usr/bin/env python3
"""Script lock gate: blocks downstream generation until workspace status is script-final/all_done.

Usage:
    python3 scripts/check-script-locked.py <episode-id-or-md-path>

Exit codes:
    0 = locked (script-final or all_done)
    1 = not locked
    2 = workspace file not found
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _config import resolve_workspace

LOCKED_VALUES = {"script-final", "all_done"}


def read_status(md_path: pathlib.Path) -> str | None:
    m = re.search(
        r"^status:\s*(\S+)",
        md_path.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    return m.group(1) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description="Check that an episode workspace is locked at script-final.")
    ap.add_argument("target", help="Episode ID (e.g. ep01) or path to workspace .md file")
    args = ap.parse_args()

    path = resolve_workspace(args.target)
    if path is None:
        print(f"[gate] FAIL: workspace file not found for {args.target!r}")
        return 2

    status = read_status(path)
    if status in LOCKED_VALUES:
        print(f"[gate] OK: {path.name} status = {status}")
        return 0

    print(f"[gate] FAIL: {path.name} status = {status!r} (expected one of {sorted(LOCKED_VALUES)})")
    print("[gate] Lock the final script into yt-final-{lang}.md and set `status: script-final` first.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
