---
description: 建立或推進指定集數（episode ID）的 YouTube 生產流水線階段
argument-hint: "<episode-id> [phase]"
---

請載入 `youtube-pipeline` 技能，處理指定集數 `$ARGUMENTS`。

1. 讀取專案根目錄的 `pipeline.config.json`（若不存在，先引導執行 Phase 0 初始化）。
2. 定位對應的 episode workspace 檔案；若尚未建立，依據 `assets/episode-workspace.template.md` 建立新檔並詢問本集主題與參考素材。
3. 檢視 frontmatter 中的 `status` 與各階段進度，判斷目前所處 Phase（1 / 2 / 2.5 / 3 / 4 / 4.5 / 5）。
4. 嚴格遵守 `SKILL.md` 中的**人手審批閘門**：凡涉及定稿鎖定、外部付費/額度消耗（NotebookLM 生成、AtlasCloud 動畫提交）或最終剪輯組裝，必須先報告並等候使用者明確確認。
