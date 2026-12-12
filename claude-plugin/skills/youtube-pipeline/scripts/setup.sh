#!/usr/bin/env bash
# setup.sh — Environment checker and on-demand dependency installer for youtube-pipeline
#
# Usage:
#   sh scripts/setup.sh check              # Check all local tools & env vars (default)
#   sh scripts/setup.sh deps               # Install core Python deps (pillow)
#   sh scripts/setup.sh deps deck          # Install NotebookLM CLI + pillow (Phase 3)
#   sh scripts/setup.sh deps srt           # Create .venv-srt and install stable-ts (Phase 4)
#   sh scripts/setup.sh deps all           # Install core + deck + srt Python deps

set -euo pipefail

CMD="${1:-check}"
shift || true

check_cmd() {
    local bin="$1"
    local label="$2"
    if command -v "$bin" >/dev/null 2>&1; then
        printf "  [OK]      %-18s (%s)\n" "$label" "$(command -v "$bin")"
    else
        printf "  [MISSING] %-18s\n" "$label"
    fi
}

do_check() {
    echo "=== YouTube Pipeline Environment Check ==="
    echo ""
    echo "Core (Phase 1-2):"
    check_cmd git "git"
    check_cmd python3 "python3"
    if command -v python3 >/dev/null 2>&1; then
        echo "            $(python3 --version 2>&1)"
    fi

    echo ""
    echo "Deck & Watermark (Phase 3):"
    check_cmd notebooklm "notebooklm CLI"
    check_cmd pdftoppm "pdftoppm (poppler)"
    if python3 -c "import PIL" >/dev/null 2>&1; then
        printf "  [OK]      %-18s\n" "Python Pillow"
    else
        printf "  [MISSING] %-18s (run: sh scripts/setup.sh deps)\n" "Python Pillow"
    fi

    echo ""
    echo "SRT Transcription (Phase 4):"
    if [[ -x ".venv-srt/bin/python" ]] && .venv-srt/bin/python -c "import stable_whisper" >/dev/null 2>&1; then
        printf "  [OK]      %-18s (.venv-srt)\n" "stable-ts"
    elif python3 -c "import stable_whisper" >/dev/null 2>&1; then
        printf "  [OK]      %-18s (global python)\n" "stable-ts"
    else
        printf "  [MISSING] %-18s (run: sh scripts/setup.sh deps srt)\n" "stable-ts"
    fi

    echo ""
    echo "Animation & Auto-Edit (Phase 4.5 & 5):"
    check_cmd ffmpeg "ffmpeg"
    check_cmd ffprobe "ffprobe"
    if command -v ffmpeg >/dev/null 2>&1; then
        if ffmpeg -hide_banner -filters 2>/dev/null | grep -q " subtitles "; then
            printf "  [OK]      %-18s (supports --burn-subtitles)\n" "ffmpeg libass"
        else
            printf "  [INFO]    %-18s (no libass; clean master.mp4 still works)\n" "ffmpeg libass"
        fi
    fi
    if [[ -n "${ATLASCLOUD_API_KEY:-}" ]]; then
        printf "  [OK]      %-18s (set)\n" "ATLASCLOUD_API_KEY"
    else
        printf "  [MISSING] %-18s (export ATLASCLOUD_API_KEY=apikey-...)\n" "ATLASCLOUD_API_KEY"
    fi
    echo ""
}

install_core() {
    echo "▶ Installing core Python packages (pillow)..."
    python3 -m pip install --upgrade pillow
}

install_deck() {
    echo "▶ Installing NotebookLM CLI (notebooklm-py)..."
    python3 -m pip install --upgrade notebooklm-py pillow
    if ! command -v pdftoppm >/dev/null 2>&1; then
        echo "  NOTE: pdftoppm not found. On macOS run: brew install poppler"
    fi
    echo "  Next: run 'notebooklm login' to authenticate your Google account."
}

install_srt() {
    echo "▶ Setting up .venv-srt with stable-ts..."
    if [[ ! -d ".venv-srt" ]]; then
        python3 -m venv .venv-srt
    fi
    .venv-srt/bin/python -m pip install --upgrade pip stable-ts packaging
    echo "  Done. Activate with: source .venv-srt/bin/activate"
}

case "$CMD" in
    check)
        do_check
        ;;
    deps)
        if [[ $# -eq 0 ]]; then
            install_core
        else
            for target in "$@"; do
                case "$target" in
                    core) install_core ;;
                    deck) install_deck ;;
                    srt)  install_srt ;;
                    all)  install_core; install_deck; install_srt ;;
                    *)    echo "Unknown deps target: $target (use: core | deck | srt | all)" >&2; exit 1 ;;
                esac
            done
        fi
        ;;
    *)
        echo "Usage: $0 [check | deps [core|deck|srt|all]]" >&2
        exit 1
        ;;
esac
