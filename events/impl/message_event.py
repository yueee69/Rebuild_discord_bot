import asyncio
import os
import traceback

import nextcord

from .coin_activity import MessageCoinActivity
from .mention_chat import MentionChat
from features.reward_log import REWARD_LOG_COMMAND_USER_ID, RewardLogStats

REWARD_LOG_STATS_TIMEOUT_SECONDS = int(os.getenv("REWARD_LOG_STATS_TIMEOUT_SECONDS", "45"))


class MessageEvent():
    def __init__(self, bot):
        self.bot = bot
        self.coin_activity = MessageCoinActivity()
        self.mention_chat = MentionChat(bot)
        self._reward_log_stats_lock = asyncio.Lock()
        
    async def on_message(self, message):
        if await self._handle_reward_log_stats(message):
            return
        self.mention_chat.maybe_handle(message)   # 丟到背景，不影響下面的金幣活動
        await self.coin_activity.on_message(message)

    async def on_message_delete(self, message):
        await self.coin_activity.on_message_delete(message)

    async def on_message_edit(self, before, after):
        await self.coin_activity.on_message_edit(before, after)

    async def _handle_reward_log_stats(self, message) -> bool:
        if (message.content or "").strip() != "-l":
            return False
        if message.author.id != REWARD_LOG_COMMAND_USER_ID:
            return True

        if self._reward_log_stats_lock.locked():
            await self._safe_send(message.channel, "Reward log stats is already running.")
            return True

        async with self._reward_log_stats_lock:
            try:
                await message.channel.trigger_typing()
                stats = RewardLogStats(self.bot)
                messages = await asyncio.wait_for(
                    stats.build_messages(),
                    timeout=REWARD_LOG_STATS_TIMEOUT_SECONDS,
                )
                for content in messages:
                    await message.channel.send(content)
            except asyncio.TimeoutError:
                print(
                    f"(reward-log-stats) timed out after {REWARD_LOG_STATS_TIMEOUT_SECONDS}s; "
                    "try lowering REWARD_LOG_HISTORY_LIMIT"
                )
                await self._safe_send(
                    message.channel,
                    f"Reward log stats timed out after {REWARD_LOG_STATS_TIMEOUT_SECONDS}s. "
                    "Try lowering REWARD_LOG_HISTORY_LIMIT.",
                )
            except nextcord.Forbidden as exc:
                print(f"(reward-log-stats) missing Discord permission: {exc}")
                await self._safe_send(message.channel, f"Reward log stats failed: missing permission. `{exc}`")
            except nextcord.HTTPException as exc:
                print(f"(reward-log-stats) Discord API error: {exc}")
                await self._safe_send(message.channel, f"Reward log stats failed: Discord API error. `{exc}`")
            except Exception as exc:
                print(f"(reward-log-stats) unexpected error: {exc}")
                traceback.print_exc()
                await self._safe_send(message.channel, f"Reward log stats failed: `{exc}`")
        return True

    @staticmethod
    async def _safe_send(channel, content: str):
        try:
            await channel.send(content[:1900])
        except nextcord.HTTPException:
            pass
