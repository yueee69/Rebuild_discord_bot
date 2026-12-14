# 專案審查問題總表

整合三份唯讀審查（經濟與遊戲機制／架構與穩健性／UI 與文字），以同一套編號追蹤。
最後更新：2026-12-15（第二輪全面修正後）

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
| E-H1 | High | `UserDatas` 每次存取都重建所有 `User`，持有舊物件的流程（每日商店確認頁、抽獎 modal、兌換確認）扣款不會寫入。可在確認頁停留時觸發 `/排行榜` 後免費購買（未重現） | ✅ `UserManager` 就地重載（有測試）。`ItemManager`／`AirManager` 的整批重載只在外部改 DB／每日重置觸發，風險低，列為已知限制 |
| E-H2 | High | 轉帳讓收款人累積收入與等級上升，來回轉帳可灌排行榜 | ✅ |
| E-H3 | High | 語音／直播只要頻道有 2 位非 bot 即發獎，可用拒聽小號掛機 | 📌 設計決定：每人每日上限（約 2.3 陽壽）使損害有限，使用者規模小，維持現狀 |
| E-M1 | Medium | 道具 10 連抽鮭魚幣期望值約 107% 成本，搭配折扣陽壽每人每日淨賺約 1.2 萬 | 📌 設計決定：刻意讓用戶「越抽越賺」以促進每日回訪。目前僅 2~3 人每日抽，通膨影響小；經濟定位是「讓用戶花錢抽獎」，不追求自成循環 |
| E-M2 | Medium | 每日商店價格不一致，陽壽折扣過深（約 1,225 幣/陽壽 vs 兌換 3,500）；眾神幣各價位單價對不上 | ✅ 全品項折扣改為 80～99%（陽壽 95/90/85/80、眾神幣 95/95/90/80、書 80），眾神幣原價統一為每萬 1,000 幣；新價格於下次商店刷新生效 |
| E-M3 | Medium | 一般獎池過於慷慨（每抽約 18.5 萬眾神幣期望，保底約 79 抽） | ⚠️ 大獎已降（基礎 0.5%→0.3%、保底 100→300 抽，有效機率 1.26%→約 0.50%，有測試）；「一般」池的 50/75/100 萬眾神幣仍未動，待作者決定 |
| E-M4 | Medium | 每日商店 `reserve` 後若扣款／編輯訊息失敗不會回滾，用戶丟額度 | ✅ 購買失敗時歸還額度、庫存與鮭魚幣（`release_daily_purchase`，有測試） |
| E-M5 | Medium | 商店跨日刷新時可能「付新價拿舊品」；`get_goods(idx)` 與 DB position 可能不一致 | ✅ 預訂時比對商品與價格，不符回「商品已更新」，不再付新價拿舊品（有測試） |
| E-M6 | Medium | 轉帳兩次 commit，非原子（另見 A-C3） | ✅ 新增 `UserManager.transfer()` 單次 commit，匯款改用；兌換陽壽也合併為單次 commit |
| E-M7 | Medium | 每次屬性修改即 commit；每日首則訊息對每位用戶各 commit 一次；抽獎 25 抽約 75 次寫入 | ⚠️ 每日重置已改為單次 commit；聊天等每次修改仍即時 commit，抽獎 25 抽的寫入未處理 |
| E-L1 | Low | 刪除訊息回扣可讓餘額變負 | ✅ 凍結期間不會觸發；解凍後仍需下限 0 |
| E-L2 | Low | `fortune` setter 遇負值靜默 return | ✅ 陽壽設為負數改丟 `ValueError`（有測試） |
| E-L3 | Low | 抽獎順序為先抽、再發獎、最後扣陽壽，中途失敗留下免費保底進度 | ✅ 改為先扣再抽，失敗時退還陽壽與每日旗標（有測試） |
| E-L4 | Low | 空氣次數有兩份（`LotteryState.air_times` 與 `AirManager.times`），可能分歧 | ✅ 移除 `LotteryState.air_times` 的重複累計，統一由 `AirManager` 記錄 |
| E-L5 | Low | 驗證碼答案放在按鈕 custom_id（同 U-H5） | ✅ 同 U-H5 |
| E-L6 | Low | 午夜後商店要等 60 秒輪詢才刷新，期間可買前一天存貨 | ✅ 每日事件尚未完成時商店拒絕購買，提示稍後再試 |
| E-L7 | Low | 部分 manager 未使用 `_lock`，若改用 `to_thread` 會有併發問題 | 📌 目前全在 event loop 執行緒，無實際競爭；若日後使用 `to_thread` 存取 manager 再處理 |

### 貨幣產生路徑（備查）

聊天字數、編輯差額、語音（30/分，日上限 3000）、直播（50/分，日上限 5000）、普通獎池鮭魚幣、道具 10 連抽鮭魚幣、道具卡、商店陽壽、管理員腳本（`scripts/db_tool.py`）。前七項都已受凍結開關控制；商店陽壽與道具卡不是「幣」，目前**不受**開關影響。

---

## 三、架構與穩健性（A）

| 編號 | 嚴重度 | 問題 | 狀態 |
|---|---|---|---|
| A-C1 | Critical | `voice_reward_loop`／`daily_event_loop` 沒有錯誤處理，一次例外即永久停擺；`daily_event` 中途失敗會重複已完成步驟（如商店重抽） | ✅ 兩個背景迴圈加上錯誤保護；每日事件改為分步記錄完成日期，失敗只重試失敗的步驟（有測試） |
| A-C2 | Critical | `constants` 於 import 時讀 `lavalink_nodes.json`，缺檔整個 bot 起不來 | ✅ |
| A-C3 | Critical | 轉帳非原子，兩次 commit 之間崩潰會讓金幣消失；`exchange_fortune` 同理 | ✅ 同 E-M6（有測試） |
| A-H4 | High | `new_bot.` 與無前綴 import 並存，同一模組可能載入兩份、產生兩個 singleton | ✅ 全專案改為無前綴 import，所有 cog 可正常載入 |
| A-H5 | High | 阻塞 I/O 在 event loop：`character_exp_calculator` 的同步 `requests.get`（最長 20 秒）、DP 計算 | ✅ 角色經驗計算機的下載與計算改在執行緒執行 |
| A-H6 | High | `UserDatas`／`reset_daily_activity_if_needed` 重建物件與 commit 風暴（同 E-H1、E-M7） | ⚠️ `UserDatas` 與重載已改為就地更新、每日重置單次 commit；`ranks/base.py` 用 `dir(manager)` 找 dict 屬性的做法仍脆弱 |
| A-H7 | High | 無全域指令錯誤處理；`main.py` 的 `load/unload/reload` 無 owner 限制且用裸 `except` | ✅ 新增 `events/error_handler.py` 全域錯誤處理（記錄＋回覆用戶）；`load/unload/reload` 限 owner 並改用 `except Exception` |
| A-M8 | Medium | 共用 cursor 與 `check_same_thread=False`；`close()` 失敗時連線洩漏 | 📌 同 E-L7，目前無實際競爭 |
| A-M9 | Medium | `dump_jsons` 非原子寫入、成功時無回傳值、裸 `except` | ✅ 暫存檔＋`os.replace`，成功回傳 True |
| A-M10 | Medium | `requirements.txt` 幾乎未釘版本；缺 `Pillow`、`pytest` 等 | ✅ 補齊依賴並設定版本範圍（未加入 pytest：測試使用 unittest） |
| A-M11 | Medium | `close_all` 裸 `except: pass`；`LotteryStateManager` 與 `UserManager` 的 dirty/flush 邏輯重複 | ⚠️ 未處理：`close_all` 裸 except、`LotteryStateManager` 與 `UserManager` 重複的 dirty/flush（結構重構，風險較高，暫緩） |
| A-M12 | Medium | `Json/user.json` 等真實用戶資料被 git 追蹤 | ✅ 含用戶資料的舊 Json 改為不追蹤（本機檔案保留）；**git 歷史中仍有這些資料**，若 repo 公開需另行清除歷史 |
| A-L13 | Low | 死碼與雜檔：`agent.py`、`claude`、`before_reset.patch`、`commands/impl/_init_.py`、`models/*_manager.py`、未載入的 `trusteeship`、`Xtal_pool_components` | ⚠️ 已移除 `models/*_manager` 轉接層與 `_init_.py`；`agent.py`、`claude`、`before_reset.patch` 不在版控內，是本機檔案，請自行處理；`models/trusteeship`、`Xtal_pool_components` 屬未完成功能，保留 |
| A-L14 | Low | README 過時（仍寫 chatgpt）、缺安裝步驟與 `.env` 說明 | ✅ README 補上啟動方式、環境變數、測試指令 |
| A-L15 | Low | 經濟核心（`UserManager`、轉帳、每日重置、商店、抽獎）缺測試；SQLite 路徑寫死不易注入 | ⚠️ 已補用戶管理、轉帳、商店、抽獎、每日事件、錯誤處理、節點池等測試；SQLite 路徑寫死仍不易注入（以 `__new__` 建立 in-memory 管理器繞過） |

---

## 四、UI 與文字（U）

| 編號 | 嚴重度 | 問題 | 狀態 |
|---|---|---|---|
| U-H1 | High | 餘額、累積收入、匯款頁、兌換錯誤等預設公開（`BASIC_VIEW` 預設 `ephemeral=False`），與背包的 ephemeral 策略不一致 | 📌 設計決定：匯款、兌換陽壽、`/用戶資訊`、`/排行榜` 皆維持公開（互相可見），以「只有本人能按按鈕」防止被亂點，不改成私人訊息 |
| U-H2 | High | 抽獎歷史任何人可翻頁／關閉別人的訊息，`timeout=None` 永久佔用記憶體 | ✅ 抽獎歷史加擁有者驗證；分頁元件 timeout 改為 10 分鐘（`on_timeout` 需持有 message 才能停用按鈕，目前僅釋放記憶體） |
| U-H3 | High | 音樂面板「節點資訊」任何同伺服器成員可看到 Host/Port/Session ID | ⚠️ 節點資訊本就是私人訊息，且現為公開節點、不含密碼；按鈕仍任何同伺服器成員可按，影響低 |
| U-H4 | High | 每日商店「一天一件」只在購買時才告知；價格未標單位 | ✅ 主頁標示「每人每天限購 1 件」，價格加單位「鮭魚幣」 |
| U-H5 | High | 轉帳驗證碼答案放在 custom_id，客戶端可直接讀出 | ✅ 答案改存伺服器端（一次性 nonce、10 分鐘過期），custom_id 不再含答案（有測試） |
| U-H6 | High | 問候語時段錯誤（12、13、4 時顯示「晚安」） | ✅ 5～11 時早安、12～17 時午安，其餘晚安（有測試） |
| U-M1 | Medium | 排行榜第 6 名以後顯示「無排名」；選單文字與標題不符；`RankSelectView` 無擁有者驗證 | ✅ 名次以完整名單計算；選單文字改為「累積鮭魚幣排行（歷史總收入）」；面板加擁有者驗證與逾時；資料表改依 `*Datas` 命名取得 |
| U-M2 | Medium | 貨幣用語混用（鮭魚幣／眾神幣／陽壽）、千分位不一致 | ⚠️ 已統一商店價格單位與千分位；眾神幣／鮭魚幣／陽壽的全面用語審視仍待 |
| U-M2b | Medium | 抽獎標題「這波純賺不虧」不論結果都顯示；道具 10 連抽選項未標價格與限制 | ✅ 抽獎結果標題中性化；道具抽選項標明價格與每日 1 次 |
| U-M3 | Medium | 錯誤 embed 風格不一（三種語氣）；`Error.error` 預設英文、空縮圖 | ✅ `Error.error` 預設改中文、空縮圖不再設定；兌換錯誤標題與其一致 |
| U-M4 | Medium | 消耗卡片無二次確認；`GenericModal` 無 `max_length`；事件取消時卡片仍被扣 | ⚠️ `GenericModal` 支援 `max_length`，暱稱 32／身分組名稱 100／色碼 7；消耗卡片的二次確認未做 |
| U-M5 | Medium | 指定身分組權限錯誤訊息複製貼上；選項文字「好啊好啊／啊就不要」看不出意義 | ✅ 權限訊息改為「管理身分組」，選項文字改為說明性文字 |
| U-M6 | Medium | 角色經驗計算機描述不符、顯示 Python 例外原文、結果公開且無擁有者驗證、embed 可能超長 | ✅ 描述修正、輸入錯誤改人話、結果面板限本人操作並逾時停用、embed 長度保護 |
| U-M7 | Medium | 音樂術語不一（播放狀態／模式、點歌用戶／點歌者）、`STR_MUSIC_HELP` 死碼、`music_help` 為全域指令、清空佇列無確認、面板重啟後失效 | ⚠️ 已統一「播放模式／點歌者／YouTube／語音頻道」、刪除 `STR_MUSIC_HELP`、`music_help` 限定公會；清空佇列二次確認與面板重啟後失效未處理 |
| U-M8 | Medium | 轉帳搜尋最多顯示 25 筆卻寫「找到 N 名」；金額欄永遠「尚未輸入」；footer 太技術性 | ✅ 搜尋結果註明最多 25 名、金額欄改「稍後輸入」、footer 改「轉帳已完成」 |
| U-L | Low | 分頁空資料顯示「1 / 0」、返回鈕用紅色、25 選項上限、顏文字與措辭不一、embed 顏色語意不穩、數學粗體標題、迴轉卡事件文字混用日／簡中、硬編碼指令 mention ID、管理員指令英文、指令選項命名不一（用戶／成員）、`/歷史紀錄` 命名過泛、多數 view 逾時不停用元件 | ⚠️ 已修：分頁空資料頁碼、硬編碼指令 ID、modal 顏文字。其餘（返回鈕紅色、embed 顏色語意、迴轉卡事件日／簡中混用、指令選項命名等）屬風格取捨，未動 |

---

## 五、剩餘事項

- 重新開放經濟前：E-M3 的「一般」池數值（作者決定）
- A-M11：`close_all` 與 manager 的 dirty/flush 重複（結構重構）
- U-M4／U-M7：消耗卡片與清空佇列的二次確認、音樂面板重啟後失效
- 若 repo 要公開：清除 git 歷史中的舊用戶資料（A-M12）
