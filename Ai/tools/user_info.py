"""查詢伺服器成員的公開資訊（名稱、身分組、加入時間）。"""
from datetime import timedelta, timezone

from core import constants
from .context import ToolContext, ToolError
from .registry import Tool

_TZ = timezone(timedelta(hours=constants.TIME_ZONE))
_MAX_MATCHES = 5


def _describe(member) -> str:
    roles = [r.name for r in reversed(member.roles) if r.name != "@everyone"]
    joined = member.joined_at.astimezone(_TZ).strftime("%Y-%m-%d") if member.joined_at else "未知"
    return (f"{member.display_name}（帳號 {member.name}，ID {member.id}）"
            f"{'［機器人］' if member.bot else ''}\n"
            f"  身分組：{'、'.join(roles) if roles else '無'}\n"
            f"  加入伺服器：{joined}")


async def _get_member_info(ctx: ToolContext, user_id: str | None = None, name: str | None = None) -> str:
    if not user_id and not name:
        raise ToolError("請提供 user_id 或 name 其中一個。")

    if user_id:
        try:
            member = ctx.guild.get_member(int(user_id))
        except ValueError:
            raise ToolError("user_id 格式不正確，應為數字 ID。")
        if member is None:
            raise ToolError("伺服器裡找不到這位成員。")
        return _describe(member)

    keyword = name.casefold()
    exact = [m for m in ctx.guild.members if keyword in (m.display_name.casefold(), m.name.casefold())]
    matches = exact or [m for m in ctx.guild.members
                        if keyword in m.display_name.casefold() or keyword in m.name.casefold()]
    if not matches:
        raise ToolError("伺服器裡找不到符合的成員。")
    shown = matches[:_MAX_MATCHES]
    extra = f"\n（另有 {len(matches) - len(shown)} 位符合，請縮小關鍵字）" if len(matches) > len(shown) else ""
    return "\n".join(_describe(m) for m in shown) + extra


TOOLS = [
    Tool(
        name="get_member_info",
        description="查詢伺服器成員的暱稱、身分組與加入時間。可用 ID 或名稱關鍵字查，用於理解聊天中提到的人。",
        input_schema={"type": "object", "properties": {
            "user_id": {"type": "string", "description": "成員 ID"},
            "name": {"type": "string", "description": "暱稱或帳號名稱關鍵字"},
        }},
        handler=_get_member_info,
    ),
]
