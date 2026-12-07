import asyncio
import os
import re
import time
from collections import Counter
from datetime import datetime

import nextcord


REWARD_LOG_GUILD_ID = 988729128121430036
REWARD_LOG_CHANNEL_ID = 1183431186161340466
REWARD_LOG_COMMAND_USER_ID = 579618807237312512
REWARD_LOG_HISTORY_LIMIT = int(os.getenv("REWARD_LOG_HISTORY_LIMIT", "0"))
REWARD_LOG_HISTORY_AFTER = datetime.fromisoformat(
    os.getenv("REWARD_LOG_HISTORY_AFTER", "2026-05-01T00:00:00+08:00")
)


class RewardLog:
    COIN_PATTERN = re.compile(r"^(\d+)萬眾神幣(?::star:)?$")
    COUNT_PATTERN = re.compile(r"^(\d+)次(.+)$")
    OLD_TITLE_PATTERN = re.compile(r"^(.*?)\s*(?:買了|得到了|抽到了)：?$")

    @classmethod
    def build_embed(cls, user_name: str, items: list[str], source: str = "") -> nextcord.Embed:
        embed = nextcord.Embed(
            title=user_name,
            description="\n".join(cls.summarize_items(items))
        )
        if source:
            embed.set_footer(text=source)
        return embed

    @classmethod
    def summarize_items(cls, items: list[str]) -> list[str]:
        coin_total = 0
        item_counts = Counter()

        for item in items:
            prize, count = cls.parse_item_line(str(item))
            if not prize:
                continue

            match = cls.COIN_PATTERN.match(prize)
            if match:
                coin_total += int(match.group(1)) * count
                continue

            item_counts[prize] += count

        summary = []
        if coin_total:
            summary.append(f"{coin_total}萬眾神幣")

        for prize, count in item_counts.items():
            summary.append(f"{count}次{prize}" if count > 1 else prize)

        return summary

    @classmethod
    def parse_embed(cls, embed: nextcord.Embed) -> tuple[str, list[str]]:
        user_name = cls.normalize_user_name(embed.title or "")
        lines = [
            line.strip()
            for line in (embed.description or "").splitlines()
            if line.strip()
        ]
        return user_name, lines

    @classmethod
    def parse_item_line(cls, line: str) -> tuple[str, int]:
        line = line.strip()
        if not line:
            return "", 0

        match = cls.COUNT_PATTERN.match(line)
        if match:
            return match.group(2).strip(), int(match.group(1))

        return line, 1

    @classmethod
    def normalize_user_name(cls, title: str) -> str:
        title = title.strip()
        match = cls.OLD_TITLE_PATTERN.match(title)
        if match:
            return match.group(1).strip()
        return title

    @staticmethod
    async def get_log_channel(bot):
        guild = bot.get_guild(REWARD_LOG_GUILD_ID)
        if guild:
            channel = guild.get_channel(REWARD_LOG_CHANNEL_ID)
            if channel:
                return channel

        channel = bot.get_channel(REWARD_LOG_CHANNEL_ID)
        if channel:
            return channel

        try:
            return await bot.fetch_channel(REWARD_LOG_CHANNEL_ID)
        except (nextcord.NotFound, nextcord.Forbidden, nextcord.HTTPException):
            return None


class RewardLogStats:
    def __init__(self, bot):
        self.bot = bot
        self.scanned_count = 0
        self.matched_count = 0

    async def collect(self) -> dict[str, list[str]]:
        channel = await RewardLog.get_log_channel(self.bot)
        if channel is None:
            return {}

        started_at = time.perf_counter()
        grouped_items: dict[str, list[str]] = {}
        history_limit = REWARD_LOG_HISTORY_LIMIT or None
        async for message in channel.history(
            limit=history_limit,
            after=REWARD_LOG_HISTORY_AFTER,
            oldest_first=True,
        ):
            self.scanned_count += 1
            if self.scanned_count % 100 == 0:
                await asyncio.sleep(0)
            if self.scanned_count % 1000 == 0:
                elapsed = time.perf_counter() - started_at
                print(f"(reward-log-stats) scanned {self.scanned_count} messages in {elapsed:.1f}s")

            if not message.embeds:
                continue
            bot_user = getattr(self.bot, "user", None)
            if bot_user and message.author.id != bot_user.id:
                continue

            for embed in message.embeds:
                user_name, items = RewardLog.parse_embed(embed)
                if not user_name or not items:
                    continue
                self.matched_count += 1
                grouped_items.setdefault(user_name, []).extend(items)

        elapsed = time.perf_counter() - started_at
        print(
            f"(reward-log-stats) finished: scanned={self.scanned_count}, "
            f"matched={self.matched_count}, elapsed={elapsed:.1f}s, "
            f"limit={history_limit or 'none'}, after={REWARD_LOG_HISTORY_AFTER.isoformat()}"
        )

        return {
            user_name: RewardLog.summarize_items(items)
            for user_name, items in grouped_items.items()
        }

    async def build_messages(self) -> list[str]:
        stats = await self.collect()
        if not stats:
            return ["獎品統計\n目前沒有可統計的獎品紀錄。"]

        lines = ["獎品統計"]

        for user_name, items in stats.items():
            lines.append("")
            lines.append(f"{user_name}:")
            lines.extend(f"- {item}" for item in items)

        return self._chunk_lines(lines, max_length=1900)

    @staticmethod
    def _chunk_lines(lines: list[str], max_length: int = 1024) -> list[str]:
        chunks = []
        current = ""

        for line in lines:
            candidate = line if not current else f"{current}\n{line}"
            if len(candidate) <= max_length:
                current = candidate
                continue

            if current:
                chunks.append(current)
            current = line[:max_length]

        if current:
            chunks.append(current)

        return chunks or ["\u200b"]
