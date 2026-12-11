# YouTube Pipeline Skill（Claude Code 通用版）

專為 **Claude Code**（及支援 Agent Skills 的 AI 代理）設計的 **YouTube 長片端對端量產流水線** 外掛與技能包。

從選題腳本、雙層審核、定稿鎖定閘門、NotebookLM 分段簡報、AI 圖生動畫、Whisper 字幕對稿校正，到 FFmpeg 自動剪輯組裝 `master.mp4`，以 **「AI 出草稿、人手把關」** 為核心設計，並透過單一 `pipeline.config.json` 徹底解耦頻道人設、語言、禁字、視覺風格與浮水印，讓任何創作者或團隊都能開箱即用。

- **官方網站**：[delicclub.ai](https://delicclub.ai)

## 專案架構

```text
youtube-pipeline-skill/
├── .claude-plugin/
│   └── marketplace.json                        # Claude Code Marketplace 清單
└── claude-plugin/
    ├── .claude-plugin/
    │   └── plugin.json                         # Plugin 中繼資料
    ├── commands/
    │   ├── init.md                             # /yt-pipeline:init（Phase 0 頻道訪談與初始化）
    │   ├── episode.md                          # /yt-pipeline:episode <id>（建立或推進單集階段）
    │   └── audit.md                            # /yt-pipeline:audit <file>（雙層腳本審核）
    └── skills/
        └── youtube-pipeline/
            ├── SKILL.md                        # 核心技能規範、6 道人手閘門與腳本速查
            ├── assets/
            │   ├── pipeline.config.example.json
            │   └── episode-workspace.template.md
            ├── references/
            │   ├── pipeline-phases.md          # Phase 1–5 完整執行指引與 DoD
            │   ├── script-audit-sop.md         # 機械層 + 語意層雙層審核 SOP
            │   ├── notebooklm-deck-sop.md      # NotebookLM 分段簡報與浮水印 SOP
            │   ├── srt-and-caption-sop.md      # Whisper SRT、對稿校正與 9 段 YT Description
            │   ├── animation-sop.md            # AtlasCloud 圖生動畫 + 2x 拉長 SOP
            │   └── auto-edit-sop.md            # slide-map → cut-plan → FFmpeg 自動組裝
            └── scripts/
                ├── _config.py                  # 零依賴共用配置與 workspace 定位模組
                ├── audit-script.py             # 配置驅動機械審核（TTS 標記/禁字/字數/繁簡）
                ├── check-script-locked.py      # 定稿鎖定閘門（status: script-final）
                ├── strip-tts-markers.py        # 剝除 TTS 停頓標記並按中點切分 pt1/pt2
                ├── run-deck-pipeline.sh        # NotebookLM 8 步並行 wrapper（含 MD5 防呆檢查）
                ├── add-watermark.py            # 可配置右下角浮水印（自動探測系統字體）
                ├── generate-srt.py             # stable-ts Whisper 轉錄與行寬切分
                ├── srt-correct.py              # SRT 對齊 yt-final 定稿與覆蓋率驗收
                ├── srt-splice-window.py        # 局部重轉修補 Whisper 漏段 gap
                ├── wan-prompt-lint.py          # I2V 動畫 prompts.json 黑名單與規格檢查
                ├── atlascloud-batch-animate.py # 支援斷點續傳與單價安全閘的批量動畫生成
                ├── stretch-animations.py       # FFmpeg 精準拉長 5s 動畫至 10s
                ├── generate-cut-plan.py        # 劇本 ↔ slide-map ↔ SRT 自動對時
                └── auto-edit-video.py          # 讀取 cut-plan.json 產出 master-{lang}.mp4
```

## 核心流程與 6 道人手閘門

```text
backlog → researching → drafting → validated → script-final → all_done

Phase 0    頻道訪談 → 生成 pipeline.config.json
Phase 1    選題研究 + YT 長片腳本 + Description 初稿   [audit-script.py]
   🛑 Gate 1：創作者批准內容方向
Phase 2    Layer 2 語意朗讀審核與修訂
Phase 2.5  定稿入庫 yt-final-{lang}.md → status: script-final
   ═══ Gate 2（定稿鎖定閘）：下游生圖／配音／剪輯皆強制驗證 ═══
Phase 3    Scene Brief → NotebookLM 雙段並行出圖 + 可選浮水印  [🛑 Gate 3 額度確認]
Phase 4    創作者配音 → Whisper SRT → yt-final 對稿校正 → 9 段 YT Description
Phase 4.5  I2V prompts lint → 🛑 Gate 4（Prompt 與單價閘）→ 5s 動畫 → 10s 拉長 → 🛑 Gate 5
Phase 5    slide-map → cut-plan.json → 🛑 Gate 6（時間窗確認）→ master-{lang}.mp4
```

## 安裝方式

### 方式一：透過 Claude Code Plugin Marketplace（推薦）

```bash
claude plugin marketplace add delicclub-ship-it/youtube-pipeline-skill
claude plugin install yt-pipeline@youtube-pipeline-skill
```

### 方式二：手動安裝技能

```bash
git clone https://github.com/delicclub-ship-it/youtube-pipeline-skill.git
mkdir -p ~/.claude/skills
cp -r youtube-pipeline-skill/claude-plugin/skills/youtube-pipeline ~/.claude/skills/
```

若只想在單一專案內使用，將 `claude-plugin/skills/youtube-pipeline` 複製到該專案的 `.claude/skills/youtube-pipeline` 即可。

## 快速上手

1. 安裝完成後重開 Claude Code session，輸入 **`/yt-pipeline:init`**（或直接說「幫我初始化 YouTube 頻道流水線」），回答 5 題訪談即可自動建立 `pipeline.config.json` 與 `episodes/` 目錄。
2. 輸入 **`/yt-pipeline:episode ep01`** 建立第一集 workspace，並依序推進各個階段。
3. 隨時可執行 **`/yt-pipeline:audit episodes/ep01-*.md`** 進行機械與語意雙層審核。

## 環境依賴（按需安裝）

並非所有階段都需要一次裝齊，只安裝你會用到的工具即可：

| 階段 | 需求工具 / 環境變數 |
|---|---|
| Phase 1–2（腳本與審核） | Python 3.10+（零外部依賴） |
| Phase 3（NotebookLM 簡報與浮水印） | `notebooklm` CLI、`pdftoppm`（poppler）、Python `Pillow` |
| Phase 4（SRT 轉錄與對稿校正） | `stable-ts`（Whisper）建議獨立 venv |
| Phase 4.5（AI 動畫與拉長） | 環境變數 `ATLASCLOUD_API_KEY`、`ffmpeg` / `ffprobe` |
| Phase 5（自動剪輯組裝） | `ffmpeg` / `ffprobe`（若要 `--burn-subtitles` 需支援 `libass`） |

## 作者與致謝

- 維護團隊：[delicclub.ai](https://delicclub.ai)

## 授權條款

MIT
