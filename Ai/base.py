"""與廠商無關的共用型別。各 provider 負責把這些轉成自家 API 格式。"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal


class AiError(Exception):
    """AI 模組的錯誤基底。"""


class AiQuotaError(AiError):
    """額度不足；訊息可直接顯示給使用者。"""


# ---- 訊息內容區塊 ----
@dataclass
class TextBlock:
    text: str


@dataclass
class ImageBlock:
    media_type: str   # "image/png" 等
    data: str         # base64


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict


@dataclass
class ToolResultBlock:
    tool_use_id: str
    content: "str | list[TextBlock | ImageBlock]"   # 工具可回傳文字，或文字加圖片
    is_error: bool = False


Block = TextBlock | ImageBlock | ToolUseBlock | ToolResultBlock


@dataclass
class Message:
    role: Literal["user", "assistant"]   # 工具結果放在 role="user" 的 ToolResultBlock
    content: str | list[Block]


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict


# ---- 回應 ----
@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass
class AiResponse:
    text: str
    tool_calls: list[ToolUseBlock] = field(default_factory=list)
    stop_reason: str = ""   # "end" / "tool_use" / "max_tokens" / 其他
    model: str = ""
    usage: TokenUsage = field(default_factory=TokenUsage)
    # 原始 assistant 內容轉成的中立區塊，工具迴圈可直接當歷史訊息送回
    content: list[Block] = field(default_factory=list)


class AiProvider(ABC):
    """一家廠商的實作。只負責格式轉換與呼叫，不處理額度。"""
    name: str = ""
    default_model: str = ""

    @abstractmethod
    async def generate(self, *, model: str, messages: list[Message],
                       system: str | None = None, max_tokens: int = 1000,
                       temperature: float | None = None,
                       tools: list[ToolSpec] | None = None,
                       cache: bool = False) -> AiResponse:
        """cache：允許的 provider 會快取 system 提示（Claude），其他忽略。"""
