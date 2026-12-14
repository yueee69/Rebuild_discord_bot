from nextcord import Interaction

from profile_management import main_driver
from callbacks.profile_response import send_profile_components
from views.card_confirm import confirm_card_use

class Main_handler:
    @staticmethod
    async def nick_result(name: str, interaction: Interaction, service: str, user: object):
        async def run(confirm_interaction: Interaction):
            comp = await main_driver.Driver().get(
                interaction = confirm_interaction,
                service = service,
                target_user = user,
                nick_name = name
                )
            await send_profile_components(confirm_interaction, comp)

        await confirm_card_use(interaction, service, f"將 {user.mention} 的暱稱改為「{name}」", run)
