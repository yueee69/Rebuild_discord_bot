import nextcord
from nextcord import Interaction, SlashOption
import nextcord.ext.application_checks

from new_bot.commands.base_command import Cog_Extension

from core import constants
from callbacks.summary_callback import Main_handler


class Summary(Cog_Extension):
    def __init__(self, bot):
        super().__init__(bot)

    @nextcord.slash_command(name="懶人包", description="整理一段聊天紀錄的重點（只有你看得到）", guild_ids=constants.ENABLE_COMMAND_USE_GUILDS)
    @nextcord.ext.application_checks.guild_only()
    async def summary(
        self,
        interaction: Interaction,
        start_message_id: str = SlashOption(name="開始訊息id", description="起點訊息 ID（對訊息按右鍵 → 複製訊息 ID）"),
        end_message_id: str = SlashOption(name="結束訊息id", description="終點訊息 ID"),
        channel: nextcord.TextChannel = SlashOption(name="頻道", description="要整理的頻道，不填就是目前頻道", required=False),
    ):
        await interaction.response.defer(ephemeral=True, with_message=True)

        embed, view, ephemeral, content = await Main_handler.main(interaction, start_message_id, end_message_id, channel)
        await interaction.edit_original_message(
            content=content,   # 清掉「整理中」進度文字
            **({"embed": embed} if embed else {}),
            **({"view": view} if view else {}),
        )


def setup(bot):
    bot.add_cog(Summary(bot))
