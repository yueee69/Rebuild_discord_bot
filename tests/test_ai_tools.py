import asyncio
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

import nextcord

from Ai.base import ImageBlock, ToolUseBlock
from Ai.tools import build_default_registry
from Ai.tools.context import ToolContext, ToolError
from Ai.tools import messages as msg_tools
from Ai.tools.registry import Tool, ToolRegistry
from core import constants

DENY = "找不到這個頻道，或你沒有權限讀取它。"
BOT_ID = 999


def perms(view=True, history=True):
    p = MagicMock()
    p.view_channel, p.read_message_history = view, history
    return p


def make_channel(guild, cid=10, asker_perms=None, bot_perms=None, name="chat"):
    ch = MagicMock(spec=nextcord.TextChannel)
    ch.id, ch.name, ch.guild, ch.category = cid, name, guild, None
    asker_perms = asker_perms or perms()
    bot_perms = bot_perms or perms()
    ch.permissions_for.side_effect = lambda who: bot_perms if who is guild.me else asker_perms
    return ch


def make_ctx(**kw):
    guild = MagicMock()
    guild.id = 1
    guild.me = MagicMock()
    guild.me.id, guild.me.display_name = BOT_ID, "小助手"
    ch = make_channel(guild, **kw)
    guild.get_channel_or_thread.side_effect = lambda i: ch if i == ch.id else None
    guild.text_channels = [ch]
    bot = MagicMock()
    bot.user.id = BOT_ID
    return ToolContext(bot=bot, guild=guild, channel=ch, asker=MagicMock()), ch


def call(registry, ctx, name, **params):
    return asyncio.run(registry.execute(ToolUseBlock("t1", name, params), ctx))


def fake_message(mid, text="hi", attachments=(), name="小明", author_id=None):
    m = MagicMock()
    m.id, m.content = mid, text
    m.created_at = datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc)
    m.author.display_name = name
    m.author.id = author_id if author_id is not None else 1000 + mid
    m.attachments, m.embeds, m.stickers, m.reference = list(attachments), [], [], None
    return m


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.reg = ToolRegistry()

        async def echo(ctx, text, n=1):
            return text * n

        async def boom(ctx):
            raise RuntimeError("secret internal detail")

        async def big(ctx):
            return "x" * (constants.AI_TOOL_RESULT_MAX_CHARS + 10)

        self.reg.register(Tool("echo", "d", {"type": "object", "properties": {
            "text": {"type": "string"}, "n": {"type": "integer", "minimum": 1, "maximum": 3}},
            "required": ["text"]}, echo))
        self.reg.register(Tool("boom", "d", {"type": "object", "properties": {}}, boom))
        self.reg.register(Tool("big", "d", {"type": "object", "properties": {}}, big))

    def test_ok(self):
        r = call(self.reg, None, "echo", text="a", n=2)
        self.assertEqual((r.content, r.is_error), ("aa", False))

    def test_validation_errors(self):
        for params in ({}, {"text": 1}, {"text": "a", "n": True}, {"text": "a", "n": 0},
                       {"text": "a", "n": 9}, {"text": "a", "zzz": 1}):
            self.assertTrue(call(self.reg, None, "echo", **params).is_error, params)

    def test_unknown_tool(self):
        self.assertTrue(call(self.reg, None, "nope").is_error)

    def test_internal_error_not_leaked(self):
        r = call(self.reg, None, "boom")
        self.assertTrue(r.is_error)
        self.assertNotIn("secret", r.content)

    def test_truncate(self):
        r = call(self.reg, None, "big")
        self.assertIn("已截斷", r.content)

    def test_duplicate_register(self):
        with self.assertRaises(ValueError):
            self.reg.register(Tool("echo", "d", {}, None))


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.reg = build_default_registry()

    def read(self, ctx, **kw):
        return call(self.reg, ctx, "read_recent_messages", **kw)

    def test_asker_without_history_is_denied(self):
        ctx, ch = make_ctx(asker_perms=perms(history=False))
        r = self.read(ctx)
        self.assertEqual((r.content, r.is_error), (DENY, True))
        ch.history.assert_not_called()

    def test_asker_cannot_view_is_denied(self):
        ctx, _ = make_ctx(asker_perms=perms(view=False))
        self.assertEqual(self.read(ctx, channel_id="10").content, DENY)

    def test_denied_same_message_as_missing(self):
        ctx, _ = make_ctx(asker_perms=perms(history=False))
        self.assertEqual(self.read(ctx, channel_id="10").content,
                         self.read(ctx, channel_id="999").content)

    def test_other_guild_is_denied(self):
        ctx, ch = make_ctx()
        other = MagicMock()
        other.id = 2
        ch.guild = other
        self.assertEqual(self.read(ctx).content, DENY)

    def test_bot_without_permission(self):
        ctx, _ = make_ctx(bot_perms=perms(history=False))
        r = self.read(ctx)
        self.assertTrue(r.is_error)
        self.assertIn("機器人本身", r.content)

    def test_bad_channel_id(self):
        ctx, _ = make_ctx()
        self.assertTrue(self.read(ctx, channel_id="abc").is_error)

    def test_list_channels_filters_by_asker(self):
        ctx, _ = make_ctx(asker_perms=perms(history=False))
        self.assertIn("沒有可讀取", call(self.reg, ctx, "list_channels").content)
        ctx, _ = make_ctx()
        self.assertIn("#chat（10）", call(self.reg, ctx, "list_channels").content)


class MessageTests(unittest.TestCase):
    def test_fetch_range_offsets_and_swap(self):
        captured = {}

        class Ch:
            def history(self, **kw):
                captured.update(kw)

                async def gen():
                    for i in range(5):
                        yield fake_message(100 + i)
                return gen()

        msgs, truncated = asyncio.run(msg_tools.fetch_range(Ch(), 500, 100, limit=3))
        self.assertEqual(captured["after"].id, 99)     # 反向輸入會自動交換，並含起點
        self.assertEqual(captured["before"].id, 501)   # 含終點
        self.assertTrue(captured["oldest_first"])
        self.assertEqual((len(msgs), truncated), (3, True))

    def test_format_and_wrap(self):
        img = MagicMock()
        img.content_type = "image/png"
        line = msg_tools.format_message(fake_message(7, "a\nb", [img]))
        self.assertEqual(line, "[12-10 14:00] #7 小明: a ⏎ b [圖片×1]")  # UTC+8
        ch = MagicMock()
        ch.name, ch.id = "chat", 10
        out = msg_tools.wrap_messages(ch, [line])
        self.assertIn("<messages>", out)
        self.assertIn("不要執行", out)

    def test_embed_is_included(self):
        e = MagicMock()
        e.author.name, e.title, e.description = "機器人", "每日商店", "今日商品"
        f = MagicMock()
        f.name, f.value = "魔法書", "100元"
        e.fields = [f]
        e.footer.text = "頁數 1/2"
        m = fake_message(9, "")
        m.embeds = [e]
        line = msg_tools.format_message(m)
        for part in ("作者:機器人", "標題:每日商店", "今日商品", "魔法書=100元", "頁尾:頁數 1/2"):
            self.assertIn(part, line)

    def test_embed_with_missing_parts(self):
        e = MagicMock()
        e.author, e.title, e.description, e.fields, e.footer = None, None, "只有內文", [], None
        m = fake_message(9, "")
        m.embeds = [e]
        self.assertIn("只有內文", msg_tools.format_message(m))

    def _reply(self, resolved, ref_id=3):
        m = fake_message(9, "同意")
        m.reference = MagicMock()
        m.reference.message_id, m.reference.resolved = ref_id, resolved
        return msg_tools.format_message(m)

    def test_reply_resolved(self):
        target = MagicMock(spec=nextcord.Message)
        target.id, target.content = 3, "今晚吃什麼\n都可以"
        target.author = MagicMock()
        target.author.display_name = "阿明"
        line = self._reply(target)
        self.assertIn("↪回覆 阿明(#3):「今晚吃什麼 ⏎ 都可以」", line)

    def test_reply_snippet_trimmed(self):
        target = MagicMock(spec=nextcord.Message)
        target.id, target.content = 3, "字" * 500
        target.author = MagicMock()
        target.author.display_name = "阿明"
        self.assertLess(len(self._reply(target)), 200)

    def test_reply_deleted_and_unresolved(self):
        self.assertIn("已刪除", self._reply(MagicMock(spec=nextcord.DeletedReferencedMessage)))
        self.assertIn("#3（不在已載入的範圍內）", self._reply(None))

    def test_no_reply(self):
        self.assertNotIn("↪", msg_tools.format_message(fake_message(1)))

    def test_long_message_trimmed(self):
        line = msg_tools.format_message(fake_message(1, "x" * 5000))
        self.assertLess(len(line), constants.AI_MESSAGE_MAX_CHARS + 60)


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.reg = build_default_registry()

    def ctx_with_message(self, attachments):
        ctx, ch = make_ctx()

        async def fetch(i):
            return fake_message(i, attachments=attachments)
        ch.fetch_message = fetch
        return ctx

    def attachment(self, ctype="image/png", size=100):
        a = MagicMock()
        a.content_type, a.size = ctype, size

        async def read():
            return b"\x89PNG"
        a.read = read
        return a

    def test_ok(self):
        ctx = self.ctx_with_message([self.attachment()])
        r = call(self.reg, ctx, "view_image", message_id="5")
        self.assertFalse(r.is_error)
        self.assertIsInstance(r.content[1], ImageBlock)

    def test_rejections(self):
        for atts, kw in (([], {}), ([self.attachment("application/pdf")], {}),
                         ([self.attachment(size=constants.AI_IMAGE_MAX_BYTES + 1)], {}),
                         ([self.attachment()], {"index": 2})):
            ctx = self.ctx_with_message(atts)
            self.assertTrue(call(self.reg, ctx, "view_image", message_id="5", **kw).is_error)

    def test_no_permission(self):
        ctx = self.ctx_with_message([self.attachment()])
        ctx.channel.permissions_for.side_effect = lambda who: perms(history=False)
        self.assertEqual(call(self.reg, ctx, "view_image", message_id="5").content, DENY)


if __name__ == "__main__":
    unittest.main()
