# Slide Animation SOP (Phase 4.5)

將靜態 Slide PNG 轉為柔和的原地微動動畫（5s），再於本地以 FFmpeg 拉長為 10s，讓長片視覺有呼吸感且不搶奪口播注意力。

## Locked Order of Operations

```text
Draft prompts.json → wan-prompt-lint.py → 🛑 GATE 4 (Creator approval + PriceGate)
  → atlascloud-batch-animate.py (5s, 720p, audio off)
  → 5s QA → stretch-animations.py (10s) → 🛑 GATE 5 (Creator 10s QA)
```

## Prompt Design Rules (`prompts.json`)

每張 slide 的 I2V prompt 應遵守「**原地微動、禁止敘事改圖**」原則：
- **允許**：鏡頭極緩慢推拉（subtle slow zoom/pan）、光影微閃、浮塵／水面／雲層輕微漂移、人物輕微呼吸或眨眼。
- **禁止**：跨畫面行走、翻頁、舉手換姿勢、新增未出現物體、文字變形或大幅構圖改變。
- **固定骨架**：包含 `CAMERA`、`SCENE MOTION`、`STYLE`、`CONSTRAINTS` 及 `Smooth 5-second seamless loop.` 段落。

## Step 1: Lint Prompts

```bash
python3 <skill-dir>/scripts/wan-prompt-lint.py <deck-dir>/prompts.json --seconds 5
```

必須 0 violation 才可提交審批。

## Step 2: Batch Animate via AtlasCloud

**🛑 GATE 4**：請創作者審閱 `prompts.json` 並確認預算後執行（需設定環境變數 `ATLASCLOUD_API_KEY`）：

```bash
python3 <skill-dir>/scripts/atlascloud-batch-animate.py \
  --slides <deck-dir>/slide-images-<lang>-1 \
  --output <deck-dir>/wan-videos-<lang>-1 \
  --prompt-map <deck-dir>/prompts.json \
  --resolution 720p --duration 5
```

- 腳本內建 **PriceGate**：若模型單價超過 `max_price_per_sec`（預設 `$0.02/s`），自動中止並回報，須創作者明確核准後以 `--max-price-per-sec <price>` 覆寫重跑。
- 預設**強制關閉音訊生成**與供應商浮水印，避免背景雜音干擾口播或觸發版權偵測。
- 狀態持久化於 `<output>/atlas-tasks.json`，中斷後可直接重跑續傳。

## Step 3: Stretch 5s → 10s (`stretch-animations.py`)

5s 原片節奏偏快，本地以 `setpts` 精準拉長為 10s：

```bash
python3 <skill-dir>/scripts/stretch-animations.py \
  --input <deck-dir>/wan-videos-<lang>-1 \
  --output <deck-dir>/wan-videos-<lang>-1-x2 \
  --target-sec 10
```

全部驗收通過後，可選加 `--delete-source` 清理 5s 原始 MP4 以節省磁碟空間。通過 **🛑 GATE 5** 後即可進入 Phase 5 自動組裝。
