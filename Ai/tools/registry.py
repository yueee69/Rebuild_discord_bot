"""工具註冊表：註冊、參數驗證、執行與錯誤包裝。AI 只會看到 ToolSpec 與 ToolResultBlock。"""
import copy
from dataclasses import dataclass
from typing import Awaitable, Callable

from core import constants
from ..base import Block, ImageBlock, TextBlock, ToolResultBlock, ToolSpec, ToolUseBlock
from .context import ToolContext, ToolError

# handler 回傳文字，或文字加圖片
Handler = Callable[..., Awaitable["str | list[TextBlock | ImageBlock]"]]

_JSON_TYPES = {"string": str, "integer": int, "boolean": bool, "number": (int, float)}


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict    # JSON Schema（type=object，只支援單層的基本型別）
    handler: Handler      # async def handler(ctx: ToolContext, **params)
    cross_channel: bool = False   # True = 本質上就是跨頻道的工具（如 list_channels），限制單頻道時整個隱藏

    def schema_for(self, ctx: "ToolContext | None") -> dict:
        """限制單頻道時，把 channel_id 參數從 schema 拿掉（模型看不到、驗證也不收）。"""
        if ctx is None or ctx.allow_cross_channel or "channel_id" not in self.input_schema.get("properties", {}):
            return self.input_schema
        schema = copy.deepcopy(self.input_schema)
        schema["properties"].pop("channel_id")
        return schema

    def spec(self, ctx: "ToolContext | None" = None) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.schema_for(ctx))


def _validate(schema: dict, params: dict) -> dict:
    props = schema.get("properties", {})
    for key in schema.get("required", []):
        if key not in params:
            raise ToolError(f"缺少必要參數：{key}")
    clean = {}
    for key, value in params.items():
        if key not in props:
            raise ToolError(f"不認識的參數：{key}")
        expected = _JSON_TYPES.get(props[key].get("type"))
        # bool 是 int 的子類別，要特別擋掉
        if expected and (not isinstance(value, expected) or (isinstance(value, bool) and expected is not bool)):
            raise ToolError(f"參數 {key} 型別不正確，應為 {props[key]['type']}。")
        if "enum" in props[key] and value not in props[key]["enum"]:
            raise ToolError(f"參數 {key} 必須是 {props[key]['enum']} 其中之一。")
        if isinstance(value, int) and not isinstance(value, bool):
            if "minimum" in props[key] and value < props[key]["minimum"]:
                raise ToolError(f"參數 {key} 不可小於 {props[key]['minimum']}。")
            if "maximum" in props[key] and value > props[key]["maximum"]:
                raise ToolError(f"參數 {key} 不可大於 {props[key]['maximum']}。")
        clean[key] = value
    return clean


def _truncate(blocks: "str | list[Block]"):
    limit = constants.AI_TOOL_RESULT_MAX_CHARS
    if isinstance(blocks, str):
        if len(blocks) > limit:
            return blocks[:limit] + f"\n…（結果過長，已截斷，僅顯示前 {limit} 字）"
        return blocks
    return blocks


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"工具重複註冊：{tool.name}")
        self._tools[tool.name] = tool

    @staticmethod
    def _visible(tool: Tool, ctx: "ToolContext | None") -> bool:
        return ctx is None or ctx.allow_cross_channel or not tool.cross_channel

    def specs(self, ctx: "ToolContext | None" = None) -> list[ToolSpec]:
        """給 ctx 時依該次對話的限制過濾（例如只能讀目前頻道）。"""
        return [t.spec(ctx) for t in self._tools.values() if self._visible(t, ctx)]

    async def execute(self, call: ToolUseBlock, ctx: ToolContext) -> ToolResultBlock:
        """永遠回傳 ToolResultBlock；任何失敗都包成 is_error，讓 AI 自己決定怎麼處理。"""
        tool = self._tools.get(call.name)
        if tool is not None and not self._visible(tool, ctx):
            tool = None   # 被隱藏的工具，對模型來說就是不存在
        if tool is None:
            return ToolResultBlock(call.id, f"沒有這個工具：{call.name}", is_error=True)
        try:
            params = _validate(tool.schema_for(ctx), call.input)
            result = await tool.handler(ctx, **params)
            return ToolResultBlock(call.id, _truncate(result))
        except ToolError as e:
            return ToolResultBlock(call.id, str(e), is_error=True)
        except Exception as e:
            # 不把內部例外細節給 AI（也不給使用者），只留紀錄
            print(f"(ai tool) {call.name} failed: {e.__class__.__name__}: {e}")
            return ToolResultBlock(call.id, "工具執行時發生內部錯誤。", is_error=True)
