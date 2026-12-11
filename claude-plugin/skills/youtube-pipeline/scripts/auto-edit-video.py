#!/usr/bin/env python3
"""Auto-edit assembly: cut-plan-{lang}.json -> FFmpeg -> master-{lang}.mp4.

Flow: lock gate (check-script-locked.py) -> load cut-plan -> validate gaps/assets
-> render each window (looped animation or static PNG) -> concat -> master-{lang}.mp4.

Subtitles are NOT hard-burned by default (upload SRT to YouTube Studio or style in NLE).
Pass --burn-subtitles (requires libass-enabled ffmpeg) to burn hard subtitles.

Usage:
    python3 scripts/auto-edit-video.py --id ep01 --lang zh-Hant \
        [--canvas 1920x1080] [--anim-volume 0.25] [--burn-subtitles] \
        [--sub-style "FontName=PingFang TC,FontSize=22,MarginV=10"] \
        [--allow-unmatched] [--keep-temp] [--print-commands]
"""
import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
from _config import find_repo_root, load_config, resolve_deck_dir, resolve_workspace

REPO = find_repo_root()
DEFAULT_SUB_STYLE = (
    "FontName=PingFang TC,FontSize=22,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H64000000,Outline=1.4,Shadow=0,MarginV=10"
)


def resolve_artifacts(workspace_id: str, override: str) -> pathlib.Path:
    if override:
        return pathlib.Path(override)
    ws = resolve_workspace(workspace_id, REPO)
    if ws is None:
        raise SystemExit(f"[edit] FAIL: workspace file not found for {workspace_id}")
    return resolve_deck_dir(workspace_id, ws)


def load_plan(path) -> dict:
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def validate_plan(plan: dict, artifacts: pathlib.Path, tolerance: float = 0.5):
    problems = []
    for part, windows in plan["windows"].items():
        dur = plan["durations"][part]
        prev_end = None
        for w in windows:
            if w.get("asset_type") == "missing" or not w.get("asset"):
                problems.append(f"part{part} slide {w['slide']}: asset 缺")
            elif not (pathlib.Path(artifacts) / w["asset"]).is_file():
                problems.append(
                    f"part{part} slide {w['slide']}: asset 檔唔存在：{w['asset']}")
            if prev_end is not None and abs(w["start"] - prev_end) > 0.05:
                problems.append(
                    f"part{part} slide {w['slide']}: window 有窿窿 "
                    f"({prev_end:.2f} → {w['start']:.2f})")
            prev_end = w["end"]
        if windows and abs(windows[-1]["end"] - dur) > tolerance:
            problems.append(
                f"part{part}: windows 總長 {windows[-1]['end']:.2f} "
                f"≠ audio {dur:.2f}")
    if problems:
        for p in problems:
            print(f"[edit] FAIL: {p}")
        raise SystemExit(1)


def build_window_cmd(asset, asset_type: str, dur: float, out: pathlib.Path,
                     canvas: tuple) -> list:
    w, h = canvas
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=white,setsar=1,fps=24")
    common = ["-c:v", "libx264", "-crf", "18", "-preset", "medium",
              "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000",
              "-ac", "2"]
    # 輸出端 -t 硬封頂：ffmpeg 8 嘅 -shortest 配 -stream_loop／-loop 無限
    # Clamp both input and output duration to prevent AV drift on looped clips
    if asset_type == "video":
        return ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1",
                "-i", str(asset), "-f", "lavfi", "-t", f"{dur:.3f}",
                "-i", "anullsrc=r=48000:cl=stereo", "-vf", vf,
                "-map", "0:v", "-map", "1:a", "-shortest",
                "-t", f"{dur:.3f}", *common, str(out)]
    return ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(asset),
            "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
            "-vf", vf, "-map", "0:v", "-map", "1:a", "-shortest",
            "-t", f"{dur:.3f}", *common, str(out)]


def parse_filter_names(stdout: str) -> set:
    names = set()
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and set(parts[0]) <= set("TS.C."):
            names.add(parts[1])
    return names


def has_subtitles_filter(bin_path: str) -> bool:
    try:
        r = subprocess.run([bin_path, "-hide_banner", "-filters"],
                           capture_output=True, text=True)
    except OSError:
        return False
    return "subtitles" in parse_filter_names(r.stdout)


def pick_ffmpeg(explicit: str, need_subtitles: bool) -> str:
    """要燒字幕先揀有 subtitles filter（libass）嘅 ffmpeg，homebrew 版冇
    libass，evermeet /usr/local/bin/ffmpeg 有。唔燒字幕就用預設 ffmpeg。"""
    if explicit:
        return explicit
    if not need_subtitles:
        return "ffmpeg"
    for cand in ("ffmpeg", "/usr/local/bin/ffmpeg"):
        if shutil.which(cand) and has_subtitles_filter(cand):
            return cand
    return "ffmpeg"


def build_mix_cmd(concat, audio, anim_volume: float, out, ffmpeg_bin: str,
                  srt=None, style: str = None) -> list:
    if srt:
        fc = (f"[0:a]volume={anim_volume}[aa];"
              f"[aa][1:a]amix=inputs=2:duration=first:normalize=0[aout];"
              f"[0:v]subtitles={srt}:force_style='{style}'[vout]")
        maps = ["-map", "[vout]", "-map", "[aout]"]
    else:
        fc = (f"[0:a]volume={anim_volume}[aa];"
              f"[aa][1:a]amix=inputs=2:duration=first:normalize=0[aout]")
        maps = ["-map", "0:v", "-map", "[aout]"]
    return [ffmpeg_bin, "-y", "-v", "error", "-i", str(concat), "-i", str(audio),
            "-filter_complex", fc, *maps,
            "-c:v", "libx264", "-crf", "18", "-preset", "medium",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            str(out)]


def render_part(part: str, plan: dict, artifacts: pathlib.Path, args) -> pathlib.Path:
    windows = plan["windows"][part]
    audio = pathlib.Path(artifacts) / plan["audio"][part]
    srt = pathlib.Path(artifacts) / plan["srt"][part] if args.burn_subtitles else None
    dur = plan["durations"][part]
    tmp = pathlib.Path(tempfile.mkdtemp(prefix=f"autoedit-p{part}-"))

    try:
        cmds = []
        list_file = tmp / "list.txt"
        with list_file.open("w") as fh:
            for i, w in enumerate(windows):
                seg = tmp / f"win-{i:02d}.mp4"
                fh.write(f"file '{seg}'\n")
                cmds.append(build_window_cmd(
                    pathlib.Path(artifacts) / w["asset"], w["asset_type"],
                    w["end"] - w["start"], seg, args.canvas))
        concat = tmp / "concat.mp4"
        cmds.append(["ffmpeg", "-y", "-v", "error", "-f", "concat",
                     "-safe", "0", "-i", str(list_file), "-c", "copy",
                     str(concat)])
        part_out = tmp / f"part{part}-mixed.mp4"
        cmds.append(build_mix_cmd(concat, audio, args.anim_volume, part_out,
                                  args.ffmpeg_bin, srt=srt,
                                  style=args.sub_style if srt else None))

        for cmd in cmds:
            if args.print_commands:
                print("[cmd]", " ".join(str(c) for c in cmd))
                continue
            subprocess.run([str(c) for c in cmd], check=True)
        return part_out, tmp
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def main() -> int:
    cfg = load_config(REPO)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--id", required=True, help="Episode ID (e.g. ep01)")
    ap.add_argument("--lang", default=cfg.get("default_language", "zh-Hant"), help="Language key")
    ap.add_argument("--artifacts-dir", default=None)
    ap.add_argument("--cut-plan", default=None)
    ap.add_argument("--canvas", default=cfg.get("auto_edit", {}).get("resolution", "1920x1080"))
    ap.add_argument("--anim-volume", type=float, default=0.25,
                    help="Relative volume for animation audio track if present")
    ap.add_argument("--burn-subtitles", dest="burn_subtitles",
                    action="store_true", default=cfg.get("auto_edit", {}).get("burn_subtitles", False),
                    help="Hard-burn SRT subtitles into master video (opt-in; requires libass ffmpeg)")
    ap.add_argument("--no-burn-subtitles", dest="burn_subtitles",
                    action="store_false",
                    help="Disable subtitle burn-in (default)")
    ap.add_argument("--sub-style", default=DEFAULT_SUB_STYLE)
    ap.add_argument("--allow-unmatched", action="store_true")
    ap.add_argument("--keep-temp", action="store_true")
    ap.add_argument("--print-commands", action="store_true")
    ap.add_argument("--ffmpeg-bin", default=None,
                    help="覆寫用嚟 render 嘅 ffmpeg（燒字幕要有 libass）；默認自動探測")
    args = ap.parse_args()
    args.canvas = tuple(int(x) for x in args.canvas.split("x"))
    args.ffmpeg_bin = pick_ffmpeg(args.ffmpeg_bin, args.burn_subtitles)
    if args.burn_subtitles and args.ffmpeg_bin != "ffmpeg":
        print(f"[edit] 用 {args.ffmpeg_bin}（有 subtitles filter）")

    gate = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "check-script-locked.py"), args.id],
        capture_output=True, text=True)
    print(gate.stdout.strip())
    if gate.returncode != 0:
        return gate.returncode

    artifacts = resolve_artifacts(args.id, args.artifacts_dir)
    plan_path = (pathlib.Path(args.cut_plan) if args.cut_plan
                else artifacts / f"cut-plan-{args.lang}.json")
    if not plan_path.is_file():
        print(f"[edit] FAIL: 搵唔到 cut-plan：{plan_path}（先跑 generate-cut-plan.py）")
        return 2
    plan = load_plan(plan_path)
    if plan.get("warnings") and not args.allow_unmatched:
        print("[edit] FAIL: cut plan 有 warnings，加 --allow-unmatched 或先修 plan")
        for w in plan["warnings"]:
            print(f"  ⚠ {w}")
        return 1
    validate_plan(plan, artifacts)

    master = artifacts / f"master-{args.lang}.mp4"

    tmp_dirs = []
    try:
        parts = sorted(plan["windows"].keys())
        if len(parts) == 1:
            part_out, tmp = render_part(parts[0], plan, artifacts, args)
            tmp_dirs.append(tmp)
            if not args.print_commands:
                shutil.copyfile(part_out, master)
        else:
            merge_tmp = pathlib.Path(tempfile.mkdtemp(prefix="autoedit-merge-"))
            tmp_dirs.append(merge_tmp)
            list_file = merge_tmp / "parts.txt"
            with list_file.open("w") as fh:
                for part in parts:
                    part_out, tmp = render_part(part, plan, artifacts, args)
                    tmp_dirs.append(tmp)
                    fh.write(f"file '{part_out}'\n")
            if not args.print_commands:
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                     "-i", str(list_file), "-c", "copy", str(master)], check=True)
        print(f"[edit] OK: {master}")
    finally:
        if not args.keep_temp:
            for tmp in tmp_dirs:
                shutil.rmtree(tmp, ignore_errors=True)
        elif tmp_dirs:
            print(f"[edit] --keep-temp: {', '.join(str(t) for t in tmp_dirs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
