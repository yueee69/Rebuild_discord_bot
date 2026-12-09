from dataclasses import dataclass

import nextcord


class ToolError(Exception):
    """工具執行失敗；訊息會原樣回給 AI（所以要寫清楚、不要洩漏內部細節）。"""


@dataclass
class ToolContext:
    """一次對話的執行環境。權限一律以 asker（發問者）為準，不用機器人自己的權限。"""
    bot: nextcord.Client
    guild: nextcord.Guild
    channel: nextcord.abc.GuildChannel   # 發問當下所在的頻道
    asker: nextcord.Member
