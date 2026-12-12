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
            │   ├── STYLE.example.md            # 可替換的頻道視覺風格包範本
            │   └── episode-workspace.template.md
            ├── references/
            │   ├── pipeline-phases.md          # Phase 1–5 完整執行指引與 DoD
            │   ├── script-audit-sop.md         # 機械層 + 語意層雙層審核 SOP
            │   ├── notebooklm-deck-sop.md      # NotebookLM 分段簡報與浮水印 SOP
            │   ├── srt-and-caption-sop.md      # Whisper SRT、對稿校正與 9 段 YT Description
            │   ├── animation-sop.md            # AtlasCloud 圖生動畫 + 2x 拉長 SOP
            │   └── auto-edit-sop.md            # slide-map → cut-plan → FFmpeg 自動組裝
            └── scripts/
                ├── setup.sh                    # 一鍵環境檢查與按需依賴安裝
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

### 更新與解除安裝

更新至最新版本後重開 Claude Code：

```bash
claude plugin marketplace update youtube-pipeline-skill && claude plugin update yt-pipeline@youtube-pipeline-skill
```

若想自動更新：在 Claude Code 內輸入 `/plugin` → 開啟 **Marketplaces** → 選擇 **youtube-pipeline-skill** → 開啟 **Enable auto-update**。

解除安裝（你專案內的 `pipeline.config.json`、`STYLE.md` 與 `episodes/` 不會被刪除）：

```bash
claude plugin uninstall yt-pipeline@youtube-pipeline-skill
```

## 開始前預期（Before You Start）

- **單集耗時**：完整跑完 Phase 1–5 約 45–90 分鐘（主要時間花在 NotebookLM 等待、創作者審稿與動畫渲染；若只做到腳本＋定稿約 10–15 分鐘）。
- **版本建議**：Python 3.10+、FFmpeg 7+、Git。
- **自訂視覺風格（`STYLE.md`）**：可將 `assets/STYLE.example.md` 複製到專案根目錄並命名為 `STYLE.md`，自由定義色盤、畫風、人物規範與動態邊界；`run-deck-pipeline.sh` 與 Phase 4.5 會自動讀取它，隨時替換即可切換頻道風格。
- **短片導流（Reels / Shorts）**：長片本身（10–15 分鐘）建議走內建的「NotebookLM 出圖 + AtlasCloud 微動」路線；若要把長片精華切片做成 **30–60 秒高風格化 IG Reels / YouTube Shorts**，推薦搭配 [`lemomo-ai/lemo-opuscar`](https://github.com/lemomo-ai/lemo-opuscar)（純代碼 9:16 豎屏製片）。

## 快速上手

1. 安裝完成後重開 Claude Code session，輸入 **`/yt-pipeline:init`**（或直接說「幫我初始化 YouTube 頻道流水線」），回答 5 題訪談即可自動建立 `pipeline.config.json` 與 `episodes/` 目錄。
2. 輸入 **`/yt-pipeline:episode ep01`** 建立第一集 workspace，並依序推進各個階段。
3. 隨時可執行 **`/yt-pipeline:audit episodes/ep01-*.md`** 進行機械與語意雙層審核。

## 前置準備：需要先安裝的 Skills 與應用程式

### 1. 前置 Skills

- **強制前置 Skill：無。** 本 `youtube-pipeline` 為 **Self-Contained（獨立開箱即用）** 技能包，安裝後即可直接執行 Phase 0 至 Phase 5 全流程。
- **推薦搭配的擴展 Skills（按需安裝，非必須）**：
  - **知識庫／選題研究（Phase 1 之前）**：[`delicclub-ship-it/llm-wiki-skill`](https://github.com/delicclub-ship-it/llm-wiki-skill) — 將書籍筆記與研究資料沉澱為結構化 Wiki，讓 Phase 1 寫腳本時能直接引用。
    ```bash
    claude plugin marketplace add delicclub-ship-it/llm-wiki-skill
    claude plugin install wiki@llm-wiki-skill
    ```
  - **IG Reels / YouTube Shorts 短片創作（長片切片導流）**：[`lemomo-ai/lemo-opuscar`](https://github.com/lemomo-ai/lemo-opuscar) — 99 種純代碼渲染影片風格，單支 30–60 秒剛好是它的最佳甜蜜點；非常適合把本流程產出的長片金句／核心觀點做成高質感 9:16 豎屏 Reels 與 Shorts（長片本身仍建議用內建 NotebookLM + AtlasCloud 路線）。
    ```bash
    claude plugin marketplace add lemomo-ai/lemo-opuscar
    claude plugin install lemo-opuscar@lemolab
    ```
  - **成片進度條／動態包裝（Phase 5 之後）**：[`heygen-com/hyperframes`](https://github.com/heygen-com/hyperframes) — 若想在 `master.mp4` 之上疊加章節進度條、動態片頭或圖形卡片。

### 2. 需要安裝的應用程式、CLI 與帳號（按階段）

不需要一次全部裝齊，可依實際會跑到的階段按需安裝：

| 階段 | 需要的應用 / CLI / 帳號 | 用途 | 安裝參考（macOS） |
|---|---|---|---|
| **基礎必備** | **Claude Code**（或支援 Agent Skills 的 AI 代理） | 執行本技能與斜線指令 | `npm i -g @anthropic-ai/claude-code` |
| **基礎必備** | **Git** + **Python 3.10+** | 版本控制、定稿鎖定與核心腳本 | `brew install git python` |
| **Phase 3**（簡報出圖） | **NotebookLM CLI** + Google 帳號 | 自動分段生成簡報 PDF/PPTX | `pip install notebooklm-py` 後執行 `notebooklm login` |
| **Phase 3**（圖片與浮水印） | **Poppler (`pdftoppm`)** + Python **Pillow** | 將 PDF 轉為 PNG 並加右下角浮水印 | `brew install poppler && pip install pillow` |
| **Phase 4**（配音） | **配音工具／TTS 服務**（如 MiniMax、ElevenLabs 或真人錄音） | 產出旁白音檔 `audio-{lang}.mp3` | 手動匯出放入 `<id>-deck-artifacts/` |
| **Phase 4**（字幕） | **Whisper (`stable-ts`)**（建議獨立 venv） | 自動語音轉錄並對齊定稿 SRT | `python3 -m venv .venv-srt && source .venv-srt/bin/activate && pip install stable-ts` |
| **Phase 4.5**（AI 動畫） | **AtlasCloud 帳號**（`ATLASCLOUD_API_KEY`） | 呼叫圖生影片模型將 Slide 轉為 5s 動畫 | `export ATLASCLOUD_API_KEY="apikey-..."` |
| **Phase 4.5 & 5**（拉長與剪輯） | **FFmpeg & FFprobe** | 動畫 2x 慢速拉長與自動組裝 `master.mp4` | `brew install ffmpeg`（若要 `--burn-subtitles` 硬燒字幕，需含 `libass` 的 FFmpeg 版本） |
| **Phase 5 後（可選）** | **剪輯軟體**（剪映 / CapCut、DaVinci Resolve、Premiere Pro） | 為乾淨版 `master.mp4` 疊加自訂字幕樣式、BGM 或片頭片尾 | 依個人習慣選用 |

### 一鍵檢查與安裝依賴（`setup.sh`）

```bash
# 檢查本機所有工具、Python 套件與環境變數狀態
sh claude-plugin/skills/youtube-pipeline/scripts/setup.sh check

# 按階段安裝 Python 依賴（core | deck | srt | all）
sh claude-plugin/skills/youtube-pipeline/scripts/setup.sh deps core
sh claude-plugin/skills/youtube-pipeline/scripts/setup.sh deps deck
sh claude-plugin/skills/youtube-pipeline/scripts/setup.sh deps srt
```

## 作者與致謝

- 維護團隊：[delicclub.ai](https://delicclub.ai)

## 授權條款

MIT
