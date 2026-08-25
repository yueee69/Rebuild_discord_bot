from .coin_activity import MessageCoinActivity
from features.reward_log import REWARD_LOG_COMMAND_USER_ID, RewardLogStats


class MessageEvent():
    def __init__(self, bot):
        self.bot = bot
        self.coin_activity = MessageCoinActivity()
        
    async def on_message(self, message):
        if await self._handle_reward_log_stats(message):
            return
        await self.coin_activity.on_message(message)

    async def on_message_delete(self, message):
        await self.coin_activity.on_message_delete(message)

    async def on_message_edit(self, before, after):
        await self.coin_activity.on_message_edit(before, after)

    async def _handle_reward_log_stats(self, message) -> bool:
        if message.content.strip() != "-l":
            return False
        if message.author.id != REWARD_LOG_COMMAND_USER_ID:
            return True

        messages = await RewardLogStats(self.bot).build_messages()
        for content in messages:
            await message.channel.send(content)
        return True
