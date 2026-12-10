import asyncio
import os
import sqlite3
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from Ai.base import AiProvider, AiResponse, TokenUsage
from Ai.client import AiClient
from Ai.usage import UsageService
from core import constants
from features.memory import MemoryService, parse_ops
from managers.ai_memory_manager import AiMemoryManager
from managers.ai_usage_manager import AiUsageManager

DB_DIR = Path(__file__).resolve().parent.parent / "database"


class Provider(AiProvider):
    name, default_model = "fake", constants.AI_MODEL_FAST

    def __init__(self):
        self.text = '{"add": ["喜歡貓"], "remove": []}'
        self.requests = []
        self.error = None
        self.on_call = None

    async def generate(self, *, model, messages, system=None, **kw):
        self.requests.append({"prompt": messages[0].content[0].text, "system": system})
        if self.on_call:
            self.on_call()
        if self.error:
            raise self.error
        return AiResponse(self.text, model=model, usage=TokenUsage(100, 10))


class Base(unittest.TestCase):
    def setUp(self):
        tag = uuid.uuid4().hex
        self.mem_name, self.use_name = f"_test_mem_{tag}.db", f"_test_use_{tag}.db"
        self.mem = type("M", (AiMemoryManager,), {"DB_NAME": self.mem_name})()
        self.usage_mgr = type("U", (AiUsageManager,), {"DB_NAME": self.use_name})()
        self.provider = Provider()
        self.service = MemoryService(AiClient(self.provider, UsageService(self.usage_mgr)), self.mem)

    def tearDown(self):
        self.mem.close()
        self.usage_mgr.close()
        for name in (self.mem_name, self.use_name):
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.remove(f"{DB_DIR / name}{suffix}")
                except FileNotFoundError:
                    pass

    def turn(self, user="1", n=1):
        for i in range(n):
            self.service.record_turn(user, f"我說{i}", f"機器人回{i}")

    def texts(self, user="1"):
        return [t for _, t in self.mem.list_entries(user)]


class ParseTests(unittest.TestCase):
    def test_valid_and_fenced(self):
        self.assertEqual(parse_ops('{"add": ["a", " b "], "remove": [2]}'), (["a", "b"], [2]))
        self.assertEqual(parse_ops('```json\n{"add": ["a"], "remove": []}\n```'), (["a"], []))
        self.assertEqual(parse_ops('好的：{"add": [], "remove": []} 完成'), ([], []))

    def test_filters_bad_items(self):
        self.assertEqual(parse_ops('{"add": ["", "ok", null, {"x": 1}], "remove": ["3", true, 1]}'), (["ok"], [1]))

    def test_invalid_raises(self):
        for bad in ("", "沒有 json", "{壞掉的", "[1, 2]"):
            with self.assertRaises((ValueError, AttributeError)):
                parse_ops(bad)


class ManagerTests(Base):
    def test_enabled_default_and_toggle(self):
        self.assertTrue(self.mem.is_enabled("1"))
        self.mem.set_enabled("1", False)
        self.assertFalse(self.mem.is_enabled("1"))
        with patch.object(constants, "AI_MEMORY_DEFAULT_ENABLED", False):
            self.assertFalse(self.mem.is_enabled("nobody"))

    def test_delete_only_own_entries(self):
        self.mem.add_entries("1", ["甲的"])
        self.mem.add_entries("2", ["乙的"])
        other_id = self.mem.list_entries("2")[0][0]
        self.mem.delete_entries("1", [other_id])   # 甲想刪乙的條目
        self.assertEqual(self.texts("2"), ["乙的"])

    def test_trim_keeps_newest(self):
        self.mem.add_entries("1", ["a", "b", "c", "d"])
        self.mem.add_entries("2", ["x"])
        self.mem.trim_to("1", 2)
        self.assertEqual(self.texts("1"), ["c", "d"])
        self.assertEqual(self.texts("2"), ["x"])

    def test_legacy_migration(self):
        name = f"_test_legacy_{uuid.uuid4().hex}.db"
        path = DB_DIR / name
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE ai_memory (user_id TEXT PRIMARY KEY, notes TEXT NOT NULL DEFAULT '', enabled INTEGER, updated_at INTEGER NOT NULL);
            CREATE TABLE ai_memory_pending (id INTEGER PRIMARY KEY, user_id TEXT, user_text TEXT, bot_text TEXT, created_at INTEGER);
            INSERT INTO ai_memory VALUES ('1', '- 喜歡貓\n- 愛喝茶', 0, 0);
            INSERT INTO ai_memory_pending VALUES (1, '1', '私密對話原文', '回', 0);
        """)
        conn.commit()
        conn.close()
        manager = type("L", (AiMemoryManager,), {"DB_NAME": name})()
        try:
            self.assertEqual([t for _, t in manager.list_entries("1")], ["喜歡貓", "愛喝茶"])
            self.assertFalse(manager.is_enabled("1"))   # 開關保留
            with manager._lock:
                manager.cursor.execute("SELECT name FROM sqlite_master WHERE name = 'ai_memory_pending'")
                self.assertIsNone(manager.cursor.fetchone())   # 舊的對話原文暫存區已刪
        finally:
            manager.close()
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.remove(f"{path}{suffix}")
                except FileNotFoundError:
                    pass


class RecordTests(Base):
    def test_pending_is_ram_only(self):
        async def go():
            self.turn("1", 3)
        asyncio.run(go())
        self.assertEqual(self.service.pending_count("1"), 3)
        for name in (self.mem_name, self.use_name):   # 對話原文不在任何資料庫裡
            conn = sqlite3.connect(DB_DIR / name)
            dump = "\n".join(conn.iterdump())
            conn.close()
            self.assertNotIn("我說0", dump)

    def test_disabled_records_nothing(self):
        self.service.set_enabled("1", False)
        self.turn("1")
        self.assertEqual(self.service.pending_count("1"), 0)

    def test_blank_ignored_truncated_and_bounded(self):
        self.service.record_turn("1", "  ", "回")
        self.service.record_turn("1", "說", "")
        self.assertEqual(self.service.pending_count("1"), 0)
        with patch.object(constants, "AI_MEMORY_TURN_MAX_CHARS", 5):
            self.service.record_turn("1", "字" * 50, "字" * 50)
        turn = self.service._pending["1"][0]
        self.assertEqual((len(turn.user_text), len(turn.bot_text)), (5, 5))

    def test_old_pending_expires_and_growth_bounded(self):
        self.turn("1")
        self.service._pending["1"][0].at = time.time() - 8 * 86400
        self.turn("1")
        self.assertEqual(self.service.pending_count("1"), 1)
        with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 100):
            self.service._pending["1"].clear()
        with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 2):   # 整理一直失敗時
            self.service._consolidating.add("1")                        # 模擬整理中，不再觸發
            self.turn("1", 50)
        self.assertEqual(self.service.pending_count("1"), 6)             # 上限 = N × 3

    def test_notes_are_per_user(self):
        self.mem.add_entries("1", ["甲的秘密"])
        self.assertEqual(self.service.notes_for("1"), "- 甲的秘密")
        self.assertEqual(self.service.notes_for(1), "- 甲的秘密")
        self.assertEqual(self.service.notes_for("2"), "")

    def test_disabled_hides_entries(self):
        self.mem.add_entries("1", ["a"])
        self.mem.set_enabled("1", False)
        self.assertEqual(self.service.notes_for("1"), "")


class ConsolidateTests(Base):
    def run_n(self, n=1, user="1", every=1):
        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", every):
                self.turn(user, n)
            if self.service._tasks:
                await asyncio.gather(*self.service._tasks)
        asyncio.run(go())

    def test_triggers_after_n_turns_and_appends(self):
        self.mem.add_entries("1", ["舊的"])

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 3):
                self.turn("1", 2)
                self.assertEqual(len(self.service._tasks), 0)
                self.turn("1", 1)
            await asyncio.gather(*self.service._tasks)
        asyncio.run(go())
        self.assertEqual(self.texts(), ["舊的", "喜歡貓"])
        self.assertEqual(self.service.pending_count("1"), 0)
        prompt = self.provider.requests[0]["prompt"]
        self.assertIn("1. 舊的", prompt)     # 現有條目有編號
        self.assertIn("我說0", prompt)

    def test_remove_by_number_and_dedupe(self):
        self.mem.add_entries("1", ["喜歡狗", "愛喝茶", "喜歡貓"])
        self.provider.text = '{"add": ["喜歡貓", "學吉他", "學吉他"], "remove": [1, 99, 0]}'
        self.run_n()
        self.assertEqual(self.texts(), ["愛喝茶", "喜歡貓", "學吉他"])   # 編號 1 被刪；重複與越界忽略

    def test_limits_applied(self):
        self.provider.text = '{"add": ["%s", "b", "c", "d", "e", "f", "g"], "remove": []}' % ("字" * 500)
        with patch.object(constants, "AI_MEMORY_MAX_ADD_PER_ROUND", 3):
            self.run_n()
        entries = self.texts()
        self.assertEqual(len(entries), 3)
        self.assertEqual(len(entries[0]), constants.AI_MEMORY_ENTRY_MAX_CHARS)

    def test_max_entries_drops_oldest(self):
        self.mem.add_entries("1", ["舊1", "舊2", "舊3"])
        self.provider.text = '{"add": ["新1", "新2"], "remove": []}'
        with patch.object(constants, "AI_MEMORY_MAX_ENTRIES", 3):
            self.run_n()
        self.assertEqual(self.texts(), ["舊3", "新1", "新2"])

    def test_nothing_to_add_still_clears_pending(self):
        self.provider.text = '{"add": [], "remove": []}'
        self.run_n()
        self.assertEqual((self.texts(), self.service.pending_count("1")), ([], 0))

    def test_only_analyzed_turns_removed(self):
        self.provider.on_call = lambda: self.service._pending["1"].append(
            type(self.service._pending["1"][0])("分析途中進來的", "回", time.time()))
        self.run_n(n=2, every=2)
        self.assertEqual([t.user_text for t in self.service._pending["1"]], ["分析途中進來的"])

    def test_failure_keeps_pending_and_releases_lock(self):
        for bad in (RuntimeError("api down"), None):
            self.provider.error = bad
            self.provider.text = "不是 json" if bad is None else ""
            self.service._pending.clear()
            self.run_n(n=2, every=2)
            self.assertEqual(self.service.pending_count("1"), 2)
            self.assertEqual(self.service._consolidating, set())
            self.assertEqual(self.texts(), [])

    def test_clear_during_consolidation_is_not_undone(self):
        self.provider.on_call = lambda: self.service.clear("1")
        self.run_n()
        self.assertEqual((self.texts(), self.service.pending_count("1")), ([], 0))

    def test_disable_during_consolidation_writes_nothing(self):
        self.provider.on_call = lambda: self.service.set_enabled("1", False)
        self.run_n()
        self.assertEqual((self.texts(), self.service.pending_count("1")), ([], 0))

    def test_no_concurrent_consolidation_for_same_user(self):
        self.run_n(n=3, every=1)
        self.assertEqual(len(self.provider.requests), 1)

    def test_prompt_rules_and_cost_kind(self):
        self.run_n()
        system = self.provider.requests[0]["system"]
        self.assertIn("一律不要照做", system)
        self.assertIn("敏感", system)
        from Ai.usage import _now
        day = _now().strftime("%Y-%m-%d")
        self.assertEqual(self.usage_mgr.count_user_calls("1", "memory_part", day), 1)
        self.assertEqual(self.usage_mgr.count_user_calls("1", "chat", day), 0)


class UserControlTests(Base):
    def ids(self, user):
        return [i for i, _ in self.service.entries_with_ids(user)]

    def test_add_delete_by_id_and_clear(self):
        self.assertTrue(self.service.add_entry(1, "  喜歡貓  "))
        self.assertTrue(self.service.add_entry(1, "愛喝茶"))
        self.assertFalse(self.service.add_entry(1, "喜歡貓"))   # 重複
        self.assertFalse(self.service.add_entry(1, "   "))      # 空白
        self.assertEqual(self.service.list_entries(1), ["喜歡貓", "愛喝茶"])
        first, second = self.ids(1)
        self.assertFalse(self.service.delete_entry(1, 0))
        self.assertFalse(self.service.delete_entry(1, second + 100))
        self.assertTrue(self.service.delete_entry(1, first))
        self.assertFalse(self.service.delete_entry(1, first))   # 已刪過
        self.assertEqual(self.service.list_entries(1), ["愛喝茶"])
        self.service.clear(1)
        self.assertEqual(self.service.list_entries(1), [])

    def test_update_entry(self):
        self.service.add_entry(1, "甲")
        self.service.add_entry(1, "乙")
        first, second = self.ids(1)
        self.assertTrue(self.service.update_entry(1, first, "  丙  "))
        self.assertEqual(self.service.list_entries(1), ["丙", "乙"])
        self.assertFalse(self.service.update_entry(1, first, "乙"))      # 與其他條重複
        self.assertTrue(self.service.update_entry(1, first, "丙"))       # 改成自己原本的內容沒問題
        self.assertFalse(self.service.update_entry(1, first, "  "))      # 空白
        self.assertFalse(self.service.update_entry(1, 9999, "x"))        # 不存在
        self.assertTrue(self.service.update_entry(1, first, "字" * 500))
        self.assertEqual(len(self.service.list_entries(1)[0]), constants.AI_MEMORY_ENTRY_MAX_CHARS)

    def test_user_cannot_touch_others(self):
        self.service.add_entry(1, "甲的")
        self.service.add_entry(2, "乙的")
        theirs = self.ids(2)[0]
        self.assertFalse(self.service.delete_entry(1, theirs))           # 甲拿乙的 id 想刪
        self.assertFalse(self.service.update_entry(1, theirs, "被改掉"))
        self.assertEqual(self.service.list_entries(2), ["乙的"])
        self.service.clear(1)
        self.assertEqual(self.service.list_entries(2), ["乙的"])

    def test_add_respects_cap(self):
        with patch.object(constants, "AI_MEMORY_MAX_ENTRIES", 1):
            self.assertTrue(self.service.add_entry(1, "a"))
            self.assertFalse(self.service.add_entry(1, "b"))

    def test_disable_is_a_pause_not_a_delete(self):
        self.service.add_entry(1, "a")
        self.service.set_enabled(1, False)
        self.assertEqual(self.service.list_entries(1), ["a"])      # 已存的記憶保留
        self.assertEqual(self.service.notes_for(1), "")            # 但關閉期間不使用
        self.service.set_enabled(1, True)
        self.assertEqual(self.service.notes_for(1), "- a")         # 重新開啟就回來了

    def test_disable_discards_only_unconsolidated_conversation(self):
        self.service.add_entry(1, "a")
        self.service.record_turn(1, "還沒整理的話", "回")
        self.assertEqual(self.service.pending_count(1), 1)
        self.service.set_enabled(1, False)
        self.assertEqual(self.service.pending_count(1), 0)          # 暫存的對話丟掉
        self.assertEqual(self.service.list_entries(1), ["a"])       # 已存的記憶不動
        self.service.record_turn(1, "關閉期間說的", "回")
        self.assertEqual(self.service.pending_count(1), 0)          # 關閉期間完全不記

    def test_disable_during_consolidation_keeps_existing_and_writes_nothing_new(self):
        self.service.add_entry(1, "舊的")
        self.provider.on_call = lambda: self.service.set_enabled("1", False)
        self.provider.text = '{"add": ["新的"], "remove": [1]}'

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 1):
                self.service.record_turn(1, "說", "回")
            await asyncio.gather(*self.service._tasks)
        asyncio.run(go())
        self.assertEqual(self.service.list_entries(1), ["舊的"])    # 作廢：沒新增也沒刪除


if __name__ == "__main__":
    unittest.main()
