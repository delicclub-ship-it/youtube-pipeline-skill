# Auto-Edit Assembly SOP (Phase 5)

在定稿腳本、配音、校正後 SRT、Slide PNG 與 `-x2` 10s 動畫全部就緒後，透過三步驟自動組裝成完整 `master-{lang}.mp4`。

## Prerequisites

1. `status: script-final`（`check-script-locked.py <id>` 通過）。
2. `<deck-dir>/yt-final-{lang}.md`、`audio-{lang}.mp3`、`srt-{lang}.srt` 已就緒。
3. Slide 動畫（`wan-videos-{lang}-{1,2}-x2/`）已通過 **Gate 5** 驗收。
4. 建立 `<deck-dir>/slide-map-{lang}.json`，將每張 slide 對應到腳本中的關鍵句（**陣列順序必須嚴格等同簡報頁序**）。

`slide-map-{lang}.json` 範例結構：

```json
{
  "slides": [
    {
      "part": 1,
      "slide": "slide-01.png",
      "anchor": "開場第一句或該頁對應的腳本錨點文字"
    }
  ]
}
```

## Step 1: Gate Check & Cut-Plan Generation

```bash
python3 <skill-dir>/scripts/check-script-locked.py <episode-id>
python3 <skill-dir>/scripts/generate-cut-plan.py --id <episode-id> --lang <lang>
```

- `generate-cut-plan.py` 會自動優先選用 `-x2` 10s 動畫素材（若缺則回退至靜態 PNG），並計算每張畫面的精確起訖時間窗，輸出 `<deck-dir>/cut-plan-{lang}.json`。
- 若為兩段簡報，可選擇傳入 `--part2-start-chapter "<章節關鍵字>"` 明確指定 Part 2 切換點。

## Step 2: Review Gate

**🛑 GATE 6**：向創作者展示 `cut-plan-{lang}.json` 摘要（總時長、各頁停留秒數、有無過短 <3s 或過長 >45s 的異常段落），取得確認後才可 render。

## Step 3: Render `master-{lang}.mp4`

```bash
python3 <skill-dir>/scripts/auto-edit-video.py --id <episode-id> --lang <lang>
```

- 預設產出 `1920x1080`、30fps 的 `master-{lang}.mp4` 至 `<deck-dir>/` 根目錄。
- **預設不硬燒字幕**（方便後續上傳 SRT 至 YouTube Studio 或在剪輯軟體套用自訂樣式）；如需硬燒字幕，加上 `--burn-subtitles`（需系統 FFmpeg 支援 `libass`）。
- 產出驗證完成後，將 workspace frontmatter 更新為 `status: all_done` 並 commit。
