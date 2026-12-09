"""工具註冊表：註冊、參數驗證、執行與錯誤包裝。AI 只會看到 ToolSpec 與 ToolResultBlock。"""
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

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.input_schema)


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

    def specs(self) -> list[ToolSpec]:
        return [t.spec() for t in self._tools.values()]

    async def execute(self, call: ToolUseBlock, ctx: ToolContext) -> ToolResultBlock:
        """永遠回傳 ToolResultBlock；任何失敗都包成 is_error，讓 AI 自己決定怎麼處理。"""
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResultBlock(call.id, f"沒有這個工具：{call.name}", is_error=True)
        try:
            params = _validate(tool.input_schema, call.input)
            result = await tool.handler(ctx, **params)
            return ToolResultBlock(call.id, _truncate(result))
        except ToolError as e:
            return ToolResultBlock(call.id, str(e), is_error=True)
        except Exception as e:
            # 不把內部例外細節給 AI（也不給使用者），只留紀錄
            print(f"(ai tool) {call.name} failed: {e.__class__.__name__}: {e}")
            return ToolResultBlock(call.id, "工具執行時發生內部錯誤。", is_error=True)
