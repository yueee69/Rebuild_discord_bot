import asyncio
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from Ai.base import AiProvider, AiResponse, ImageBlock, TokenUsage
from Ai.client import AiClient
from Ai.usage import KIND_SUMMARY, KIND_SUMMARY_PART, UsageService
from core import constants
from features import summarizer as sm
from managers.ai_usage_manager import AiUsageManager
from tests.test_ai_tools import fake_message, make_ctx, perms


class FakeProvider(AiProvider):
    name, default_model = "fake", constants.AI_MODEL_FAST

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    async def generate(self, *, model, messages, **kw):
        self.calls.append((model, messages))
        number = len(self.calls)
        await asyncio.sleep(0)
        if self.fail_on is not None and number == self.fail_on:
            raise RuntimeError("api down")
        return AiResponse("摘要內容", model=model, usage=TokenUsage(1000, 100))


def image_attachment():
    a = MagicMock()
    a.content_type, a.size = "image/png", 10

    async def read():
        return b"png"
    a.read = read
    return a


class SummarizerTests(unittest.TestCase):
    def setUp(self):
        name = f"_test_{uuid.uuid4().hex}.db"
        self.manager = type("T", (AiUsageManager,), {"DB_NAME": name})()
        self.db = Path(__file__).resolve().parent.parent / "database" / name
        self.provider = FakeProvider()
        self.usage = UsageService(self.manager)
        self.summarizer = sm.Summarizer(AiClient(self.provider, self.usage))
        self.ctx, self.channel = make_ctx()
        self.ctx.asker.id = 42

    def tearDown(self):
        self.manager.close()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(f"{self.db}{suffix}")
            except FileNotFoundError:
                pass

    def set_messages(self, messages):
        async def history(**kw):
            for m in messages:
                yield m
        self.channel.history = lambda **kw: history(**kw)

    def run_summary(self, start=1, end=10_000):
        return asyncio.run(self.summarizer.run(self.ctx, self.channel, start, end))

    def count(self, kind):
        return self.manager.count_user_calls("42", kind, sm_day())

    def test_single_chunk(self):
        self.set_messages([fake_message(i) for i in range(1, 6)])
        result = self.run_summary()
        self.assertEqual((result.message_count, result.chunk_count), (5, 1))
        self.assertEqual([c[0] for c in self.provider.calls], [constants.AI_MODEL_SMART])
        self.assertEqual((self.count(KIND_SUMMARY), self.count(KIND_SUMMARY_PART)), (1, 1))

    def test_multi_chunk_counts_as_one_use(self):
        self.set_messages([fake_message(i) for i in range(1, 6)])
        with patch.object(constants, "AI_SUMMARY_CHUNK_SIZE", 2):
            result = self.run_summary()
        self.assertEqual(result.chunk_count, 3)
        models = [c[0] for c in self.provider.calls]
        self.assertEqual(models, [constants.AI_MODEL_FAST] * 3 + [constants.AI_MODEL_SMART])
        self.assertEqual((self.count(KIND_SUMMARY), self.count(KIND_SUMMARY_PART)), (1, 4))

    def test_daily_limit_counts_summaries_not_api_calls(self):
        self.set_messages([fake_message(i) for i in range(1, 6)])
        with patch.object(constants, "AI_SUMMARY_CHUNK_SIZE", 2), \
                patch.object(constants, "AI_SUMMARY_DAILY_LIMIT_PER_USER", 2):
            self.run_summary()
            self.run_summary()
            with self.assertRaises(sm.SummaryError) as cm:
                self.run_summary()
        self.assertIn("上限", str(cm.exception))

    def test_cooldown_does_not_block_parts(self):
        self.set_messages([fake_message(i) for i in range(1, 6)])
        with patch.object(constants, "AI_SUMMARY_CHUNK_SIZE", 2), \
                patch.object(constants, "AI_COOLDOWN_SECONDS", 1000):
            self.run_summary()                      # 子呼叫不受冷卻影響
            with self.assertRaises(sm.SummaryError):
                self.run_summary()                  # 第二次入口才受冷卻

    def test_too_many_messages(self):
        self.set_messages([fake_message(i) for i in range(1, 6)])
        with patch.object(constants, "AI_SUMMARY_MAX_MESSAGES", 3):
            # fetch_range 多取 1 則來偵測超過，這裡的假 history 會全部吐出
            with self.assertRaises(sm.SummaryError) as cm:
                self.run_summary()
        self.assertIn("超過", str(cm.exception))
        self.assertEqual((self.count(KIND_SUMMARY), len(self.provider.calls)), (0, 0))

    def test_empty_range_not_charged(self):
        self.set_messages([])
        with self.assertRaises(sm.SummaryError):
            self.run_summary()
        self.assertEqual(self.count(KIND_SUMMARY), 0)

    def test_no_permission(self):
        self.ctx, self.channel = make_ctx(asker_perms=perms(history=False))
        self.ctx.asker.id = 42
        self.set_messages([fake_message(1)])
        with self.assertRaises(sm.SummaryError):
            self.run_summary()
        self.assertEqual(len(self.provider.calls), 0)

    def test_images_included_and_capped(self):
        self.set_messages([fake_message(1, attachments=[image_attachment(), image_attachment()]),
                           fake_message(2, attachments=[image_attachment()])])
        with patch.object(constants, "AI_SUMMARY_MAX_IMAGES", 2):
            result = self.run_summary()
        self.assertEqual((result.image_count, result.images_skipped), (2, 1))
        blocks = self.provider.calls[0][1][0].content
        self.assertEqual(sum(isinstance(b, ImageBlock) for b in blocks), 2)

    def test_failed_image_is_skipped_not_fatal(self):
        bad = image_attachment()

        async def boom():
            raise OSError("download failed")
        bad.read = boom
        self.set_messages([fake_message(1, attachments=[bad])])
        result = self.run_summary()
        self.assertEqual((result.image_count, result.images_skipped), (0, 1))

    def test_one_chunk_failure_aborts_all(self):
        self.provider.fail_on = 2
        self.set_messages([fake_message(i) for i in range(1, 9)])
        with patch.object(constants, "AI_SUMMARY_CHUNK_SIZE", 2):
            with self.assertRaises(RuntimeError):
                self.run_summary()
        self.assertEqual(sm._running_channels, set())   # 失敗後仍會釋放頻道鎖

    def test_failure_not_refunded_by_default(self):
        self.provider.fail_on = 1
        self.set_messages([fake_message(1)])
        with self.assertRaises(RuntimeError):
            self.run_summary()
        self.assertEqual(self.count(KIND_SUMMARY), 1)

    def test_failure_refunded_when_switch_on(self):
        self.provider.fail_on = 1
        self.set_messages([fake_message(1)])
        with patch.object(constants, "AI_REFUND_ON_FAILURE", True):
            with self.assertRaises(RuntimeError):
                self.run_summary()
        self.assertEqual(self.count(KIND_SUMMARY), 0)

    def test_success_never_refunded(self):
        self.set_messages([fake_message(1)])
        with patch.object(constants, "AI_REFUND_ON_FAILURE", True):
            self.run_summary()
        self.assertEqual(self.count(KIND_SUMMARY), 1)

    def test_same_channel_runs_one_at_a_time(self):
        self.set_messages([fake_message(1)])

        async def go():
            first = asyncio.ensure_future(self.summarizer.run(self.ctx, self.channel, 1, 9))
            await asyncio.sleep(0)
            with self.assertRaises(sm.SummaryError):
                await self.summarizer.run(self.ctx, self.channel, 1, 9)
            await first
        asyncio.run(go())

    def test_budget_exhausted(self):
        self.set_messages([fake_message(1)])
        with patch.object(constants, "AI_MONTHLY_BUDGET_USD", 0):
            with self.assertRaises(sm.SummaryError) as cm:
                self.run_summary()
        self.assertIn("額度", str(cm.exception))


def sm_day():
    from Ai.usage import _now
    return _now().strftime("%Y-%m-%d")


if __name__ == "__main__":
    unittest.main()
