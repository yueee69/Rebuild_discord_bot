from nextcord import Interaction

from features.memory import get_memory_service
from views.memory_view import Create


class Main_handler:
    ACTIONS = ("查看", "清除", "開啟", "關閉")

    @staticmethod
    def main(interaction: Interaction, action: str):
        """回傳 (embed, view, ephemeral, content)。一律只處理發出指令的本人。"""
        memory = get_memory_service()
        user_id = interaction.user.id

        if action == "清除":
            memory.clear(user_id)
            return Create.message("已清除", "你的記憶筆記與尚未整理的對話暫存都已刪除。")
        if action == "開啟":
            memory.set_enabled(user_id, True)
            return Create.message("已開啟", "之後我會從我們的對話中記下適合的事，讓聊天更貼近你。")
        if action == "關閉":
            memory.set_enabled(user_id, False)
            return Create.message("已關閉", "我不會再記錄，也不會使用記憶；你原有的記憶筆記與暫存已一併刪除。")
        return Create.notes(memory.manager.get_notes(str(user_id)), memory.manager.is_enabled(str(user_id)))
