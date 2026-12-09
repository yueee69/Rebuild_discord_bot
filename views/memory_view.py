import nextcord

from .BASIC_VIEW import BASIC_VIEW


class Create:
    @staticmethod
    def notes(notes: str, enabled: bool) -> BASIC_VIEW:
        status = "開啟" if enabled else "關閉"
        description = notes if notes else "目前沒有任何記憶。"
        embed = nextcord.Embed(title="🧠 我對你的記憶", description=description, color=nextcord.Color.blurple())
        embed.set_footer(text=f"記憶功能：{status}")
        return BASIC_VIEW.views(embed=embed, ephemeral=True)

    @staticmethod
    def message(title: str, description: str) -> BASIC_VIEW:
        embed = nextcord.Embed(title=title, description=description, color=nextcord.Color.blurple())
        return BASIC_VIEW.views(embed=embed, ephemeral=True)
