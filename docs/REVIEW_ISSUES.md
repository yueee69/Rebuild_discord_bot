# 專案審查問題總表

整合三份唯讀審查（經濟與遊戲機制／架構與穩健性／UI 與文字），以同一套編號追蹤。
最後更新：2026-12-10（E-H1／A-C3 完成後）

狀態：✅ 已改善　📌 設計決定（不改）　⚠️ 部分改善（說明缺口）　⬜ 未處理

> 審查是讀程式碼得出的，標註「未重現」者表示沒有實際執行驗證。

---

## 一、已處理摘要

| 項目 | 狀態 | 說明 |
|---|---|---|
| 經濟凍結（所有賺幣路徑） | ✅ | `ECONOMY_EARNING_ENABLED=False`，含抽獎、聊天、語音、直播與刪改訊息回扣 |
| 轉帳灌累積收入／等級（E-H2） | ✅ | 收款改走 `receive_transfer`，不計入 `gain` |
| Lavalink 設定缺檔讓 bot 起不來（A-C2） | ✅ | 靜態檔改為選用 |
| 音樂節點不穩定 | ✅ | 節點池（公開清單 API＋探測＋備援），不再依賴靜態清單 |
| 商店折扣與大獎機率（E-M2、E-M3） | ✅ | 折扣 80～99%；大獎有效機率約 0.50% |
| 背景迴圈／全域錯誤處理／問候語（A-C1、A-H7、U-H6） | ✅ | 見下表 |
| 用戶物件過期導致扣款丟失（E-H1） | ✅ | `UserManager` 重載改為就地更新 |
| 轉帳／兌換非原子（A-C3、E-M6） | ✅ | 新增 `transfer()` 與 `batch()`，單次 commit |

---

## 二、經濟與遊戲機制（E）

| 編號 | 嚴重度 | 問題 | 狀態 |
|---|---|---|---|
| E-C1 | Critical | 聊天獎勵每字 1 幣，無每日上限、無冷卻、無單則上限，可無限刷 | 📌 設計決定：不設上限以鼓勵聊天，使用者信任度高，不處理 |
| E-H1 | High | `UserDatas` 每次存取都重建所有 `User`，持有舊物件的流程（每日商店確認頁、抽獎 modal、兌換確認）扣款不會寫入。可在確認頁停留時觸發 `/排行榜` 後免費購買（未重現） | ⚠️ 已修 `UserManager`（就地重載、保留物件身分，有測試）；`ItemManager`／`AirManager` 仍整批替換物件，但只在外部改 DB 或每日重置時觸發，風險低，待處理 |
| E-H2 | High | 轉帳讓收款人累積收入與等級上升，來回轉帳可灌排行榜 | ✅ |
| E-H3 | High | 語音／直播只要頻道有 2 位非 bot 即發獎，可用拒聽小號掛機 | 📌 設計決定：每人每日上限（約 2.3 陽壽）使損害有限，使用者規模小，維持現狀 |
| E-M1 | Medium | 道具 10 連抽鮭魚幣期望值約 107% 成本，搭配折扣陽壽每人每日淨賺約 1.2 萬 | 📌 設計決定：刻意讓用戶「越抽越賺」以促進每日回訪。目前僅 2~3 人每日抽，通膨影響小；經濟定位是「讓用戶花錢抽獎」，不追求自成循環 |
| E-M2 | Medium | 每日商店價格不一致，陽壽折扣過深（約 1,225 幣/陽壽 vs 兌換 3,500）；眾神幣各價位單價對不上 | ✅ 全品項折扣改為 80～99%（陽壽 95/90/85/80、眾神幣 95/95/90/80、書 80），眾神幣原價統一為每萬 1,000 幣；新價格於下次商店刷新生效 |
| E-M3 | Medium | 一般獎池過於慷慨（每抽約 18.5 萬眾神幣期望，保底約 79 抽） | ⚠️ 大獎已降（基礎 0.5%→0.3%、保底 100→300 抽，有效機率 1.26%→約 0.50%，有測試）；「一般」池的 50/75/100 萬眾神幣仍未動，待作者決定 |
| E-M4 | Medium | 每日商店 `reserve` 後若扣款／編輯訊息失敗不會回滾，用戶丟額度 | ⬜ |
| E-M5 | Medium | 商店跨日刷新時可能「付新價拿舊品」；`get_goods(idx)` 與 DB position 可能不一致 | ⬜ |
| E-M6 | Medium | 轉帳兩次 commit，非原子（另見 A-C3） | ✅ 新增 `UserManager.transfer()` 單次 commit，匯款改用；兌換陽壽也合併為單次 commit |
| E-M7 | Medium | 每次屬性修改即 commit；每日首則訊息對每位用戶各 commit 一次；抽獎 25 抽約 75 次寫入 | ⚠️ 每日重置已改為單次 commit；聊天等每次修改仍即時 commit，抽獎 25 抽的寫入未處理 |
| E-L1 | Low | 刪除訊息回扣可讓餘額變負 | ✅ 凍結期間不會觸發；解凍後仍需下限 0 |
| E-L2 | Low | `fortune` setter 遇負值靜默 return | ⬜ |
| E-L3 | Low | 抽獎順序為先抽、再發獎、最後扣陽壽，中途失敗留下免費保底進度 | ⬜ |
| E-L4 | Low | 空氣次數有兩份（`LotteryState.air_times` 與 `AirManager.times`），可能分歧 | ⬜ |
| E-L5 | Low | 驗證碼答案放在按鈕 custom_id（同 U-H5） | ⬜ |
| E-L6 | Low | 午夜後商店要等 60 秒輪詢才刷新，期間可買前一天存貨 | ⬜ |
| E-L7 | Low | 部分 manager 未使用 `_lock`，若改用 `to_thread` 會有併發問題 | ⬜ |

### 貨幣產生路徑（備查）

聊天字數、編輯差額、語音（30/分，日上限 3000）、直播（50/分，日上限 5000）、普通獎池鮭魚幣、道具 10 連抽鮭魚幣、道具卡、商店陽壽、管理員腳本（`scripts/db_tool.py`）。前七項都已受凍結開關控制；商店陽壽與道具卡不是「幣」，目前**不受**開關影響。

---

## 三、架構與穩健性（A）

| 編號 | 嚴重度 | 問題 | 狀態 |
|---|---|---|---|
| A-C1 | Critical | `voice_reward_loop`／`daily_event_loop` 沒有錯誤處理，一次例外即永久停擺；`daily_event` 中途失敗會重複已完成步驟（如商店重抽） | ✅ 兩個背景迴圈加上錯誤保護；每日事件改為分步記錄完成日期，失敗只重試失敗的步驟（有測試） |
| A-C2 | Critical | `constants` 於 import 時讀 `lavalink_nodes.json`，缺檔整個 bot 起不來 | ✅ |
| A-C3 | Critical | 轉帳非原子，兩次 commit 之間崩潰會讓金幣消失；`exchange_fortune` 同理 | ✅ 同 E-M6（有測試） |
| A-H4 | High | `new_bot.` 與無前綴 import 並存，同一模組可能載入兩份、產生兩個 singleton | ⬜ |
| A-H5 | High | 阻塞 I/O 在 event loop：`character_exp_calculator` 的同步 `requests.get`（最長 20 秒）、DP 計算 | ⬜ |
| A-H6 | High | `UserDatas`／`reset_daily_activity_if_needed` 重建物件與 commit 風暴（同 E-H1、E-M7） | ⚠️ `UserDatas` 與重載已改為就地更新、每日重置單次 commit；`ranks/base.py` 用 `dir(manager)` 找 dict 屬性的做法仍脆弱 |
| A-H7 | High | 無全域指令錯誤處理；`main.py` 的 `load/unload/reload` 無 owner 限制且用裸 `except` | ✅ 新增 `events/error_handler.py` 全域錯誤處理（記錄＋回覆用戶）；`load/unload/reload` 限 owner 並改用 `except Exception` |
| A-M8 | Medium | 共用 cursor 與 `check_same_thread=False`；`close()` 失敗時連線洩漏 | ⬜ |
| A-M9 | Medium | `dump_jsons` 非原子寫入、成功時無回傳值、裸 `except` | ⬜ |
| A-M10 | Medium | `requirements.txt` 幾乎未釘版本；缺 `Pillow`、`pytest` 等 | ⬜ |
| A-M11 | Medium | `close_all` 裸 `except: pass`；`LotteryStateManager` 與 `UserManager` 的 dirty/flush 邏輯重複 | ⬜ |
| A-M12 | Medium | `Json/user.json` 等真實用戶資料被 git 追蹤 | ⬜ |
| A-L13 | Low | 死碼與雜檔：`agent.py`、`claude`、`before_reset.patch`、`commands/impl/_init_.py`、`models/*_manager.py`、未載入的 `trusteeship`、`Xtal_pool_components` | ⬜ |
| A-L14 | Low | README 過時（仍寫 chatgpt）、缺安裝步驟與 `.env` 說明 | ⬜ |
| A-L15 | Low | 經濟核心（`UserManager`、轉帳、每日重置、商店、抽獎）缺測試；SQLite 路徑寫死不易注入 | ⚠️ 已補經濟凍結與節點池測試，其餘仍缺 |

---

## 四、UI 與文字（U）

| 編號 | 嚴重度 | 問題 | 狀態 |
|---|---|---|---|
| U-H1 | High | 餘額、累積收入、匯款頁、兌換錯誤等預設公開（`BASIC_VIEW` 預設 `ephemeral=False`），與背包的 ephemeral 策略不一致 | ⬜ |
| U-H2 | High | 抽獎歷史任何人可翻頁／關閉別人的訊息，`timeout=None` 永久佔用記憶體 | ⬜ |
| U-H3 | High | 音樂面板「節點資訊」任何同伺服器成員可看到 Host/Port/Session ID | ⚠️ 節點改為公開節點，洩漏風險降低，但按鈕仍未限制權限 |
| U-H4 | High | 每日商店「一天一件」只在購買時才告知；價格未標單位 | ⬜ |
| U-H5 | High | 轉帳驗證碼答案放在 custom_id，客戶端可直接讀出 | ⬜ |
| U-H6 | High | 問候語時段錯誤（12、13、4 時顯示「晚安」） | ✅ 5～11 時早安、12～17 時午安，其餘晚安（有測試） |
| U-M1 | Medium | 排行榜第 6 名以後顯示「無排名」；選單文字與標題不符；`RankSelectView` 無擁有者驗證 | ⬜ |
| U-M2 | Medium | 貨幣用語混用（鮭魚幣／眾神幣／陽壽）、千分位不一致 | ⬜ |
| U-M2b | Medium | 抽獎標題「這波純賺不虧」不論結果都顯示；道具 10 連抽選項未標價格與限制 | ⬜ |
| U-M3 | Medium | 錯誤 embed 風格不一（三種語氣）；`Error.error` 預設英文、空縮圖 | ⬜ |
| U-M4 | Medium | 消耗卡片無二次確認；`GenericModal` 無 `max_length`；事件取消時卡片仍被扣 | ⬜ |
| U-M5 | Medium | 指定身分組權限錯誤訊息複製貼上；選項文字「好啊好啊／啊就不要」看不出意義 | ⬜ |
| U-M6 | Medium | 角色經驗計算機描述不符、顯示 Python 例外原文、結果公開且無擁有者驗證、embed 可能超長 | ⬜ |
| U-M7 | Medium | 音樂術語不一（播放狀態／模式、點歌用戶／點歌者）、`STR_MUSIC_HELP` 死碼、`music_help` 為全域指令、清空佇列無確認、面板重啟後失效 | ⬜ |
| U-M8 | Medium | 轉帳搜尋最多顯示 25 筆卻寫「找到 N 名」；金額欄永遠「尚未輸入」；footer 太技術性 | ⬜ |
| U-L | Low | 分頁空資料顯示「1 / 0」、返回鈕用紅色、25 選項上限、顏文字與措辭不一、embed 顏色語意不穩、數學粗體標題、迴轉卡事件文字混用日／簡中、硬編碼指令 mention ID、管理員指令英文、指令選項命名不一（用戶／成員）、`/歷史紀錄` 命名過泛、多數 view 逾時不停用元件 | ⬜ |

---

## 五、建議處理順序

1. ~~E-H1、A-C3、A-C1、A-H7、U-H6~~（已完成）
2. **A-H4**（import 路徑統一）、**A-H5**（阻塞 I/O）、**A-M9**（`dump_jsons` 原子寫入）
3. **重新開放經濟前必做：** E-M3 的「一般」池數值。E-C1、E-H3、E-M1 為作者的設計決定
4. **U-H1～H6**（隱私、驗證碼、問候語等低風險修正）
5. 其餘 Medium／Low 依需要排入
