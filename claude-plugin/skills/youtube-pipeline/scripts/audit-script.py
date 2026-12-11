#!/usr/bin/env python3
"""Mechanical script audit driven by pipeline.config.json.

Checks performed:
  1. TTS pause marker validity & count range
  2. Forbidden words / phrases (loaded from pipeline.config.json; skips quoted text)
  3. TTS-unfriendly punctuation in body text (configurable, e.g. '：', '—')
  4. Word / CJK character count within configured range
  5. Script consistency (Traditional vs Simplified leakage when --lang is zh-Hant/cantonese or zh-Hans/mandarin)

Usage:
    python3 scripts/audit-script.py <workspace.md-or-episode-id> [--lang zh-Hant]

Exit codes:
    0 = 0 FAIL findings (warnings allowed)
    1 = FAIL findings detected
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _config import load_config, resolve_workspace

ANY_TTS_MARKER_RE = re.compile(r"<#\d+(?:\.\d+)?#>")
QUOTE_RE = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"]*\"")

# Common high-signal Simplified-only chars (flagged in Traditional mode)
SIMPLIFIED_LEAK_CHARS = set("们这国为发时实说对经开关来动还进过边见点体书学习长问无产")
# Common high-signal Traditional-only chars (flagged in Simplified mode)
TRADITIONAL_LEAK_CHARS = set("們這國為發時實說對經開關來動還進過邊見點體書學習長問無產")
# Common Cantonese-only colloquial chars (flagged in Mandarin mode)
CANTONESE_LEAK_CHARS = set("咗嘅咁喺唔哋啲佢睇搵講畀")


def extract_script_section(content: str, lang: str) -> str:
    """Extract the target YT script section, or fall back to full document if no H2 header."""
    if lang in ("zh-Hans", "mandarin"):
        m = re.search(
            r"##\s+[^\n]*(?:简体|簡體|普通话|普通話|mandarin)[^\n]*\n(.*?)(?=\n##\s+|\Z)",
            content,
            re.DOTALL | re.IGNORECASE,
        )
        if m:
            return m.group(1).strip()

    m = re.search(
        r"##\s+[^\n]*YT\s+long-form\s+script[^\n]*\n(.*?)(?=\n##\s+|\Z)",
        content,
        re.DOTALL | re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()

    # Fallback: strip YAML frontmatter and audit whole file
    return re.sub(r"\A---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()


def count_content_units(text: str, lang: str) -> int:
    cleaned = ANY_TTS_MARKER_RE.sub("", text)
    cjk = re.findall(r"[\u4e00-\u9fff]", cleaned)
    if lang.startswith("en"):
        return len(re.findall(r"\b[A-Za-z0-9']+\b", cleaned))
    return len(cjk) if cjk else len(re.findall(r"\b\w+\b", cleaned))


def audit(text: str, lang: str, cfg: dict) -> tuple[list[str], list[str]]:
    fails: list[str] = []
    warns: list[str] = []
    scfg = cfg.get("script", {})

    # 1. TTS markers
    legal_markers = set(scfg.get("tts_markers", []))
    found_markers = ANY_TTS_MARKER_RE.findall(text)
    if legal_markers:
        illegal = sorted(set(found_markers) - legal_markers)
        if illegal:
            fails.append(f"Illegal TTS markers found: {illegal} (legal: {sorted(legal_markers)})")
        min_m = scfg.get("tts_marker_min", 0)
        max_m = scfg.get("tts_marker_max", 9999)
        if found_markers and not (min_m <= len(found_markers) <= max_m):
            warns.append(f"TTS marker count = {len(found_markers)} (recommended {min_m}-{max_m})")

    # Strip quotes before checking forbidden words
    unquoted = QUOTE_RE.sub("", text)

    # 2. Forbidden words
    for word in scfg.get("forbidden_words", []):
        if word and word in unquoted:
            fails.append(f"Forbidden word/phrase detected: {word!r}")

    # 3. TTS-unfriendly chars in prose lines (skip headings/timestamps/markdown tables)
    bad_chars = scfg.get("forbidden_chars_in_tts", [])
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("-") or s.startswith("|") or s.startswith("<!--"):
            continue
        for ch in bad_chars:
            if ch in s:
                warns.append(f"Line {lineno}: TTS-unfriendly char {ch!r} in prose: {s[:40]}...")

    # 4. Word / CJK count
    units = count_content_units(text, lang)
    min_w = scfg.get("word_count_min", 0)
    max_w = scfg.get("word_count_max", 999999)
    if units < min_w:
        warns.append(f"Length {units} below target minimum {min_w}")
    elif units > max_w:
        warns.append(f"Length {units} above target maximum {max_w}")

    # 5. Script consistency checks
    if lang in ("zh-Hant", "cantonese"):
        leaks = sorted({c for c in unquoted if c in SIMPLIFIED_LEAK_CHARS})
        if leaks:
            fails.append(f"Simplified Chinese leakage in {lang} script: {''.join(leaks)}")
    elif lang in ("zh-Hans", "mandarin"):
        trad_leaks = sorted({c for c in unquoted if c in TRADITIONAL_LEAK_CHARS})
        if trad_leaks:
            fails.append(f"Traditional Chinese leakage in {lang} script: {''.join(trad_leaks)}")
        cant_leaks = sorted({c for c in unquoted if c in CANTONESE_LEAK_CHARS})
        if cant_leaks:
            fails.append(f"Cantonese colloquial leakage in {lang} script: {''.join(cant_leaks)}")

    return fails, warns


def main() -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(description="Mechanical audit for YouTube scripts.")
    ap.add_argument("target", help="Workspace .md path or episode ID")
    ap.add_argument("--lang", default=cfg.get("default_language", "zh-Hant"), help="Language profile")
    args = ap.parse_args()

    path = resolve_workspace(args.target)
    if path is None:
        print(f"FAIL: file not found: {args.target}", file=sys.stderr)
        return 1

    content = path.read_text(encoding="utf-8")
    section = extract_script_section(content, args.lang)
    units = count_content_units(section, args.lang)
    fails, warns = audit(section, args.lang, cfg)

    print(f"Audit: {path.name} (lang={args.lang}, length={units})")
    for f in fails:
        print(f"  [FAIL] {f}")
    for w in warns:
        print(f"  [WARN] {w}")
    print(f"Summary: {len(fails)} FAIL, {len(warns)} WARN")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
