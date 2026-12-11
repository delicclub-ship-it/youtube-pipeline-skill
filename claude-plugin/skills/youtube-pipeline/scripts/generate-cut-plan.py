#!/usr/bin/env python3
"""Generate time-coded cut-plan-{lang}.json (yt-final <-> slide-map <-> SRT).

Aligns chapter anchors in yt-final-{lang}.md against SRT cues via difflib,
then distributes time windows across slides defined in slide-map-{lang}.json.
Automatically prefers stretched `-x2` animation clips over raw clips or static PNGs.

Usage:
    python3 scripts/generate-cut-plan.py --id ep01 --lang zh-Hant
    python3 scripts/generate-cut-plan.py --id ep01 --lang zh-Hant \
        --part2-start-chapter "Chapter 4"
    python3 scripts/generate-cut-plan.py --id ep01 --lang zh-Hant \
        [--artifacts-dir DIR] [--slide-map PATH] [--out PATH]
"""
import argparse
import bisect
import difflib
import json
import pathlib
import re
import subprocess
import sys
import unicodedata

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
from _config import find_repo_root, load_config, resolve_deck_dir, resolve_workspace

REPO = find_repo_root()


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[^\w]", "", text, flags=re.UNICODE).lower()


def parse_srt(path) -> list:
    raw = pathlib.Path(path).read_text(encoding="utf-8")
    cues = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        tline = next((l for l in lines if "-->" in l), None)
        if not tline:
            continue
        m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->", tline)
        idx = lines.index(tline)
        text = " ".join(lines[idx + 1:])
        start = (int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
                 + int(m[4]) / 1000)
        cues.append({"start": start, "text": text})
    return cues


def parse_chapters(yt_final_text: str) -> list:
    """解析 `### 📍 章節 timestamps` block。

    回傳 [{"time": secs, "marker": str}, ...]。淨係收 `MM:SS 內文` 行；
    If '：' is present, use the prefix as chapter marker; otherwise
    就成句做 marker。Block 到下一個 `##`/`###` heading 為止。
    """
    chapters = []
    in_block = False
    for line in yt_final_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") and "章節" in stripped:
            in_block = True
            continue
        if in_block and stripped.startswith("#"):
            break
        if not in_block or not stripped:
            continue
        m = re.match(r"(\d+):(\d+)\s+(.+)", stripped)
        if not m:
            continue
        title, sep, anchor = m[3].partition("：")
        if not sep:
            title, sep, anchor = m[3].partition(":")
        title = title.strip()
        chapters.append({
            "time": int(m[1]) * 60 + int(m[2]),
            # title 係 slide-map 用嘅章節名稱；冒號後如有句子，先係實際
            # 口播錨點。兩者分開，先可兼容「第一把鑰匙：好，第一把……」。
            "marker": title or m[3].strip(),
            "anchor": anchor.strip() or title or m[3].strip(),
        })
    return chapters


def strip_scene_cues(body: str) -> str:
    """剔走（畫面，...) 生圖指示行——唔係口播內容。"""
    return "\n".join(
        l for l in body.splitlines() if not l.strip().startswith("（畫面")
    )


def split_sentences(body: str) -> list:
    body = strip_scene_cues(body)
    text = re.sub(r"\s+", "", body)
    return [normalize(c) for c in re.split(r"[。！？!?]", text) if c]


def build_alignment(sentences: list, cues: list):
    """劇本句 stream ↔ SRT cue stream 全局 char-level 對齊（同序）。"""
    sent_offsets, acc = [], 0
    for s in sentences:
        sent_offsets.append(acc)
        acc += len(s)
    cue_offsets, cue_stream, acc2 = [], "", 0
    for c in cues:
        n = normalize(c["text"])
        cue_offsets.append((acc2, acc2 + len(n)))
        cue_stream += n
        acc2 = len(cue_stream)
    sm = difflib.SequenceMatcher(None, "".join(sentences), cue_stream,
                                 autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size > 0]
    return sent_offsets, cue_offsets, blocks


def script_char_to_cue(pos: int, blocks: list, cue_offsets: list) -> int:
    mapped = None
    for b in blocks:
        if b.a <= pos < b.a + b.size:
            mapped = b.b + (pos - b.a)
            break
        if b.a + b.size <= pos:
            mapped = b.b + b.size
    if mapped is None:
        mapped = 0
    starts = [s for s, _e in cue_offsets]
    return max(bisect.bisect_right(starts, mapped) - 1, 0)


def lerp_time(prev_sent: int, prev_t: float, next_sent: int, next_t: float,
              target_sent: int) -> float:
    if next_sent <= prev_sent:
        return next_t
    frac = (target_sent - prev_sent) / (next_sent - prev_sent)
    frac = min(max(frac, 0.0), 1.0)
    return prev_t + (next_t - prev_t) * frac


def extract_yt_final_body(md_text: str) -> str:
    """剝走 frontmatter，回傳 yt-final-{lang}.md 正文（整個檔案已經係
    定稿正文，唔再需要由 workspace 主檔切 section）。"""
    text = md_text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            text = parts[2]
    return text


def build_plan(yt_final_text: str, artifacts_dir, slide_map,
               parts: dict, part2_start_chapter: str, lang: str) -> dict:
    """parts: {"1": {"audio": str, "srt": str, "duration": float},
                "2": {...}}（"2" 可能唔存在 = 單 part）。"""
    body = extract_yt_final_body(yt_final_text)
    chapters = parse_chapters(body)
    if not chapters:
        raise SystemExit("[cut-plan] FAIL: 搵唔到「章節 timestamps」block")

    body_after_ts = (body.split("章節 timestamps", 1)[-1]
                     if "章節 timestamps" in body else body)
    # 章節時間碼係 metadata，唔係口播；保留佢會令章節 marker 誤中自己，
    # 而同 SRT 對齊時一律落到第一個 cue（即所有 slide 都由 0 秒開始）。
    body_after_ts = "\n".join(
        line for line in body_after_ts.splitlines()
        if not re.match(r"^\s*\d{1,2}:\d{2}\s+.+$", line)
    )
    sentences = split_sentences(re.sub(r"```.*?```", "", body_after_ts,
                                       flags=re.DOTALL))

    plan = {"id": None, "lang": None, "audio": {}, "srt": {},
            "durations": {}, "windows": {}, "warnings": []}

    # 章節錨：單調掃描搵每個章節 marker 喺句子流嘅位置
    anchors = {}
    search_from = 0
    for ch in chapters:
        mk = normalize(ch["anchor"])
        hit = None
        for i in range(search_from, len(sentences)):
            if sentences[i].startswith(mk):
                hit = i
                break
        if hit is None:
            for i in range(search_from, len(sentences)):
                if mk in sentences[i]:
                    hit = i
                    break
        if hit is None:
            plan["warnings"].append(
                f"章節「{ch['marker']}」喺劇本搵唔到錨句（用鄰近錨點插值）")
            continue
        anchors[ch["marker"]] = hit
        search_from = hit + 1

    # Part 邊界
    part2_start = len(sentences)
    if "2" in parts:
        if not part2_start_chapter:
            raise SystemExit(
                "[cut-plan] FAIL: 有 audio-{lang}2.mp3 但未指定 "
                "--part2-start-chapter (required when splitting audio across 2 parts,"
                "要人手話低第二段配音由邊個章節開始）")
        if part2_start_chapter not in anchors:
            raise SystemExit(
                f"[cut-plan] FAIL: --part2-start-chapter "
                f"「{part2_start_chapter}」喺章節錨搵唔到（睇下係咪打錯字，"
                f"或者呢個章節冇匹配到句子）")
        part2_start = anchors[part2_start_chapter]

    part_ranges = {"1": (0, part2_start)}
    if "2" in parts:
        part_ranges["2"] = (part2_start, len(sentences))

    for part_s, (lo, hi) in part_ranges.items():
        dur = parts[part_s]["duration"]
        cues = parse_srt(pathlib.Path(artifacts_dir) / parts[part_s]["srt"])
        sent_offsets, cue_offsets, blocks = build_alignment(sentences, cues)

        def exact_time(i: int) -> float:
            cue_i = script_char_to_cue(sent_offsets[i], blocks, cue_offsets)
            return cues[cue_i]["start"]

        part_chapters = [ch for ch in chapters
                         if ch["marker"] in anchors
                         and lo <= anchors[ch["marker"]] < hi]
        knots = [(lo, exact_time(min(lo, len(sentences) - 1)))]
        for ch in part_chapters:
            knots.append((anchors[ch["marker"]], exact_time(anchors[ch["marker"]])))
        knots.append((hi, dur))
        knots.sort()
        dedup = []
        for k in knots:
            if not dedup or k[0] != dedup[-1][0]:
                dedup.append(k)
        knots = dedup
        knot_sents = [k[0] for k in knots]

        def time_at(sent_idx: int, exact_for: str) -> tuple:
            if exact_for in anchors and sent_idx == anchors[exact_for]:
                return exact_time(anchors[exact_for]), "exact"
            for (s0, t0), (s1, t1) in zip(knots, knots[1:]):
                if s0 <= sent_idx < s1 or (s1 == knots[-1][0] and sent_idx >= s1):
                    return lerp_time(s0, t0, s1, t1, sent_idx), "approx"
            return dur, "approx"

        # 有一條完整配音但有兩套 deck 時，兩套 slide 都屬同一條時間軸；
        # asset_part 只決定要讀哪個動畫／PNG 目錄，唔代表第二條 audio。
        map_parts = ([(asset_part, entries)
                      for asset_part, entries in slide_map["parts"].items()]
                     if len(parts) == 1
                     else [(part_s, slide_map["parts"][part_s])])
        sm_part = [dict(entry, asset_part=asset_part)
                   for asset_part, entries in map_parts for entry in entries]
        ch_seg = {}
        cur_seg = 0
        for ch in part_chapters:
            if anchors[ch["marker"]] in knot_sents:
                cur_seg = knot_sents.index(anchors[ch["marker"]])
            ch_seg[ch["marker"]] = cur_seg
        seg_slides = {}
        for entry in sm_part:
            seg = ch_seg.get(entry["chapter"], 0)
            seg_slides.setdefault(seg, []).append(entry)

        windows = []
        # anchor_text alignment: each slide maps to its spoken anchor
        # OCR 文字配對返嘅稿句喺 SRT 度搵出場時間 —— 出場序＝內容時間序。
        # 純編號序制式（同日早前）已廢：OCR 證實 deck 概念叢集序 ≠ 稿序。
        def anchor_sent(entry):
            at = entry.get("anchor_text")
            if not at:
                return None
            n = normalize(at)
            for i in range(lo, hi):
                if n in sentences[i]:
                    return i
            return None

        anchored = 0
        for seg in sorted(seg_slides):
            entries = seg_slides[seg]
            s0, s1 = knots[seg][0], knots[seg + 1][0]
            span = max(s1 - s0, 1)
            for k, entry in enumerate(entries):
                a_idx = anchor_sent(entry)
                if a_idx is not None:
                    anchored += 1
                    t, _ = time_at(a_idx, entry["chapter"])
                    windows.append({"slide": entry["slide"],
                                    "chapter": entry["chapter"],
                                    "asset_part": entry["asset_part"],
                                    "anchor": "srt", "start": t, "end": None})
                else:
                    if entry.get("anchor_text"):
                        plan["warnings"].append(
                            f"slide {entry['asset_part']}-{entry['slide']:02d} "
                            f"anchor_text「{entry['anchor_text'][:18]}」喺稿搵唔到"
                            f"（fallback 章內平均分）")
                    sent_idx = min(s0 + round(k * span / len(entries)), hi - 1)
                    t, how = time_at(sent_idx, entry["chapter"])
                    windows.append({"slide": entry["slide"],
                                    "chapter": entry["chapter"],
                                    "asset_part": entry["asset_part"],
                                    "anchor": how, "start": t, "end": None})
        print(f"[cut-plan] part{part_s} anchored {anchored}/{len(windows)} "
              f"windows（anchor_text→SRT）")

        windows.sort(key=lambda w: w["start"])
        # min-window 保護：兩個 anchor 撞埋一齊（<4s）就將後者向後推，
        # 免得出現閃一閃就跳走嘅 window
        MIN_WINDOW = 4.0
        for i in range(1, len(windows)):
            if windows[i]["start"] - windows[i - 1]["start"] < MIN_WINDOW:
                windows[i]["start"] = windows[i - 1]["start"] + MIN_WINDOW
        for i, w in enumerate(windows):
            w["end"] = windows[i + 1]["start"] if i + 1 < len(windows) else dur
            # 動畫候選：-x2 拉長版（stretch-animations.py 產出，10s 慢速版）
            # Prefer stretched -x2 clips (10s), falling back to raw 5s clips
            # 目錄前綴雙軌（2026-10-11 補）：seedance-videos-*（2026-10-09
            # Prefer atlas-videos-* naming first,
            # falling back to legacy wan-videos-* directories
            asset_part = w["asset_part"]
            vpaths = [
                pathlib.Path(artifacts_dir) / f"seedance-videos-{lang}-{asset_part}-x2"
                / f"slide-{w['slide']:02d}.mp4",
                pathlib.Path(artifacts_dir) / f"seedance-videos-{lang}-{asset_part}"
                / f"slide-{w['slide']:02d}.mp4",
                pathlib.Path(artifacts_dir) / f"wan-videos-{lang}-{asset_part}-x2"
                / f"slide-{w['slide']:02d}.mp4",
                pathlib.Path(artifacts_dir) / f"wan-videos-{lang}-{asset_part}"
                / f"slide-{w['slide']:02d}.mp4",
            ]
            ipath = (pathlib.Path(artifacts_dir) / f"slide-images-{lang}-{asset_part}"
                     / f"slide-{w['slide']:02d}.png")
            vpath = next((v for v in vpaths if v.is_file()), None)
            if vpath is not None:
                w["asset"] = str(vpath.relative_to(artifacts_dir))
                w["asset_type"] = "video"
            elif ipath.is_file():
                # 靜態 fallback 要可見：動畫齊嘅批唔應該有任何 window 跌落嚟；
                # Falling back here means animation clip is missing or misnamed (fallback
                # 靜靜用留底舊批 PNG，出錯圖都冇聲出）
                print(f"[cut-plan] ⚠️ slide {asset_part}-{w['slide']:02d} "
                      f"冇動畫，fallback 靜態 PNG："
                      f"{ipath.relative_to(artifacts_dir)}")
                w["asset"] = str(ipath.relative_to(artifacts_dir))
                w["asset_type"] = "image"
            else:
                w["asset"] = None
                w["asset_type"] = "missing"
        plan["windows"][part_s] = windows
        plan["audio"][part_s] = parts[part_s]["audio"]
        plan["srt"][part_s] = parts[part_s]["srt"]
        plan["durations"][part_s] = dur
    return plan


def ffprobe_duration(path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def main() -> int:
    cfg = load_config(REPO)
    ap = argparse.ArgumentParser(description="Generate time-coded cut-plan-{lang}.json from yt-final, slide-map, and SRT.")
    ap.add_argument("--id", required=True, help="Episode ID (e.g. ep01)")
    ap.add_argument("--lang", default=cfg.get("default_language", "zh-Hant"), help="Language key")
    ap.add_argument("--artifacts-dir", default=None,
                    help="Default: <workspace-dir>/<id>-deck-artifacts")
    ap.add_argument("--slide-map", default=None,
                    help="Default: {artifacts}/slide-map-{lang}.json")
    ap.add_argument("--out", default=None, help="Default: {artifacts}/cut-plan-{lang}.json")
    ap.add_argument("--part2-start-chapter", default=None,
                    help="Required for split 2-part audio: chapter heading where Part 2 begins")
    args = ap.parse_args()

    ws = resolve_workspace(args.id, REPO)
    if ws is None and not args.artifacts_dir:
        print(f"[cut-plan] FAIL: workspace file not found for {args.id}")
        return 2

    artifacts = (pathlib.Path(args.artifacts_dir) if args.artifacts_dir
                 else resolve_deck_dir(args.id, ws))
    yt_final_path = artifacts / f"yt-final-{args.lang}.md"
    if not yt_final_path.is_file():
        print(f"[cut-plan] FAIL: final script not found: {yt_final_path}")
        print("[cut-plan] Lock yt-final-{lang}.md first (Phase 2.5).")
        return 2
    yt_final_text = yt_final_path.read_text(encoding="utf-8")

    slide_map_path = (pathlib.Path(args.slide_map) if args.slide_map
                      else artifacts / f"slide-map-{args.lang}.json")
    if not slide_map_path.is_file():
        print(f"[cut-plan] FAIL: slide-map not found: {slide_map_path}")
        print("[cut-plan] Create and review slide-map-{lang}.json before generating cut-plan.")
        return 2
    slide_map = json.loads(slide_map_path.read_text(encoding="utf-8"))

    parts = {}
    audio1 = artifacts / f"audio-{args.lang}.mp3"
    srt1 = artifacts / f"srt-{args.lang}.srt"
    if not audio1.is_file() or not srt1.is_file():
        print(f"[cut-plan] FAIL: 缺 audio/SRT：{audio1.name} / {srt1.name}")
        return 2
    parts["1"] = {"audio": audio1.name, "srt": srt1.name,
                  "duration": ffprobe_duration(audio1)}

    audio2 = artifacts / f"audio-{args.lang}2.mp3"
    if audio2.is_file():
        srt2 = artifacts / f"srt-{args.lang}2.srt"
        if not srt2.is_file():
            print(f"[cut-plan] FAIL: 有 {audio2.name} 但缺 {srt2.name}")
            return 2
        parts["2"] = {"audio": audio2.name, "srt": srt2.name,
                      "duration": ffprobe_duration(audio2)}

    plan = build_plan(yt_final_text, artifacts, slide_map, parts,
                      args.part2_start_chapter, args.lang)
    plan["id"] = args.id
    plan["lang"] = args.lang

    out = (pathlib.Path(args.out) if args.out
          else artifacts / f"cut-plan-{args.lang}.json")
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    n1 = len(plan["windows"].get("1", []))
    n2 = len(plan["windows"].get("2", []))
    print(f"[cut-plan] OK: {out}")
    print(f"[cut-plan] part1 {n1} windows"
          + (f"／part2 {n2} windows" if "2" in parts else "")
          + f"／warnings {len(plan['warnings'])}")
    for w in plan["warnings"]:
        print(f"  ⚠ {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
