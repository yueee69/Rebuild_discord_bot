import traceback

from managers.daily_shop_manager import DailyShopManager
from managers.item_manager import ItemManager
from managers.lottery_manager import LotteryStateManager
from managers.user_manager import UserManager


class DailyEvent:
    META_KEY = "daily_event_date"

    def __init__(
        self,
        user_manager: UserManager | None = None,
        daily_shop_manager: DailyShopManager | None = None,
        item_manager: ItemManager | None = None,
        lottery_manager: LotteryStateManager | None = None,
    ):
        self.user_manager = user_manager or UserManager()
        self.daily_shop_manager = daily_shop_manager or DailyShopManager()
        self.item_manager = item_manager or ItemManager()
        self.lottery_manager = lottery_manager or LotteryStateManager()

    async def run_if_needed(self) -> bool:
        today = UserManager.today_key()
        if self.user_manager.get_meta(self.META_KEY) == today:
            return False

        if not self.run_daily_events(today):
            return False  # 有步驟失敗：下次輪詢只重試失敗的步驟
        self.user_manager.set_meta(self.META_KEY, today)
        return True

    def run_daily_events(self, today: str | None = None) -> bool:
        """逐步執行並各自記錄完成日期，某步失敗時已完成的步驟不會重複（例如商店不會重抽）。

        全部成功回傳 True。
        """
        today = today or UserManager.today_key()
        steps = (
            ("reset_activity", self.user_manager.reset_daily_activity_if_needed),
            ("shop_goods", self.daily_shop_manager.daily_random_goods),
            ("lottery_flags", self.item_manager.reset_daily_lottery_flags),
            ("item_pool_flags", self.lottery_manager.reset_daily_item_pool_flags),
        )
        all_ok = True
        for name, step in steps:
            key = f"daily_step_{name}"
            if self.user_manager.get_meta(key) == today:
                continue
            try:
                step()
            except Exception:
                print(f"(daily event) step {name} failed:")
                traceback.print_exc()
                all_ok = False
                continue
            self.user_manager.set_meta(key, today)
        return all_ok
