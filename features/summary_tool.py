"""讓 AI 能口頭觸發懶人包的工具。與 /懶人包 共用同一個 Summarizer。"""
from datetime import datetime, timezone

from nextcord.utils import time_snowflake

from Ai.tools.context import ToolContext, ToolError
from Ai.tools.messages import parse_snowflake
from Ai.tools.permissions import resolve_channel
from Ai.tools.registry import Tool
from features.summarizer import Summarizer, SummaryError


def make_summary_tool(summarizer: Summarizer) -> Tool:
    async def handler(ctx: ToolContext, start_message_id: str | None = None,
                      end_message_id: str | None = None, minutes: int | None = None,
                      channel_id: str | None = None) -> str:
        channel = resolve_channel(ctx, channel_id)

        if minutes:
            # 「最近 N 分鐘」→ 用時間換算成訊息 ID 的範圍
            now = datetime.now(timezone.utc)
            start = time_snowflake(datetime.fromtimestamp(now.timestamp() - minutes * 60, timezone.utc))
            end = time_snowflake(now, high=True)
        elif start_message_id and end_message_id:
            start = parse_snowflake(start_message_id, "start_message_id")
            end = parse_snowflake(end_message_id, "end_message_id")
        else:
            raise ToolError("請提供 minutes，或同時提供 start_message_id 與 end_message_id。")

        try:
            result = await summarizer.run(ctx, channel, start, end)
        except SummaryError as e:
            raise ToolError(str(e))

        note = f"（共 {result.message_count} 則訊息"
        if result.image_count:
            note += f"、圖片 {result.image_count} 張"
        note += "）"
        return f"{result.text}\n{note}"

    return Tool(
        name="summarize_range",
        description=("為一大段聊天紀錄產生「懶人包」摘要（會讀圖片，適合幾百到幾千則訊息）。"
                     "使用者想整理、摘要、看重點時用這個，不要自己用 read 工具逐則讀完再整理。"
                     "可給最近幾分鐘（minutes），或起訖訊息 ID。回傳的是已整理好的懶人包，請原樣轉述給使用者。"
                     "每位使用者每天有次數限制。"),
        input_schema={"type": "object", "properties": {
            "minutes": {"type": "integer", "minimum": 1, "description": "整理最近幾分鐘的訊息"},
            "start_message_id": {"type": "string", "description": "起點訊息 ID（與 end_message_id 搭配）"},
            "end_message_id": {"type": "string", "description": "終點訊息 ID"},
            "channel_id": {"type": "string", "description": "頻道 ID。省略則使用使用者目前所在的頻道。"},
        }},
        handler=handler,
    )
