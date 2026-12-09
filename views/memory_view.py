import nextcord

from .BASIC_VIEW import BASIC_VIEW


class Create:
    @staticmethod
    def entries(entries: list[str], enabled: bool) -> BASIC_VIEW:
        description = "\n".join(f"**{n}.** {text}" for n, text in enumerate(entries, 1)) or "目前沒有任何記憶。"
        embed = nextcord.Embed(title="🧠 我對你的記憶", description=description[:4000], color=nextcord.Color.blurple())
        embed.set_footer(text=f"記憶功能：{'開啟' if enabled else '關閉'}・用「刪除」加編號可移除單條")
        return BASIC_VIEW.views(embed=embed, ephemeral=True)

    @staticmethod
    def message(title: str, description: str) -> BASIC_VIEW:
        embed = nextcord.Embed(title=title, description=description, color=nextcord.Color.blurple())
        return BASIC_VIEW.views(embed=embed, ephemeral=True)
