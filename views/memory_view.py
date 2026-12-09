"""/我的記憶 的互動面板：分頁列表 → 下拉選單選一條 → 刪除 / 編輯 / 返回。只有發起人能操作。"""
import nextcord
from nextcord import ButtonStyle, Interaction, SelectOption
from nextcord.ui import Button, Modal, StringSelect, TextInput, View

from core import constants
from .BASIC_VIEW import BASIC_VIEW

PER_PAGE = 10
TIMEOUT_SECONDS = 600

_CONFIRM_TEXT = {
    "clear": ("確定要清除全部記憶嗎？", "你所有的記憶與尚未整理的對話都會刪除，無法復原。"),
    "disable": ("確定要關閉記憶功能嗎？", "關閉後我不會再記錄，也不會使用記憶；**你現有的所有記憶會一併刪除**，無法復原。"),
}


class _EntryModal(Modal):
    """新增 / 編輯共用的輸入視窗。"""

    def __init__(self, title: str, on_submit, default: str = ""):
        super().__init__(title, timeout=300)
        self._on_submit = on_submit
        self.text = TextInput(
            label="記憶內容", style=nextcord.TextInputStyle.paragraph, required=True,
            max_length=constants.AI_MEMORY_ENTRY_MAX_CHARS, default_value=default or None,
            placeholder="一句話就好，例如：喜歡貓、不吃香菜",
        )
        self.add_item(self.text)

    async def callback(self, interaction: Interaction):
        await self._on_submit(interaction, self.text.value or "")


class MemoryPanel(View):
    def __init__(self, owner_id: int, memory):
        super().__init__(timeout=TIMEOUT_SECONDS)
        self.owner_id = owner_id
        self.memory = memory          # features.memory.MemoryService（只用到「這個人」的方法）
        self.page = 0
        self.mode = "list"            # list / detail / confirm
        self.selected_id: int | None = None
        self.confirm_action: str | None = None   # clear / disable
        self.notice = ""              # 上一個操作的結果，顯示一次後清掉
        self._last_interaction: Interaction | None = None

    # ---- 權限 ----
    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("這是別人的記憶面板，不能操作。", ephemeral=True)
            return False
        self._last_interaction = interaction
        return True

    async def on_timeout(self):
        # 盡力而為：把按鈕收掉，避免點了沒反應
        if self._last_interaction is not None:
            try:
                await self._last_interaction.edit_original_message(view=None)
            except nextcord.HTTPException:
                pass

    # ---- 畫面 ----
    def refresh(self) -> nextcord.Embed:
        """依最新資料重建 embed 與所有元件。每次操作後都呼叫。"""
        entries = self.memory.entries_with_ids(self.owner_id)
        enabled = self.memory.is_enabled(self.owner_id)
        self.clear_items()

        if self.mode == "detail" and self.selected_id not in {i for i, _ in entries}:
            self.mode, self.notice = "list", self.notice or "找不到這條記憶，可能已被刪除。"

        if self.mode == "confirm":
            embed = self._confirm_embed()
        elif self.mode == "detail":
            embed = self._detail_embed(entries)
        else:
            embed = self._list_embed(entries, enabled)
        self.notice = ""
        return embed

    def _embed(self, title: str, description: str, color=nextcord.Color.blurple()) -> nextcord.Embed:
        return nextcord.Embed(title=title, description=(f"{self.notice}\n\n" if self.notice else "") + description, color=color)

    def _list_embed(self, entries, enabled) -> nextcord.Embed:
        pages = max(1, -(-len(entries) // PER_PAGE))
        self.page = min(max(self.page, 0), pages - 1)
        start = self.page * PER_PAGE
        shown = entries[start:start + PER_PAGE]

        if not enabled:
            description = "記憶功能目前**關閉**：我不會記錄，也不會使用記憶。可以按下方按鈕重新開啟。"
        elif not entries:
            description = "目前沒有任何記憶。\n聊天累積後我會自動記下，也可以按「新增」自己寫一條。"
        else:
            description = "\n".join(f"**{start + n}.** {text}" for n, (_, text) in enumerate(shown, 1))
            description += "\n\n用下方選單選一條，可以查看、編輯或刪除。"

        embed = self._embed("🧠 我對你的記憶", description)
        embed.set_footer(text=f"第 {self.page + 1}/{pages} 頁・共 {len(entries)}/{constants.AI_MEMORY_MAX_ENTRIES} 條・"
                              f"記憶：{'開啟' if enabled else '關閉'}")

        if shown:
            select = StringSelect(
                placeholder="選一條記憶…",
                options=[SelectOption(label=f"{start + n}. {text}"[:100], value=str(i))
                         for n, (i, text) in enumerate(shown, 1)],
                row=0,
            )
            select.callback = lambda interaction, s=select: self._select_entry(interaction, int(s.values[0]))
            self.add_item(select)

        self._button("◀", self.prev_page, row=1, disabled=self.page == 0)
        self._button("▶", self.next_page, row=1, disabled=self.page >= pages - 1)
        self._button("➕ 新增", self.add, row=1, style=ButtonStyle.success,
                     disabled=not enabled or len(entries) >= constants.AI_MEMORY_MAX_ENTRIES)
        self._button("🔕 關閉記憶" if enabled else "🔔 開啟記憶", self.toggle, row=2,
                     style=ButtonStyle.secondary)
        self._button("🗑 清除全部", self.ask_clear, row=2, style=ButtonStyle.danger, disabled=not entries)
        self._button("❌ 關閉面板", self.close, row=2, style=ButtonStyle.secondary)
        return embed

    def _detail_embed(self, entries) -> nextcord.Embed:
        number, text = next((n, t) for n, (i, t) in enumerate(entries, 1) if i == self.selected_id)
        embed = self._embed(f"🧠 第 {number} 條記憶", text)
        self._button("🗑 刪除", self.delete, row=0, style=ButtonStyle.danger)
        self._button("✏ 編輯", self.edit, row=0, style=ButtonStyle.primary)
        self._button("↩ 返回", self.back, row=0, style=ButtonStyle.secondary)
        return embed

    def _confirm_embed(self) -> nextcord.Embed:
        title, description = _CONFIRM_TEXT[self.confirm_action]
        embed = self._embed(f"⚠️ {title}", description, nextcord.Color.red())
        self._button("確認", self.confirm, row=0, style=ButtonStyle.danger)
        self._button("取消", self.back, row=0, style=ButtonStyle.secondary)
        return embed

    def _button(self, label, callback, *, row, style=ButtonStyle.primary, disabled=False):
        button = Button(label=label, style=style, row=row, disabled=disabled)
        button.callback = callback
        self.add_item(button)

    async def _update(self, interaction: Interaction):
        await interaction.response.edit_message(embed=self.refresh(), view=self)

    # ---- 列表操作 ----
    async def prev_page(self, interaction: Interaction):
        self.page -= 1
        await self._update(interaction)

    async def next_page(self, interaction: Interaction):
        self.page += 1
        await self._update(interaction)

    async def _select_entry(self, interaction: Interaction, entry_id: int):
        self.mode, self.selected_id = "detail", entry_id
        await self._update(interaction)

    async def back(self, interaction: Interaction):
        self.mode, self.selected_id, self.confirm_action = "list", None, None
        await self._update(interaction)

    async def close(self, interaction: Interaction):
        self.stop()
        await interaction.response.edit_message(content="面板已關閉。", embed=None, view=None)

    # ---- 單條操作 ----
    async def delete(self, interaction: Interaction):
        deleted = self.memory.delete_entry(self.owner_id, self.selected_id)
        self.notice = "✅ 已刪除這條記憶。" if deleted else "找不到這條記憶，可能已被刪除。"
        self.mode, self.selected_id = "list", None
        await self._update(interaction)

    async def edit(self, interaction: Interaction):
        current = dict(self.memory.entries_with_ids(self.owner_id)).get(self.selected_id)
        if current is None:
            return await self._update(interaction)   # 已不存在：回列表並提示
        entry_id = self.selected_id
        await interaction.response.send_modal(
            _EntryModal("編輯記憶", lambda i, text: self.submit_edit(i, entry_id, text), default=current))

    async def submit_edit(self, interaction: Interaction, entry_id: int, text: str):
        if self.memory.update_entry(self.owner_id, entry_id, text):
            self.notice = "✅ 已更新。"
        else:
            self.notice = "⚠️ 沒有更新：內容是空的、和其他條重複，或這條已不存在。"
        await self._update(interaction)

    async def add(self, interaction: Interaction):
        await interaction.response.send_modal(_EntryModal("新增記憶", self.submit_add))

    async def submit_add(self, interaction: Interaction, text: str):
        if self.memory.add_entry(self.owner_id, text):
            self.notice = "✅ 已新增。"
        else:
            self.notice = f"⚠️ 沒有新增：內容是空的、已經存在，或已達上限（{constants.AI_MEMORY_MAX_ENTRIES} 條）。"
        self.mode = "list"
        await self._update(interaction)

    # ---- 危險操作（都要確認）----
    async def toggle(self, interaction: Interaction):
        if self.memory.is_enabled(self.owner_id):
            self.mode, self.confirm_action = "confirm", "disable"   # 關閉會刪除現有記憶，所以要確認
        else:
            self.memory.set_enabled(self.owner_id, True)
            self.notice = "✅ 已開啟，之後我會從對話中記下適合的事。"
        await self._update(interaction)

    async def ask_clear(self, interaction: Interaction):
        self.mode, self.confirm_action = "confirm", "clear"
        await self._update(interaction)

    async def confirm(self, interaction: Interaction):
        if self.confirm_action == "clear":
            self.memory.clear(self.owner_id)
            self.notice = "✅ 已清除全部記憶。"
        elif self.confirm_action == "disable":
            self.memory.set_enabled(self.owner_id, False)
            self.notice = "✅ 已關閉記憶功能，並刪除了現有記憶。"
        self.mode, self.confirm_action, self.page = "list", None, 0
        await self._update(interaction)


class Create:
    @staticmethod
    def get_components(owner_id: int, memory) -> BASIC_VIEW:
        """記憶是個人隱私，面板一律 ephemeral（只有本人看得到）。"""
        panel = MemoryPanel(owner_id, memory)
        return BASIC_VIEW.views(embed=panel.refresh(), view=panel, ephemeral=True)
