import asyncio
import unittest
from unittest.mock import patch

import nextcord

from Ai.usage import KIND_RANDOM, RANDOM_USER_ID, _now
from core import constants
from events.impl import mention_chat as mc
from tests.test_ai_tools import fake_message, perms
from tests.test_mention_chat import Base

CHANNEL_ID = 10   # make_ctx 建立的頻道 ID


class RandomBase(Base):
    def setUp(self):
        super().setUp()
        patches = [
            patch.object(constants, "AI_RANDOM_REPLY_CHANNEL_IDS", (CHANNEL_ID,)),
            patch.object(constants, "AI_RANDOM_REPLY_CHANCE", 1.0),
            patch.object(constants, "AI_RANDOM_REPLY_COOLDOWN_SECONDS", 1800),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.assistant.text = "哈哈對欸"

    def msg(self, content="今天天氣真的很好欸", **kw):
        return self.make_message(content, mentions_bot=False, **kw)

    def random_count(self):
        return self.manager.count_user_calls(RANDOM_USER_ID, KIND_RANDOM, _now().strftime("%Y-%m-%d"))

    def trigger(self, message):
        async def go():
            self.chat.maybe_handle(message)
            if self.chat._tasks:
                await asyncio.gather(*self.chat._tasks)
        asyncio.run(go())


class FilterTests(RandomBase):
    def test_disabled_when_whitelist_empty(self):
        with patch.object(constants, "AI_RANDOM_REPLY_CHANNEL_IDS", ()):
            self.assertFalse(self.chat._should_random_reply(self.msg()))

    def test_chance_zero_never_triggers(self):
        with patch.object(constants, "AI_RANDOM_REPLY_CHANCE", 0.0):
            self.assertFalse(any(self.chat._should_random_reply(self.msg()) for _ in range(200)))

    def test_ignored_messages(self):
        for m in (self.msg(author_bot=True), self.msg("短"), self.msg("!這是一個指令喔喔喔"),
                  self.msg("/slash command here"), self.make_message("<@999> 你好呀你好呀", mentions_bot=True)):
            self.assertFalse(self.chat._should_random_reply(m), m.content)

    def test_dm_ignored_other_guild_allowed(self):
        dm = self.msg()
        dm.guild = None
        other = self.msg()
        other.guild = type("G", (), {"id": 1})()
        self.assertFalse(self.chat._should_random_reply(dm))
        self.assertTrue(self.chat._should_random_reply(other))  # 不限定伺服器名單，靠頻道白名單控管

    def test_other_channel_ignored(self):
        with patch.object(constants, "AI_RANDOM_REPLY_CHANNEL_IDS", (555,)):
            self.assertFalse(self.chat._should_random_reply(self.msg()))

    def test_mention_takes_priority_over_random(self):
        m = self.make_message("<@999> 你好呀你好呀", mentions_bot=True)
        self.trigger(m)
        self.assertEqual(self.random_count(), 0)
        self.assertEqual(self.memory.recorded[0][0], 42)   # 走的是一般對話


class ReplyTests(RandomBase):
    def test_posts_safe_reply_without_tools_or_memory(self):
        m = self.msg()
        self.trigger(m)
        args, kw = m.reply.call_args
        self.assertEqual(args[0], "哈哈對欸")
        self.assertEqual(kw["allowed_mentions"].to_dict(), nextcord.AllowedMentions.none().to_dict())
        ctx, _ = self.assistant.calls[0]
        self.assertFalse(ctx.allow_cross_channel)
        self.assertFalse(self.assistant.kwargs["tools_enabled"])
        self.assertEqual(self.assistant.kwargs["user_id"], RANDOM_USER_ID)
        self.assertEqual(self.assistant.kwargs["max_tokens"], constants.AI_RANDOM_REPLY_MAX_TOKENS)
        self.assertIn("SKIP", self.assistant.kwargs["extra_system"])
        self.assertEqual(self.memory.recorded, [])          # 插話不寫入個人記憶
        self.assertEqual(self.random_count(), 1)

    def test_prompt_includes_trigger_message_context(self):
        self.set_history([fake_message(1, "前一句"), fake_message(2, "最新這句")])
        m = self.msg()
        self.trigger(m)
        prompt = self.assistant.calls[0][1][0].content[0].text
        self.assertIn("最新這句", prompt)
        self.assertIn("<messages>", prompt)
        self.assertIsNone(self.history_kwargs["before"])   # 不排除最新一則（它就是插話對象）

    def test_skip_posts_nothing(self):
        for text in ("[SKIP]", "", "  [SKIP]  "):
            self.assistant.text = text
            self.chat._random_last.clear()
            m = self.msg()
            self.trigger(m)
            m.reply.assert_not_awaited()

    def test_cooldown_blocks_second(self):
        first = self.msg()
        self.trigger(first)
        self.assertFalse(self.chat._should_random_reply(self.msg()))
        with patch.object(constants, "AI_RANDOM_REPLY_COOLDOWN_SECONDS", 0):
            self.assertTrue(self.chat._should_random_reply(self.msg()))

    def test_cooldown_applies_even_when_skipped_or_failed(self):
        self.assistant.error = RuntimeError("boom")
        self.trigger(self.msg())
        self.assertFalse(self.chat._should_random_reply(self.msg()))

    def test_errors_are_silent(self):
        self.assistant.error = RuntimeError("secret detail")
        m = self.msg()
        self.trigger(m)
        m.reply.assert_not_awaited()
        self.channel.send.assert_not_awaited()
        self.assertEqual(self.chat._busy_channels, set())

    def test_daily_limit_is_global_and_silent(self):
        with patch.object(constants, "AI_RANDOM_REPLY_DAILY_LIMIT", 1):
            first, second = self.msg(), self.msg()
            self.trigger(first)
            self.chat._random_last.clear()
            self.trigger(second)
        first.reply.assert_awaited_once()
        second.reply.assert_not_awaited()
        self.assertEqual(len(self.assistant.calls), 1)

    def test_no_permission_stays_silent(self):
        self.channel.permissions_for.side_effect = lambda who: perms(history=False)
        m = self.msg()
        self.trigger(m)
        self.assertEqual(len(self.assistant.calls), 0)
        self.assertEqual(self.random_count(), 0)

    def test_busy_channel_skipped(self):
        self.chat._busy_channels.add(CHANNEL_ID)
        self.assertFalse(self.chat._should_random_reply(self.msg()))


if __name__ == "__main__":
    unittest.main()
