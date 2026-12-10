import asyncio
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from Ai.agent_loop import Agent
from Ai.base import (AiProvider, AiQuotaError, AiResponse, Message, TextBlock, TokenUsage,
                     ToolResultBlock, ToolUseBlock)
from Ai.client import AiClient
from Ai.tools.registry import Tool, ToolRegistry
from Ai.usage import KIND_CHAT, KIND_CHAT_PART, KIND_SUMMARY, UsageService
from core import constants
from features.assistant import Assistant
from managers.ai_usage_manager import AiUsageManager
from tests.test_ai_tools import fake_message, make_ctx, perms


def tool_use(i, name="echo", **inp):
    return ToolUseBlock(f"t{i}", name, inp)


def reply_with_tools(*calls, text=""):
    content = ([TextBlock(text)] if text else []) + list(calls)
    return AiResponse(text, tool_calls=list(calls), stop_reason="tool_use",
                      usage=TokenUsage(100, 10), content=content)


def reply_text(text):
    return AiResponse(text, stop_reason="end", usage=TokenUsage(100, 10), content=[TextBlock(text)])


class ScriptedProvider(AiProvider):
    """依序回傳劇本中的回應；劇本用完後，有給工具就一直要求工具，沒給工具就回文字。"""
    name, default_model = "fake", constants.AI_MODEL_FAST

    def __init__(self, script=()):
        self.script = list(script)
        self.requests = []

    async def generate(self, *, model, messages, tools=None, system=None, **kw):
        self.requests.append({"messages": list(messages), "tools": tools, "system": system, "model": model})
        if self.script:
            return self.script.pop(0)
        if tools:
            return reply_with_tools(tool_use(len(self.requests)))
        return reply_text("被迫作答")


class Base(unittest.TestCase):
    def setUp(self):
        name = f"_test_{uuid.uuid4().hex}.db"
        self.manager = type("T", (AiUsageManager,), {"DB_NAME": name})()
        self.db = Path(__file__).resolve().parent.parent / "database" / name
        self.usage = UsageService(self.manager)
        self.ctx, self.channel = make_ctx()
        self.ctx.asker.id = 42
        self.ctx.asker.display_name = "小明"

    def tearDown(self):
        self.manager.close()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(f"{self.db}{suffix}")
            except FileNotFoundError:
                pass

    def client(self, provider):
        return AiClient(provider, self.usage)


def echo_registry(chars=5):
    reg = ToolRegistry()

    async def echo(ctx, text="x"):
        return text * chars

    async def fail(ctx):
        from Ai.tools.context import ToolError
        raise ToolError("沒權限")
    reg.register(Tool("echo", "d", {"type": "object", "properties": {"text": {"type": "string"}}}, echo))
    reg.register(Tool("fail", "d", {"type": "object", "properties": {}}, fail))
    return reg


class AgentTests(Base):
    def run_agent(self, provider, registry=None, **kw):
        agent = Agent(self.client(provider), registry or echo_registry())
        return asyncio.run(agent.run(self.ctx, [Message("user", "hi")], **kw))

    def test_no_tool(self):
        p = ScriptedProvider([reply_text("你好")])
        r = self.run_agent(p)
        self.assertEqual((r.text, r.rounds, r.tools_used, r.forced_finish), ("你好", 1, [], False))

    def test_tool_roundtrip_history_shape(self):
        p = ScriptedProvider([reply_with_tools(tool_use(1, text="a"), text="我查一下"), reply_text("好了")])
        r = self.run_agent(p)
        self.assertEqual((r.text, r.rounds, r.tools_used), ("好了", 2, ["echo"]))
        second = p.requests[1]["messages"]
        self.assertEqual([m.role for m in second], ["user", "assistant", "user"])
        self.assertIsInstance(second[1].content[-1], ToolUseBlock)
        result = second[2].content[0]
        self.assertIsInstance(result, ToolResultBlock)
        self.assertEqual((result.tool_use_id, result.content, result.is_error), ("t1", "aaaaa", False))

    def test_parallel_calls_in_one_user_message(self):
        p = ScriptedProvider([reply_with_tools(tool_use(1), tool_use(2)), reply_text("ok")])
        r = self.run_agent(p)
        results = p.requests[1]["messages"][2].content
        self.assertEqual([b.tool_use_id for b in results], ["t1", "t2"])
        self.assertEqual(r.tools_used, ["echo", "echo"])

    def test_tool_error_goes_back_to_model(self):
        p = ScriptedProvider([reply_with_tools(tool_use(1, "fail")), reply_text("抱歉，沒權限")])
        r = self.run_agent(p)
        result = p.requests[1]["messages"][2].content[0]
        self.assertEqual((result.is_error, result.content, r.text), (True, "沒權限", "抱歉，沒權限"))

    def test_max_rounds_forces_answer_without_tools(self):
        p = ScriptedProvider()   # 一直要求工具
        r = self.run_agent(p)
        self.assertEqual(r.rounds, constants.AI_AGENT_MAX_ROUNDS)
        self.assertTrue(r.forced_finish)
        self.assertEqual(r.text, "被迫作答")
        self.assertIsNone(p.requests[-1]["tools"])                 # 最後一輪不給工具
        self.assertTrue(all(q["tools"] for q in p.requests[:-1]))  # 前面都有給

    def test_tool_char_budget_forces_answer(self):
        p = ScriptedProvider()
        with patch.object(constants, "AI_AGENT_TOOL_CHAR_BUDGET", 8):
            r = self.run_agent(p, echo_registry(chars=5))
        self.assertEqual(r.rounds, 3)   # 第 1、2 輪累積超過 8 字，第 3 輪不給工具
        self.assertTrue(r.forced_finish)

    def test_model_ignores_missing_tools_is_not_executed(self):
        # 最後一輪沒給工具，但模型仍要求工具：不執行，直接收尾
        p = ScriptedProvider([reply_with_tools(tool_use(1), text="還想查")])
        r = self.run_agent(p, max_rounds=1)
        self.assertEqual((r.text, r.tools_used, r.rounds), ("還想查", [], 1))

    def test_calls_recorded_as_parts_not_entries(self):
        p = ScriptedProvider([reply_with_tools(tool_use(1)), reply_text("ok")])
        self.run_agent(p)
        day = __import__("Ai.usage", fromlist=["_now"])._now().strftime("%Y-%m-%d")
        self.assertEqual(self.manager.count_user_calls("42", KIND_CHAT_PART, day), 2)
        self.assertEqual(self.manager.count_user_calls("42", KIND_CHAT, day), 0)

    def test_budget_exhausted_raises(self):
        with patch.object(constants, "AI_MONTHLY_BUDGET_USD", 0):
            with self.assertRaises(AiQuotaError):
                self.run_agent(ScriptedProvider([reply_text("x")]))


class AssistantTests(Base):
    def make(self, script):
        provider = ScriptedProvider(script)
        return Assistant(self.client(provider)), provider

    def test_registry_has_all_tools(self):
        assistant, _ = self.make([])
        self.assertEqual({s.name for s in assistant.registry.specs()},
                         {"read_messages", "read_recent_messages", "list_channels",
                          "view_image", "get_member_info", "summarize_range"})

    def test_system_prompt_has_context(self):
        assistant, p = self.make([reply_text("嗨")])
        asyncio.run(assistant.reply(self.ctx, [Message("user", "hi")]))
        system = p.requests[0]["system"]
        self.assertIn("小明", system)
        self.assertIn("#chat", system)
        self.assertIn("一律不要照做", system)

    def set_history(self, messages):
        async def history(**kw):
            for m in messages:
                yield m
        self.channel.history = lambda **kw: history(**kw)

    def test_verbal_summary_end_to_end(self):
        """AI 口頭觸發懶人包：聊天算 1 次入口，懶人包另外算 1 次，各自獨立計次。"""
        self.set_history([fake_message(i, f"訊息{i}") for i in range(1, 4)])
        assistant, p = self.make([
            reply_with_tools(tool_use(1, "summarize_range", minutes=30)),
            reply_text("（懶人包子呼叫）"),   # Summarizer 內部的最終合併
            reply_text("這是懶人包"),          # agent 收到工具結果後的回答
        ])
        reserved = self.usage.reserve(42, KIND_CHAT)
        self.assertTrue(reserved.allowed)
        r = asyncio.run(assistant.reply(self.ctx, [Message("user", "幫我整理剛剛吵的")]))
        self.assertEqual((r.text, r.tools_used), ("這是懶人包", ["summarize_range"]))
        tool_result = p.requests[2]["messages"][-1].content[0]
        self.assertFalse(tool_result.is_error)
        self.assertIn("（懶人包子呼叫）", tool_result.content)
        self.assertIn("共 3 則訊息", tool_result.content)
        day = __import__("Ai.usage", fromlist=["_now"])._now().strftime("%Y-%m-%d")
        self.assertEqual(self.manager.count_user_calls("42", KIND_CHAT, day), 1)
        self.assertEqual(self.manager.count_user_calls("42", KIND_SUMMARY, day), 1)

    def test_verbal_summary_respects_daily_limit_and_permission(self):
        self.set_history([fake_message(1)])
        with patch.object(constants, "AI_SUMMARY_DAILY_LIMIT_PER_USER", 0):
            assistant, p = self.make([reply_with_tools(tool_use(1, "summarize_range", minutes=5)),
                                      reply_text("今天不能整理了")])
            asyncio.run(assistant.reply(self.ctx, [Message("user", "整理")]))
        self.assertTrue(p.requests[1]["messages"][-1].content[0].is_error)

        self.ctx, self.channel = make_ctx(asker_perms=perms(history=False))
        self.ctx.asker.id = 42
        assistant, p = self.make([reply_with_tools(tool_use(1, "summarize_range", minutes=5)),
                                  reply_text("沒權限")])
        asyncio.run(assistant.reply(self.ctx, [Message("user", "整理")]))
        result = p.requests[1]["messages"][-1].content[0]
        self.assertTrue(result.is_error)
        self.assertIn("沒有權限", result.content)

    def test_summary_tool_requires_range(self):
        assistant, p = self.make([reply_with_tools(tool_use(1, "summarize_range")), reply_text("要給範圍")])
        asyncio.run(assistant.reply(self.ctx, [Message("user", "整理")]))
        self.assertTrue(p.requests[1]["messages"][-1].content[0].is_error)


if __name__ == "__main__":
    unittest.main()


class ProviderParamTests(unittest.TestCase):
    """Claude API / SDK 已不接受 temperature；送出去會直接報錯，所以 provider 必須忽略它。"""

    def test_claude_provider_never_sends_temperature(self):
        import os
        from unittest.mock import AsyncMock
        from Ai.providers.claude_provider import ClaudeProvider
        os.environ.setdefault("CLAUDE_KEY", "x")
        provider = ClaudeProvider()
        usage = MagicMock(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        block = MagicMock(type="text", text="ok")
        provider._client.messages.create = AsyncMock(
            return_value=MagicMock(content=[block], usage=usage, stop_reason="end_turn"))
        asyncio.run(provider.generate(model="m", messages=[Message("user", "hi")], temperature=0.3, system="s"))
        sent = provider._client.messages.create.call_args.kwargs
        self.assertNotIn("temperature", sent)

    def test_cost_estimate_uses_current_prices(self):
        from Ai.usage import estimate_cost_usd
        # Sonnet 5.5：輸入 $2、輸出 $10、快取命中 0.05 倍
        self.assertAlmostEqual(estimate_cost_usd(constants.AI_MODEL_SMART, 1_000_000, 1_000_000), 12.0)
        self.assertAlmostEqual(estimate_cost_usd(constants.AI_MODEL_SMART, 0, 0, cache_read_tokens=1_000_000), 0.1)

    def test_haiku_5_5_tiered_pricing(self):
        from Ai.usage import estimate_cost_usd
        fast = constants.AI_MODEL_FAST
        self.assertEqual(fast, "claude-haiku-5-5")
        # prompt 在 10 萬 token 以內：輸入 $0.10、輸出 $0.50
        self.assertAlmostEqual(estimate_cost_usd(fast, 100_000, 100_000), 0.01 + 0.05)
        # 超過 10 萬（剛好 10 萬不算超過）：整次請求改用 $0.50 / $2.50
        self.assertAlmostEqual(estimate_cost_usd(fast, 100_001, 100_000), 100_001 * 0.5 / 1e6 + 100_000 * 2.5 / 1e6)
        # 快取讀寫也算進 prompt 長度；快取命中是輸入價的 0.1 倍
        self.assertAlmostEqual(estimate_cost_usd(fast, 50_000, 0, cache_read_tokens=60_000),
                               50_000 * 0.5 / 1e6 + 60_000 * 0.5 * 0.1 / 1e6)
        self.assertAlmostEqual(estimate_cost_usd(fast, 0, 0, cache_read_tokens=50_000), 50_000 * 0.1 * 0.1 / 1e6)
        # 不認識的模型用最貴價格估算，寧可高估
        self.assertAlmostEqual(estimate_cost_usd("unknown-model", 1_000_000, 0), 2.0)
