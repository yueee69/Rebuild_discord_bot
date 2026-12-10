"""
這裡用於計算各種購買的消耗
"""
from contextlib import nullcontext

from core import constants


class Calculater:
    @staticmethod
    def exchange_fortune(user_object: object, fortune: int):
        user_data = getattr(user_object, "user", user_object)
        manager = getattr(user_data, "manager", None)
        with (manager.batch() if manager else nullcontext()):  # 扣幣與加陽壽同一次 commit
            user_data.coin -= fortune * constants.FORTUNE_COIN_PRICE
            user_data.fortune += fortune
        if hasattr(user_object, "save_all_users"):
            user_object.save_all_users()

    @staticmethod
    def daily_shop_buy(user_object: object, coin: int):
        user_data = user_object.user
        user_data.coin -= coin
