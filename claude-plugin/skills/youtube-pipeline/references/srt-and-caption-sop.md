# Voiceover, Whisper SRT & YouTube Description SOP (Phase 4)

創作者完成配音（TTS 或真人錄音）並將 `audio-{lang}.mp3` 放入 `<id>-deck-artifacts/` 後，依以下流程產出高精度 SRT 字幕與最終 YouTube Description。

## Step 1: Whisper Transcription (`generate-srt.py`)

```bash
set -o pipefail
python3 <skill-dir>/scripts/generate-srt.py <episode-id> --language <lang>
```

- 預設透過 `stable-ts`（Whisper）轉錄，會自動讀取 `pipeline.config.json` 的語言碼與 `initial_prompts`。
- 建議將原始輸出備份為 `srt-{lang}.whisper-raw.srt`，再進行對稿校正。

## Step 2: Ground-Truth Alignment (`srt-correct.py`)

以 `yt-final-{lang}.md` 為唯一 ground truth，將 Whisper 產出的錯別字與斷句校正回定稿文字，同時保留精確時間碼：

```bash
python3 <skill-dir>/scripts/srt-correct.py \
  <deck-dir>/yt-final-<lang>.md \
  <deck-dir>/srt-<lang>.whisper-raw.srt \
  <deck-dir>/srt-<lang>.srt
```

**驗收標準**：
- 覆蓋率（coverage）≥ 95% 且 alignment problems = 0。
- 若覆蓋率低於 95%，通常是 ground truth 用了舊稿或音檔與定稿不符，應立即停下確認。

## Step 3: Gap Scan & Local Splice (`srt-splice-window.py`)

掃描 `srt-{lang}.srt` 中相鄰字幕間隔 **> 5 秒** 的可疑區段（Whisper 偶爾會跳過重複句式或輕聲段）。若確認漏段：
1. 用 `ffmpeg` 擷取該時間窗音訊並單獨重轉為局部 SRT。
2. 用 `srt-splice-window.py` 將重轉片段精準拼回主 SRT 並自動重編號。

## Step 4: YouTube Description (9-Section Anatomy)

SRT 驗收完成後，立即依實際時間碼生成最終 YouTube Description（同時寫入 workspace 與 `<deck-dir>/yt-caption-{lang}.md`）：

1. **Hook 鉤子（前 2 行，摺疊前可見）**：點出觀眾痛點與本集核心價值。
2. **本集精華摘要**：3–5 行條列本集收穫。
3. **精確章節時間碼（Timestamps）**：直接從 `srt-{lang}.srt` 對應每個 H3 章節起點（`00:00` 必填）。
4. **引用書籍／參考來源**：列出本集提及的書目或資料連結。
5. **延伸觀看／相關集數**：導流至頻道內相關主題。
6. **核心行動呼籲（CTA）**：訂閱、留言互動問題、社群或電子報入口。
7. **頻道簡介**：2–3 句介紹頻道定位。
8. **免責聲明（若適用）**：如理財、健康、心理類主題提示。
9. **Hashtags**：3–5 個精準主題標籤。
