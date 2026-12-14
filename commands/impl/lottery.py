import nextcord
from nextcord import Interaction, SlashOption

from managers import user_manager
from views.lottery_views import get_components
from utils import global_views
from core import constants
from commands.base_command import Cog_Extension

class Lottery(Cog_Extension):
    def __init__(self, bot):
        super().__init__(bot)
        
    @nextcord.slash_command(name="抽獎", description="展現陽壽的時候到了！", guild_ids=constants.ENABLE_COMMAND_USE_GUILDS)
    async def lottery(
        self,
        interaction: Interaction,
        pool:str = SlashOption(
            name = "選擇獎池",
            description="選擇你要的獎池",
            choices={
                "普通獎池": "norm_pool",
                f"道具10連抽（{constants.ITEM_LOTTERY_PRICE_PER_DRAW}陽壽・每日1次）": "item_pool",
                #"王石獎池": "xtal_pool"
            },
            required=True
        )):
        if pool != "norm_pool" and not interaction.response.is_done():
            await interaction.response.defer(with_message=True)

        user, status = user_manager.UserManager().get_user(interaction.user.id)
        components = global_views.UserCallback.get_Components(
            status,
            await get_components.lottery_views(pool, interaction, user)
        )

        if isinstance(components, tuple):
            embed, view, ephemeral, content = components
            kwargs = {
                **({"embed": embed} if embed else {}),
                **({"view": view} if view else {}),
                **({"content": content} if content else {})
            }
            if interaction.response.is_done():
                await interaction.followup.send(ephemeral=ephemeral, **kwargs)
            else:
                await interaction.response.send_message(ephemeral=ephemeral, **kwargs)
            return

        if not interaction.response.is_done():
            await interaction.response.send_modal(components)

def setup(bot):
    bot.add_cog(Lottery(bot))
