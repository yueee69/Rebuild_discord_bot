"""全域指令錯誤處理：記錄完整錯誤，並回給使用者一句人話，而不是「應用程式沒有回應」。"""
import traceback

from nextcord import Interaction
from nextcord.ext import commands
from nextcord.errors import ApplicationCheckFailure

GENERIC_MESSAGE = "發生未知錯誤，請稍後再試。"
CHECK_FAILED_MESSAGE = "你目前無法使用這個指令。"


class ErrorHandler(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_application_command_error(self, interaction: Interaction, error: Exception):
        command = interaction.application_command
        if command and command.has_error_handler():
            return

        if isinstance(error, ApplicationCheckFailure):
            message = CHECK_FAILED_MESSAGE
        else:
            name = command.qualified_name if command else "unknown"
            print(f"(error) application command '{name}' failed:")
            traceback.print_exception(type(error), error, error.__traceback__)
            message = GENERIC_MESSAGE

        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except Exception:
            pass  # 互動可能已過期，記錄過就夠了

    @commands.Cog.listener()
    async def on_command_error(self, ctx: commands.Context, error: Exception):
        # 前綴指令只剩管理用途：找不到指令或沒權限就安靜忽略，其餘才記錄
        if isinstance(error, (commands.CommandNotFound, commands.CheckFailure)):
            return
        print(f"(error) prefix command '{ctx.command}' failed:")
        traceback.print_exception(type(error), error, error.__traceback__)


def setup(bot):
    bot.add_cog(ErrorHandler(bot))
