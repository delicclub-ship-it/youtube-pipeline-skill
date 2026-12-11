# NotebookLM Split Deck SOP (Phase 3)

將定稿腳本切分為上下兩半（`pt1` + `pt2`），並行透過 `notebooklm` CLI 生成兩份約 20 頁的簡報（合計約 40 頁），匯出高解析 PNG 並可選加上品牌浮水印。

## Prerequisites

1. Workspace frontmatter `status: script-final`（`run-deck-pipeline.sh` 內建前置鎖定檢查）。
2. `<id>-deck-artifacts/yt-final-{lang}.md` 已入庫。
3. 準備兩份逐頁場景規劃：`deck-scene-brief-pt1.md` 與 `deck-scene-brief-pt2.md`（每頁以 `## 第NN頁` 或 `## Slide NN` 開頭）。
4. 若需依語意章節切分（而非字數中點），可放一行錨點文字於 `deck-split-anchor.txt`。
5. 已安裝並登入 `notebooklm` CLI，且系統已安裝 `pdftoppm`（poppler）。

## Execution (Wrapper Script)

**🛑 GATE 3**：執行前必須先向創作者確認 `deck-scene-brief-pt1/2.md` 與視覺風格設定，取得明確批准後再跑：

```bash
<skill-dir>/scripts/run-deck-pipeline.sh <episode-id> [--lang zh-Hant] [--output-dir <dir>]
```

Wrapper 自動執行的 8 個步驟：
1. 檢查 `status: script-final` 閘門。
2. 讀取 `pipeline.config.json` 的 `deck.visual_style`、`deck.scene_rules`、`deck.language` 與 `watermark.text`。
3. 剝除標記並切分 `yt-final-{lang}.md` → 合併對應 scene brief 輸出 `slide-images-{lang}-{1,2}/yt-clean-{lang}-pt{1,2}.md`。
4. 建立單一 NotebookLM notebook 並上傳兩份 source。
5. **並行**提交 pt1 與 pt2 兩個 slide-deck 生成任務（內建 visual style 關鍵字 pre-flight 驗證）。
6. 等待兩個 artifact 完成，並以精確 `-a <artifact-id>` 下載 PDF 與 PPTX（避免 `--latest` 抓錯）。
7. `pdftoppm -png -r 150` 匯出所有 slide PNG；若 `watermark.text` 非空，自動呼叫 `add-watermark.py` 加上右下角浮水印。
8. **Post-generation Invariants Check**：驗證 `deck-1.pdf` 與 `deck-2.pdf` 的 MD5 不同（防止 NotebookLM 混合來源）且每份頁數合理。

## Troubleshooting

- **NotebookLM auth 過期**：請使用者手動執行 `notebooklm login`。
- **MD5 相同（兩份 deck 內容重複）**：刪除該 notebook 後重新執行 wrapper。
- **Quota rate limit**：等待 24 小時重置，或稍後以 `--output-dir` 重跑單獨驗證。
