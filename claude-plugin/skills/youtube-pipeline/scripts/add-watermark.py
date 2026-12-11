#!/usr/bin/env python3
"""Add a subtle bottom-right text watermark to slide PNGs.

Reads defaults from pipeline.config.json (`watermark.text`, `opacity`, `font`)
and falls back cleanly to system sans-serif fonts (no bundled multi-MB font file).

Usage:
    python3 scripts/add-watermark.py <dir-or-file> [...] \
        --text "yourchannel.com" [--opacity 0.62] [--font /path/to/font.ttf] [--dry-run]
"""
from __future__ import annotations

import argparse
import pathlib
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _config import load_config

FILL = (0, 0, 0)


def load_font(size: int, custom_font: str = "") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[Path] = []
    if custom_font:
        candidates.append(Path(custom_font).expanduser())
    candidates.extend([
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc"),
    ])
    for path in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def collect_pngs(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            files.extend(sorted(p for p in path.iterdir() if p.suffix.lower() == ".png"))
        elif path.is_file():
            if path.suffix.lower() == ".png":
                files.append(path)
            else:
                print(f"  skip non-PNG: {path}")
        else:
            print(f"  not found: {path}", file=sys.stderr)
    return files


def add_watermark(path: Path, text: str, opacity: float, size_ratio: int, margin_ratio: int, font_path: str) -> None:
    with Image.open(path) as im:
        if im.mode != "RGBA":
            im = im.convert("RGBA")
        w, h = im.size
        font_size = max(14, round(h / size_ratio))
        margin = max(6, round(h / margin_ratio))
        font = load_font(font_size, font_path)

        bbox = ImageDraw.Draw(im).textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x = w - tw - margin
        y = h - th - margin

        overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.text((x, y), text, font=font, fill=FILL + (round(255 * opacity),))
        out = Image.alpha_composite(im, overlay).convert("RGB")

    tmp = path.with_name(f".{path.stem}.watermark-tmp.png")
    out.save(tmp, format="PNG")
    tmp.replace(path)


def main() -> int:
    cfg = load_config().get("watermark", {})
    ap = argparse.ArgumentParser(description="Add bottom-right text watermark to slide PNGs.")
    ap.add_argument("paths", nargs="+", help="PNG files or directories")
    ap.add_argument("--text", default=cfg.get("text", ""), help="Watermark text (from pipeline.config.json if omitted)")
    ap.add_argument("--opacity", type=float, default=cfg.get("opacity", 0.62))
    ap.add_argument("--size-ratio", type=int, default=cfg.get("size_ratio", 26))
    ap.add_argument("--margin-ratio", type=int, default=cfg.get("margin_ratio", 60))
    ap.add_argument("--font", default=cfg.get("font", ""), help="Optional path to .ttf/.otf/.ttc font")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.text:
        print("Watermark text is empty (not set via --text or pipeline.config.json); skipping.")
        return 0

    files = collect_pngs(args.paths)
    if not files:
        print("No PNG files found.", file=sys.stderr)
        return 1

    for f in files:
        if args.dry_run:
            print(f"  [dry-run] {f}")
            continue
        add_watermark(f, args.text, args.opacity, args.size_ratio, args.margin_ratio, args.font)
        print(f"  OK {f.name} <- {args.text!r}")

    print(f"Done: {len(files)} PNG(s) watermarked." if not args.dry_run else f"[dry-run] {len(files)} PNG(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
