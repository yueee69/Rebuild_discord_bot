"""AI 用量與額度檢查。只負責「能不能用」與「記錄用了多少」，不碰 Anthropic API。"""
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from core import constants
from managers.ai_usage_manager import AiUsageManager, UsageRecord

# 入口種類：一次使用者操作算一次，有每日次數與冷卻限制
KIND_SUMMARY = "summary"
KIND_CHAT = "chat"
# 子呼叫種類：入口內部的多次 API 呼叫（分段摘要、工具迴圈），只受全域月度預算限制，
# 不重複計入每日次數與冷卻。入口要先用 UsageService.reserve() 登記一次。
KIND_SUMMARY_PART = "summary_part"
KIND_CHAT_PART = "chat_part"
KIND_MEMORY_PART = "memory_part"   # 背景整理個人化記憶，只受全域月度預算限制
KIND_RANDOM = "random"   # 隨機插話：入口種類，用量記在假使用者 RANDOM_USER_ID 名下（全伺服器共用每日上限）
RANDOM_USER_ID = "random"

_DAILY_LIMITS = {
    KIND_SUMMARY: lambda: constants.AI_SUMMARY_DAILY_LIMIT_PER_USER,
    KIND_CHAT: lambda: constants.AI_CHAT_DAILY_LIMIT_PER_USER,
    KIND_RANDOM: lambda: constants.AI_RANDOM_REPLY_DAILY_LIMIT,
}


@dataclass(frozen=True)
class QuotaResult:
    allowed: bool
    reason: str = ""   # 不允許時，給使用者看的繁中原因
    reservation_id: int | None = None   # reserve() 通過時，登記的那筆紀錄 ID（供退還用）


def _now():
    return datetime.now(timezone(timedelta(hours=constants.TIME_ZONE)))


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int,
                      cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
    """依 constants 的價目表估算花費；不認識的模型用最貴的價格，寧可高估。"""
    prices = constants.AI_MODEL_PRICES_USD_PER_MTOK
    in_price, out_price = prices.get(model) or max(prices.values())
    tier = constants.AI_MODEL_LONG_PROMPT_PRICES.get(model)
    if tier and input_tokens + cache_read_tokens + cache_write_tokens > tier[0]:
        in_price, out_price = tier[1]   # prompt 太長，整次請求改用較貴的價格
    total = (
        input_tokens * in_price
        + output_tokens * out_price
        + cache_read_tokens * in_price * constants.AI_CACHE_READ_MULTIPLIER_BY_MODEL.get(
            model, constants.AI_CACHE_READ_MULTIPLIER)
        + cache_write_tokens * in_price * constants.AI_CACHE_WRITE_MULTIPLIER
    )
    return total / 1_000_000


class UsageService:
    def __init__(self, manager: AiUsageManager | None = None):
        self.manager = manager or AiUsageManager()

    def reserve(self, user_id: int | str, kind: str) -> QuotaResult:
        """
        入口用：檢查通過就立刻登記一筆（0 花費），算這個人用掉一次。
        先登記再執行，同一個人同時發多個請求也無法繞過每日次數。
        執行失敗不退還次數（避免用失敗請求反覆消耗額度）。
        """
        result = self.check(user_id, kind)
        if not result.allowed:
            return result
        _, record_id = self._save(user_id, kind, "-", 0, 0)
        return QuotaResult(True, reservation_id=record_id)

    def refund(self, reservation: QuotaResult) -> None:
        """退還一次使用次數（刪掉登記）。已花的 API 費用仍保留在月度預算中。"""
        if reservation.reservation_id is not None:
            self.manager.delete_record(reservation.reservation_id)

    def check(self, user_id: int | str, kind: str) -> QuotaResult:
        """
        呼叫 API 之前先檢查。
        子呼叫種類只檢查全域預算；入口種類另外檢查冷卻與每人每日次數。
        """
        user_id = str(user_id)
        now = _now()

        if self.manager.month_cost(now.strftime("%Y-%m")) >= constants.AI_MONTHLY_BUDGET_USD:
            return QuotaResult(False, "本月 AI 額度已用完，下個月再來吧。")

        if kind not in _DAILY_LIMITS:
            return QuotaResult(True)

        last = self.manager.last_call_time(user_id)
        if last is not None:
            wait = constants.AI_COOLDOWN_SECONDS - (time.time() - last)
            if wait > 0:
                return QuotaResult(False, f"太頻繁了，請 {int(wait) + 1} 秒後再試。")

        limit = _DAILY_LIMITS[kind]()
        used = self.manager.count_user_calls(user_id, kind, now.strftime("%Y-%m-%d"))
        if used >= limit:
            return QuotaResult(False, f"你今天的使用次數已達上限（{limit} 次）。")

        return QuotaResult(True)

    def record(self, user_id: int | str, kind: str, model: str,
               input_tokens: int, output_tokens: int,
               cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
        """呼叫 API 之後記一筆，回傳估算花費（美金）。"""
        cost, _ = self._save(user_id, kind, model, input_tokens, output_tokens,
                             cache_read_tokens, cache_write_tokens)
        return cost

    def _save(self, user_id, kind, model, input_tokens, output_tokens,
              cache_read_tokens=0, cache_write_tokens=0) -> tuple[float, int]:
        now = _now()
        cost = estimate_cost_usd(model, input_tokens, output_tokens,
                                 cache_read_tokens, cache_write_tokens)
        record_id = self.manager.add_record(UsageRecord(
            user_id=str(user_id), kind=kind, model=model,
            input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens, cache_write_tokens=cache_write_tokens,
            cost_usd=cost,
            day_key=now.strftime("%Y-%m-%d"), month_key=now.strftime("%Y-%m"),
        ))
        return cost, record_id

    def month_cost(self) -> float:
        return self.manager.month_cost(_now().strftime("%Y-%m"))
