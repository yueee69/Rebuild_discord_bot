import nextcord

from .BASIC_VIEW import BASIC_VIEW

EMBED_DESCRIPTION_LIMIT = 4096


class Create:
    @staticmethod
    def get_components(result) -> BASIC_VIEW:
        """result 為 features.summarizer.SummaryResult。懶人包只給本人看（ephemeral）。"""
        text = result.text
        if len(text) > EMBED_DESCRIPTION_LIMIT:
            text = text[:EMBED_DESCRIPTION_LIMIT - 20] + "\n…（內容過長已截斷）"

        embed = nextcord.Embed(title="📋 懶人包", description=text, color=nextcord.Color.blurple())
        footer = f"共 {result.message_count} 則訊息"
        if result.image_count:
            footer += f"・圖片 {result.image_count} 張"
        if result.images_skipped:
            footer += f"（另有 {result.images_skipped} 張未納入）"
        embed.set_footer(text=footer)
        return BASIC_VIEW.views(embed=embed, ephemeral=True)

    @staticmethod
    def error(message: str) -> BASIC_VIEW:
        embed = nextcord.Embed(title="❌ 無法產生懶人包", description=message, color=nextcord.Color.red())
        return BASIC_VIEW.views(embed=embed, ephemeral=True)
