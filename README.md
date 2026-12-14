# Discord bot 重構專案

[舊版](https://github.com/yueee69/discord-bot)

## 🚩 專案背景
此專案和舊版的功能幾乎完全一樣，在於此版是利用OOP(物件導向設計)方式寫的。
因原版的架構是一次寫到底，可讀性、可修改性、可拓展性 基本可以說是沒有。
有幸與元智大學的資工系學長交流後，發現自己之前的設計架構存在嚴重缺陷，於是開始進行大規模的程式重構。

---

## ✨ 目前已完成的重構內容

- [x] 部分核心指令已拆解為獨立模組並進行程式重寫
- [x] 建立明確且易於維護的架構

---

## 🚀 啟動方式

1. Python 3.11，安裝依賴：`pip install -r requirements.txt`
2. 在專案根目錄建立 `.env`（已被 `.gitignore` 排除，勿提交）：

   | 變數 | 用途 |
   |---|---|
   | `BOT_TOKEN` / `TEST_BOT_TOKEN` | Discord 機器人 token（`main.py` 讀取哪一個請看 `bot.run`） |
   | `CLAUDE_KEY` | Claude API 金鑰（AI 功能） |
   | `CHATGPT_KEY` | OpenAI 金鑰（備援 provider，可不填） |

3. 執行 `python main.py`
4. 測試：`python -m unittest discover -s tests -p "test_*.py"`（需將專案根目錄放進 `PYTHONPATH`）

音樂功能的 Lavalink 節點會自動從公開清單取得並探測可用性；若要使用自架節點，可在 `Json/lavalink_nodes.json` 放節點清單（選用）。
角色經驗計算機的任務資料來自 `data.cy-grimoire.com/public/quests/manifest.json`：程式讀取其中 `files.questsData.file` 組出 CSV 網址（檔名含雜湊，來源更新時會自動跟著變，並驗證 sha256）。資料快取 6 小時，任何一步失敗（網路、雜湊不符、格式改變）都沿用舊資料。另可用本地覆寫檔 `Json/quest_overrides.json` 自行修正（選用，改檔後不需重啟；檔案可寫 `//` 與 `/* */` 註解，完整說明與範例見 [docs/quest_overrides.example.jsonc](docs/quest_overrides.example.jsonc)）。格式為 list，以 `chapter`＋`section` 指定任務：

```json
[
  {"chapter": 3, "section": 2, "exp": 500000},
  {"chapter": 4, "section": 1, "skip": true},
  {"chapter": 17, "section": 1, "exp": 300000000, "name": "新任務", "chapter_name": "新章節"}
]
```

- 已存在的任務：可改 `exp`、`name`、`chapter_name`，或用 `"skip": true` 排除
- 不存在的任務：必須提供 `exp`，會依章節順序插入
- 格式有誤的項目會被略過並在 console 警告，不影響其他計算
經濟系統的賺幣開關在 `core/constants.py` 的 `ECONOMY_EARNING_ENABLED`。
專案審查發現與處理進度見 [docs/REVIEW_ISSUES.md](docs/REVIEW_ISSUES.md)，AI 功能設計見 [docs/AI_FEATURE_PLAN.md](docs/AI_FEATURE_PLAN.md)。

---

## 📂 專案結構

```
discord-bot
├── Ai/                       # AI 模組：Claude／GPT 統一介面、用量限制、工具、對話代理
├── callbacks                 # 依指令為單位，用於驅動UI交互後的回應
├── views                     # 依指令為單位，用於創建該指令會用到的所有視圖組件
├── commands/impl             # Discord 機器人指令模組
├── core/constants            # 用於存放各種字串、定數
├── events/                   # 用於監聽各種觸發事件(on_message、錯誤處理等)
├── features/                 # (開發中)此功能是用來實現自動購買的服務
├── Json/                     # 保留舊版的Json，只有重構內部的Json架構
├── Lottery/                  # 抽獎的驅動資料夾，由main_driver負責啟動各獎池的驅動器，大致架構利用了抽象、策略模式
├── managers/                 # 各資料的管理器（SQLite），用戶、道具、抽獎、商店等
├── models/                   # (未啟用)自動託管方案的雛形
├── profile_management/       # 需要權限級指令的存放資料夾(更改暱稱、指定身分組、創建身分組)，包括main_driver
|   ├── drivers/              # 存放各種指令driver的資料夾，架構和pattern和Lottery差不多
│   ├── DiscordPermissionsTool/ #存放需要權限級操作的模塊(創建身分組、加派身分組、更改別人的暱稱等)
│   ├── events/               # 迴轉卡觸發後的event模塊
├── ranks/                    # 存放"排行榜"的模塊，這裡用到抽象模式，子類只需要初始化父類即可
└── main.py                   # 專案進入點
```

---
