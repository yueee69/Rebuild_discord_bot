"""與廠商無關的客戶端：額度檢查 → 呼叫 provider → 記錄用量。"""
from core import constants
from .base import AiProvider, AiQuotaError, AiResponse, Message, TextBlock, ToolSpec
from .usage import UsageService


class AiClient:
    def __init__(self, provider: AiProvider, usage: UsageService | None = None):
        self.provider = provider
        self.usage = usage or UsageService()

    async def generate(self, *, user_id: int | str, kind: str, messages: list[Message],
                       system: str | None = None, model: str | None = None,
                       max_tokens: int = 1000, temperature: float | None = None,
                       tools: list[ToolSpec] | None = None, cache: bool = False) -> AiResponse:
        """額度不足時丟 AiQuotaError（訊息可直接給使用者看）。"""
        quota = self.usage.check(user_id, kind)
        if not quota.allowed:
            raise AiQuotaError(quota.reason)

        model = model or self.provider.default_model
        response = await self.provider.generate(
            model=model, messages=messages, system=system, max_tokens=max_tokens,
            temperature=temperature, tools=tools, cache=cache,
        )
        u = response.usage
        self.usage.record(user_id, kind, model, u.input_tokens, u.output_tokens,
                          u.cache_read_tokens, u.cache_write_tokens)
        return response

    async def ask(self, *, user_id: int | str, kind: str, question: str,
                  system: str | None = None, **kwargs) -> str:
        """單輪純文字的快捷方式，直接回傳文字。"""
        response = await self.generate(
            user_id=user_id, kind=kind,
            messages=[Message("user", [TextBlock(question)])],
            system=system, **kwargs,
        )
        return response.text
