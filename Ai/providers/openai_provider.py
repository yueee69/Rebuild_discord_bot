import os

from openai import AsyncOpenAI

from core import constants
from ..base import AiError, AiProvider, AiResponse, Message, TextBlock, TokenUsage

_STOP_REASONS = {"stop": "end", "length": "max_tokens", "tool_calls": "tool_use"}


class OpenAIProvider(AiProvider):
    """目前只支援純文字對話（圖片、工具呼叫等到真的需要時再補）。"""
    name = "gpt"
    default_model = constants.AI_MODEL_GPT

    def __init__(self):
        self._client = AsyncOpenAI(api_key=os.environ.get("CHATGPT_KEY"))

    @staticmethod
    def _to_text(message: Message) -> str:
        if isinstance(message.content, str):
            return message.content
        if all(isinstance(b, TextBlock) for b in message.content):
            return "".join(b.text for b in message.content)
        raise AiError("GPT provider 目前只支援純文字訊息")

    async def generate(self, *, model, messages, system=None, max_tokens=1000,
                       temperature=None, tools=None, cache=False) -> AiResponse:
        if tools:
            raise AiError("GPT provider 目前不支援工具呼叫")

        api_messages = []
        if system:
            api_messages.append({"role": "system", "content": system})
        api_messages += [{"role": m.role, "content": self._to_text(m)} for m in messages]

        params = {"model": model, "messages": api_messages, "max_tokens": max_tokens}
        if temperature is not None:
            params["temperature"] = temperature

        response = await self._client.chat.completions.create(**params)
        choice = response.choices[0]
        text = (choice.message.content or "").strip()
        u = response.usage

        return AiResponse(
            text=text,
            stop_reason=_STOP_REASONS.get(choice.finish_reason, choice.finish_reason or ""),
            model=model,
            usage=TokenUsage(
                input_tokens=u.prompt_tokens if u else 0,
                output_tokens=u.completion_tokens if u else 0,
            ),
            content=[TextBlock(text)],
        )
