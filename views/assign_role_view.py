import nextcord
from nextcord import Interaction
from nextcord.ui import View, Select

from utils.general import Toolkit
from .BASIC_VIEW import BASIC_VIEW

from callbacks import assign_role_callback

class Select_view:
    def __init__(self, random_choice: str) -> BASIC_VIEW:
        self.random_choice = random_choice

    def get_components(self, data: object) -> BASIC_VIEW:
        """返回要不要顯示顏色的選項"""
        return BASIC_VIEW.views(
            view = ColorSelectView(self.random_choice, data),
            content = "請選擇是否顯示顏色。"
        )


class ColorSelectView(View):
    def __init__(self, random_choice: str, data: object):
        super().__init__()
        self.add_item(ColorSelect(random_choice, data))


class ColorSelect(Select):
    def __init__(self, random_choice: str, data: object):
        self.data = data
        self.DISPLAY_COLOR = [
        nextcord.SelectOption(label = "顯示身分組顏色", value = "1", description = "被指定的用戶名字會套用這個身分組的顏色"),
        nextcord.SelectOption(label = "不顯示顏色", value = "0", description = "只給身分組，不改變名字顏色"),
        nextcord.SelectOption(label = "隨機決定", value = random_choice, description = "由機器人隨機決定要不要顯示顏色")
    ]
        super().__init__(placeholder = "你要不要顯示顏色？", options = self.DISPLAY_COLOR)
        self.custom_id = "assign_role_display_color"
        
    async def callback(self, interaction: Interaction):
        await assign_role_callback.SelectHandler.select_color(interaction, self.data)

class Create:
    @staticmethod
    def result(context: object) -> BASIC_VIEW:
        embed = nextcord.Embed(
            title = "成功施加身分組！", 
            description = context.description, 
            color = Toolkit.randomcolor()
        )
        
        embed.set_thumbnail(url = "https://media.tenor.com/Ym6VeAcZoTcAAAAi/aaaah-cat.gif")
        return BASIC_VIEW.views(embed = embed)
    
