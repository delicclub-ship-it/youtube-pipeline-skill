# Script Audit SOP (Mechanical + Semantic)

腳本審核分為兩層：**Layer 1（機械檢查）**抓出規則違規與字元漂移，**Layer 2（語意朗讀審核）**確保口播節奏自然、邏輯連貫。

## Layer 1: Mechanical Audit (`audit-script.py`)

```bash
python3 <skill-dir>/scripts/audit-script.py <workspace.md> [--lang zh-Hant]
```

腳本會自動讀取 `pipeline.config.json` 並檢查：
1. **TTS 停頓標記合規**：檢查是否存在未定義的標記（如 `<#0.2#>` 等非白名單值），並核對總數是否落於建議區間。
2. **禁字／禁短語**：比對 `script.forbidden_words`（自動跳過引號內的直接引述）。
3. **TTS 避用符號**：偵測正文中可能干擾語音合成斷句的符號（預設 `：`、`—`）。
4. **字數區間**：統計腳本主體字數，核對 `word_count_min` 至 `word_count_max`。
5. **語言與繁簡一致性**：
   - `zh-Hant` / `cantonese` 模式：偵測簡體字滲漏。
   - `zh-Hans` / `mandarin` 模式：偵測常見繁體字與粵語口語滲漏。

**通過標準**：0 FAIL（所有 FAIL 必須修復並重跑至清零）。

## Layer 2: Semantic Readthrough Audit

逐一審視腳本中的每個 H3 小節，檢查 5 個問題：
1. **主謂賓是否完整？** 有無因刪改造成的殘句或主語突然切換？
2. **動詞與時間副詞是否自然？** 念出口播時會不會拗口或書面感過重？
3. **連接詞與轉折是否順暢？** 段落之間是否有清晰的因果／遞進過渡？
4. **跨段核心概念用詞是否一致？** 同一概念在全片中是否使用了統一稱呼？
5. **實際朗讀節奏是否順耳？** 長句是否需要拆短，停頓標記是否落在呼吸點上？

修復完成後，務必再次執行 `audit-script.py` 確認未引入新的違規，再 commit 並進入 Phase 2.5 定稿鎖定。
