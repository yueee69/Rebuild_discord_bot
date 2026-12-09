"""工具層的權限檢查。以「發問者」身分判斷，沒權限就靜默拒絕（不跳任何授權詢問）。"""
import nextcord

from .context import ToolContext, ToolError

_READABLE = (nextcord.TextChannel, nextcord.Thread)


def resolve_channel(ctx: ToolContext, channel_id: str | None):
    """channel_id 省略時用發問當下的頻道。找不到與沒權限回同樣訊息，避免洩漏頻道是否存在。"""
    if not channel_id:
        channel = ctx.channel
    elif not ctx.allow_cross_channel and str(channel_id) != str(ctx.channel.id):
        # 多一道防線：即使工具清單與參數驗證被繞過，這裡仍會擋
        raise ToolError("目前的對話只能讀取當前所在的頻道。")
    else:
        try:
            channel = ctx.guild.get_channel_or_thread(int(channel_id))
        except (TypeError, ValueError):
            raise ToolError("channel_id 格式不正確，應為數字 ID。")
    if channel is None or not isinstance(channel, _READABLE):
        raise ToolError("找不到這個頻道，或你沒有權限讀取它。")
    ensure_can_read(ctx, channel)
    return channel


def ensure_can_read(ctx: ToolContext, channel) -> None:
    deny = ToolError("找不到這個頻道，或你沒有權限讀取它。")
    if channel.guild.id != ctx.guild.id:
        raise deny

    asker_perms = channel.permissions_for(ctx.asker)
    if not (asker_perms.view_channel and asker_perms.read_message_history):
        raise deny

    # 機器人自己也要讀得到，否則是技術上的失敗，不是權限問題
    bot_perms = channel.permissions_for(ctx.guild.me)
    if not (bot_perms.view_channel and bot_perms.read_message_history):
        raise ToolError("機器人本身沒有這個頻道的讀取權限。")
