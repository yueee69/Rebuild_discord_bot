import asyncio
import contextlib
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import nextcord

from Ai.agent_loop import AgentResult
from Ai.base import AiError, AiQuotaError, ImageBlock, TextBlock
from Ai.usage import KIND_CHAT, UsageService, _now
from core import constants
from events.impl import mention_chat as mc
from managers.ai_usage_manager import AiUsageManager
from tests.test_ai_tools import fake_message, make_ctx, perms

GUILD_ID = constants.ENABLE_COMMAND_USE_GUILDS[0]
BOT_ID = 999


class StubMemory:
    def __init__(self):
        self.notes = {}
        self.recorded = []

    def notes_for(self, user_id):
        return self.notes.get(user_id, "")

    def record_turn(self, user_id, user_text, bot_text):
        self.recorded.append((user_id, user_text, bot_text))


class StubAssistant:
    def __init__(self, usage, text="你好呀"):
        self.usage = usage
        self.text = text
        self.calls = []
        self.error = None
        self.gate = None

    async def reply(self, ctx, messages, **kw):
        self.calls.append((ctx, messages))
        self.kwargs = kw
        if self.gate:
            await self.gate.wait()
        if self.error:
            raise self.error
        return AgentResult(self.text, 1)


def image_attachment(ok=True):
    a = MagicMock()
    a.content_type, a.size = "image/png", 10

    async def read():
        if not ok:
            raise OSError("fail")
        return b"png"
    a.read = read
    return a


class Base(unittest.TestCase):
    def setUp(self):
        name = f"_test_{uuid.uuid4().hex}.db"
        self.manager = type("T", (AiUsageManager,), {"DB_NAME": name})()
        self.db = Path(__file__).resolve().parent.parent / "database" / name
        self.usage = UsageService(self.manager)

        self.bot = MagicMock()
        self.bot.user = MagicMock()
        self.bot.user.id = BOT_ID
        self.chat = mc.MentionChat(self.bot)
        self.assistant = StubAssistant(self.usage)
        self.chat._assistant = self.assistant
        self.memory = StubMemory()
        self.chat._memory = self.memory

        self.ctx, self.channel = make_ctx()
        self.channel.guild.id = GUILD_ID
        self.channel.guild.get_channel_or_thread.side_effect = lambda i: self.channel if i == 10 else None

        @contextlib.asynccontextmanager
        async def typing():
            yield
        self.channel.typing = typing
        self.channel.send = AsyncMock()
        self.history = [fake_message(1, "前情提要")]
        self.set_history(self.history)

    def tearDown(self):
        self.manager.close()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(f"{self.db}{suffix}")
            except FileNotFoundError:
                pass

    def set_history(self, msgs):
        self.history_kwargs = {}

        def history(**kw):
            self.history_kwargs.update(kw)

            async def gen():
                for m in msgs:
                    yield m
            return gen()
        self.channel.history = history

    def make_message(self, content=f"<@{BOT_ID}> 你好", attachments=(), author_bot=False, mentions_bot=True):
        m = MagicMock()
        m.content = content
        m.author = MagicMock()
        m.author.id, m.author.display_name, m.author.bot = 42, "小明", author_bot
        m.guild = self.channel.guild
        m.channel = self.channel
        m.attachments = list(attachments)
        m.mentions = [self.bot.user] if mentions_bot else []
        m.reply = AsyncMock()
        return m

    def handle(self, message):
        asyncio.run(self.chat.handle(message))

    def chat_count(self):
        return self.manager.count_user_calls("42", KIND_CHAT, _now().strftime("%Y-%m-%d"))


class FilterTests(Base):
    def test_is_for_me(self):
        self.assertTrue(self.chat._is_for_me(self.make_message()))
        self.assertFalse(self.chat._is_for_me(self.make_message(author_bot=True)))
        self.assertFalse(self.chat._is_for_me(self.make_message(mentions_bot=False)))
        dm = self.make_message()
        dm.guild = None
        self.assertFalse(self.chat._is_for_me(dm))
        other = self.make_message()
        other.guild = MagicMock()
        other.guild.id = 1
        self.assertTrue(self.chat._is_for_me(other))  # AI 聊天不限定伺服器名單

    def test_clean_text(self):
        other = MagicMock()
        other.id, other.display_name = 7, "阿明"
        m = self.make_message(f"<@!{BOT_ID}> 你覺得 <@7> 怎麼樣")
        m.mentions = [self.bot.user, other]
        self.assertEqual(self.chat.clean_text(m), "你覺得 @阿明 怎麼樣")

    def test_split_message(self):
        text = "\n".join(["行" * 100] * 50)
        parts = mc.split_message(text)
        self.assertTrue(all(len(p) <= 1900 for p in parts))
        self.assertEqual("".join(parts).replace("\n", ""), text.replace("\n", ""))
        self.assertEqual(mc.split_message("短"), ["短"])
        self.assertEqual(len(mc.split_message("x" * 4000)), 3)   # 沒換行時硬切


class HandleTests(Base):
    def test_normal_reply_is_safe_and_counted(self):
        m = self.make_message()
        self.handle(m)
        m.reply.assert_awaited_once()
        args, kw = m.reply.call_args
        self.assertEqual(args[0], "你好呀")
        self.assertEqual(kw["allowed_mentions"].to_dict(), nextcord.AllowedMentions.none().to_dict())
        self.assertFalse(kw["mention_author"])
        self.assertEqual(self.chat_count(), 1)

    def test_chat_context_is_single_channel_only(self):
        self.handle(self.make_message())
        self.assertFalse(self.assistant.calls[0][0].allow_cross_channel)

    def test_context_excludes_trigger_and_is_wrapped(self):
        m = self.make_message()
        self.handle(m)
        self.assertIs(self.history_kwargs["before"], m)
        blocks = self.assistant.calls[0][1][0].content
        self.assertIn("<messages>", blocks[0].text)
        self.assertIn("前情提要", blocks[0].text)
        self.assertIn("小明 對你說：你好", blocks[1].text)

    def test_no_context_when_asker_cannot_read_history(self):
        self.channel.permissions_for.side_effect = lambda who: perms(history=False) \
            if who is not self.channel.guild.me else perms()
        m = self.make_message()
        self.handle(m)
        self.assertEqual(self.history_kwargs, {})   # 根本沒去讀歷史
        blocks = self.assistant.calls[0][1][0].content
        self.assertEqual(len(blocks), 1)

    def test_images_attached_and_failures_skipped(self):
        m = self.make_message(attachments=[image_attachment(), image_attachment(ok=False)])
        self.handle(m)
        blocks = self.assistant.calls[0][1][0].content
        self.assertEqual(sum(isinstance(b, ImageBlock) for b in blocks), 1)

    def test_image_cap(self):
        m = self.make_message(attachments=[image_attachment() for _ in range(9)])
        with patch.object(constants, "AI_CHAT_MAX_IMAGES", 3):
            self.handle(m)
        blocks = self.assistant.calls[0][1][0].content
        self.assertEqual(sum(isinstance(b, ImageBlock) for b in blocks), 3)

    def test_memory_notes_injected_for_asker_only(self):
        self.memory.notes = {42: "- 喜歡貓", 7: "- 別人的秘密"}
        self.handle(self.make_message())
        text = " ".join(b.text for b in self.assistant.calls[0][1][0].content if hasattr(b, "text"))
        self.assertIn("喜歡貓", text)
        self.assertNotIn("別人的秘密", text)

    def test_no_notes_block_when_empty(self):
        self.handle(self.make_message())
        text = " ".join(b.text for b in self.assistant.calls[0][1][0].content if hasattr(b, "text"))
        self.assertNotIn("記憶筆記", text)

    def test_turn_recorded_after_successful_reply(self):
        self.handle(self.make_message())
        self.assertEqual(self.memory.recorded, [(42, "你好", "你好呀")])

    def test_turn_not_recorded_on_failure_or_empty_reply(self):
        self.assistant.error = RuntimeError("x")
        self.handle(self.make_message())
        self.assistant.error, self.assistant.text = None, ""
        self.handle(self.make_message())
        self.assertEqual(self.memory.recorded, [])

    def test_only_mention_costs_nothing(self):
        m = self.make_message(f"<@{BOT_ID}>")
        self.handle(m)
        self.assertIn("叫我", m.reply.call_args.args[0])
        self.assertEqual((self.chat_count(), len(self.assistant.calls)), (0, 0))

    def test_image_only_is_allowed(self):
        m = self.make_message(f"<@{BOT_ID}>", attachments=[image_attachment()])
        self.handle(m)
        self.assertEqual(len(self.assistant.calls), 1)

    def test_quota_denied(self):
        with patch.object(constants, "AI_CHAT_DAILY_LIMIT_PER_USER", 0):
            m = self.make_message()
            self.handle(m)
        self.assertIn("上限", m.reply.call_args.args[0])
        self.assertEqual(len(self.assistant.calls), 0)

    def test_one_at_a_time_per_channel(self):
        async def go():
            self.assistant.gate = asyncio.Event()
            first, second = self.make_message(), self.make_message()
            task = asyncio.ensure_future(self.chat.handle(first))
            await asyncio.sleep(0.05)
            await self.chat.handle(second)
            self.assertIn("還在處理", second.reply.call_args.args[0])
            self.assistant.gate.set()
            await task
            self.assertEqual(first.reply.call_args.args[0], "你好呀")
            self.assertEqual(self.chat_count(), 1)   # 被擋下的那次不扣次數
        asyncio.run(go())

    def test_ai_error_message_shown_and_lock_released(self):
        self.assistant.error = AiQuotaError("本月 AI 額度已用完，下個月再來吧。")
        m = self.make_message()
        self.handle(m)
        self.assertIn("額度", m.reply.call_args.args[0])
        self.assertEqual(self.chat._busy_channels, set())

    def test_unexpected_error_hides_details(self):
        self.assistant.error = RuntimeError("secret key abc")
        m = self.make_message()
        self.handle(m)
        self.assertNotIn("secret", m.reply.call_args.args[0])
        self.assertEqual(self.chat._busy_channels, set())
        self.assertEqual(self.chat_count(), 1)   # 預設失敗不退

    def test_refund_switch(self):
        self.assistant.error = RuntimeError("x")
        with patch.object(constants, "AI_REFUND_ON_FAILURE", True):
            self.handle(self.make_message())
        self.assertEqual(self.chat_count(), 0)

    def test_empty_ai_reply_has_fallback(self):
        self.assistant.text = ""
        m = self.make_message()
        self.handle(m)
        self.assertTrue(m.reply.call_args.args[0])

    def test_long_reply_split(self):
        self.assistant.text = "\n".join(["字" * 100] * 50)
        m = self.make_message()
        self.handle(m)
        self.assertGreaterEqual(self.channel.send.await_count, 1)
        self.assertTrue(all("allowed_mentions" in c.kwargs for c in self.channel.send.await_args_list))

    def test_maybe_handle_runs_in_background(self):
        async def go():
            m = self.make_message()
            self.chat.maybe_handle(m)
            self.assertEqual(len(self.chat._tasks), 1)
            await asyncio.gather(*self.chat._tasks)
            await asyncio.sleep(0)
            self.assertEqual(self.chat._tasks, set())
            m.reply.assert_awaited_once()
            ignored = self.make_message(mentions_bot=False)
            self.chat.maybe_handle(ignored)
            self.assertEqual(len(self.chat._tasks), 0)
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
