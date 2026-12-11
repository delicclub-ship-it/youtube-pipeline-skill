---
description: 對指定腳本執行機械層（audit-script.py）與語意層雙重審核
argument-hint: "<workspace-file-or-id>"
---

請載入 `youtube-pipeline` 技能並閱讀 `references/script-audit-sop.md`，針對 `$ARGUMENTS` 執行雙層腳本審核：

1. 先執行 `scripts/audit-script.py` 進行機械檢查（TTS 標記合法性、禁字、字數區間、TTS 避用符號、繁簡/語言混用）。
2. 接著逐段執行 Layer 2 語意人手審核（主謂賓完整度、口語節奏、跨段術語一致、朗讀流暢度）。
3. 輸出清晰的 FAIL / WARN 報告與具體修改建議，待使用者確認後再修訂並重新驗證至 0 FAIL。
