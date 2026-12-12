#!/usr/bin/env bash
# run-deck-pipeline.sh — NotebookLM split slide deck wrapper (config-driven)
#
# Usage:
#   run-deck-pipeline.sh <episode-id> [--lang zh-Hant] [--output-dir <dir>]
#
# Reads visual_style, scene_rules, deck.language, and watermark.text from
# pipeline.config.json at the project root.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

EPISODE_ID="${1:-}"
if [[ -z "$EPISODE_ID" ]]; then
    echo "Usage: $0 <episode-id> [--lang <lang>] [--output-dir <dir>]" >&2
    exit 1
fi
shift

LANG_ARG=""
OUTPUT_DIR_ARG=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --lang)
            LANG_ARG="${2:?--lang requires a value}"
            shift 2
            ;;
        --output-dir)
            OUTPUT_DIR_ARG="${2:?--output-dir requires a directory}"
            shift 2
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 1
            ;;
    esac
done

# Resolve workspace, config values, and lock gate via _config.py
eval "$(python3 - "$SCRIPT_DIR" "$EPISODE_ID" "$LANG_ARG" <<'PY'
import pathlib, re, shlex, sys
sys.path.insert(0, sys.argv[1])
from _config import find_repo_root, load_config, resolve_deck_dir, resolve_workspace

ep_id, lang_arg = sys.argv[2], sys.argv[3]
root = find_repo_root()
cfg = load_config(root)
lang = lang_arg or cfg.get("default_language", "zh-Hant")
ws = resolve_workspace(ep_id, root)
if ws is None:
    print(f"echo 'ERROR: Workspace not found for {ep_id}' >&2; exit 1")
    sys.exit(0)
deck_dir = resolve_deck_dir(ep_id, ws)
deck_cfg = cfg.get("deck", {})
wm_cfg = cfg.get("watermark", {})
visual_style = deck_cfg.get("visual_style", "")
# If project root defines STYLE.md with a `## Visual Prompt` section, prefer it
style_md = root / "STYLE.md"
if style_md.is_file():
    m = re.search(r"##\s+Visual\s+Prompt\s*\n(.*?)(?=\n##\s+|\Z)", style_md.read_text(encoding="utf-8"), re.DOTALL | re.IGNORECASE)
    if m and m.group(1).strip():
        visual_style = m.group(1).strip()
print(f"WORKSPACE={shlex.quote(str(ws))}")
print(f"SOURCE_DECK_DIR={shlex.quote(str(deck_dir))}")
print(f"SCRIPT_LANG={shlex.quote(lang)}")
print(f"NLM_LANG={shlex.quote(deck_cfg.get('language', 'zh_Hant'))}")
print(f"NLM_FORMAT={shlex.quote(deck_cfg.get('format', 'presenter'))}")
print(f"VISUAL_STYLE={shlex.quote(visual_style)}")
print(f"SCENE_RULES={shlex.quote(deck_cfg.get('scene_rules', ''))}")
print(f"WATERMARK_TEXT={shlex.quote(wm_cfg.get('text', ''))}")
PY
)"

# Gate: enforce script-final / all_done
python3 "$SCRIPT_DIR/check-script-locked.py" "$WORKSPACE"

DECK_DIR="${OUTPUT_DIR_ARG:-$SOURCE_DECK_DIR}"
mkdir -p "$DECK_DIR"
DECK_DIR="$(cd "$DECK_DIR" && pwd)"
SOURCE_DECK_DIR="$(cd "$SOURCE_DECK_DIR" && pwd)"

echo "Workspace: $WORKSPACE"
echo "Deck dir:  $DECK_DIR"
echo "Language:  $SCRIPT_LANG (NotebookLM: $NLM_LANG)"
echo ""

# Step 1: Split yt-final into pt1/pt2 and merge scene briefs
echo "Step 1: Split yt-final-${SCRIPT_LANG}.md into pt1/pt2..."
YTF="$SOURCE_DECK_DIR/yt-final-${SCRIPT_LANG}.md"
if [[ ! -f "$YTF" ]]; then
    echo "ERROR: $YTF not found. Lock yt-final-${SCRIPT_LANG}.md first." >&2
    exit 1
fi

DIR1="$DECK_DIR/slide-images-${SCRIPT_LANG}-1"
DIR2="$DECK_DIR/slide-images-${SCRIPT_LANG}-2"
mkdir -p "$DIR1" "$DIR2"

python3 - "$SCRIPT_DIR" "$YTF" "$DECK_DIR" "$SCRIPT_LANG" <<'PY'
import importlib.util, pathlib, sys
script_dir = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("strip_mod", script_dir / "strip-tts-markers.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

ytf = pathlib.Path(sys.argv[2])
base = pathlib.Path(sys.argv[3])
lang = sys.argv[4]

text = mod.strip_tts_markers(ytf.read_text(encoding="utf-8"))
split_anchor = ytf.parent / "deck-split-anchor.txt"
if split_anchor.exists():
    anchor = split_anchor.read_text(encoding="utf-8").strip()
    if text.count(anchor) != 1:
        raise SystemExit("ERROR: deck-split-anchor.txt must match exactly once in yt-final")
    idx = text.index(anchor)
    pt1, pt2 = text[:idx].strip(), text[idx:].strip()
else:
    pt1, pt2 = mod.split_at_midpoint(text)

for n, part in ((1, pt1), (2, pt2)):
    brief = ytf.parent / f"deck-scene-brief-pt{n}.md"
    if brief.exists():
        source = "# Scene Brief\n\n" + brief.read_text(encoding="utf-8").strip() + "\n\n# Narration Script\n\n" + part
    else:
        source = part
    out = base / f"slide-images-{lang}-{n}" / f"yt-clean-{lang}-pt{n}.md"
    out.write_text(source + "\n", encoding="utf-8")
print(f"  pt1: {len(pt1)} chars, pt2: {len(pt2)} chars")
PY

# Step 2: Create NotebookLM notebook
echo "Step 2: Create NotebookLM notebook..."
NOTEBOOK_OUTPUT=$(notebooklm create "${EPISODE_ID} PPT (${SCRIPT_LANG})" 2>&1)
NOTEBOOK_ID=$(echo "$NOTEBOOK_OUTPUT" | grep -oE 'Created notebook: [a-f0-9-]+' | awk '{print $3}')
if [[ -z "$NOTEBOOK_ID" ]]; then
    echo "ERROR: Failed to create notebook" >&2
    echo "$NOTEBOOK_OUTPUT" >&2
    exit 1
fi
echo "  Notebook: $NOTEBOOK_ID"
notebooklm use "$NOTEBOOK_ID" > /dev/null

# Step 3: Upload sources
echo "Step 3: Upload pt1 + pt2 sources..."
cd "$DECK_DIR"
PT1_SRC_OUTPUT=$(notebooklm source add "slide-images-${SCRIPT_LANG}-1/yt-clean-${SCRIPT_LANG}-pt1.md" 2>&1)
PT1_SRC_ID=$(echo "$PT1_SRC_OUTPUT" | grep -oE 'Added source: [a-f0-9-]+' | awk '{print $3}')
PT2_SRC_OUTPUT=$(notebooklm source add "slide-images-${SCRIPT_LANG}-2/yt-clean-${SCRIPT_LANG}-pt2.md" 2>&1)
PT2_SRC_ID=$(echo "$PT2_SRC_OUTPUT" | grep -oE 'Added source: [a-f0-9-]+' | awk '{print $3}')
echo "  pt1 source: $PT1_SRC_ID"
echo "  pt2 source: $PT2_SRC_ID"

# Step 4: Build descriptions & generate in parallel
PT1_DESC="Part 1: Opening hook and first half of key points. Generate ~20 slides.\n\nVISUAL STYLE: ${VISUAL_STYLE}\n\n${SCENE_RULES}"
PT2_DESC="Part 2: Second half of key points and closing. Generate ~20 slides.\n\nVISUAL STYLE: ${VISUAL_STYLE}\n\n${SCENE_RULES}"

if [[ -f "$SOURCE_DECK_DIR/deck-scene-brief-pt1.md" ]]; then
    PT1_INDEX=$(grep '^## ' "$SOURCE_DECK_DIR/deck-scene-brief-pt1.md" | sed 's/^## //' || true)
    [[ -n "$PT1_INDEX" ]] && PT1_DESC="${PT1_DESC}\n\nSlide list (in order):\n${PT1_INDEX}"
fi
if [[ -f "$SOURCE_DECK_DIR/deck-scene-brief-pt2.md" ]]; then
    PT2_INDEX=$(grep '^## ' "$SOURCE_DECK_DIR/deck-scene-brief-pt2.md" | sed 's/^## //' || true)
    [[ -n "$PT2_INDEX" ]] && PT2_DESC="${PT2_DESC}\n\nSlide list (in order):\n${PT2_INDEX}"
fi

echo "Step 4: Generate deck-1 and deck-2 in parallel..."
DECK1_TMP=$(mktemp)
DECK2_TMP=$(mktemp)
trap 'rm -f "$DECK1_TMP" "$DECK2_TMP"' EXIT

notebooklm generate slide-deck "$(printf '%b' "$PT1_DESC")" \
    --format "$NLM_FORMAT" --language "$NLM_LANG" -s "$PT1_SRC_ID" --retry 5 > "$DECK1_TMP" 2>&1 &
PID1=$!
notebooklm generate slide-deck "$(printf '%b' "$PT2_DESC")" \
    --format "$NLM_FORMAT" --language "$NLM_LANG" -s "$PT2_SRC_ID" --retry 5 > "$DECK2_TMP" 2>&1 &
PID2=$!
wait "$PID1" "$PID2"

DECK1_ID=$(grep -oE 'Started: [a-f0-9-]+' "$DECK1_TMP" | awk '{print $2}' | head -1)
DECK2_ID=$(grep -oE 'Started: [a-f0-9-]+' "$DECK2_TMP" | awk '{print $2}' | head -1)
if [[ -z "$DECK1_ID" || -z "$DECK2_ID" ]]; then
    echo "ERROR: Failed to extract artifact IDs" >&2
    cat "$DECK1_TMP" "$DECK2_TMP" >&2
    exit 1
fi
echo "  deck-1 artifact: $DECK1_ID"
echo "  deck-2 artifact: $DECK2_ID"

# Step 5: Wait in parallel
echo "Step 5: Waiting for NotebookLM generation..."
notebooklm artifact wait "$DECK1_ID" --timeout 900 &
W1=$!
notebooklm artifact wait "$DECK2_ID" --timeout 900 &
W2=$!
wait "$W1" "$W2"

# Step 6: Download PDF + PPTX by explicit artifact ID
echo "Step 6: Downloading PDF + PPTX..."
PDF1="slide-images-${SCRIPT_LANG}-1/deck-${SCRIPT_LANG}-1.pdf"
PPTX1="slide-images-${SCRIPT_LANG}-1/deck-${SCRIPT_LANG}-1.pptx"
PDF2="slide-images-${SCRIPT_LANG}-2/deck-${SCRIPT_LANG}-2.pdf"
PPTX2="slide-images-${SCRIPT_LANG}-2/deck-${SCRIPT_LANG}-2.pptx"

notebooklm download slide-deck "$PDF1" -a "$DECK1_ID"
notebooklm download slide-deck "$PPTX1" --format pptx -a "$DECK1_ID"
notebooklm download slide-deck "$PDF2" -a "$DECK2_ID"
notebooklm download slide-deck "$PPTX2" --format pptx -a "$DECK2_ID"

# Step 7: Extract PNGs + optional watermark
echo "Step 7: Extracting slide PNGs..."
pdftoppm -png -r 150 "$PDF1" "slide-images-${SCRIPT_LANG}-1/slide"
pdftoppm -png -r 150 "$PDF2" "slide-images-${SCRIPT_LANG}-2/slide"

if [[ -n "$WATERMARK_TEXT" ]]; then
    echo "  Applying watermark: $WATERMARK_TEXT"
    python3 "$SCRIPT_DIR/add-watermark.py" \
        "slide-images-${SCRIPT_LANG}-1" "slide-images-${SCRIPT_LANG}-2" \
        --text "$WATERMARK_TEXT"
fi

# Step 8: Post-generation invariants check
echo "Step 8: Checking invariants (MD5 & slide counts)..."
MD5_1=$(md5 -q "$PDF1" 2>/dev/null || md5sum "$PDF1" | awk '{print $1}')
MD5_2=$(md5 -q "$PDF2" 2>/dev/null || md5sum "$PDF2" | awk '{print $1}')
if [[ "$MD5_1" == "$MD5_2" ]]; then
    echo "ERROR: deck-1 and deck-2 have identical MD5 ($MD5_1). NotebookLM mixed sources — delete notebook and retry." >&2
    exit 1
fi

CNT1=$(ls "slide-images-${SCRIPT_LANG}-1"/slide-*.png 2>/dev/null | wc -l | tr -d ' ')
CNT2=$(ls "slide-images-${SCRIPT_LANG}-2"/slide-*.png 2>/dev/null | wc -l | tr -d ' ')
echo "Done: pt1=${CNT1} PNGs, pt2=${CNT2} PNGs (MD5 verified distinct)."
