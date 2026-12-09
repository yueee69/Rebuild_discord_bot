import nextcord
from nextcord import Interaction, SlashOption
import nextcord.ext.application_checks

from new_bot.commands.base_command import Cog_Extension

from core import constants
from callbacks.memory_callback import Main_handler


class Memory(Cog_Extension):
    def __init__(self, bot):
        super().__init__(bot)

    @nextcord.slash_command(name="我的記憶", description="查看或管理 AI 對你的個人化記憶（只有你看得到）", guild_ids=constants.ENABLE_COMMAND_USE_GUILDS)
    @nextcord.ext.application_checks.guild_only()
    async def memory(
        self,
        interaction: Interaction,
        action: str = SlashOption(name="操作", description="要做什麼", choices=list(Main_handler.ACTIONS), default="查看"),
        number: int = SlashOption(name="編號", description="（刪除用）要刪第幾條，編號見「查看」", required=False, min_value=1),
        text: str = SlashOption(name="內容", description="（新增用）要我記住的一句話", required=False, max_length=constants.AI_MEMORY_ENTRY_MAX_CHARS),
    ):
        embed, view, ephemeral, content = Main_handler.main(interaction, action, number, text)
        await interaction.response.send_message(
            ephemeral=ephemeral,
            **({"embed": embed} if embed else {}),
            **({"view": view} if view else {}),
            **({"content": content} if content else {})
        )


def setup(bot):
    bot.add_cog(Memory(bot))
