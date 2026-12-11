# Pipeline Phases Execution Guide

本手冊說明單集 YouTube 長片從 `backlog` 到 `all_done` 的完整執行順序與每個階段的 Definition of Done (DoD)。所有頻道專屬規則（字數、語氣、語言、禁字、視覺風格）皆由專案根目錄的 `pipeline.config.json` 驅動。

## Status Lifecycle

```text
backlog → researching → drafting → validated → script-final → all_done → published
```

## Phase 1: Research + Script Drafting

1. 讀取 `pipeline.config.json` 與目標 episode workspace（例如 `episodes/ep01-topic.md`）。
2. 填寫 `## 📖 Source synthesis`、`## 🎯 Core message`、`## 🎭 Hook options`。
3. 撰寫三幕式長片腳本（`## 🎥 YT long-form script`）：
   - **Act 1（約 0:00–1:30）**：場景切入 Hook（套用 `personas.hook_and_close` 語氣）+ 本集核心問題／參考書目鋪墊。
   - **Act 2（約 1:30–12:00）**：3–5 個核心論點（套用 `personas.body` 語氣），邏輯層層推進。
   - **Act 3（約 12:00–15:00）**：金句收束 + 行動呼籲（CTA）+ 頻道結尾口號。
   - 個人經歷處一律留佔位符 `（等候創作者補充個人故事）`，絕不編造。
   - 依 `pipeline.config.json` 嵌入合法 TTS 停頓標記（預設 `<#0.15#>` `<#0.3#>` `<#0.4#>` `<#0.5#>`）與章節時間碼。
4. 同步產出 `## 📝 YT Description` 初稿。
5. 執行機械審核：`python3 <skill-dir>/scripts/audit-script.py <workspace.md>`，確認 **0 FAIL**。
6. **🛑 GATE 1**：向創作者回報字數、審核結果與核心論點摘要，**停止並等候明確批准**，不可自行進入 Phase 2。

**Phase 1 DoD**
- [ ] Source synthesis、Core message、Hook options 已完成
- [ ] 腳本字數落於 `pipeline.config.json` 的 `[word_count_min, word_count_max]` 區間
- [ ] `audit-script.py` 0 FAIL
- [ ] 創作者明確批准方向

## Phase 2: Layer 2 Semantic Audit & Fixes

先完成語意審核再進入生圖／配音，避免把腳本缺陷帶進耗時且消耗額度的下游階段（詳見 `references/script-audit-sop.md`）。

**Phase 2 DoD**
- [ ] 完成逐段語意朗讀審核並修訂
- [ ] 重跑 `audit-script.py` 確認 0 FAIL
- [ ] frontmatter 更新為 `status: validated`

## Phase 2.5: Lock Final Script (`script-final` Gate)

創作者完成最終潤飾（含個人故事與 TTS 試聽微調）後：
1. 剝除 TTS 停頓標記（保留章節標題、時間碼與畫面提示），寫入 `<id>-deck-artifacts/yt-final-{lang}.md`。
2. 提交定稿至版本控制，並將 workspace frontmatter 更新為 `status: script-final`。
3. 執行 `python3 <skill-dir>/scripts/check-script-locked.py <id>` 確認鎖定通過。

> **鐵律**：`yt-final-{lang}.md` 是後續生圖、SRT 對稿校正與 Auto-Edit 對時的唯一 ground truth。

## Phase 3–5 Summary

鎖定 `script-final` 後，可依序或並行推進下游：
- **Phase 3（NotebookLM 分段簡報）**：見 `references/notebooklm-deck-sop.md`（執行前須過 **Gate 3**）。
- **Phase 4（配音 + Whisper SRT + YT Description）**：見 `references/srt-and-caption-sop.md`。
- **Phase 4.5（Slide 動畫生成與 2x 拉長）**：見 `references/animation-sop.md`（須過 **Gate 4 & Gate 5**）。
- **Phase 5（cut-plan 對時 + FFmpeg 自動組裝）**：見 `references/auto-edit-sop.md`（須過 **Gate 6**）。
