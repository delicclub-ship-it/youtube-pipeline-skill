#!/usr/bin/env python3
"""stretch-animations.py — Smoothly stretch short animation clips (e.g. 5s -> 10s) via FFmpeg.

Uses ffprobe to measure exact duration and calculates the setpts factor to reach --target-sec.
Also scales audio via chained atempo filters when an audio stream is present.

Usage:
    python3 scripts/stretch-animations.py \
        --input episodes/ep01-deck-artifacts/wan-videos-zh-Hant-1 \
        --output episodes/ep01-deck-artifacts/wan-videos-zh-Hant-1-x2 \
        [--target-sec 10] [--overwrite] [--delete-source]
"""
import argparse
import json
import pathlib
import subprocess
import sys


def stretch_factor(dur: float, target: float) -> float:
    """實際時長 → 目標時長嘅 setpts 倍數。"""
    return target / dur if dur > 0 else 1.0


def atempo_chain(speed: float) -> str:
    """音軌速度（1/factor）→ atempo filter 鏈。0.5–2.0 一級，超出拆兩級。"""
    if abs(speed - 1.0) < 1e-6:
        return "anull"
    lo, hi = 0.5, 2.0
    if lo <= speed <= hi:
        return f"atempo={speed:g}"
    # 拆兩級：s = a*a → a = sqrt(s)；再唔夠（<0.25）就釘死兩級 0.5
    import math
    a = math.sqrt(speed)
    a = min(max(a, lo), hi)
    b = min(max(speed / a, lo), hi)
    return f"atempo={a:g},atempo={b:g}"


def probe_duration(path: pathlib.Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True)
    return float(json.loads(r.stdout)["format"]["duration"])


def has_audio(path: pathlib.Path) -> bool:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True)
    return bool(r.stdout.strip())


def build_cmd(src: pathlib.Path, dst: pathlib.Path, factor: float,
              speed: float, with_audio: bool) -> list:
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
    if with_audio:
        cmd += ["-vf", f"setpts={factor:.6f}*PTS",
                "-af", atempo_chain(speed) if atempo_chain(speed) != "anull" else "anull",
                "-c:v", "libx264", "-crf", "18", "-preset", "medium",
                "-c:a", "aac", "-ar", "48000", "-ac", "2"]
    else:
        cmd += ["-vf", f"setpts={factor:.6f}*PTS", "-an",
                "-c:v", "libx264", "-crf", "18", "-preset", "medium"]
    cmd.append(str(dst))
    return cmd


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="來源 mp4 目錄")
    ap.add_argument("--output", required=True, help="輸出目錄（-x2）")
    ap.add_argument("--target-sec", type=float, default=10.0,
                    help="目標時長（秒，預設 10）")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--delete-source", action="store_true",
                    help="Delete source *.mp4 files after all clips succeed (keeps metadata JSONs)")
    args = ap.parse_args()

    src_dir = pathlib.Path(args.input)
    dst_dir = pathlib.Path(args.output)
    clips = sorted(src_dir.glob("*.mp4"))
    if not clips:
        print(f"error: 冇 mp4 喺 {src_dir}", file=sys.stderr)
        return 1
    dst_dir.mkdir(parents=True, exist_ok=True)

    done = skip = 0
    for src in clips:
        dst = dst_dir / src.name
        if dst.is_file() and not args.overwrite:
            skip += 1
            continue
        dur = probe_duration(src)
        factor = stretch_factor(dur, args.target_sec)
        speed = 1.0 / factor
        audio = has_audio(src)
        cmd = build_cmd(src, dst, factor, speed, audio)
        print(f"[stretch] {src.name} {dur:.2f}s → {args.target_sec:g}s (×{factor:.3f})")
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"  FAIL: {r.stderr.strip()[-200:]}", file=sys.stderr)
            return 1
        done += 1
    print(f"\nDone: {done} 拉長, {skip} 已存在跳過 -> {dst_dir}")
    if args.delete_source:
        # 全部成功先刪（fail 會 return 1 行唔到呢度）；淨刪 mp4
        for src in clips:
            if (dst_dir / src.name).is_file():
                src.unlink()
        print(f"已刪來源 {len(clips)} 條 mp4（--delete-source）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
