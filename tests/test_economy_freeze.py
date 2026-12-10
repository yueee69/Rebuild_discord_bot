import unittest
from unittest import mock

from core import constants
from managers.user_manager import User


class EconomyFreezeTest(unittest.TestCase):
    def setUp(self):
        self.user = User.new("1")
        self.user._coin = 100

    def freeze(self, enabled):
        return mock.patch.object(constants, "ECONOMY_EARNING_ENABLED", enabled)

    def test_frozen_blocks_all_earning(self):
        with self.freeze(False):
            self.user.add_coin(50)
            self.user.add_chat_coin(50)
            self.user.add_chat_coin(-50)  # 刪訊息回扣也不能扣
            self.user.add_voice_coin(50)
            self.user.add_stream_coin(50)
            self.user.coin += 500  # 抽獎路徑
        self.assertEqual(self.user.coin, 100)
        self.assertEqual(self.user.gain, 0)
        self.assertEqual(self.user.chat, 0)

    def test_frozen_still_allows_spending_and_transfer(self):
        with self.freeze(False):
            self.user.coin -= 30
            self.user.receive_transfer(20)
        self.assertEqual(self.user.coin, 90)
        self.assertEqual(self.user.gain, 0)  # 轉帳不算賺取

    def test_unfrozen_earns_normally(self):
        with self.freeze(True):
            self.user.add_chat_coin(10)
            self.user.coin += 5
        self.assertEqual(self.user.coin, 115)
        self.assertEqual(self.user.chat, 10)


if __name__ == "__main__":
    unittest.main()
