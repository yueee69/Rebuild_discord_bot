import os

from anthropic import AsyncAnthropic

from core import constants
from ..base import (AiProvider, AiResponse, ImageBlock, Message, TextBlock,
                    TokenUsage, ToolResultBlock, ToolSpec, ToolUseBlock)


def _block_to_api(block) -> dict:
    if isinstance(block, TextBlock):
        return {"type": "text", "text": block.text}
    if isinstance(block, ImageBlock):
        return {"type": "image",
                "source": {"type": "base64", "media_type": block.media_type, "data": block.data}}
    if isinstance(block, ToolUseBlock):
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    if isinstance(block, ToolResultBlock):
        content = block.content
        if not isinstance(content, str):
            content = [_block_to_api(b) for b in content]
        return {"type": "tool_result", "tool_use_id": block.tool_use_id,
                "content": content, "is_error": block.is_error}
    raise TypeError(f"不支援的區塊：{type(block)}")


def _message_to_api(message: Message) -> dict:
    if isinstance(message.content, str):
        return {"role": message.role, "content": message.content}
    return {"role": message.role, "content": [_block_to_api(b) for b in message.content]}


_STOP_REASONS = {"end_turn": "end", "tool_use": "tool_use", "max_tokens": "max_tokens"}


class ClaudeProvider(AiProvider):
    name = "claude"
    default_model = constants.AI_MODEL_FAST

    def __init__(self):
        self._client = AsyncAnthropic(api_key=os.environ.get("CLAUDE_KEY"))

    async def generate(self, *, model, messages, system=None, max_tokens=1000,
                       temperature=None, tools=None, cache=False) -> AiResponse:
        params = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [_message_to_api(m) for m in messages],
        }
        if system:
            if cache:
                params["system"] = [{"type": "text", "text": system,
                                     "cache_control": {"type": "ephemeral"}}]
            else:
                params["system"] = system
        # temperature 刻意不送：目前的 Claude API / SDK 已不接受這個參數（送了會直接報錯）。
        # 介面保留 temperature 是為了 GPT provider，這裡收到就忽略。
        if tools:
            params["tools"] = [{"name": t.name, "description": t.description,
                                "input_schema": t.input_schema} for t in tools]

        response = await self._client.messages.create(**params)

        content, tool_calls, texts = [], [], []
        for b in response.content:
            if b.type == "text":
                texts.append(b.text)
                content.append(TextBlock(b.text))
            elif b.type == "tool_use":
                call = ToolUseBlock(b.id, b.name, dict(b.input))
                tool_calls.append(call)
                content.append(call)

        u = response.usage
        return AiResponse(
            text="".join(texts).strip(),
            tool_calls=tool_calls,
            stop_reason=_STOP_REASONS.get(response.stop_reason, response.stop_reason or ""),
            model=model,
            usage=TokenUsage(
                input_tokens=u.input_tokens,
                output_tokens=u.output_tokens,
                cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            ),
            content=content,
        )
