#!/usr/bin/env python3
"""Batch animate slide PNGs → MP4 clips via AtlasCloud image-to-video, then ffmpeg concat.

Pipeline:
  1. Base64-encode all slide PNGs into state (or reuse --image-url-map URLs)
  2. Rolling submit/poll window (≤4 in flight; auto-retry on submit/network failure;
     one auto-resubmit for generation failures; errors recorded in state)
  3. Download all video clips
  4. ffmpeg concat into a single final video (optional)

State is persisted in <output_dir>/atlas-tasks.json — safe to resume after interruption.

Usage:
    python3 scripts/atlascloud-batch-animate.py \\
        --slides <dir_with_pngs> \\
        --output <output_dir> \\
        [--concat final.mp4] \\
        [--prompt "<custom prompt>"] \\
        [--prompt-map prompts.json] \\
        [--resolution 720p] [--duration 5]

Env vars:
    ATLASCLOUD_API_KEY  — required (export ATLASCLOUD_API_KEY=apikey-...)

Default settings: 720p, 5s, audio off, watermark off.
Keep audio disabled so generated clips never conflict with narration or trigger copyright filters.

PROMPT: the built-in slide prompt follows the seedance-2.0-superprompt I2V
rulebook (~/.claude/skills/seedance): motion-only, never re-describe the
subject; one declared camera move (locked-off); 3 contiguous time segments;
film-stock token instead of junk tokens; audio atmosphere on line 2; exactly
5 specific negatives; no em-dashes. Inspect it with --print-prompt.

I2V NOTE: the first-frame image MUST go in the `image` field (URL, Base64 or
asset://<ASSET_ID>). Do NOT send `last_image` unless you really want a tail
frame — leaving the stub value "example_value" in the payload makes the API
reject the request.

Example:
    export ATLASCLOUD_API_KEY=apikey-...
    python3 scripts/atlascloud-batch-animate.py \\
        --slides episodes/ep01-deck-artifacts/slide-images-zh-Hant-1/ \\
        --output episodes/ep01-deck-artifacts/wan-videos-zh-Hant-1/ \\
        --prompt-map episodes/ep01-deck-artifacts/prompts.json
"""

import argparse
import base64
import io
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import requests as req_lib
from PIL import Image

ATLAS_SUBMIT_URL = "https://api.atlascloud.ai/api/v1/model/generateVideo"
ATLAS_PREDICTION_URL = "https://api.atlascloud.ai/api/v1/model/prediction/{prediction_id}"
MODELS_LIST_URL = "https://api.atlascloud.ai/api/v1/models"

DEFAULT_MODEL = "bytedance/seedance-2.0-mini/image-to-video"
# Price gate: abort before submitting if model unit price exceeds max_price_per_sec
DEFAULT_MAX_PRICE_PER_SEC = 0.02

SLIDE_PROMPT = (
    "Locked-off camera, static framing, no zoom and no pan. The illustration animates in place "
    "only.\n\n"
    "Overall audio atmosphere: {audio}.\n\n"
    "HARD CONSTRAINT: every Chinese text block, title, subtitle, caption and any typography is a "
    "frozen zone, pixel-identical and perfectly sharp from the first frame to the last. Zero "
    "blurring, morphing, drifting, restyling or reflowing of text.\n\n"
    "MOTION, in place, cyclic and continuous, nothing enters or leaves the frame:\n"
    "{seg1} Gentle waking: leaves, fabric, hair and small props start to sway and breathe, the "
    "old paper grain shimmers faintly.\n"
    "{seg2} Motion peaks: pronounced swaying, bobbing and slow rotation about each element's own "
    "axis, light flickers and ripples across surfaces.\n"
    "{seg3} Motion settles back into the exact starting pose for a seamless {duration}-second "
    "loop, the final frame matches the first frame exactly.\n\n"
    "The existing warm paper-toned light stays constant: no new light sources, no sweeping beams, "
    "no growing shadows. Every illustrated element keeps its exact position, nothing is added, "
    "removed or relocated.\n\n"
    "Rendered as a 35mm film scan of the original illustration, slight film grain, muted warm "
    "palette, Ligne claire, old paper texture, hand-drawn feel.\n\n"
    "No text distortion, no new objects or characters, no camera movement, no added on-screen "
    "text, no oversaturated colors."
)

AUDIO_SILENT = "none, silent clip, no music and no sound effects"
AUDIO_ON = "soft paper rustle and a warm low-key ambient bed, no voiceover"

POLL_INTERVAL = 5      # seconds between polls
MAX_INFLIGHT = 4       # max concurrent jobs
SUBMIT_RETRIES = 6     # submit attempts per slide before giving up
GEN_RETRIES = 1        # automatic resubmits after a generation failure
MAX_WAIT = 1800        # give up on a single job after 30 min
STATE_FILE = "atlas-tasks.json"

DONE_STATUSES = ("completed", "succeeded")
FAIL_STATUSES = ("failed", "canceled", "cancelled")


# ── helpers ──────────────────────────────────────────────────────────────────

def enforce_price_gate(api_key: str, model: str, max_price: float) -> None:
    """PRICE GATE: check model unit price (USD/s) before submitting.
    Aborts if price exceeds max_price; override with --max-price-per-sec after user approval."""
    try:
        r = req_lib.get(MODELS_LIST_URL, headers={"Authorization": f"Bearer {api_key}"},
                        timeout=15)
        r.raise_for_status()
        items = r.json().get("data") or []
        if isinstance(items, dict):
            items = list(items.values())
        entry = next((m for m in items
                      if isinstance(m, dict) and m.get("model") == model), None)
        if entry is None:
            print(f"[PriceGate] ⚠️  models list 搵唔到 '{model}' —— 照常用(人工留意單價)")
            return
        raw = (entry.get("price") or {}).get("actual", {}).get("base_price")
        if raw is None:
            print(f"[PriceGate] ⚠️  '{model}' 冇報價欄位 —— 照常用(人工留意單價)")
            return
        price = float(raw)
        if price > max_price:
            sys.exit(
                f"\n💰 PRICE GATE: {model} 實收 ${price}/s > 閾值 ${max_price}/s\n"
                f"   (PriceGate: unit price exceeds threshold)\n"
                f"   -> Confirm with creator and re-run with --max-price-per-sec {price}"
            )
        print(f"[PriceGate] ✓ {model} 實收 ${price}/s ≤ ${max_price}/s")
    except SystemExit:
        raise
    except Exception as exc:  # 查價網絡問題唔應該擋住成個 batch
        print(f"[PriceGate] ⚠️  查價失敗({exc}) —— 照常用(人工留意單價)")


def load_state(state_path: Path) -> list[dict]:
    if state_path.exists():
        return json.loads(state_path.read_text())
    return []


def save_state(state_path: Path, tasks: list[dict]) -> None:
    state_path.write_text(json.dumps(tasks, indent=2, ensure_ascii=False))


def download_file(url: str, dest: Path, api_key: str | None = None) -> None:
    """Download, retrying with backoff. Plain first, then with Bearer auth."""
    for attempt in range(1, 6):
        try:
            req = urllib.request.Request(url)
            if api_key and attempt > 1:
                req.add_header("Authorization", f"Bearer {api_key}")
            with urllib.request.urlopen(req, timeout=180) as r:
                with open(dest, "wb") as f:
                    while chunk := r.read(8192):
                        f.write(chunk)
            if dest.stat().st_size > 0:
                return
            raise RuntimeError("empty file")
        except Exception as e:
            if attempt == 5:
                raise RuntimeError(f"Download failed after 5 retries: {e}") from e
            print(f"  ⚠️  Download attempt {attempt}/5: {e} — retrying in {attempt*10}s")
            time.sleep(attempt * 10)


def build_slide_prompt(duration: int = 5, generate_audio: bool = False) -> str:
    """Fill the I2V-safe slide prompt: timeline split into 3 contiguous segments.

    Follows the seedance-2.0-superprompt I2V rules (~/.claude/skills/seedance):
    motion-only (never re-describe the subject), one camera move declared
    (locked-off), named film-stock token instead of junk tokens, audio
    atmosphere on line 2, 3 contiguous segments, exactly 5 specific negatives,
    no em-dashes (they truncate the rest of the prompt).
    """
    a = round(duration * 0.4, 1)
    b = round(duration * 0.7, 1)
    fmt = lambda x: f"{x:g}"  # noqa: E731
    return (
        SLIDE_PROMPT
        .replace("{audio}", AUDIO_ON if generate_audio else AUDIO_SILENT)
        .replace("{seg1}", f"[0-{fmt(a)}s]")
        .replace("{seg2}", f"[{fmt(a)}-{fmt(b)}s]")
        .replace("{seg3}", f"[{fmt(b)}-{fmt(duration)}s]")
        .replace("{duration}", str(duration))
    )


def image_as_base64(image_path: str, max_width: int = 1280) -> str:
    im = Image.open(image_path).convert("RGB")
    if im.width > max_width:
        im = im.resize((max_width, round(im.height * max_width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=92, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ── phases ────────────────────────────────────────────────────────────────────

def phase_encode(tasks: list[dict], state_path: Path, max_width: int = 1280) -> None:
    pending = [t for t in tasks if not t.get("img_url")]
    if not pending:
        print(f"[Encode] All {len(tasks)} slides already encoded. Skipping.")
        return

    print(f"[Encode] Base64-encoding {len(pending)} slides (max_width={max_width})...")
    for t in pending:
        t["img_url"] = image_as_base64(t["local_path"], max_width)
        t["img_kind"] = "base64"
        print(f"  ✓ {t['slide']} ({len(t['img_url'])//1024} KB)")
        save_state(state_path, tasks)
    print("[Encode] Done.\n")


def atlas_submit(
    api_key: str,
    model: str,
    prompt: str,
    image: str,
    duration: int = 5,
    resolution: str = "720p",
    ratio: str = "adaptive",
    bitrate_mode: str = "standard",
    generate_audio: bool = False,
    seed: int = -1,
    watermark: bool = False,
    last_image: str | None = None,
) -> tuple[str | None, str | None]:
    """Submit one job. Returns (prediction_id, error)."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload = {
        "model": model,
        "prompt": prompt,
        "image": image,
        "duration": duration,          # 4–15, or -1 for auto
        "resolution": resolution,      # 480p | 720p | 720p-SR | 1080p-SR | 1440p-SR
        "ratio": ratio,
        "bitrate_mode": bitrate_mode,  # standard | high
        "generate_audio": generate_audio,
        "seed": seed,                  # -1 = random
        "watermark": watermark,
        "return_last_frame": False,
    }
    if last_image:
        payload["last_image"] = last_image

    try:
        r = req_lib.post(ATLAS_SUBMIT_URL, headers=headers, json=payload, timeout=180)
        r.raise_for_status()
        data = r.json()
        pid = (data.get("data") or {}).get("id")
        if pid:
            return pid, None
        return None, f"unexpected response: {str(data)[:200]}"
    except req_lib.HTTPError as e:
        body = ""
        try:
            body = e.response.text[:300]
        except Exception:
            pass
        return None, f"HTTP {e.response.status_code}: {body}"
    except Exception as e:
        return None, str(e)[:200]


def atlas_poll(api_key: str, prediction_id: str) -> dict | None:
    url = ATLAS_PREDICTION_URL.format(prediction_id=prediction_id)
    try:
        r = req_lib.get(url, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
        r.raise_for_status()
        return (r.json() or {}).get("data") or {}
    except Exception as e:
        print(f"  ⚠️ poll {prediction_id}: {str(e)[:120]}")
        return None


def phase_run(
    tasks: list[dict],
    state_path: Path,
    api_key: str,
    model: str,
    prompt: str,
    prompt_map: dict | None = None,
    duration: int = 5,
    resolution: str = "720p",
    ratio: str = "adaptive",
    bitrate_mode: str = "standard",
    generate_audio: bool = False,
    seed: int = -1,
) -> None:
    """Rolling submit + poll executor with self-healing retries."""
    prompt_map = prompt_map or {}

    def in_flight() -> list[dict]:
        return [
            t for t in tasks
            if t.get("job_id") and t.get("status") not in (*DONE_STATUSES, *FAIL_STATUSES, "SUBMIT_FAILED")
        ]

    def unsubmitted() -> list[dict]:
        return [
            t for t in tasks
            if t.get("img_url") and not t.get("job_id") and t.get("status") != "SUBMIT_FAILED"
        ]

    print(f"[Run] {len(tasks)} slides | model: {model} | inflight window={MAX_INFLIGHT} | "
          f"per-slide prompts={len(prompt_map)}")

    round_no = 0
    while True:
        round_no += 1

        # One automatic resubmit for slides whose generation failed
        for t in tasks:
            if t.get("status") in FAIL_STATUSES and t.get("gen_retries", 0) < GEN_RETRIES:
                t["gen_retries"] = t.get("gen_retries", 0) + 1
                t["job_id"] = None
                t["status"] = None
                t["video_url"] = None
                t["submitted_at"] = None
                print(f"  ↻ {t['slide']} generation failed "
                      f"({str(t.get('error', ''))[:80]}) — resubmitting "
                      f"({t['gen_retries']}/{GEN_RETRIES})")

        # Fill the in-flight window
        for t in unsubmitted():
            if len(in_flight()) >= MAX_INFLIGHT:
                break
            t["submit_attempts"] = (t.get("submit_attempts") or 0) + 1
            slide_prompt = prompt_map.get(t["slide"], prompt)
            if generate_audio and "Overall audio atmosphere" not in slide_prompt:
                # prompt-map prompts bypass SLIDE_PROMPT's {audio} line (the
                # default prompt embeds it via build_slide_prompt); re-attach it
                # so Atlas generates the audio bed we want instead of guessing
                # Audio generation is intentionally disabled for narration-driven videos
                # 靜音」,guard 保留但唔好再開)
                slide_prompt += f"\n\nOverall audio atmosphere: {AUDIO_ON}."
            pid, err = atlas_submit(
                api_key, model, slide_prompt, t["img_url"],
                duration=duration, resolution=resolution, ratio=ratio,
                bitrate_mode=bitrate_mode, generate_audio=generate_audio, seed=seed,
            )
            if pid:
                t["job_id"] = pid
                t["status"] = "pending"
                t["submitted_at"] = time.time()
                t.pop("error", None)
                print(f"  ✓ {t['slide']} submitted (attempt {t['submit_attempts']}) → {pid}")
            else:
                t["error"] = err
                if t["submit_attempts"] >= SUBMIT_RETRIES:
                    t["status"] = "SUBMIT_FAILED"
                    print(f"  ✗ {t['slide']} submit FAILED after "
                          f"{t['submit_attempts']} attempts: {err}")
                else:
                    print(f"  ⏳ {t['slide']} attempt {t['submit_attempts']} "
                          f"rejected: {err} — retry next round")
            save_state(state_path, tasks)
            time.sleep(1)

        # Poll every in-flight job
        for t in in_flight():
            data = atlas_poll(api_key, t["job_id"])
            if data is None:
                continue
            status = (data.get("status") or "").lower()
            if status != t.get("status"):
                print(f"  · {t['slide']} {t.get('status')} → {status}")
            t["status"] = status
            if status in DONE_STATUSES:
                outputs = data.get("outputs") or []
                t["video_url"] = outputs[0] if outputs else None
                if not t["video_url"]:
                    t["status"] = "failed"
                    t["error"] = "completed but no output url"
            elif status in FAIL_STATUSES:
                t["error"] = str(data.get("error") or "unknown")[:200]
            elif t.get("submitted_at") and time.time() - t["submitted_at"] > MAX_WAIT:
                t["status"] = "failed"
                t["error"] = f"timeout after {MAX_WAIT}s"
                print(f"  ✗ {t['slide']} timed out after {MAX_WAIT}s")

        done = sum(1 for t in tasks if t.get("status") in DONE_STATUSES)
        failed = sum(1 for t in tasks if t.get("status") in (*FAIL_STATUSES, "SUBMIT_FAILED"))
        save_state(state_path, tasks)
        print(f"  [{time.strftime('%H:%M:%S')}] round {round_no}: done={done} failed={failed} "
              f"in_flight={len(in_flight())} to_submit={len(unsubmitted())}")

        if not in_flight() and not unsubmitted():
            break
        time.sleep(POLL_INTERVAL)

    ok = sum(1 for t in tasks if t.get("status") in DONE_STATUSES)
    bad = [t for t in tasks if t.get("status") in (*FAIL_STATUSES, "SUBMIT_FAILED")]
    print(f"\n[Run] Complete: {ok} succeeded, {len(bad)} failed")
    for t in bad:
        print(f"    ✗ {t['slide']}: {t.get('error', 'unknown')}")
    print()


def phase_download(tasks: list[dict], state_path: Path, output_dir: Path, api_key: str) -> None:
    to_download = [
        t for t in tasks
        if t.get("status") in DONE_STATUSES and t.get("video_url") and not t.get("local_video")
    ]
    if not to_download:
        print("[Download] All clips already downloaded. Skipping.")
        return

    print(f"[Download] Downloading {len(to_download)} clips...")
    for t in to_download:
        stem = Path(t["slide"]).stem
        dest = output_dir / f"{stem}.mp4"
        print(f"  → {stem}.mp4", end="", flush=True)
        t0 = time.time()
        try:
            download_file(t["video_url"], dest, api_key)
            t["local_video"] = str(dest)
            size_mb = dest.stat().st_size / (1024 * 1024)
            print(f" ({size_mb:.1f} MB, {time.time()-t0:.1f}s)")
        except Exception as e:
            print(f" ✗ FAILED: {e}")
        save_state(state_path, tasks)

    downloaded = sum(1 for t in tasks if t.get("local_video"))
    print(f"[Download] {downloaded}/{len(tasks)} clips downloaded.\n")


def phase_concat(tasks: list[dict], output_path: Path) -> None:
    clips = sorted([t for t in tasks if t.get("local_video")], key=lambda t: t["slide"])
    if not clips:
        print("[Concat] No clips to concatenate.")
        return

    print(f"[Concat] Concatenating {len(clips)} clips → {output_path}")
    list_file = output_path.parent / "ffmpeg-concat-list.txt"
    with open(list_file, "w") as f:
        for t in clips:
            f.write(f"file '{Path(t['local_video']).resolve()}'\n")

    cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy",
           str(output_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print("  ⚠️  ffmpeg -c copy failed, trying with re-encode...")
        cmd_re = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
                  "-c:v", "libx264", "-preset", "fast", "-crf", "23", "-c:a", "aac",
                  str(output_path)]
        result2 = subprocess.run(cmd_re, capture_output=True, text=True)
        if result2.returncode != 0:
            print(f"  ✗ ffmpeg re-encode also failed:\n{result2.stderr[-500:]}")
            return

    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"[Concat] Done: {output_path} ({size_mb:.1f} MB)\n")


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--slides", required=True, help="directory containing slide PNGs")
    parser.add_argument("--output", required=True, help="output directory for MP4 clips")
    parser.add_argument("--concat", default=None, help="path for final concatenated MP4 (optional)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"model name (default: {DEFAULT_MODEL})")
    parser.add_argument("--max-price-per-sec", type=float, default=DEFAULT_MAX_PRICE_PER_SEC,
                        help=f"abort if model actual price exceeds this USD/s "
                             f"(default {DEFAULT_MAX_PRICE_PER_SEC} USD/s)")
    parser.add_argument("--prompt", default=None, help="animation prompt (default: built-in slide-loop template)")
    parser.add_argument("--prompt-map", default=None, help="JSON file mapping slide filename -> prompt")
    parser.add_argument("--image-url-map", default=None,
                        help="JSON file mapping slide filename -> public image URL (skips base64 encode)")
    parser.add_argument("--max-width", type=int, default=1280,
                        help="downscale slides to this width before base64 upload (default 1280)")
    parser.add_argument("--resolution", default="720p",
                        choices=["480p", "720p", "720p-SR", "1080p-SR", "1440p-SR"],
                        help="output resolution (default 720p)")
    parser.add_argument("--duration", type=int, default=5, help="clip duration in seconds (4-15, default 5)")
    parser.add_argument("--ratio", default="adaptive", help="aspect ratio (default adaptive)")
    parser.add_argument("--bitrate-mode", default="standard", choices=["standard", "high"])
    parser.add_argument("--generate-audio", action="store_true", help="generate synchronized audio")
    parser.add_argument("--seed", type=int, default=-1, help="seed (-1 = random)")
    parser.add_argument("--watermark", action="store_true", help="add AtlasCloud watermark")
    parser.add_argument("--print-prompt", action="store_true",
                        help="print the prompt that would be sent, then exit")
    args = parser.parse_args()

    if args.print_prompt:
        print(args.prompt or build_slide_prompt(args.duration, args.generate_audio))
        return

    api_key = os.environ.get("ATLASCLOUD_API_KEY")
    if not api_key:
        sys.exit("Error: ATLASCLOUD_API_KEY env var not set.")
    api_key = api_key.strip()

    enforce_price_gate(api_key, args.model, args.max_price_per_sec)

    prompt = args.prompt or build_slide_prompt(args.duration, args.generate_audio)

    slides_dir = Path(args.slides)
    if not slides_dir.is_dir():
        sys.exit(f"Error: slides directory not found: {slides_dir}")

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    state_path = output_dir / STATE_FILE

    slide_files = sorted(slides_dir.glob("*.png"))
    if not slide_files:
        sys.exit(f"Error: no PNG files found in {slides_dir}")

    print(f"\n{'='*60}")
    print(f"atlascloud-batch-animate  |  model: {args.model}")
    print(f"  slides: {slides_dir} ({len(slide_files)} PNGs)")
    print(f"  output: {output_dir}")
    print(f"  concat: {args.concat or '(skip)'}")
    print(f"  resolution: {args.resolution} | duration: {args.duration}s | audio: "
          f"{'on' if args.generate_audio else 'off'}")
    print(f"{'='*60}\n")

    tasks = load_state(state_path)
    existing = {t["slide"]: t for t in tasks}
    for sf in slide_files:
        if sf.name not in existing:
            tasks.append({
                "slide": sf.name,
                "local_path": str(sf.resolve()),
                "img_url": None,
                "img_kind": None,
                "job_id": None,
                "status": None,
                "video_url": None,
                "local_video": None,
            })
    save_state(state_path, tasks)

    url_map = {}
    if args.image_url_map:
        url_map = json.loads(Path(args.image_url_map).read_text())
        print(f"Image URL map loaded: {len(url_map)} slides")
        for t in tasks:
            if not t.get("img_url") and t["slide"] in url_map:
                t["img_url"] = url_map[t["slide"]]
                t["img_kind"] = "url"
        save_state(state_path, tasks)

    prompt_map = {}
    if args.prompt_map:
        prompt_map = json.loads(Path(args.prompt_map).read_text())
        print(f"Prompt map loaded: {len(prompt_map)} slides\n")

    phase_encode(tasks, state_path, args.max_width)
    phase_run(tasks, state_path, api_key, args.model, prompt, prompt_map,
              duration=args.duration, resolution=args.resolution, ratio=args.ratio,
              bitrate_mode=args.bitrate_mode, generate_audio=args.generate_audio, seed=args.seed)
    phase_download(tasks, state_path, output_dir, api_key)

    if args.concat:
        phase_concat(tasks, Path(args.concat))

    succeeded = sum(1 for t in tasks if t.get("local_video"))
    failed = sum(1 for t in tasks if t.get("status") in (*FAIL_STATUSES, "SUBMIT_FAILED"))
    print(f"{'='*60}")
    print(f"COMPLETE: {succeeded}/{len(tasks)} clips generated")
    if failed:
        print(f"  ⚠️  {failed} failed — see {state_path} for details")
    if args.concat and Path(args.concat).exists():
        print(f"  Final video: {args.concat}")
    print(f"  State: {state_path}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
