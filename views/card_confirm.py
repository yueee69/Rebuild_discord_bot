"""消耗道具卡前的二次確認：顯示會消耗哪張卡、剩餘幾張，確認後才執行原本的流程。"""
from typing import Awaitable, Callable

import nextcord
from nextcord import Interaction
from nextcord.ui import Button, View, button

from managers.item_manager import ItemManager

CARD_INFO = {
    "nick": ("指定暱稱卡", "nick_card"),
    "create_role": ("創建身分組卡", "add_role_card"),
    "assign_role": ("指定身分組卡", "role_card"),
}

OnConfirm = Callable[[Interaction], Awaitable[None]]


class CardConfirmView(View):
    def __init__(self, owner_id: int, on_confirm: OnConfirm, source_message=None):
        super().__init__(timeout=120)
        self.owner_id = owner_id
        self.on_confirm = on_confirm
        self.source_message = source_message  # 確認後要清掉的舊選單訊息

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("這不是你的操作。", ephemeral=True)
            return False
        return True

    @button(label="確認使用", style=nextcord.ButtonStyle.green)
    async def confirm(self, button: Button, interaction: Interaction):
        self.stop()
        await interaction.response.edit_message(content="處理中…", embed=None, view=None)
        if self.source_message:
            try:
                await self.source_message.delete()
            except nextcord.HTTPException:
                pass
        await self.on_confirm(interaction)

    @button(label="取消", style=nextcord.ButtonStyle.secondary)
    async def cancel(self, button: Button, interaction: Interaction):
        self.stop()
        await interaction.response.edit_message(content="已取消，沒有消耗道具卡。", embed=None, view=None)

    async def on_timeout(self):
        self.stop()


async def confirm_card_use(interaction: Interaction, service: str, detail: str, on_confirm: OnConfirm):
    """卡片不足時不打擾，直接交給原流程顯示原本的錯誤訊息。"""
    name, attr = CARD_INFO[service]
    remaining = getattr(ItemManager().get_user(interaction.user.id), attr, 0)
    if remaining < 1:
        await on_confirm(interaction)
        return

    embed = nextcord.Embed(
        title="確認使用道具卡？",
        description=f"{detail}\n\n將消耗 **1 張{name}**（目前持有 {remaining} 張，使用後剩 {remaining - 1} 張）",
        color=nextcord.Colour.orange(),
    )
    view = CardConfirmView(interaction.user.id, on_confirm, getattr(interaction, "message", None))
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
