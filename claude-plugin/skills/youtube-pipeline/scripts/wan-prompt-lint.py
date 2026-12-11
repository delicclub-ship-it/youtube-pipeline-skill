#!/usr/bin/env python3
"""Lint wan I2V prompts.json against references/animation-sop.md.

Checks (per slide prompt):
1. SCENE MOTION section contains no blacklisted narrative/compositional verbs (§3)
2. Fixed skeleton sections present (§2), including the N-second loop sentence
3. Loop seconds match --seconds

Exit 1 on any violation. Run before every batch submit.

Usage:
    python3 scripts/wan-prompt-lint.py <prompts.json> [--seconds 7]
"""

import argparse
import json
import re
import sys

BLACKLIST = [
    r"walk\w*\s+(across|around|away|through)",
    r"cross(es|ing)?\s+the\s+scene",
    r"(turn(s|ing)?|flip(s|ping)?)\s+(the\s+)?pages?",
    r"page.?turn",
    r"lift(s|ing)?\s+(his\s+|her\s+|the\s+)?head",
    r"pick(s|ing)?\s+up",
    r"lower(s|ing)?\s+(the\s+|his\s+|her\s+)?(mask|arm|head)",
    r"sweep(s|ing)?\s+across",
    r"\bgrow(s|ing)?\b",
    r"\bspread(s|ing)?\b",
    r"\bappear(s|ing)?\b",
    r"\bform(s|ing)?\b",
    r"add(s|ing)?\s+new",
    r"\bunroll(s|ing)?\b",
    r"\bextend(s|ing)?\b",
    r"\bemerg(e|es|ing)\b",
    r"draw(s|ing)?\s+new",
    r"step(s|ping)?\s+forward",
    r"new\s+(characters|objects|lines|marks)",
    r"open(s|ing)?\s+(the\s+)?(door|lock|pages)",
]

SKELETON = [
    "protected frozen zone",
    "HARD RULES",
    "SCENE MOTION (in-place only)",
    "MOTION BUDGET: rich but local",
    "camera stays locked",
    "retro 1970s children's science textbook illustration",
]


def scene_section(prompt: str) -> str:
    if "SCENE MOTION" not in prompt or "MOTION BUDGET" not in prompt:
        return ""
    return prompt.split("SCENE MOTION", 1)[1].split("MOTION BUDGET", 1)[0]


def lint(prompt: str, seconds: int) -> list[str]:
    problems = []
    low = prompt.lower()

    for sk in SKELETON:
        if sk.lower() not in low:
            problems.append(f"skeleton missing: {sk!r}")
    if f"seamless {seconds}-second loop".lower() not in low:
        problems.append(f"loop sentence missing or wrong seconds (expect {seconds})")

    sec = scene_section(prompt).lower()
    if not sec:
        problems.append("cannot locate SCENE MOTION ... MOTION BUDGET section")
        return problems
    for pat in BLACKLIST:
        m = re.search(pat, sec)
        if m:
            problems.append(f"blacklist verb: /{m.group(0)}/")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("prompts_json")
    ap.add_argument("--seconds", type=int, default=7)
    args = ap.parse_args()

    prompts = json.loads(open(args.prompts_json).read())
    bad = 0
    for slide in sorted(prompts):
        problems = lint(prompts[slide], args.seconds)
        if problems:
            bad += 1
            print(f"✗ {slide}")
            for p in problems:
                print(f"    - {p}")
        else:
            print(f"✓ {slide}")

    if bad:
        sys.exit(f"\nLINT FAILED: {bad}/{len(prompts)} slides violate the standard")
    print(f"\nLINT PASSED: {len(prompts)}/{len(prompts)} slides conform "
          f"({args.seconds}s loop, 0 blacklist verbs)")


if __name__ == "__main__":
    main()
