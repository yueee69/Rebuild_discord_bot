# AI 功能規劃與現況（交接用懶人包）

> 目的：讓下一次對話的 AI 快速理解需求、現況與決策。最後更新：2026-12-10。
> 狀態：**第 1～6 階段與人設、個人化記憶、隨機插話皆已實作並通過單元測試（共 119 個），尚未用真實 Claude API / Discord 實測。**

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
features/assistant.py          組裝工具 + 系統提示詞（含 constants.AI_PERSONA 人設），@bot 對話用
features/memory.py             個人化記憶：對話暫存於記憶體，累積 N 輪 → Haiku 輸出 JSON（新增/刪除條目）→ 存成一條條短記憶
managers/ai_memory_manager.py  SQLite：database/ai_memory.db（ai_memory_entries 每人一條條記憶、ai_memory 開關；舊版資料會自動轉換）
commands/impl/memory.py → callbacks/memory_callback.py → views/memory_view.py   /我的記憶（無參數，開啟互動面板；面板元件在 views/memory_view.py）
commands/impl/summary.py → callbacks/summary_callback.py → views/summary_view.py   /懶人包
events/impl/mention_chat.py    @bot 對話 + 隨機插話（背景執行，由 message_event.py 呼叫）
tests/                         unittest（無 pytest）：python -m unittest tests.test_ai_tools tests.test_summarizer tests.test_agent tests.test_mention_chat tests.test_single_channel tests.test_memory tests.test_random_reply
```

## 4. 重要設計決策

- **用量儲存**：只存流水帳，每日次數 = 即時 COUNT，月度花費 = 即時 SUM，無獨立計數器。
- **入口 vs 子呼叫**：`summary`、`chat` 是入口（有每日次數與冷卻，用 `usage.reserve()` 先登記再執行）；`summary_part`、`chat_part` 是入口內部的 API 呼叫，只受全域月度預算限制。
- **失敗不退次數**，但 `constants.AI_REFUND_ON_FAILURE = True` 可開啟退還（成功永遠不退，已花費仍算預算）。
- **權限放工具層**，一律以發問者身分檢查 `view_channel` + `read_message_history`；沒權限與找不到回同樣訊息；不跳任何授權詢問。
- **公開回覆只能讀目前頻道**：@bot 對話的 `ToolContext.allow_cross_channel=False`。三道防線：工具清單隱藏 `list_channels` 與 `channel_id` 參數 → 參數驗證拒收 → `resolve_channel` 再擋。跨頻道需求交給私密（ephemeral）的 `/懶人包`。**不採用「提示詞叫 AI 不要提」的做法**（無法驗證、各地隱私定義不同）。
- **AI 的自我認知**：系統提示詞告訴它機器人的名字（取伺服器暱稱）、要用第一人稱；聊天紀錄中機器人自己的發言標成「（你）」。**身分一律靠 Discord ID 判斷，不靠暱稱**（避免有人改成同名冒充）。懶人包不標，因為摘要時機器人只是參與者。
- **提示詞注入**：聊天內容一律包在 `<messages>` 並標成資料；工具全是唯讀；AI 回覆用 `AllowedMentions.none()`。
- **@bot 對話**：丟到背景執行不阻塞事件、不影響金幣活動；同頻道同時只處理一個；發問者讀不到歷史時不附上下文。
- **個人化記憶**：每人一張條目表，AI 每次只決定「新增哪幾條、刪哪幾條過時的」；每條 ≤100 字、每人最多 30 條（超過刪最舊）、每次最多新增 5 條。**對話原文只放記憶體，從不寫入硬碟**（重啟會丟掉未整理的對話，可接受），累積 `AI_MEMORY_CONSOLIDATE_EVERY`（10）輪才整理一次；整理失敗或 JSON 格式錯誤時保留對話、下次重試；使用者在整理途中清除或關閉記憶會讓該次整理結果作廢。只記「使用者自己和機器人的對話」，記憶只在該使用者本人對話時使用。`/我的記憶` 無參數，回傳 ephemeral 互動面板：分頁列表 → 下拉選單選一條 → 刪除/編輯/返回，另有新增（輸入視窗）、清除全部、開關；**只有「清除全部」要二次確認；開關只是暫停——關閉後不再記錄也不使用，但已存的記憶保留（只丟掉記憶體內還沒整理的對話），重新開啟就能繼續用，關閉期間仍可在面板查看、編輯、刪除**；只有發起人能操作（連管理員也不行）。提示詞要求不記敏感資訊。預設開啟（`AI_MEMORY_DEFAULT_ENABLED`）。**使用者要求不存對話長期記錄，所以刻意不做永久對話紀錄。**
- **隨機插話**：`AI_RANDOM_REPLY_CHANNEL_IDS` 留空 = 關閉，**使用者需自行填入頻道 ID 才會啟用**；機率 1%、同頻道冷卻 30 分、訊息至少 8 字、跳過指令與 @bot 訊息；單次便宜呼叫（不給工具、不帶個人記憶、只讀目前頻道）；AI 可輸出 `[SKIP]` 表示不插話；用量記在假使用者 `random` 名下，全伺服器共用每日上限 `AI_RANDOM_REPLY_DAILY_LIMIT`；任何失敗一律靜默。
- 其他限制：同頻道同時只跑一個懶人包；訊息超過上限請使用者縮小範圍；圖片超過上限略過並註明。

## 5. 設定位置

全部在 `core/constants.py` 的 AI 區塊：模型名稱、價目表、各項用量限制（目前為 `AI_UNLIMITED` 等超大數字，規劃預設值寫在註解：懶人包每日 3 次、對話每日 30 則、月度預算 150 美金、單次 5000 則、圖片 20 張）、分段參數、工具安全上限、`AI_AGENT_MAX_ROUNDS = 6`、`AI_CHAT_CONTEXT_MESSAGES = 20` 等。

## 6. 尚未完成 / 待確認

- 模型與價格已對照官方價目表（2026-12-10）：`AI_MODEL_FAST = claude-haiku-5-5`（$0.10/$0.50，單次 prompt 超過 10 萬 token 改 $0.50/$2.50，已實作分級計價）、`AI_MODEL_SMART = claude-sonnet-5-5`（$2/$10，快取命中 0.05 倍）。舊的 sonnet-4-5 已下線。**Claude API 目前不接受 `temperature`，provider 會忽略它。** 換模型時要同步更新 `constants.py` 的價目表。
- 分段摘要、最終合併、助理的提示詞都沒實測，品質需實際跑後調整。
- Discord Developer Portal 必須開 **Message Content Intent**。
- 口頭懶人包的結果目前會讓 AI 再轉述一次（多一次輸出費用且可能走樣）；可考慮工具結果直接回傳不經 AI。
- 隨機插話的頻道白名單目前是空的，要填 `AI_RANDOM_REPLY_CHANNEL_IDS` 才會運作；機率與冷卻需上線後依觀察調整。
- 個人化記憶預設開啟，建議上線前在伺服器公告，並讓使用者知道有 `/我的記憶`。Discord 開發者政策對儲存訊息內容有規範，上線前請自行確認。
- 人設在 `constants.AI_PERSONA`，使用者尚未指定想要的口吻，目前是通用的親切簡短風格。

## 7. 注意事項

- 使用者以繁體中文溝通，回覆請用繁體中文；commit 訊息習慣為中文。
- 使用者希望：常回報進度、讓他 code review、不要亂了架構。
- 專案曾產生巢狀 `new_bot/new_bot/`，備份在 `D:\yue\source\repos\new_bot_backup_*`，使用者自行處理，**不要動**。
- 資料庫（`database/*.db`、`-wal`、`-shm`）是機器人真實資料，不要覆蓋或刪除。
- Windows 寫檔小心：用 python heredoc 寫含中文與 `\n` 的字串容易出錯，改用 Edit/Write 工具。
