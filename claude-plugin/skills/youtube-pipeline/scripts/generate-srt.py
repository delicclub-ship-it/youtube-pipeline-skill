#!/usr/bin/env python3
"""Generate SRT subtitle files from narration audio via Whisper (stable-ts).

Reads language codes, Whisper model name, and initial_prompts from pipeline.config.json.
Subtitle lines are capped at --max-chars visible characters (default 20) by splitting
at punctuation boundaries with char-proportional interpolated timing.

Usage:
    python3 scripts/generate-srt.py ep01
    python3 scripts/generate-srt.py ep01 --language zh-Hant
    python3 scripts/generate-srt.py ep01 --align       # opt-in forced alignment
    python3 scripts/generate-srt.py --all
    python3 scripts/generate-srt.py ep01 --max-chars 18

Inputs:
    <workspace-dir>/<id>-deck-artifacts/audio-<lang>.mp3

Outputs:
    <workspace-dir>/<id>-deck-artifacts/srt-<lang>.srt
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

import stable_whisper

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _config import find_repo_root, get_workspaces_dir, load_config, resolve_deck_dir, resolve_workspace  # noqa: E402

_CFG = load_config()
_SRT_CFG = _CFG.get("srt", {})
AUDIO_FILENAME = "audio-{lang}.mp3"
SRT_FILENAME = "srt-{lang}.srt"
LANGUAGE_CODES = _SRT_CFG.get("language_codes", {
    "zh-Hant": "zh",
    "zh-Hans": "zh",
    "cantonese": "yue",
    "mandarin": "zh",
    "en": "en",
})
INITIAL_PROMPTS = _SRT_CFG.get("initial_prompts", {})
WHISPER_MODEL = _SRT_CFG.get("whisper_model", "large-v3")
ANY_MARKER_RE = re.compile(r"<#\d+(?:\.\d+)?#>")

# Patterns for cleaning script before alignment
_MD_HEADING_RE = re.compile(r'^#{1,6}\s+.*$', re.MULTILINE)
# Visual cues（畫面，...) are NotebookLM slide instructions, not spoken
# (added 2026-09-24; without this --align treats them as speech and fails)
_VISUAL_CUE_RE = re.compile(r'^\s*[（(][畫画]面[，,].*$', re.MULTILINE)
_TIMESTAMP_LINE_RE = re.compile(
    r'^.*\d{1,2}:\d{2}(?::\d{2})?\s*[–—-]\s*\d{1,2}:\d{2}(?::\d{2})?.*$',
    re.MULTILINE
)
_MULTI_NEWLINE_RE = re.compile(r'\n{3,}')
# Blockquote / horizontal-rule / structural lines (no spoken audio)
_BLOCKQUOTE_LINE_RE = re.compile(r'^>\s.*$', re.MULTILINE)
_HR_LINE_RE = re.compile(r'^---+\s*$', re.MULTILINE)
# Trailing metadata blocks: "**Hashtags：**" + tag list (no audio)
_HASHTAG_HEADER_RE = re.compile(r'^\*\*Hashtags[：:]\*\*\s*$', re.MULTILINE)
_HASHTAG_LIST_RE = re.compile(r'^#[^\n]+\s*$', re.MULTILINE)
# Inline markdown emphasis markers (**bold**, *italic*, _under_) — keep text, drop **
_INLINE_BOLD_RE = re.compile(r'\*\*(.+?)\*\*')


def _clean_script_for_alignment(text: str) -> str:
    """Remove markdown headings + chapter timestamp lines that aren't spoken.

    The YT script section includes structural markdown (act headings, chapter
    timestamps, version-history blockquotes, hashtag blocks) that has no
    corresponding audio. Feeding these to the aligner causes mass alignment
    failures. Inline bold markers (**text**) are also stripped since the TTS
    audio never pronounces the asterisks.
    """
    # Remove markdown headings (entire line)
    text = _MD_HEADING_RE.sub('', text)
    # Remove（畫面，...) visual cue lines (NotebookLM instructions, not spoken)
    text = _VISUAL_CUE_RE.sub('', text)
    # Remove chapter timestamp lines like "00:00–01:00" or "Act 1 — Hook（00:00–01:00）"
    text = _TIMESTAMP_LINE_RE.sub('', text)
    # Remove blockquote metadata (version-history notes prefixed with '>')
    text = _BLOCKQUOTE_LINE_RE.sub('', text)
    # Remove horizontal-rule separators ('---')
    text = _HR_LINE_RE.sub('', text)
    # Remove trailing Hashtags header + tag list
    text = _HASHTAG_HEADER_RE.sub('', text)
    text = _HASHTAG_LIST_RE.sub('', text)
    # Strip inline **bold** markers (keep the text inside)
    text = _INLINE_BOLD_RE.sub(r'\1', text)
    # Collapse multiple blank lines
    text = _MULTI_NEWLINE_RE.sub('\n\n', text)
    return text.strip()


class AudioNotFoundError(FileNotFoundError):
    """Raised when expected audio file is missing."""
    pass


class ScriptSectionNotFoundError(LookupError):
    """Raised when YT section for a language is missing in workspace."""
    pass


def _extract_episode_id(ws_path: pathlib.Path, explicit_id: str | None = None) -> str:
    if explicit_id and not explicit_id.endswith(".md"):
        return explicit_id
    m = re.search(r"^id:\s*(\S+)", ws_path.read_text(encoding="utf-8"), re.MULTILINE)
    if m:
        return m.group(1)
    return ws_path.stem.split("-")[0]


def locate_workspace(workspace_id: str) -> pathlib.Path:
    """Find workspace file by ID (e.g. ep01) or path."""
    ws = resolve_workspace(workspace_id)
    if ws is None:
        raise FileNotFoundError(f"Workspace {workspace_id} not found")
    return ws


def get_langs_for_path(ws_path: pathlib.Path) -> list[str]:
    """Return langs present in this workspace's deck-artifacts."""
    ep_id = _extract_episode_id(ws_path)
    deck_dir = resolve_deck_dir(ep_id, ws_path)
    if not deck_dir.is_dir():
        return []
    return sorted(
        p.stem[len("audio-"):]
        for p in deck_dir.glob("audio-*.mp3")
        if p.stem.startswith("audio-")
    )


def discover_workspaces_with_audio() -> list[tuple[pathlib.Path, list[str]]]:
    """Find all workspaces that have at least one audio-*.mp3 file."""
    seen: dict[str, pathlib.Path] = {}
    base = get_workspaces_dir(find_repo_root(), _CFG)
    if not base.is_dir():
        return []
    for ws_path in sorted(base.glob("**/*.md")):
        if ws_path.name.startswith("README") or any("deck-artifacts" in part for part in ws_path.parts):
            continue
        ep_id = _extract_episode_id(ws_path)
        langs = get_langs_for_path(ws_path)
        if not langs:
            continue
        if ep_id not in seen:
            seen[ep_id] = ws_path
    return [(path, get_langs_for_path(path)) for path in seen.values()]


def get_audio_path(workspace_dir: pathlib.Path, lang: str) -> pathlib.Path:
    """Return expected audio path. Raises AudioNotFoundError if missing.

    `lang` is 'cantonese' or 'mandarin'.
    """
    audio_path = workspace_dir / AUDIO_FILENAME.format(lang=lang)
    if not audio_path.exists():
        raise AudioNotFoundError(
            f"Audio file not found for {lang}.\n"
            f"  Expected: {audio_path}\n"
            f"  Manually generate TTS audio from the YT script and save as "
            f"audio-{lang}.mp3 in this directory."
        )
    if audio_path.suffix.lower() != ".mp3":
        raise AudioNotFoundError(
            f"Only .mp3 supported, got: {audio_path.name}"
        )
    return audio_path


def get_clean_script(workspace_path: pathlib.Path, lang: str, episode_id: str | None = None) -> str:
    """Load clean script text (prefers yt-final-{lang}.md, falls back to workspace YT section)."""
    ep_id = _extract_episode_id(workspace_path, episode_id)
    deck_dir = resolve_deck_dir(ep_id, workspace_path)
    yt_final = deck_dir / f"yt-final-{lang}.md"
    if yt_final.is_file():
        clean = ANY_MARKER_RE.sub("", yt_final.read_text(encoding="utf-8"))
        return _clean_script_for_alignment(clean)

    content = workspace_path.read_text(encoding="utf-8")
    m = re.search(
        r"##\s+[^\n]*YT\s+long-form\s+script[^\n]*\n(.*?)(?=\n##\s+|\Z)",
        content,
        re.DOTALL | re.IGNORECASE,
    )
    if not m or not m.group(1).strip():
        raise ScriptSectionNotFoundError(
            f"YT {lang} section not found in {workspace_path.name}"
        )
    clean = ANY_MARKER_RE.sub("", m.group(1).strip())
    return _clean_script_for_alignment(clean)


def get_srt_output_path(workspace_dir: pathlib.Path, lang: str) -> pathlib.Path:
    """Return SRT output path (does not check existence)."""
    return workspace_dir / SRT_FILENAME.format(lang=lang)


def format_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp HH:MM:SS,mmm."""
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds - int(seconds)) * 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


# Subtitle line capping: Whisper's own segmentation ignores display length
# (observed up to 69 chars/line), so lines are re-split to
# max_chars (default 20), preferring punctuation boundaries.
BREAK_AFTER_CHARS = "，。！？；：、…—～）」』》!?;:, "
MIN_CHUNK_CHARS = 6  # don't cut after a break point that yields a tiny chunk


def split_subtitle_text(text: str, max_chars: int = 20) -> list[str]:
    """Split text into display chunks of at most `max_chars` visible chars.

    Prefers breaking after punctuation/space within each window; hard-cuts
    at max_chars when no usable break point exists. Trailing mid-sentence
    separators (，、；) are dropped from chunk ends for display.
    """
    normalized = re.sub(r"\s+", " ", text).strip()
    if not normalized:
        return []
    chunks = []
    i = 0
    while i < len(normalized):
        window = normalized[i : i + max_chars]
        if len(window) < max_chars:  # tail fits in one chunk
            chunks.append(window)
            break
        last_break = max(
            (window.rfind(c) + 1 for c in BREAK_AFTER_CHARS),
            default=0,
        )
        if last_break >= MIN_CHUNK_CHARS:
            chunks.append(window[:last_break])
            i += last_break
        else:
            chunks.append(window)
            i += max_chars
        while i < len(normalized) and normalized[i] == " ":
            i += 1
    return [c for c in (ch.strip().rstrip("，、；,;") for ch in chunks) if c]


def expand_segments(segments, max_chars: int = 20) -> list[tuple[float, float, str]]:
    """Expand stable-ts segments into ≤max_chars subtitle blocks.

    Split segments keep the original [start, end] span; sub-chunk timings
    are interpolated proportionally by visible char count. The last chunk
    always ends exactly at the segment end (no drift accumulation).
    """
    blocks: list[tuple[float, float, str]] = []
    for seg in segments:
        chunks = split_subtitle_text(getattr(seg, "text", ""), max_chars)
        if not chunks:
            continue
        start, end = float(seg.start), float(seg.end)
        counts = [len(c.replace(" ", "")) for c in chunks]
        total = sum(counts) or 1
        dur = max(end - start, 0.0)
        t = start
        for k, (chunk, n) in enumerate(zip(chunks, counts)):
            t_end = end if k == len(chunks) - 1 else t + dur * n / total
            blocks.append((t, t_end, chunk))
            t = t_end
    return blocks


def write_srt(blocks: list[tuple[float, float, str]], path: pathlib.Path) -> int:
    """Write subtitle blocks as an SRT file. Returns block count."""
    lines = [
        f"{idx}\n{format_timestamp(s)} --> {format_timestamp(e)}\n{txt}"
        for idx, (s, e, txt) in enumerate(blocks, 1)
    ]
    path.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    return len(blocks)


def generate_srt_for_language(
    model,
    workspace_path: pathlib.Path,
    lang: str,
    free_mode: bool = False,
    max_chars: int = 20,
    episode_id: str | None = None,
) -> dict:
    """Generate SRT via free transcription (default) or forced alignment (--align)."""
    ep_id = _extract_episode_id(workspace_path, episode_id)
    workspace_dir = resolve_deck_dir(ep_id, workspace_path)

    audio_path = get_audio_path(workspace_dir, lang)
    whisper_lang = LANGUAGE_CODES.get(lang, lang.split("-")[0])

    if free_mode:
        print(f"  [{lang}] Free transcription (language={whisper_lang})...")
        result = model.transcribe(
            str(audio_path),
            language=whisper_lang,
            vad=True,
            initial_prompt=INITIAL_PROMPTS.get(lang, ""),
        )
        mode = "free"
    else:
        clean_script = get_clean_script(workspace_path, lang, ep_id)
        print(f"  [{lang}] Forced alignment (language={whisper_lang})...")
        result = model.align(
            str(audio_path),
            clean_script,
            language=whisper_lang,
            vad=True,
        )
        mode = "align"

    srt_path = get_srt_output_path(workspace_dir, lang)
    blocks = expand_segments(result.segments, max_chars)
    segments = write_srt(blocks, srt_path)

    duration_sec = result.segments[-1].end if result.segments else 0.0

    return {
        "lang": lang,
        "srt_path": srt_path,
        "segments": segments,
        "duration_sec": duration_sec,
        "mode": mode,
        "status": "ok",
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "workspace_id",
        nargs="?",
        help="Episode ID, e.g. ep01 (required unless --all)",
    )
    parser.add_argument(
        "--language",
        default="all",
        help="Language key to process (e.g. zh-Hant, cantonese, mandarin, en, or 'all')",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Batch process all workspaces with audio files present",
    )
    parser.add_argument(
        "--align",
        action="store_true",
        help="Use forced alignment (stable-ts align) instead of default free transcription. "
             "Faster but requires audio + script to share character forms. For Cantonese "
             "this usually fails because Whisper's tokenizer defaults to Mandarin characters "
             "even with language='yue'.",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=20,
        help="Max visible characters per subtitle line (default: 20). Longer segments "
             "are split at punctuation boundaries with proportional timing.",
    )
    args = parser.parse_args()

    if args.all and args.workspace_id:
        parser.error("--all cannot be combined with workspace_id")

    if not args.all and not args.workspace_id:
        parser.error("workspace_id required (or use --all)")

    if args.all:
        candidates = discover_workspaces_with_audio()

        if args.language not in ("all", "both"):
            candidates = [
                (ws_path, [l for l in langs_present if l == args.language])
                for ws_path, langs_present in candidates
            ]
            candidates = [
                (ws_path, langs) for ws_path, langs in candidates if langs
            ]

        if not candidates:
            print("No workspaces with audio files found. Drop audio-*.mp3 into deck-artifacts/ first.")
            return 1

        print(f"Found {len(candidates)} workspace(s) with audio.")
        print(f"Loading Whisper {WHISPER_MODEL} model...")
        model = stable_whisper.load_model(WHISPER_MODEL)
        print("Model loaded.\n")

        all_results = []
        for ws_path, langs_present in candidates:
            ep_id = _extract_episode_id(ws_path)
            print(f"=== {ep_id} ({ws_path.parent.name}) ===")

            for lang in langs_present:
                try:
                    r = generate_srt_for_language(
                        model, ws_path, lang,
                        free_mode=not args.align,
                        max_chars=args.max_chars,
                        episode_id=ep_id,
                    )
                    print(f"  [{lang}] OK [{r['mode']}] {r['segments']} segments -> {r['srt_path'].name}")
                    all_results.append({"workspace": ep_id, **r})
                except Exception as e:
                    print(f"  [{lang}] FAIL: {e}", file=sys.stderr)
                    all_results.append({"workspace": ep_id, "lang": lang, "status": "fail", "reason": str(e)})

        ok = sum(1 for r in all_results if r.get("status") == "ok")
        fail = sum(1 for r in all_results if r.get("status") == "fail")
        print(f"\nBatch complete: {ok} ok, {fail} failed, out of {len(all_results)} total.")
        return 0 if fail == 0 else 1

    try:
        ws_path = locate_workspace(args.workspace_id)
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    ep_id = _extract_episode_id(ws_path, args.workspace_id)
    workspace_dir = resolve_deck_dir(ep_id, ws_path)
    if args.language in ("all", "both"):
        langs = get_langs_for_path(ws_path) or _CFG.get("languages", ["zh-Hant"])
    else:
        langs = [args.language]
    missing_audio = []
    for lang in langs:
        try:
            get_audio_path(workspace_dir, lang)
        except AudioNotFoundError as e:
            missing_audio.append((lang, str(e)))
    if missing_audio:
        for lang, msg in missing_audio:
            print(f"error: [{lang}] {msg}", file=sys.stderr)
        return 1

    print(f"Loading Whisper {WHISPER_MODEL} model (first run downloads model weights)...")
    model = stable_whisper.load_model(WHISPER_MODEL)
    print("Model loaded.")

    results = []
    for lang in langs:
        try:
            r = generate_srt_for_language(
                model, ws_path, lang,
                free_mode=not args.align,
                max_chars=args.max_chars,
                episode_id=ep_id,
            )
            results.append(r)
            print(f"  [{lang}] ✓ {r['segments']} segments → {r['srt_path']}")
        except (AudioNotFoundError, ScriptSectionNotFoundError) as e:
            print(f"  [{lang}] SKIP: {e}", file=sys.stderr)
            results.append({"lang": lang, "status": "skipped", "reason": str(e)})
        except Exception as e:
            print(f"  [{lang}] FAIL: {e}", file=sys.stderr)
            results.append({"lang": lang, "status": "fail", "reason": str(e)})

    # Summary
    print()
    print(f"SRT generation complete for {args.workspace_id}")
    print()
    print(f"  {'Language':<12} | {'Status':<8} | {'Segments':<10} | {'Duration':<10} | File")
    print(f"  {'-'*12} | {'-'*8} | {'-'*10} | {'-'*10} | {'-'*40}")
    for r in results:
        seg = str(r.get("segments", "-"))
        dur = format_timestamp(r["duration_sec"]).split(",", 1)[0] if r.get("duration_sec") else "-"
        path = str(r.get("srt_path", "-"))
        print(f"  {r['lang']:<12} | {r['status']:<8} | {seg:<10} | {dur:<10} | {path}")

    return 0 if all(r["status"] == "ok" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
