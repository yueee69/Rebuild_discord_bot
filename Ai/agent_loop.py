"""工具呼叫迴圈：模型提出工具請求 → 我們執行（含權限檢查）→ 結果送回 → 直到模型給出文字答案。"""
import asyncio
from dataclasses import dataclass, field

from core import constants
from .base import AiResponse, Message, TextBlock, ToolResultBlock
from .client import AiClient
from .tools.context import ToolContext
from .tools.registry import ToolRegistry
from .usage import KIND_CHAT_PART


@dataclass
class AgentResult:
    text: str
    rounds: int                                   # 實際呼叫模型的次數
    tools_used: list[str] = field(default_factory=list)
    forced_finish: bool = False                   # 因輪數或字數上限，被迫不再使用工具作答


def _result_chars(result: ToolResultBlock) -> int:
    if isinstance(result.content, str):
        return len(result.content)
    return sum(len(b.text) for b in result.content if isinstance(b, TextBlock))


class Agent:
    """
    不處理入口額度：呼叫端（@bot 對話、口頭懶人包）要先 usage.reserve() 登記一次，
    迴圈內的每次模型呼叫都是子呼叫（預設 chat_part），只受全域月度預算限制。
    """

    def __init__(self, client: AiClient, registry: ToolRegistry):
        self.client = client
        self.registry = registry

    async def run(self, ctx: ToolContext, messages: list[Message], *,
                  system: str | None = None, model: str | None = None,
                  kind: str = KIND_CHAT_PART, max_tokens: int = 1500,
                  max_rounds: int | None = None, user_id: int | str | None = None,
                  tools_enabled: bool = True) -> AgentResult:
        """user_id：用量記在誰名下，省略則為發問者。tools_enabled=False 時整個對話不提供工具。"""
        max_rounds = max_rounds or constants.AI_AGENT_MAX_ROUNDS
        history = list(messages)
        specs = self.registry.specs(ctx) if tools_enabled else []
        tools_used: list[str] = []
        tool_chars = 0

        for round_no in range(1, max_rounds + 1):
            # 最後一輪或工具結果已太多：不再提供工具，逼模型用現有資訊作答
            out_of_budget = tool_chars >= constants.AI_AGENT_TOOL_CHAR_BUDGET
            last_round = round_no == max_rounds
            allow_tools = bool(specs) and not last_round and not out_of_budget

            response: AiResponse = await self.client.generate(
                user_id=user_id if user_id is not None else ctx.asker.id, kind=kind, messages=history, system=system,
                model=model, max_tokens=max_tokens, tools=specs if allow_tools else None,
            )

            # 沒有工具請求，或這輪本來就沒開放工具（模型硬要呼叫也不執行）：用現有文字收尾
            if not response.tool_calls or not allow_tools:
                forced = not allow_tools and bool(tools_used)
                return AgentResult(response.text, round_no, tools_used, forced)

            history.append(Message("assistant", response.content))
            results = await asyncio.gather(*(self.registry.execute(c, ctx) for c in response.tool_calls))
            tools_used += [c.name for c in response.tool_calls]
            tool_chars += sum(_result_chars(r) for r in results)
            history.append(Message("user", list(results)))

        # 不會走到這裡：最後一輪不提供工具，一定會在上面 return
        raise RuntimeError("agent loop ended unexpectedly")

