#!/usr/bin/env python3
"""Strip TTS pause markers from YT script(s) and split at paragraph midpoint (pt1/pt2).

Usage:
    python3 scripts/strip-tts-markers.py <episode-id> [--language zh-Hant]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _config import load_config, resolve_deck_dir, resolve_workspace

ANY_MARKER_RE = re.compile(r"<#\d+(?:\.\d+)?#>")


def extract_script_section(content: str, lang: str) -> str:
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
    return m.group(1).strip() if m else ""


def strip_tts_markers(text: str, legal_markers: set[str] | None = None) -> str:
    if legal_markers:
        pattern = "|".join(re.escape(m) for m in legal_markers)
        return re.sub(pattern, "", text)
    return ANY_MARKER_RE.sub("", text)


def validate_only_legal_markers(text: str, legal_markers: set[str]) -> list[str]:
    found = set(ANY_MARKER_RE.findall(text))
    return sorted(found - legal_markers)


def split_at_midpoint(text: str) -> tuple[str, str]:
    """Split text at the paragraph boundary closest to 50% character length."""
    if not text:
        return "", ""
    target = len(text) // 2
    paragraphs = text.split("\n\n")
    cumulative = 0
    for i, p in enumerate(paragraphs):
        cumulative += len(p) + 2
        if cumulative >= target:
            before = cumulative - len(p) - 2
            split_at = i if (target - before) < (cumulative - target) else i + 1
            pt1 = "\n\n".join(paragraphs[:split_at]).strip()
            pt2 = "\n\n".join(paragraphs[split_at:]).strip()
            return pt1, pt2
    return text, ""


def main() -> int:
    cfg = load_config()
    legal = set(cfg.get("script", {}).get("tts_markers", ["<#0.15#>", "<#0.3#>", "<#0.4#>", "<#0.5#>"]))

    ap = argparse.ArgumentParser(description="Strip TTS markers and split script into pt1/pt2.")
    ap.add_argument("episode_id", help="Episode ID (e.g. ep01) or workspace .md path")
    ap.add_argument("--language", default=cfg.get("default_language", "zh-Hant"), help="Language key")
    args = ap.parse_args()

    ws_path = resolve_workspace(args.episode_id)
    if ws_path is None:
        print(f"ERROR: workspace not found: {args.episode_id}", file=sys.stderr)
        return 1

    ep_id = args.episode_id if not args.episode_id.endswith(".md") else ws_path.stem.split("-")[0]
    out_dir = resolve_deck_dir(ep_id, ws_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    section = extract_script_section(ws_path.read_text(encoding="utf-8"), args.language)
    if not section:
        print(f"ERROR: no YT script section found for language={args.language}", file=sys.stderr)
        return 1

    illegal = validate_only_legal_markers(section, legal)
    if illegal:
        print(f"ERROR: illegal TTS markers found: {illegal}", file=sys.stderr)
        return 1

    clean = strip_tts_markers(section, legal)
    pt1, pt2 = split_at_midpoint(clean)

    prefix = f"yt-clean-{args.language}"
    (out_dir / f"{prefix}.md").write_text(clean + "\n", encoding="utf-8")
    (out_dir / f"{prefix}-pt1.md").write_text(pt1 + "\n", encoding="utf-8")
    (out_dir / f"{prefix}-pt2.md").write_text(pt2 + "\n", encoding="utf-8")

    print(json.dumps({
        "episode": ep_id,
        "language": args.language,
        "clean_chars": len(clean),
        "pt1_chars": len(pt1),
        "pt2_chars": len(pt2),
        "out_dir": str(out_dir),
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
