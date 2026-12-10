import random
import types
import unittest

from core import constants
from Lottery.gacha_tools import Norm_pool


def effective_rate(p: float, pity: int) -> float:
    """每抽大獎基礎機率 p、連續 pity 抽未中則下一抽必中 → 長期有效機率。"""
    return 1 / sum((1 - p) ** k for k in range(pity + 1))


class LotteryBalanceTest(unittest.TestCase):
    def test_weights_sum_to_1000(self):
        self.assertEqual(sum(constants.NORM_POOL_RARITY_WEIGHTS.values()), 1000)

    def test_effective_jackpot_rate_about_half_percent(self):
        p = constants.NORM_POOL_RARITY_WEIGHTS["大獎"] / 1000
        rate = effective_rate(p, constants.NORM_POOL_PITY_COUNT)
        self.assertAlmostEqual(rate, 0.005, delta=0.0005)

    def test_pity_triggers_exactly_after_configured_count(self):
        pool = Norm_pool()
        pool.percent = {"一般": 1000, "普通": 0, "大獎": 0}  # 關掉自然中獎，只測保底
        data = types.SimpleNamespace(current_lottery_times=0, total_lottery_times=0, air_times=0)
        results = pool.draw(data, times=constants.NORM_POOL_PITY_COUNT + 1)
        self.assertEqual([r.rarity for r in results].count("大獎"), 1)
        self.assertEqual(results[-1].rarity, "大獎")
        self.assertTrue(results[-1].is_pity_reset)
        self.assertEqual(data.current_lottery_times, 0)

    def test_simulated_jackpot_rate(self):
        random.seed(7)
        pool = Norm_pool()
        data = types.SimpleNamespace(current_lottery_times=0, total_lottery_times=0, air_times=0)
        results = pool.draw(data, times=200_000)
        rate = sum(r.rarity == "大獎" for r in results) / len(results)
        self.assertAlmostEqual(rate, 0.005, delta=0.001)


class ShopDiscountTest(unittest.TestCase):
    def test_every_discount_is_at_most_20_percent_off(self):
        for name, price, discount, weight in constants.DAILY_SHOP_DEFAULT_ITEMS:
            self.assertTrue(80 <= discount <= 99, f"{name} 折扣 {discount}% 不在 80~99")
            self.assertGreater(price, 0)
            self.assertGreater(weight, 0)


if __name__ == "__main__":
    unittest.main()
