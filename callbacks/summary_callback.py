import traceback
import nextcord
from nextcord import Interaction

from Ai.base import AiError
from Ai.factory import get_client
from Ai.tools.context import ToolContext, ToolError
from Ai.tools.messages import parse_snowflake
from Ai.tools.permissions import resolve_channel
from features.summarizer import Summarizer, SummaryError
from views.summary_view import Create


class Main_handler:
    @staticmethod
    async def main(interaction: Interaction, start_message_id: str, end_message_id: str,
                   channel: nextcord.abc.GuildChannel | None):
        """回傳 (embed, view, ephemeral, content)，由指令層負責送出。"""
        ctx = ToolContext(bot=interaction.client, guild=interaction.guild,
                          channel=interaction.channel, asker=interaction.user)
        try:
            target = resolve_channel(ctx, str(channel.id) if channel else None)
            start = parse_snowflake(start_message_id.strip(), "開始訊息 ID")
            end = parse_snowflake(end_message_id.strip(), "結束訊息 ID")

            async def on_progress(done: int, total: int):
                await interaction.edit_original_message(content=f"⏳ 整理中…（{done}/{total} 段完成）")

            result = await Summarizer(get_client("claude")).run(ctx, target, start, end, on_progress)
            return Create.get_components(result)
        except (ToolError, SummaryError) as e:
            return Create.error(str(e))
        except AiError as e:
            return Create.error(str(e))
        except Exception as e:
            print(f"(summary) failed: {e.__class__.__name__}: {e}")
            traceback.print_exc()
            return Create.error("整理時發生未預期的錯誤，請稍後再試。")
