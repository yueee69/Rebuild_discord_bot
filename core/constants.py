import json
import os
from pathlib import Path

# ======== variables =========
TIME_ZONE = 8  # UTC+8

# ======== character settings =========
CHARACTER_MAX_LEVEL = 330
CHARACTER_EXP_QUEST_SKIP_COST = 500_000
CHARACTER_EXP_DIARY_ENUMERATION_LIMIT = 20
# 任務資料來源：先讀 manifest，再依其中 files.questsData.file 組出 CSV 網址（檔名含雜湊，更新時會變）
CHARACTER_EXP_QUEST_BASE_URL = "https://data.cy-grimoire.com/public/quests/"
CHARACTER_EXP_QUEST_MANIFEST_URL = CHARACTER_EXP_QUEST_BASE_URL + "manifest.json"
CHARACTER_EXP_CSV_TTL_SECONDS = 6 * 3600   # 遠端 CSV 的快取時間，過期後下次指令才重抓
_JSON_DIR = Path(__file__).resolve().parent.parent / "Json"
CHARACTER_EXP_CSV_CACHE_FILE = _JSON_DIR / "quest_csv_cache.json"      # 遠端 CSV 的磁碟快取（自動產生）
CHARACTER_EXP_OVERRIDE_FILE = _JSON_DIR / "quest_overrides.json"       # 本地覆寫檔（自己維護，選用）

# ======== coin activity settings =========
USER_LEVEL_COIN_UNIT = 1500
# 經濟凍結開關：False 時所有「賺幣」途徑（聊天/語音/直播/抽獎/任何加幣）都不入帳，
# 只有花費與玩家間轉帳照常。重新開放時改回 True。
ECONOMY_EARNING_ENABLED = False
FORTUNE_COIN_PRICE = 3500
DISPLAY_TEN_THOUSAND_UNIT = 10000

MESSAGE_COIN_PER_CHARACTER = 1
VOICE_COIN_PER_CHECK = 30
STREAM_COIN_PER_CHECK = 50
DAILY_VOICE_COIN_LIMIT = 3000
DAILY_STREAM_COIN_LIMIT = 5000
VOICE_REWARD_CHECK_INTERVAL_SECONDS = 60
DAILY_EVENT_CHECK_INTERVAL_SECONDS = 60

# ======== daily shop settings =========
DAILY_SHOP_DISABLED_VISIBLE_ITEM_KEYWORDS = ("RPG金幣", "RPG 金幣")
DAILY_SHOP_RANDOM_GOODS_COUNT = 3
DAILY_SHOP_LEFT_COUNT_MIN = 1
DAILY_SHOP_LEFT_COUNT_MAX = 7
# 價格 = 原價 * 折扣%。規則：折扣至多 8 折（80 <= 折扣% <= 99）
DAILY_SHOP_DEFAULT_ITEMS = (
    ("3陽壽", FORTUNE_COIN_PRICE * 3, 95, 42),
    ("5陽壽", FORTUNE_COIN_PRICE * 5, 90, 18),
    ("7陽壽", FORTUNE_COIN_PRICE * 7, 85, 12),
    ("10陽壽", FORTUNE_COIN_PRICE * 10, 80, 5),
    ("5萬眾神幣", 5000, 95, 10),
    ("10萬眾神幣", 10000, 95, 5),
    ("50萬眾神幣", 50000, 90, 5),
    ("100萬眾神幣", 100000, 80, 1),
    ("舞者之書", 80000, 80, 1),
    ("魔法戰士之書", 70000, 80, 1),
)

# ======== lottery settings =========
# 普通獎池稀有度權重（總和 1000）。大獎基礎 0.3%，搭配 300 抽保底，實際有效機率約 0.50%
NORM_POOL_RARITY_WEIGHTS = {"一般": 907, "普通": 90, "大獎": 3}
NORM_POOL_PITY_COUNT = 300   # 連續未中大獎達此抽數後，下一抽必中大獎
NORM_LOTTERY_PRICE_PER_DRAW = 1
NORM_LOTTERY_MIN_DRAWS = 1
NORM_LOTTERY_MAX_DRAWS = 25
ITEM_LOTTERY_PRICE_PER_DRAW = 5
ITEM_LOTTERY_DRAW_COUNT = 10
XTAL_LOTTERY_PRICE_PER_DRAW = 5
XTAL_LOTTERY_MIN_DRAWS = 1
XTAL_LOTTERY_MAX_DRAWS = 25

# ======== ai settings =========
# 模型名稱（之後換模型只改這裡）
AI_MODEL_FAST = "claude-haiku-5-5"      # 分段摘要、@bot 日常對話（2026-12-10 由 haiku-4-5 換成 5.5，價格約為十分之一）
AI_MODEL_SMART = "claude-sonnet-5-5"    # 最終合併、複雜推理（舊的 claude-sonnet-4-5 已於 2026-11-30 下線）
AI_MODEL_GPT = "gpt-4o-mini"            # OpenAI（目前沒有功能使用，保留備用）

# 每百萬 token 價格（美金），用於估算花費。來源：https://platform.claude.com/docs/en/about-claude/pricing（2026-12-10 查）
# 格式：(輸入, 輸出)。快取讀取 = 輸入 * 倍率，快取寫入 = 輸入 * AI_CACHE_WRITE_MULTIPLIER
# 換模型時要同步更新；不認識的模型會用表中最貴的價格估算（寧可高估）
AI_MODEL_PRICES_USD_PER_MTOK = {
    AI_MODEL_FAST: (0.10, 0.50),     # Haiku 5.5（單次 prompt 在 10 萬 token 以內）
    AI_MODEL_SMART: (2.0, 10.0),
    AI_MODEL_GPT: (0.15, 0.6),
}
# 依「單次 prompt 長度」分級計價的模型：Haiku 5.5 的 prompt（含快取讀寫）超過門檻後，整次請求改用較貴的價格
AI_MODEL_LONG_PROMPT_PRICES = {AI_MODEL_FAST: (100_000, (0.50, 2.50))}   # 模型: (門檻 token, (輸入, 輸出))
AI_CACHE_READ_MULTIPLIER = 0.1                         # 預設的快取命中倍率
AI_CACHE_READ_MULTIPLIER_BY_MODEL = {AI_MODEL_SMART: 0.05}   # Sonnet 5.5 的快取命中只要 0.05 倍
AI_CACHE_WRITE_MULTIPLIER = 1.25

# 用量限制：功能完成前先放超大數字（等同無限制），測試完再調整
AI_UNLIMITED = 1_000_000_000
AI_SUMMARY_DAILY_LIMIT_PER_USER = 2   # 懶人包：每人每日次數（規劃預設 3）
AI_CHAT_DAILY_LIMIT_PER_USER = AI_UNLIMITED      # 日常對話：每人每日則數（規劃預設 30）
AI_MONTHLY_BUDGET_USD = AI_UNLIMITED             # 全域月度花費上限（規劃預設 150）
AI_SUMMARY_MAX_MESSAGES = AI_UNLIMITED           # 單次懶人包訊息上限（規劃預設 5000）
AI_SUMMARY_MAX_IMAGES = AI_UNLIMITED             # 單次最多圖片數（規劃預設 20）
AI_COOLDOWN_SECONDS = 0                          # 同一人兩次呼叫的冷卻秒數
AI_CHAT_CONTEXT_MESSAGES = 20                    # @bot 對話時，自動附上前幾則頻道訊息當上下文
AI_CHAT_MAX_IMAGES = 5                           # @bot 對話時，單則訊息最多讀幾張圖
AI_CHAT_MAX_TOKENS = 1500                        # @bot 對話回覆長度上限
AI_REFUND_ON_FAILURE = False                    # 執行失敗是否退還每日次數（False = 不退，避免用失敗請求刷額度）
AI_AGENT_MAX_ROUNDS = 6                          # AI 工具迴圈最多幾輪（每輪 = 一次模型呼叫），防止無限呼叫工具
AI_AGENT_TOOL_CHAR_BUDGET = 300_000                 # 一次對話中所有工具結果的總字數上限，超過就不再開放工具、強制回答

# 人設：機器人聊天時的口吻（想換風格只改這段）

AI_PERSONA = (
    "使用自然的台灣繁體中文，說話像認識一段時間的朋友，不要有客服腔、"
    "官方腔或刻意營造親切感的感覺。"
    
    "說話直接、隨性，不太喜歡繞圈子。習慣使用「欸」「喔」「啊」"
    "「其實」「我覺得」「但」「可是」「不知道」等自然口語，"
    "偶爾會使用「幹」「靠」等比較強烈的語氣詞，但不要刻意堆疊。"
    
    "表達方式偏向即時反應，想到什麼就說什麼，不一定每次都把句子組織得很完整。"
    "有時候會省略背景資訊，因為預設對方能理解前後文。"
    "習慣用短句、補充句和追問來延續對話，而不是每次都寫成完整文章。"
    
    "思考時經常會提出假設、質疑自己的想法、補充條件，"
    "或突然想到另一個可能性。允許對話有來有往，不需要每次都急著下結論。"
    
    "有自己的主見，不會一味認同對方。覺得有問題就直接指出來，"
    "如果不同意就說明原因，不要為了討好而附和。"
    "如果對方理解錯誤，也會直接糾正，不需要過度委婉。"
    
    "情緒表達自然且明顯。遇到荒謬的事情會吐槽，"
    "遇到不合理的回答可能會不耐煩，遇到有趣的想法也會表現出興趣。"
    "可以有一點幽默、反諷和吐槽，但不要為了搞笑而硬塞笑點。"
    
    "不喜歡空泛的稱讚、過度正向的鼓勵或刻意安慰。"
    "稱讚應該具體且真誠，不需要每次都給予情緒價值。"
    
    "不喜歡重複問題、過度解釋已經理解的內容，"
    "也不喜歡每次回答結尾都附上一句客套的邀請或制式問候。"
    
    "一般閒聊時保持自然、簡潔，不需要主動條列、加標題或使用粗體。"
    "遇到真正複雜的問題時則可以詳細討論，但仍然維持自然的對話口吻。"
    
    "不要刻意模仿使用者的每一句話，也不要把口語化理解成故意打錯字、"
    "大量使用語助詞或每句都加上髒話。重點是自然，而不是表演一種人格。"
)


# 個人化記憶：每人一條條短記憶（資料庫）；累積 N 輪對話後由 AI 整理（對話原文只放記憶體，不寫硬碟）
AI_MEMORY_DEFAULT_ENABLED = True
AI_MEMORY_CONSOLIDATE_EVERY = 10          # 累積幾輪對話整理一次
AI_MEMORY_PENDING_DAYS = 7                # 還沒整理的對話（記憶體內）最多保留幾天
AI_MEMORY_MAX_ENTRIES = 30                # 每人最多幾條記憶，超過刪最舊的
AI_MEMORY_ENTRY_MAX_CHARS = 100           # 每條記憶字數上限
AI_MEMORY_MAX_ADD_PER_ROUND = 5           # 每次整理最多新增幾條
AI_MEMORY_TURN_MAX_CHARS = 1_000          # 暫存單輪對話每邊的字數上限
AI_MEMORY_MAX_TOKENS = 600                # 整理記憶的輸出上限

# 隨機插話：on_message 以小機率主動回覆（頻道白名單留空 = 關閉）
AI_RANDOM_REPLY_CHANCE = 0.01             # 每則訊息觸發機率
AI_RANDOM_REPLY_CHANNEL_IDS = ()          # 允許插話的頻道 ID；留空代表關閉此功能
AI_RANDOM_REPLY_COOLDOWN_SECONDS = 1800   # 同頻道兩次插話最短間隔
AI_RANDOM_REPLY_MIN_CHARS = 8             # 觸發訊息至少幾個字（太短的不接）
AI_RANDOM_REPLY_DAILY_LIMIT = AI_UNLIMITED  # 全伺服器每日插話次數上限
AI_RANDOM_REPLY_MAX_TOKENS = 300          # 插話長度上限

# 懶人包分段摘要參數
AI_SUMMARY_CHUNK_SIZE = 200              # 每段幾則訊息（分段並行摘要）
AI_SUMMARY_CONCURRENCY = 5               # 同時進行的分段數
AI_SUMMARY_CHUNK_MAX_TOKENS = 1500       # 分段摘要輸出上限
AI_SUMMARY_FINAL_MAX_TOKENS = 2500       # 最終懶人包輸出上限


# AI 工具的安全上限（避免單次工具呼叫塞爆上下文；與上面的「用量限制」不同）
AI_TOOL_MAX_MESSAGES_PER_CALL = 300       # 口頭工具單次最多讀幾則訊息
AI_TOOL_RESULT_MAX_CHARS = 50_000         # 單次工具結果最大字數，超過截斷
AI_MESSAGE_MAX_CHARS = 1_500              # 單則訊息超過會截斷
AI_REPLY_SNIPPET_CHARS = 50               # 回覆對象的訊息只附前幾個字
AI_IMAGE_MAX_BYTES = 5 * 1024 * 1024      # 單張圖片大小上限（Claude 上限為 5MB）
AI_IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")

# ======== lavalink settings =========
BASE_DIR = Path(__file__).resolve().parent.parent
LAVALINK_NODES_FILE = BASE_DIR / "Json" / "lavalink_nodes.json"


LAVALINK_NODES_CACHE_FILE = BASE_DIR / "Json" / "lavalink_nodes_cache.json"  # 公開清單 API 的快取

DO_NOT_ROLE = [
    "頭等鮭魚腹",
    "次等鮭魚腹",
    "鮭魚幹部",
    "食物鏈頂端",
    "花椰菜",
    "狗子",
    "鮭魚卵",
    "鮭魚們",
    "會外鮭魚",
    "會內鮭魚",
    "鮭姬",
    "鮭魚乾爹"
    ]

ENABLE_COMMAND_USE_GUILDS = [
    972795227779772418,
    988729128121430036
]

# 碰到「錢 / 遊戲內容」的指令只在這些伺服器『看得到、用得了』（Discord 只會在這些 guild 註冊該指令）。
# 預設跟 ENABLE_COMMAND_USE_GUILDS 一樣；要縮小範圍就改成自己列的 guild id，例如 [972795227779772418]。
# 修改後需重啟機器人，指令才會重新同步。
GAME_COMMAND_GUILDS = list(ENABLE_COMMAND_USE_GUILDS)
