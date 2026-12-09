from nextcord import Interaction

from features.memory import get_memory_service
from views.memory_view import Create


class Main_handler:
    @staticmethod
    def main(interaction: Interaction):
        """回傳 (embed, view, ephemeral, content)。面板只處理發出指令的本人。"""
        return Create.get_components(interaction.user.id, get_memory_service())
