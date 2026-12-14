import sqlite3
import threading
import types
import unittest
from unittest import mock

from Lottery import lottery_driver
from managers.daily_shop_manager import DailyShopManager
from managers.user_manager import User


def make_shop() -> DailyShopManager:
    m = DailyShopManager.__new__(DailyShopManager)
    m._lock = threading.RLock()
    m.conn = sqlite3.connect(":memory:")
    m.cursor = m.conn.cursor()
    m.shop_data = []
    m._remember_database_signature = lambda: None
    m._init_schema()
    m.cursor.execute(
        "INSERT INTO daily_shop_goods (position, item, price, left_count, updated_at) VALUES (0, '3陽壽', 9975, 2, 0)"
    )
    m.conn.commit()
    return m


class ShopReserveTest(unittest.TestCase):
    def setUp(self):
        self.shop = make_shop()

    def left(self):
        self.shop.cursor.execute("SELECT left_count FROM daily_shop_goods WHERE position=0")
        return self.shop.cursor.fetchone()[0]

    def test_reserve_ok_then_release_restores_quota_and_stock(self):
        status = self.shop.reserve_daily_purchase("1", 0, expected_item="3陽壽", expected_price=9975)
        self.assertEqual(status, "ok")
        self.assertEqual(self.left(), 1)
        self.assertTrue(self.shop.user_has_purchased_today("1"))

        self.shop.release_daily_purchase("1", 0)
        self.assertEqual(self.left(), 2)
        self.assertFalse(self.shop.user_has_purchased_today("1"))
        self.assertEqual(self.shop.reserve_daily_purchase("1", 0), "ok")  # 可重新購買

    def test_changed_item_or_price_is_rejected_without_side_effects(self):
        self.assertEqual(self.shop.reserve_daily_purchase("1", 0, expected_item="5陽壽"), "changed")
        self.assertEqual(self.shop.reserve_daily_purchase("1", 0, expected_price=1), "changed")
        self.assertEqual(self.left(), 2)
        self.assertFalse(self.shop.user_has_purchased_today("1"))

    def test_release_without_purchase_does_not_add_stock(self):
        self.shop.release_daily_purchase("9", 0)
        self.assertEqual(self.left(), 2)


class FortuneTest(unittest.TestCase):
    def test_negative_fortune_raises(self):
        user = User.new("1")
        user.fortune = 1
        with self.assertRaises(ValueError):
            user.fortune -= 2
        self.assertEqual(user.fortune, 1)


class LotteryRefundTest(unittest.TestCase):
    def make_user(self, fortune):
        user = User.new("7")
        user.fortune = fortune
        return user

    def test_norm_pool_refunds_when_draw_fails(self):
        user = self.make_user(10)
        lottery_state = types.SimpleNamespace(current_lottery_times=0, total_lottery_times=0)
        with mock.patch.object(lottery_driver, "LotteryStateManager") as mgr, \
                mock.patch.object(lottery_driver.gacha_tools.Norm_pool, "draw", side_effect=RuntimeError("db")):
            mgr.return_value.get.return_value = lottery_state
            with self.assertRaises(RuntimeError):
                lottery_driver.Driver.norm_pool_with_prizes(user, 3)
        self.assertEqual(user.fortune, 10)  # 陽壽已退還

    def test_item_pool_refunds_and_clears_daily_flag_on_failure(self):
        user = self.make_user(10)
        lottery_state = types.SimpleNamespace(item_pool_is_lottery=False)
        with mock.patch.object(lottery_driver, "LotteryStateManager") as mgr, \
                mock.patch.object(lottery_driver.gacha_tools.Item_pool, "draw", side_effect=RuntimeError("db")):
            mgr.return_value.get.return_value = lottery_state
            with self.assertRaises(RuntimeError):
                lottery_driver.Driver.item_pool(user, 1)
        self.assertEqual(user.fortune, 10)
        self.assertFalse(lottery_state.item_pool_is_lottery)


if __name__ == "__main__":
    unittest.main()
