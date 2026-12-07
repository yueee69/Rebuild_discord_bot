from nextcord import Interaction

from Lottery.main_driver import Driver
from features.reward_log import RewardLog


class Main_handler:
    @staticmethod
    async def result(interaction: Interaction, pool: str, user: object, times: int):
        if not interaction.response.is_done():
            await interaction.response.defer(with_message=True)

        comp, prizes = Driver().get_with_prizes(pool, user, times)
        embed, view, ephemeral, content = comp

        kwargs = {
            **({"embed": embed} if embed else {}),
            **({"view": view} if view else {}),
            **({"content": content} if content else {})
        }

        if interaction.response.is_done():
            await interaction.followup.send(ephemeral=ephemeral, **kwargs)
        else:
            await interaction.response.send_message(ephemeral=ephemeral, **kwargs)

        if pool == "norm_pool" and prizes:
            await LotteryLogSender(interaction).send(prizes)


class LotteryLogSender:
    FILTERED_PREFIXES = ("鮭魚幣+",)
    FILTERED_ITEMS = {"空氣"}

    def __init__(self, interaction: Interaction):
        self.interaction = interaction
        self.bot = interaction.client

    async def send(self, prizes: list) -> None:
        items = self._filter_prizes(prizes)
        if not items:
            return

        channel = await RewardLog.get_log_channel(self.bot)
        if channel is None:
            return

        embed = RewardLog.build_embed(
            self.interaction.user.display_name,
            items,
            source="一般抽獎"
        )
        await channel.send(embed=embed)

    def _filter_prizes(self, prizes: list) -> list[str]:
        items = []
        for item in prizes:
            prize = getattr(item, "prize", item)
            if prize in self.FILTERED_ITEMS:
                continue
            if any(prize.startswith(prefix) for prefix in self.FILTERED_PREFIXES):
                continue
            items.append(prize)
        return items
    
