#!/usr/bin/env python3
"""Replace one timed SRT window with a locally retranscribed repair window."""

import argparse
import re
from pathlib import Path


TIME_RE = re.compile(
    r"(\d+):(\d+):(\d+),(\d+)\s+-->\s+(\d+):(\d+):(\d+),(\d+)"
)


def seconds(groups: tuple[str, ...]) -> tuple[float, float]:
    def parse(values: tuple[str, ...]) -> float:
        h, m, s, ms = map(int, values)
        return h * 3600 + m * 60 + s + ms / 1000

    return parse(groups[:4]), parse(groups[4:])


def read_srt(path: Path) -> list[dict]:
    entries = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip()):
        lines = [line.rstrip() for line in block.splitlines()]
        if len(lines) < 2:
            continue
        match = TIME_RE.search(lines[1])
        if not match:
            raise ValueError(f"Invalid SRT timing in {path}: {lines[1]!r}")
        start, end = seconds(match.groups())
        entries.append({"start": start, "end": end, "time": lines[1], "text": lines[2:]})
    return entries


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Replace an SRT time window with locally retranscribed cues."
    )
    parser.add_argument("base", type=Path)
    parser.add_argument("repair", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--start", type=float, required=True, help="Window start, seconds")
    parser.add_argument("--end", type=float, required=True, help="Window end, seconds")
    args = parser.parse_args()
    if args.end <= args.start:
        parser.error("--end must be later than --start")

    base = read_srt(args.base)
    repair = read_srt(args.repair)
    kept = [cue for cue in base if cue["end"] <= args.start or cue["start"] >= args.end]
    inserted = [cue for cue in repair if cue["start"] >= args.start and cue["end"] <= args.end]
    if not inserted:
        raise SystemExit("No repair cues fall completely inside the requested window")

    merged = sorted(kept + inserted, key=lambda cue: (cue["start"], cue["end"]))
    blocks = []
    for index, cue in enumerate(merged, start=1):
        blocks.append("\n".join([str(index), cue["time"], *cue["text"]]))
    args.out.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    print(f"spliced {len(inserted)} repair cues; {len(base) - len(kept)} base cues replaced")
    print(f"written: {args.out}")


if __name__ == "__main__":
    main()
