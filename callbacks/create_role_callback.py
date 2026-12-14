from nextcord import Interaction
import random

from utils.general import Toolkit

from views import create_role_view
from profile_management import main_driver
from callbacks.profile_response import send_profile_components
from views.card_confirm import confirm_card_use

class SelectHandler:
    def __init__(self, service: str):
        self.service = service

    async def get_components(self):
        return create_role_view.Select_view(self.service, SelectHandler.__random_hex_color()).get_components()

    @staticmethod
    async def select_color(interaction: Interaction):
        """處理使用者選擇顏色後的邏輯，返回一個modal"""
        selected_color = interaction.data["values"][0]
        service = interaction.data["custom_id"]
        is_custom = Toolkit.is_custom_color(selected_color)

        modal = create_role_view.RoleCreateModal(selected_color, service, is_custom)
        await interaction.response.send_modal(modal)

    @staticmethod
    def __random_hex_color() -> str:
        """隨機產生 HEX 色碼"""
        return f"#{''.join(random.choices('0123456789ABCDEF', k = 6))}"
    

class Main_handler:
    async def create_role_result(interaction: Interaction, response: dict):
        color = response.get("color", None)
        if not color:
            color = interaction.data["custom_id"].split("/")[1]

        service = interaction.data["custom_id"].split("/")[0]

        async def run(confirm_interaction: Interaction):
            comp = await main_driver.Driver().get(
                interaction = confirm_interaction,
                service = service,
                create_role_name = response["name"],
                create_role_color = color
            )
            await send_profile_components(confirm_interaction, comp)

        await confirm_card_use(interaction, service, f"將創建身分組「{response['name']}」（顏色 {color}）", run)
