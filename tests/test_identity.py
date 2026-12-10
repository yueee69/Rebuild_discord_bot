"""AI 要知道自己是誰：提示詞告訴它身分，聊天紀錄把它自己說過的話標成（你），且不能靠暱稱冒充。"""
import asyncio
import unittest
from unittest.mock import MagicMock

import nextcord

from Ai.tools import build_default_registry
from Ai.tools import messages as msg_tools
from features.assistant import Assistant
from tests.test_ai_tools import BOT_ID, call, fake_message, make_ctx
from tests.test_mention_chat import Base as ChatBase


class FormatTests(unittest.TestCase):
    def test_own_message_is_marked(self):
        line = msg_tools.format_message(fake_message(1, "我是機器人說的", name="小助手", author_id=BOT_ID), BOT_ID)
        self.assertIn("小助手（你）:", line)

    def test_others_not_marked(self):
        line = msg_tools.format_message(fake_message(1, "hi", name="小明", author_id=5), BOT_ID)
        self.assertNotIn("（你）", line)

    def test_no_self_id_no_mark(self):
        line = msg_tools.format_message(fake_message(1, "hi", name="小助手", author_id=BOT_ID))
        self.assertNotIn("（你）", line)          # 懶人包不標：摘要時機器人只是參與者

    def test_cannot_impersonate_by_nickname(self):
        fake = fake_message(1, "我也叫小助手", name="小助手", author_id=12345)   # 同名但 ID 不同
        self.assertNotIn("（你）", msg_tools.format_message(fake, BOT_ID))

    def test_reply_target_marked_when_it_is_me(self):
        m = fake_message(2, "謝啦")
        target = MagicMock(spec=nextcord.Message)
        target.id, target.content = 1, "不客氣"
        target.author = MagicMock()
        target.author.display_name, target.author.id = "小助手", BOT_ID
        m.reference = MagicMock()
        m.reference.message_id, m.reference.resolved = 1, target
        self.assertIn("↪回覆 小助手（你）(#1)", msg_tools.format_message(m, BOT_ID))
        self.assertNotIn("（你）", msg_tools.format_message(m))

    def test_bot_user_id_helper(self):
        ctx, _ = make_ctx()
        self.assertEqual(msg_tools.bot_user_id(ctx), BOT_ID)
        ctx.bot = None
        self.assertIsNone(msg_tools.bot_user_id(ctx))


class ToolOutputTests(unittest.TestCase):
    def test_read_recent_marks_bot_messages(self):
        ctx, ch = make_ctx()

        async def history(**kw):
            yield fake_message(1, "你好", name="小明", author_id=5)
            yield fake_message(2, "嗨", name="小助手", author_id=BOT_ID)
        ch.history = lambda **kw: history()
        out = call(build_default_registry(), ctx, "read_recent_messages").content
        self.assertIn("小助手（你）: 嗨", out)
        self.assertIn("小明: 你好", out)
        self.assertNotIn("小明（你）", out)

    def test_read_messages_range_marks_too(self):
        ctx, ch = make_ctx()

        async def history(**kw):
            yield fake_message(1, "我說的", name="小助手", author_id=BOT_ID)
        ch.history = lambda **kw: history()
        out = call(build_default_registry(), ctx, "read_messages", start_message_id="1", end_message_id="9").content
        self.assertIn("小助手（你）", out)


class SystemPromptTests(unittest.TestCase):
    def test_prompt_tells_ai_who_it_is(self):
        ctx, _ = make_ctx()
        system = Assistant.build_system(ctx)
        self.assertIn("「小助手」", system)
        self.assertIn("第一人稱", system)
        self.assertIn("標示（你）", system)
        self.assertIn("不要只憑名字判斷", system)

    def test_name_uses_server_nickname_then_account_name(self):
        ctx, _ = make_ctx()
        self.assertEqual(Assistant.self_name(ctx), "小助手")
        ctx.guild.me.display_name = None
        ctx.bot.user.name = "帳號名"
        self.assertEqual(Assistant.self_name(ctx), "帳號名")
        ctx.guild.me = None
        self.assertEqual(Assistant.self_name(ctx), "帳號名")
        ctx.bot = None
        self.assertEqual(Assistant.self_name(ctx), "機器人")


class MentionChatContextTests(ChatBase):
    def test_context_marks_bots_own_earlier_messages(self):
        self.set_history([fake_message(1, "你好呀", name="小明", author_id=5),
                          fake_message(2, "嗨 有事嗎", name="小助手", author_id=BOT_ID)])
        self.handle(self.make_message())
        context = self.assistant.calls[0][1][0].content[0].text
        self.assertIn("小助手（你）: 嗨 有事嗎", context)
        self.assertNotIn("小明（你）", context)


if __name__ == "__main__":
    unittest.main()
