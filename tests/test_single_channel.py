"""公開回覆情境（allow_cross_channel=False）：只能讀目前頻道，三道防線各自驗證。"""
import asyncio
import unittest
from unittest.mock import MagicMock

from Ai.agent_loop import Agent
from Ai.base import Message
from Ai.tools import build_default_registry
from Ai.tools.registry import ToolRegistry
from features.assistant import Assistant
from tests.test_agent import (Base, ScriptedProvider, reply_text, reply_with_tools, tool_use)
from tests.test_ai_tools import call, fake_message, make_channel, make_ctx

OTHER = 20


def restricted_ctx():
    ctx, ch = make_ctx()
    other = make_channel(ctx.guild, cid=OTHER, name="secret")
    ctx.guild.get_channel_or_thread.side_effect = lambda i: {10: ch, OTHER: other}.get(i)
    ctx.guild.text_channels = [ch, other]
    ctx.allow_cross_channel = False
    return ctx, ch, other


class SingleChannelTests(unittest.TestCase):
    def setUp(self):
        self.reg = build_default_registry()
        self.ctx, self.ch, self.other = restricted_ctx()

    def test_specs_hide_cross_channel_tools_and_param(self):
        names = {s.name for s in self.reg.specs(self.ctx)}
        self.assertNotIn("list_channels", names)
        for spec in self.reg.specs(self.ctx):
            self.assertNotIn("channel_id", spec.input_schema.get("properties", {}), spec.name)

    def test_specs_unrestricted_keep_everything(self):
        self.ctx.allow_cross_channel = True
        names = {s.name for s in self.reg.specs(self.ctx)}
        self.assertIn("list_channels", names)
        read = next(s for s in self.reg.specs(self.ctx) if s.name == "read_recent_messages")
        self.assertIn("channel_id", read.input_schema["properties"])

    def test_default_registry_schema_not_mutated(self):
        self.reg.specs(self.ctx)
        read = next(s for s in self.reg.specs() if s.name == "read_recent_messages")
        self.assertIn("channel_id", read.input_schema["properties"])

    def test_validation_rejects_channel_id(self):
        r = call(self.reg, self.ctx, "read_recent_messages", channel_id=str(OTHER))
        self.assertTrue(r.is_error)
        self.assertIn("不認識的參數", r.content)
        self.other.history.assert_not_called()

    def test_hidden_tool_cannot_be_called(self):
        r = call(self.reg, self.ctx, "list_channels")
        self.assertTrue(r.is_error)
        self.assertIn("沒有這個工具", r.content)

    def test_permission_layer_blocks_even_if_validation_bypassed(self):
        from Ai.tools.context import ToolError
        from Ai.tools.permissions import resolve_channel
        with self.assertRaises(ToolError):
            resolve_channel(self.ctx, str(OTHER))
        self.assertIs(resolve_channel(self.ctx, str(self.ch.id)), self.ch)   # 指定「目前頻道」本身可以
        self.assertIs(resolve_channel(self.ctx, None), self.ch)

    def test_current_channel_still_works(self):
        async def history(**kw):
            yield fake_message(1, "本頻道訊息")
        self.ch.history = lambda **kw: history(**kw)
        r = call(self.reg, self.ctx, "read_recent_messages")
        self.assertFalse(r.is_error)
        self.assertIn("本頻道訊息", r.content)

    def test_summary_tool_cannot_reach_other_channel(self):
        assistant = Assistant(MagicMock())
        r = call(assistant.registry, self.ctx, "summarize_range", minutes=5, channel_id=str(OTHER))
        self.assertTrue(r.is_error)

    def test_system_prompt_mentions_restriction(self):
        self.assertIn("/懶人包", Assistant.build_system(self.ctx))
        self.ctx.allow_cross_channel = True
        self.assertNotIn("無法查看其他頻道", Assistant.build_system(self.ctx))


class AgentSpecTests(Base):
    def test_agent_gives_model_only_filtered_tools(self):
        self.ctx, ch, _ = restricted_ctx()
        self.ctx.asker.id = 42
        provider = ScriptedProvider([reply_text("ok")])
        agent = Agent(self.client(provider), build_default_registry())
        asyncio.run(agent.run(self.ctx, [Message("user", "hi")]))
        tools = provider.requests[0]["tools"]
        self.assertNotIn("list_channels", {t.name for t in tools})
        self.assertTrue(all("channel_id" not in t.input_schema.get("properties", {}) for t in tools))

    def test_model_cannot_call_unlisted_cross_channel(self):
        self.ctx, ch, other = restricted_ctx()
        self.ctx.asker.id = 42
        provider = ScriptedProvider([
            reply_with_tools(tool_use(1, "read_recent_messages", channel_id=str(OTHER))),
            reply_text("不行"),
        ])
        agent = Agent(self.client(provider), build_default_registry())
        asyncio.run(agent.run(self.ctx, [Message("user", "看別的頻道")]))
        result = provider.requests[1]["messages"][-1].content[0]
        self.assertTrue(result.is_error)
        other.history.assert_not_called()


if __name__ == "__main__":
    unittest.main()
