---
name: youtube-pipeline
description: End-to-end YouTube long-form video production pipeline from episode backlog to master-{lang}.mp4. Covers channel onboarding (Phase 0), script drafting, mechanical and semantic audit, script-final lock gate, NotebookLM split slide deck generation with optional watermarking, AtlasCloud image-to-video slide animation with 2x slow-down stretching, Whisper SRT transcription and ground-truth alignment, YouTube Description generation, and FFmpeg auto-editing via cut-plan.json. Use whenever the user wants to initialize a YouTube content workflow, write or audit a long-form YouTube script, lock a final script (yt-final), generate NotebookLM decks, animate slides, generate or align SRT subtitles, write YouTube captions/descriptions, build a cut-plan, or auto-assemble master.mp4 — even if they only request a single stage of the pipeline.
---

# YouTube Long-Form Production Pipeline

A configurable, human-gated pipeline that takes any episode workspace from `backlog` to an assembled `master-{lang}.mp4`. All channel-specific rules (brand voice, languages, forbidden words, TTS markers, visual style, watermark, paths) live in `pipeline.config.json` at the user's project root — never hardcoded in scripts.

## Execution Conventions

- Always run scripts with `CWD` set to the **user's project root** (where `pipeline.config.json` and `episodes/` live).
- Invoke scripts directly from this skill's `scripts/` directory (e.g., `python3 <skill-dir>/scripts/audit-script.py ...`).
- Read `pipeline.config.json` before drafting or running any phase. If missing, run **Phase 0** first.

## Phase 0: Channel Onboarding (First Run Only)

When `pipeline.config.json` does not exist in the project root, ask 5 concise questions before creating files:
1. Channel name, author persona, and target audience.
2. Output language(s) (e.g., `zh-Hant`, `zh-Hans`, `cantonese`, `mandarin`, `en`, or bilingual).
3. Target word count, TTS pause markers (default `<#0.15#>` `<#0.3#>` `<#0.4#>` `<#0.5#>`), forbidden words, and closing slogan(s).
4. Slide visual style prompt and optional bottom-right watermark text.
5. Workspace directory path (default `episodes/`).

Generate `pipeline.config.json` from `assets/pipeline.config.example.json`, optionally copy `assets/STYLE.example.md` to `STYLE.md` (your channel's replaceable visual style pack — automatically picked up by Phase 3 & Phase 4.5), create the workspaces directory, and offer to scaffold the first episode from `assets/episode-workspace.template.md`.

## Pipeline Map

```text
backlog → researching → drafting → validated → script-final → all_done

Phase 0    Channel onboarding → pipeline.config.json
Phase 1    Research + YT Script + YT Description draft          [audit-script.py]
   🛑 GATE 1: Creator approves content direction
Phase 2    Layer 2 semantic readthrough audit + fixes
Phase 2.5  Lock final script → yt-final-{lang}.md + status: script-final
   ═══ LOCK GATE: Downstream generation requires status: script-final ═══
Phase 3    Scene brief → NotebookLM split decks (pt1 + pt2) + PNGs + optional watermark
   🛑 GATE 2: Notify & confirm before calling NotebookLM
Phase 4    Voiceover (creator TTS/recording) → Whisper SRT → yt-final alignment → YT Description timestamps
Phase 4.5  I2V prompts.json → lint → 🛑 GATE 3 (approve prompts) → AtlasCloud 5s → stretch 10s → 🛑 GATE 4
Phase 5    slide-map → cut-plan.json → 🛑 GATE 5 (review timing) → auto-edit-video.py → master-{lang}.mp4
```

## Non-Negotiable Human Approval Gates

Never skip these gates, even if outputs look clean:

| Gate | Condition | Blocked Until Approved |
|---|---|---|
| **Gate 1 — Direction** | Script passes `audit-script.py` with 0 FAIL; report summary to creator | Phase 2 / downstream |
| **Gate 2 — Script Lock** | Final script saved as `yt-final-{lang}.md` and frontmatter `status: script-final` | Deck generation, voiceover, SRT, animation |
| **Gate 3 — Deck Quota** | Explicit user confirmation before running `run-deck-pipeline.sh` | NotebookLM API execution |
| **Gate 4 — Animation Cost** | `prompts.json` passes `wan-prompt-lint.py` + user approves prompts & price gate (`--max-price-per-sec`) | AtlasCloud batch submission |
| **Gate 5 — Animation QA** | Stretched 10s clips (`-x2`) verified by creator | Master video render |
| **Gate 6 — Cut-Plan QA** | Creator reviews `cut-plan-{lang}.json` time windows | `auto-edit-video.py` |

Additional invariants:
- Never render `master-{lang}.mp4` before animations are finalized (unless the creator explicitly requests a static-slide rough cut).
- Ground truth for SRT alignment and cut-plan is always `yt-final-{lang}.md`, never an earlier draft.
- Never fabricate personal stories — always insert `（等候創作者補充個人故事）` (or equivalent placeholder).
- Commit with explicit paths (e.g. `git add episodes/<id>*`), never `git add -A`.

## Phase-by-Phase Guide & References

Read the matching reference file only when executing that phase:

1. **Phase 1 & 2 (Script & Audit)** — Follow `references/pipeline-phases.md` (Phase 1–2.5) and `references/script-audit-sop.md`.
   - Run mechanical check: `python3 <skill-dir>/scripts/audit-script.py <workspace.md>`
   - Complete Layer 2 semantic readthrough before locking.
2. **Phase 2.5 (Lock Final Script)** — Strip TTS markers into `<id>-deck-artifacts/yt-final-{lang}.md`, commit, and set frontmatter `status: script-final`. Verify lock with `check-script-locked.py <id>`.
3. **Phase 3 (NotebookLM Split Deck)** — Read `references/notebooklm-deck-sop.md`.
   - Prepare `deck-scene-brief-pt1.md` and `deck-scene-brief-pt2.md`, obtain **Gate 3** approval, then run:
     ```bash
     <skill-dir>/scripts/run-deck-pipeline.sh <episode-id>
     ```
4. **Phase 4 (Voiceover, SRT & YouTube Description)** — Read `references/srt-and-caption-sop.md`.
   - Once creator drops `audio-{lang}.mp3` into `<id>-deck-artifacts/`:
     ```bash
     python3 <skill-dir>/scripts/generate-srt.py <episode-id> --language <lang>
     python3 <skill-dir>/scripts/srt-correct.py <deck-dir>/yt-final-<lang>.md <deck-dir>/srt-<lang>.whisper-raw.srt <deck-dir>/srt-<lang>.srt
     ```
   - Target coverage ≥ 95% and 0 alignment problems; scan for > 5s gaps (use `srt-splice-window.py` to patch).
   - Generate the final 9-section YouTube Description with exact SRT timestamps.
5. **Phase 4.5 (Slide Animation)** — Read `references/animation-sop.md`.
   - Draft `prompts.json` → `wan-prompt-lint.py` → **Gate 4** → `atlascloud-batch-animate.py` (720p, 5s, audio off, price gate) → `stretch-animations.py --target-sec 10` → **Gate 5**.
6. **Phase 5 (Auto-Edit Assembly)** — Read `references/auto-edit-sop.md`.
   - Prepare `slide-map-{lang}.json` (strictly in slide order) → `generate-cut-plan.py --id <id> --lang <lang>` → **Gate 6** → `auto-edit-video.py --id <id> --lang <lang>`.
   - Subtitles are **not** hard-burned by default; pass `--burn-subtitles` only if requested.

## Scripts Quick Reference

| Script | Purpose |
|---|---|
| `scripts/setup.sh` | One-command environment check (`check`) & on-demand dependency installer (`deps core\|deck\|srt\|all`) |
| `scripts/_config.py` | Shared loader for `pipeline.config.json` and workspace path resolution |
| `scripts/audit-script.py` | Mechanical script audit (TTS markers, forbidden words, length, script consistency) |
| `scripts/check-script-locked.py` | Enforces `status: script-final` / `all_done` gate before downstream steps |
| `scripts/strip-tts-markers.py` | Strips TTS pause markers and splits script at paragraph midpoint (`pt1`/`pt2`) |
| `scripts/run-deck-pipeline.sh` | 8-step NotebookLM split deck wrapper with style lock, optional watermark, MD5 invariant check |
| `scripts/add-watermark.py` | Adds configurable bottom-right watermark to slide PNGs (auto-detects system fonts) |
| `scripts/generate-srt.py` | Whisper (`stable-ts`) transcription with configurable language and initial prompt |
| `scripts/srt-correct.py` | Aligns raw Whisper SRT against `yt-final-{lang}.md` and reports coverage |
| `scripts/srt-splice-window.py` | Splices re-transcribed window into an SRT to repair Whisper drop-out gaps |
| `scripts/wan-prompt-lint.py` | Validates I2V `prompts.json` against safe motion rules and loop duration |
| `scripts/atlascloud-batch-animate.py` | Resumable AtlasCloud I2V batch runner with built-in `--max-price-per-sec` guard |
| `scripts/stretch-animations.py` | Smoothly slows 5s clips to 10s via FFmpeg `setpts` (+ optional `--delete-source`) |
| `scripts/generate-cut-plan.py` | Maps `yt-final`, `slide-map`, and `srt` into a time-coded `cut-plan-{lang}.json` |
| `scripts/auto-edit-video.py` | Renders `master-{lang}.mp4` from `cut-plan-{lang}.json` via FFmpeg |

## Prerequisites (Skills, Apps & CLI)

- **Required prerequisite skills**: None (this skill is self-contained).
- **Optional companion skills**:
  - `delicclub-ship-it/llm-wiki-skill` — maintain a persistent research Wiki to feed Phase 1 scripting.
  - `lemomo-ai/lemo-opuscar` — 99 code-rendered film styles, ideal for turning 30–60s highlights from your long-form episode into vertical IG Reels / YouTube Shorts (keep long-form episodes on the built-in NotebookLM + AtlasCloud path).
  - `heygen-com/hyperframes` — add chapter progress bars or motion overlays on top of `master-{lang}.mp4`.

| Tool / App / Env | Required For | Install Hint (macOS) |
|---|---|---|
| Git + Python 3.10+ (`Pillow` for watermark) | Core scripts & watermarking | `brew install git python && pip install pillow` |
| `notebooklm` CLI (logged in) + `pdftoppm` (`poppler`) | Phase 3 slide deck generation | `pip install notebooklm-py && brew install poppler` |
| Voiceover app / TTS (e.g., MiniMax, ElevenLabs, or mic) | Phase 4 `audio-{lang}.mp3` | Creator exports manually into deck-artifacts |
| `stable-ts` (Whisper) in dedicated `.venv-srt` | Phase 4 SRT transcription | `python3 -m venv .venv-srt && pip install stable-ts` |
| AtlasCloud account + `ATLASCLOUD_API_KEY` env var | Phase 4.5 slide animation | `export ATLASCLOUD_API_KEY="apikey-..."` |
| `ffmpeg` & `ffprobe` (`libass` build for `--burn-subtitles`) | Phase 4.5 stretching & Phase 5 auto-edit | `brew install ffmpeg` |
| Optional NLE (CapCut / DaVinci Resolve / Premiere) | Post-master styling, BGM, custom subtitles | Optional |
