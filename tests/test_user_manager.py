import sqlite3
import threading
import unittest
from unittest import mock

from core import constants
from managers.user_manager import User, UserManager


def make_manager() -> UserManager:
    """不走 Singleton／實體檔案的 in-memory UserManager。"""
    m = UserManager.__new__(UserManager)
    m._lock = threading.RLock()
    m.conn = sqlite3.connect(":memory:")
    m.cursor = m.conn.cursor()
    m._states = {}
    m._dirty_states = set()
    m._batch_depth = 0
    m._closed = False
    m._remember_database_signature = lambda: None
    m._reload_if_database_changed = lambda: None
    m._init_schema()
    return m


class CountingConn:
    """包住 sqlite 連線，計算 commit 次數。"""

    def __init__(self, conn):
        self._conn = conn
        self.commits = 0

    def commit(self):
        self.commits += 1
        self._conn.commit()

    def __getattr__(self, name):
        return getattr(self._conn, name)


class UserManagerTest(unittest.TestCase):
    def setUp(self):
        self.m = make_manager()
        patcher = mock.patch.object(constants, "ECONOMY_EARNING_ENABLED", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_user(self, uid, coin):
        user = self.m.get(uid)
        user.coin = coin
        return user

    def row(self, uid):
        self.m.cursor.execute("SELECT coin, total_gain FROM account_state WHERE user_id=?", (uid,))
        return self.m.cursor.fetchone()

    def test_transfer_moves_coins_in_one_commit(self):
        a, b = self.make_user("1", 100), self.make_user("2", 0)
        self.m.conn = CountingConn(self.m.conn)
        self.m.cursor = self.m.conn.cursor()
        gain_before = b.gain
        self.assertTrue(self.m.transfer("1", "2", 40))
        self.assertEqual(self.m.conn.commits, 1)
        self.assertEqual((a.coin, b.coin), (60, 40))
        self.assertEqual(b.gain, gain_before)  # 轉帳不算賺取
        self.assertEqual(self.row("1")[0], 60)
        self.assertEqual(self.row("2")[0], 40)

    def test_transfer_rejects_bad_requests(self):
        self.make_user("1", 10)
        self.assertFalse(self.m.transfer("1", "2", 50))  # 餘額不足
        self.assertFalse(self.m.transfer("1", "2", 0))
        self.assertFalse(self.m.transfer("1", "1", 5))   # 自己轉自己
        self.assertFalse(self.m.transfer("999", "1", 5))  # 寄件人不存在
        self.assertEqual(self.row("1")[0], 10)

    def test_user_datas_keeps_object_identity(self):
        user = self.make_user("1", 100)
        self.m.get("2")
        datas = self.m.UserDatas  # 模擬 /排行榜 觸發的重載
        self.assertIs(datas["1"], user)
        user.coin -= 30  # 持有舊參照的流程（如商店確認頁）仍然有效
        self.assertEqual(self.row("1")[0], 70)

    def test_reload_from_database_updates_in_place(self):
        user = self.make_user("1", 100)
        self.m.cursor.execute("UPDATE account_state SET coin = 555 WHERE user_id='1'")
        self.m.conn.commit()
        self.m.reload_from_database()
        self.assertIs(self.m.get("1"), user)
        self.assertEqual(user.coin, 555)

    def test_daily_reset_single_commit(self):
        for uid in "123":
            self.make_user(uid, 0)
        self.m.get("1")._chat_today = 50
        self.m.conn = CountingConn(self.m.conn)
        self.m.cursor = self.m.conn.cursor()
        self.assertTrue(self.m.reset_daily_activity_if_needed())
        self.assertEqual(self.m.conn.commits, 1)
        self.assertEqual(self.m.get("1").chat, 0)
        self.assertFalse(self.m.reset_daily_activity_if_needed())  # 同一天不重複


if __name__ == "__main__":
    unittest.main()
