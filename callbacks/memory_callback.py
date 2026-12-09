from nextcord import Interaction

from core import constants
from features.memory import get_memory_service
from views.memory_view import Create


class Main_handler:
    ACTIONS = ("查看", "新增", "刪除", "清除全部", "開啟", "關閉")

    @staticmethod
    def main(interaction: Interaction, action: str, number: int | None = None, content: str | None = None):
        """回傳 (embed, view, ephemeral, content)。一律只處理發出指令的本人。"""
        memory = get_memory_service()
        user_id = interaction.user.id

        if action == "新增":
            if not content or not content.strip():
                return Create.message("請填寫內容", "用「內容」欄位寫下你要我記住的一句話。")
            if memory.add_entry(user_id, content):
                return Create.message("已新增", f"我記住了：{content.strip()[:constants.AI_MEMORY_ENTRY_MAX_CHARS]}")
            return Create.message("無法新增", f"這句話可能已經存在，或記憶已達上限（{constants.AI_MEMORY_MAX_ENTRIES} 條）。")
        if action == "刪除":
            if number is None:
                return Create.message("請填寫編號", "先用「查看」看編號，再用「編號」欄位指定要刪哪一條。")
            if memory.delete_entry(user_id, number):
                return Create.message("已刪除", f"第 {number} 條記憶已刪除。")
            return Create.message("找不到這個編號", "請先用「查看」確認編號。")
        if action == "清除全部":
            memory.clear(user_id)
            return Create.message("已清除", "你的所有記憶與尚未整理的對話都已刪除。")
        if action == "開啟":
            memory.set_enabled(user_id, True)
            return Create.message("已開啟", "之後我會從我們的對話中記下適合的事，讓聊天更貼近你。")
        if action == "關閉":
            memory.set_enabled(user_id, False)
            return Create.message("已關閉", "我不會再記錄，也不會使用記憶；你原有的記憶已一併刪除。")
        return Create.entries(memory.list_entries(user_id), memory.manager.is_enabled(str(user_id)))
