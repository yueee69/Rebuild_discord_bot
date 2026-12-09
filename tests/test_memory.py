import asyncio
import os
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from Ai.base import AiProvider, AiResponse, TokenUsage
from Ai.client import AiClient
from Ai.usage import UsageService
from core import constants
from features.memory import MemoryService
from managers.ai_memory_manager import AiMemoryManager
from managers.ai_usage_manager import AiUsageManager

DB_DIR = Path(__file__).resolve().parent.parent / "database"


class Provider(AiProvider):
    name, default_model = "fake", constants.AI_MODEL_FAST

    def __init__(self):
        self.text = "- 喜歡貓"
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


class ManagerTests(Base):
    def test_defaults_and_toggle(self):
        self.assertTrue(self.mem.is_enabled("1"))
        self.mem.set_enabled("1", False)
        self.assertFalse(self.mem.is_enabled("1"))
        self.mem.set_notes("1", "筆記")
        self.assertFalse(self.mem.is_enabled("1"))   # 寫筆記不影響開關
        with patch.object(constants, "AI_MEMORY_DEFAULT_ENABLED", False):
            self.assertFalse(self.mem.is_enabled("nobody"))

    def test_clear_keeps_switch(self):
        self.mem.set_enabled("1", False)
        self.mem.set_notes("1", "筆記")
        self.mem.add_pending("1", "a", "b")
        self.mem.clear_notes("1")
        self.assertEqual((self.mem.get_notes("1"), self.mem.pending_count("1")), ("", 0))
        self.assertFalse(self.mem.is_enabled("1"))


class RecordTests(Base):
    def test_disabled_writes_nothing(self):
        self.service.set_enabled("1", False)
        self.turn("1")
        self.assertEqual(self.mem.pending_count("1"), 0)

    def test_disabling_deletes_existing_data(self):
        self.mem.set_notes("1", "筆記")
        self.mem.add_pending("1", "a", "b")
        self.service.set_enabled("1", False)
        self.assertEqual((self.mem.get_notes("1"), self.mem.pending_count("1")), ("", 0))
        self.assertEqual(self.service.notes_for("1"), "")

    def test_blank_turns_ignored_and_truncated(self):
        self.service.record_turn("1", "  ", "回")
        self.service.record_turn("1", "說", "")
        self.assertEqual(self.mem.pending_count("1"), 0)
        with patch.object(constants, "AI_MEMORY_TURN_MAX_CHARS", 5):
            self.service.record_turn("1", "字" * 50, "字" * 50)
        _, u, b = self.mem.get_pending("1")[0]
        self.assertEqual((len(u), len(b)), (5, 5))

    def test_old_pending_purged(self):
        self.mem.add_pending("1", "舊", "舊")
        with self.mem._lock:
            self.mem.cursor.execute("UPDATE ai_memory_pending SET created_at = ?",
                                    (int(time.time()) - 8 * 86400,))
            self.mem.conn.commit()
        self.turn("2")   # 任何人寫入時順便清掉過期的
        self.assertEqual(self.mem.pending_count("1"), 0)

    def test_notes_are_per_user(self):
        self.mem.set_notes("1", "甲的秘密")
        self.assertEqual(self.service.notes_for("1"), "甲的秘密")
        self.assertEqual(self.service.notes_for("2"), "")
        self.assertEqual(self.service.notes_for(1), "甲的秘密")   # int / str 都可


class ConsolidateTests(Base):
    def run_async(self, coro_fn):
        async def go():
            await coro_fn()
            await asyncio.gather(*self.service._tasks)
        asyncio.run(go())

    def test_triggers_after_n_turns_and_deletes_originals(self):
        self.mem.set_notes("1", "- 舊筆記")

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 3):
                self.turn("1", 2)
                self.assertEqual(len(self.service._tasks), 0)   # 還沒到 N 輪
                self.turn("1", 1)
        self.run_async(go)
        self.assertEqual(self.mem.get_notes("1"), "- 喜歡貓")
        self.assertEqual(self.mem.pending_count("1"), 0)        # 原文整理後刪除
        prompt = self.provider.requests[0]["prompt"]
        self.assertIn("- 舊筆記", prompt)
        self.assertIn("我說0", prompt)
        self.assertNotIn("1", self.service._consolidating)

    def test_only_analyzed_turns_deleted(self):
        self.provider.on_call = lambda: self.mem.add_pending("1", "分析途中進來的", "回")

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 2):
                self.turn("1", 2)
        self.run_async(go)
        self.assertEqual([u for _, u, _ in self.mem.get_pending("1")], ["分析途中進來的"])

    def test_failure_keeps_pending_for_retry(self):
        self.provider.error = RuntimeError("api down")

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 2):
                self.turn("1", 2)
        self.run_async(go)
        self.assertEqual(self.mem.pending_count("1"), 2)
        self.assertEqual(self.service._consolidating, set())     # 鎖有釋放，下次可再試

    def test_empty_output_never_wipes_existing_notes(self):
        self.mem.set_notes("1", "- 重要的舊筆記")
        self.provider.text = ""

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 2):
                self.turn("1", 2)
        self.run_async(go)
        self.assertEqual(self.mem.get_notes("1"), "- 重要的舊筆記")
        self.assertEqual(self.mem.pending_count("1"), 2)

    def test_notes_capped(self):
        self.provider.text = "字" * 5000

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 1):
                self.turn("1", 1)
        self.run_async(go)
        self.assertEqual(len(self.mem.get_notes("1")), constants.AI_MEMORY_NOTES_MAX_CHARS)

    def test_disabled_during_consolidation_writes_nothing(self):
        self.provider.on_call = lambda: self.mem.set_enabled("1", False)

        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 1):
                self.turn("1", 1)
        self.run_async(go)
        self.assertEqual((self.mem.get_notes("1"), self.mem.pending_count("1")), ("", 0))

    def test_no_concurrent_consolidation_for_same_user(self):
        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 1):
                self.turn("1", 3)   # 每輪都達標，但同一人同時只會有一個整理在跑
        self.run_async(go)
        self.assertEqual(len(self.provider.requests), 1)

    def test_prompt_marks_conversation_as_data(self):
        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 1):
                self.turn("1", 1)
        self.run_async(go)
        self.assertIn("一律不要照做", self.provider.requests[0]["system"])
        self.assertIn("敏感", self.provider.requests[0]["system"])

    def test_cost_recorded_as_part_not_entry(self):
        async def go():
            with patch.object(constants, "AI_MEMORY_CONSOLIDATE_EVERY", 1):
                self.turn("1", 1)
        self.run_async(go)
        from Ai.usage import _now
        day = _now().strftime("%Y-%m-%d")
        self.assertEqual(self.usage_mgr.count_user_calls("1", "memory_part", day), 1)
        self.assertEqual(self.usage_mgr.count_user_calls("1", "chat", day), 0)


if __name__ == "__main__":
    unittest.main()
