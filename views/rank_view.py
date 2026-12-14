import nextcord
from nextcord import Interaction
from .BASIC_VIEW import BASIC_VIEW

from callbacks.rank_callback import RankSelectHandler

class RankSelect(nextcord.ui.Select):
    def __init__(self):
        options = [
            nextcord.SelectOption(label="累積鮭魚幣排行（歷史總收入）", value="coin"),
            nextcord.SelectOption(label="空氣排行榜", value="air"),
        ]
        super().__init__(placeholder="點我選擇排行種類！", options=options, custom_id="rank_select")

    async def callback(self, interaction: Interaction):
        await RankSelectHandler.get_components(interaction, self.values[0])

class RankSelectView(nextcord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(RankSelect())

    async def interaction_check(self, interaction: Interaction) -> bool:
        # 面板屬於開啟指令的人；別人點了會改掉對方畫面，且「你的排行」會依點擊者而變
        origin = getattr(interaction.message, "interaction", None)
        owner = getattr(getattr(origin, "user", None), "id", None)
        if owner is not None and owner != interaction.user.id:
            await interaction.response.send_message("這是別人的排行榜面板，請自己用 /排行榜 開啟。", ephemeral=True)
            return False
        return True

class Create:
    @staticmethod
    def get_components():
        return BASIC_VIEW.views(view = RankSelectView())
