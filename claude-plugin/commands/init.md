---
description: 初始化 YouTube 頻道生產工作區（Phase 0 訪談並生成 pipeline.config.json 與目錄結構）
---

請載入 `youtube-pipeline` 技能並執行 **Phase 0：頻道初始化訪談**。

1. 先檢查目前專案根目錄是否已有 `pipeline.config.json`。若已存在，先摘要現有設定並詢問使用者是否要更新。
2. 若尚未初始化，向使用者一次詢問 5 個精簡問題：
   - 頻道名稱、定位與受眾
   - 產出語言（例如繁體中文/粵語、簡體中文/普通話、英文，或雙語）
   - 單集目標長度/字數、常用 TTS 停頓標記、以及任何禁字或固定結尾口號
   - 簡報視覺風格（例如復古插畫、極簡商務、手繪白板等）與是否需要右下角浮水印文字
   - 工作區存放路徑（預設 `episodes/`）
3. 依據回答生成 `pipeline.config.json`（參考 `assets/pipeline.config.example.json`）與基礎目錄，並用 `assets/episode-workspace.template.md` 示範如何建立第一集。
