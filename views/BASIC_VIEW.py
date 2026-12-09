from nextcord import Embed
from nextcord.ui import View
from nextcord.utils import utcnow

class BASIC_VIEW:
    @staticmethod
    def views(
        embed: Embed = None,
        view: View = None,
        ephemeral: bool = False,
        file: object = None,
        content: str = None,
        clear_view: bool = False,
        with_timestamp: bool = True
    ) -> tuple[Embed, View, bool ,str]:
        if clear_view:
            view = View()

        # 使用 Discord 原生 timestamp；embed 已有自己的 footer（如頁數）時不加，footer 完全交給它
        if embed and with_timestamp and not embed.footer.text:
            embed.timestamp = utcnow()

        if file:
            return (embed, view, ephemeral, content, file)
        return (embed, view, ephemeral, content)