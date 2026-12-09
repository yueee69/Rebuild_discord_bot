# AI 功能規劃與現況（交接用懶人包）

> 目的：讓下一次對話的 AI 快速理解需求、現況與決策。最後更新：2026-12-10。
> 狀態：**第 1～6 階段已實作並通過單元測試（共 84 個），尚未用真實 Claude API / Discord 實測。**

## 1. 專案背景

- Discord 機器人，nextcord 2.6.0，Python 3.11，venv 在專案根目錄 `venv/`。
- Git：`https://github.com/yueee69/Rebuild_discord_bot`，分支 `main`。commit 只在本機，**push 由使用者決定**。
- 架構：`commands/impl/`（Cog，自動載入，檔名開頭 `_` 略過）→ `callbacks/` → `features/` / `managers/`（SQLite）/ `views/` / `utils/`；事件走 `events/discord_listener.py` → `events/impl/message_event.py`。
- `.gitignore` 擋：`*.db`、`*.json`、`.env`、`*.patch`、`agent.py`、`claude`、`scripts/db_tool.py`。**因此 AI 迴圈檔名是 `agent_loop.py`，不是 `agent.py`。**
- `.env` 有 `CLAUDE_KEY`、`CHATGPT_KEY`（欄位名不要改，值不要印出或 commit）。
- `main.py` 目前 `bot.run(os.environ.get("TEST_BOT_TOKEN"))` 是使用者自己改來測試的，**commit 時不要帶上**。

## 2. 使用者需求（已完成）

1. 懶人包：長群聊整合摘要，可讀圖片，使用者只給起點與終點。→ `/懶人包`
2. 口頭請求：AI 以自建「類 MCP」工具完成同樣的事。→ `summarize_range` 工具
3. 類 MCP 唯讀工具：讀訊息、圖片、查成員，權限以發問者為準。
4. @bot 對話：自動讀上下文與圖片。
5. 模型固定 Claude（保留 GPT provider 備用）。
6. 預算每月 200 美金；用量限制先放超大數字，等功能完成後使用者自己訂。

## 3. 現行架構

```
Ai/
  base.py          中立型別（Message、各種 Block、ToolSpec、AiResponse）、AiProvider、AiQuotaError
  usage.py         額度與價目（入口 / 子呼叫兩種 kind，見下）
  client.py        AiClient(provider)：額度檢查 → 呼叫 → 記錄
  factory.py       get_client("claude" / "gpt")，外部選模型的唯一入口
  agent_loop.py    工具呼叫迴圈（上限輪數、工具結果字數上限）
  providers/       claude_provider.py（文字/圖片/tool use/prompt cache）、openai_provider.py（僅純文字）
  tools/           context.py、permissions.py、registry.py、messages.py、attachments.py、user_info.py
managers/ai_usage_manager.py   SQLite：database/ai_usage.db，流水帳 ai_usage_log
features/summarizer.py         分層摘要（200 則一段並行 Haiku → Sonnet 合併）
features/summary_tool.py       summarize_range 工具（與 /懶人包 共用 Summarizer）
features/assistant.py          組裝工具 + 系統提示詞，@bot 對話用
commands/impl/summary.py → callbacks/summary_callback.py → views/summary_view.py   /懶人包
events/impl/mention_chat.py    @bot 對話（背景執行，由 message_event.py 呼叫）
tests/                         unittest（無 pytest）：python -m unittest tests.test_ai_tools tests.test_summarizer tests.test_agent tests.test_mention_chat tests.test_single_channel
```

## 4. 重要設計決策

- **用量儲存**：只存流水帳，每日次數 = 即時 COUNT，月度花費 = 即時 SUM，無獨立計數器。
- **入口 vs 子呼叫**：`summary`、`chat` 是入口（有每日次數與冷卻，用 `usage.reserve()` 先登記再執行）；`summary_part`、`chat_part` 是入口內部的 API 呼叫，只受全域月度預算限制。
- **失敗不退次數**，但 `constants.AI_REFUND_ON_FAILURE = True` 可開啟退還（成功永遠不退，已花費仍算預算）。
- **權限放工具層**，一律以發問者身分檢查 `view_channel` + `read_message_history`；沒權限與找不到回同樣訊息；不跳任何授權詢問。
- **公開回覆只能讀目前頻道**：@bot 對話的 `ToolContext.allow_cross_channel=False`。三道防線：工具清單隱藏 `list_channels` 與 `channel_id` 參數 → 參數驗證拒收 → `resolve_channel` 再擋。跨頻道需求交給私密（ephemeral）的 `/懶人包`。**不採用「提示詞叫 AI 不要提」的做法**（無法驗證、各地隱私定義不同）。
- **提示詞注入**：聊天內容一律包在 `<messages>` 並標成資料；工具全是唯讀；AI 回覆用 `AllowedMentions.none()`。
- **@bot 對話**：丟到背景執行不阻塞事件、不影響金幣活動；同頻道同時只處理一個；發問者讀不到歷史時不附上下文。
- 其他限制：同頻道同時只跑一個懶人包；訊息超過上限請使用者縮小範圍；圖片超過上限略過並註明。

## 5. 設定位置

全部在 `core/constants.py` 的 AI 區塊：模型名稱、價目表、各項用量限制（目前為 `AI_UNLIMITED` 等超大數字，規劃預設值寫在註解：懶人包每日 3 次、對話每日 30 則、月度預算 150 美金、單次 5000 則、圖片 20 張）、分段參數、工具安全上限、`AI_AGENT_MAX_ROUNDS = 6`、`AI_CHAT_CONTEXT_MESSAGES = 20` 等。

## 6. 尚未完成 / 待確認

- **模型名稱（`claude-haiku-4-5`、`claude-sonnet-4-5`）與價格是憑記憶填的，需對照官方確認。**
- 分段摘要、最終合併、助理的提示詞都沒實測，品質需實際跑後調整。
- Discord Developer Portal 必須開 **Message Content Intent**。
- 口頭懶人包的結果目前會讓 AI 再轉述一次（多一次輸出費用且可能走樣）；可考慮工具結果直接回傳不經 AI。
- 使用者想加的功能（尚未設計/實作）：
  1. 閒聊人設（固定口吻）：改 `features/assistant.py` 提示詞即可。
  2. 隨機插話：`on_message` 以 1~2% 機率主動回覆。
  3. 以用戶 ID 為單位的個人化記憶（AI 從對話偷記筆記）。
  後兩者會增加費用與隱私風險，需先設計（頻率/冷卻/頻道白名單、記憶內容與可刪除、用 Haiku 低成本整理等）。

## 7. 注意事項

- 使用者以繁體中文溝通，回覆請用繁體中文；commit 訊息習慣為中文。
- 使用者希望：常回報進度、讓他 code review、不要亂了架構。
- 專案曾產生巢狀 `new_bot/new_bot/`，備份在 `D:\yue\source\repos\new_bot_backup_*`，使用者自行處理，**不要動**。
- 資料庫（`database/*.db`、`-wal`、`-shm`）是機器人真實資料，不要覆蓋或刪除。
- Windows 寫檔小心：用 python heredoc 寫含中文與 `\n` 的字串容易出錯，改用 Edit/Write 工具。
