from nextcord import Interaction

from views import BASIC_VIEW

class Message:
    @staticmethod
    async def send(interaction: Interaction, comp: BASIC_VIEW):
        embed, view, ephemeral, content = comp
        kwargs = {
            **({"embed": embed} if embed else {}),
            **({"view": view} if view else {}),
            **({"content": content} if content else {})
        }

        if interaction.response.is_done():
            await interaction.followup.send(ephemeral=ephemeral, **kwargs)
            return

        await interaction.response.send_message(ephemeral=ephemeral, **kwargs)

    @staticmethod
    async def edit(interaction: Interaction, comp: BASIC_VIEW):
        embed, view, ephemeral, content = comp
        kwargs = {
            **({"embed": embed} if embed else {}),
            **({"view": view} if view else {}),
            **({"content": content} if content else {})
        }

        if interaction.response.is_done():
            await interaction.edit_original_message(**kwargs)
            return

        await interaction.response.edit_message(**kwargs)
