#!/usr/bin/env python3
"""Shared configuration and workspace resolution helpers for youtube-pipeline."""
from __future__ import annotations

import json
import pathlib
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "workspaces_dir": "episodes",
    "languages": ["zh-Hant"],
    "default_language": "zh-Hant",
    "script": {
        "word_count_min": 2500,
        "word_count_max": 4500,
        "tts_markers": ["<#0.15#>", "<#0.3#>", "<#0.4#>", "<#0.5#>"],
        "tts_marker_min": 60,
        "tts_marker_max": 160,
        "forbidden_words": [],
        "forbidden_chars_in_tts": ["：", "—"],
    },
    "deck": {
        "language": "zh_Hant",
        "format": "presenter",
        "visual_style": (
            "Clean editorial illustration style. Warm muted palette, soft paper texture, "
            "clear visual metaphors, minimal text (titles and keywords only)."
        ),
        "scene_rules": (
            "Slide 1 is the title cover. Follow the provided scene brief strictly in order, "
            "one scene per slide. Prioritize visual storytelling over bullet lists."
        ),
    },
    "watermark": {
        "text": "",
        "opacity": 0.62,
        "size_ratio": 26,
        "margin_ratio": 60,
        "font": "",
    },
    "animation": {
        "model": "bytedance/seedance-2.0-mini/image-to-video",
        "resolution": "720p",
        "duration": 5,
        "stretch_target_sec": 10.0,
        "max_price_per_sec": 0.02,
    },
    "srt": {
        "whisper_model": "large-v3",
        "language_codes": {
            "zh-Hant": "zh",
            "zh-Hans": "zh",
            "cantonese": "yue",
            "mandarin": "zh",
            "en": "en",
        },
        "initial_prompts": {
            "zh-Hant": "以下是繁體中文的 YouTube 影片口播文稿，請保留正確標點與自然斷句。",
            "zh-Hans": "以下是简体中文的 YouTube 视频口播文稿，请保留正确标点与自然断句。",
            "cantonese": "以下是繁體中文的粵語口播文稿，保留粵語口語字詞與自然斷句。",
            "mandarin": "以下是简体中文的普通话口播文稿，请保留正确标点与自然断句。",
            "en": "This is a YouTube video narration transcript with natural punctuation.",
        },
    },
    "auto_edit": {
        "resolution": "1920x1080",
        "fps": 30,
        "burn_subtitles": False,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


def find_repo_root(start: pathlib.Path | None = None) -> pathlib.Path:
    """Locate project root by walking up from CWD for pipeline.config.json or workspaces dir."""
    cwd = (start or pathlib.Path.cwd()).resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "pipeline.config.json").is_file():
            return candidate
    for candidate in (cwd, *cwd.parents):
        if (candidate / "episodes").is_dir() or (candidate / "production" / "topics").is_dir():
            return candidate
    return cwd


def load_config(repo_root: pathlib.Path | None = None) -> dict[str, Any]:
    root = repo_root or find_repo_root()
    cfg_path = root / "pipeline.config.json"
    if cfg_path.is_file():
        user_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        return _deep_merge(DEFAULT_CONFIG, user_cfg)
    return json.loads(json.dumps(DEFAULT_CONFIG))


def get_workspaces_dir(repo_root: pathlib.Path | None = None, cfg: dict[str, Any] | None = None) -> pathlib.Path:
    root = repo_root or find_repo_root()
    cfg = cfg or load_config(root)
    configured = root / cfg.get("workspaces_dir", "episodes")
    if configured.is_dir():
        return configured
    # Backward-compatible fallback for legacy repo layouts
    legacy = root / "production" / "topics"
    if legacy.is_dir():
        return legacy
    return configured


def resolve_workspace(target: str, repo_root: pathlib.Path | None = None) -> pathlib.Path | None:
    """Resolve an episode ID (e.g. ep01) or direct .md path to the workspace markdown file."""
    p = pathlib.Path(target)
    if p.suffix == ".md" and p.is_file():
        return p.resolve()

    root = repo_root or find_repo_root()
    ws_dir = get_workspaces_dir(root)
    if not ws_dir.is_dir():
        return None

    patterns = [f"**/{target}-*.md", f"**/{target}.md"]
    matches: list[pathlib.Path] = []
    for pat in patterns:
        for m in sorted(ws_dir.glob(pat)):
            if any("deck-artifacts" in part for part in m.parts):
                continue
            matches.append(m)
    if not matches:
        return None
    exact = [m for m in matches if m.stem == target or m.stem.startswith(f"{target}-")]
    return (exact or matches)[0].resolve()


def resolve_deck_dir(workspace_id: str, workspace_path: pathlib.Path) -> pathlib.Path:
    """Return the canonical <id>-deck-artifacts directory adjacent to the workspace file."""
    return workspace_path.parent / f"{workspace_id}-deck-artifacts"
