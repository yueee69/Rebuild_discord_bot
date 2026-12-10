import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from core import constants
from features.memory import MemoryService
from managers.ai_memory_manager import AiMemoryManager
from views import memory_view
from views.memory_view import MemoryPanel

DB_DIR = Path(__file__).resolve().parent.parent / "database"
OWNER = 42
OTHER = 99


def interaction(user_id=OWNER):
    i = MagicMock()
    i.user.id = user_id
    i.response.edit_message = AsyncMock()
    i.response.send_modal = AsyncMock()
    i.response.send_message = AsyncMock()
    return i


class PanelBase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.name = f"_test_panel_{uuid.uuid4().hex}.db"
        self.mem = type("M", (AiMemoryManager,), {"DB_NAME": self.name})()
        self.service = MemoryService(MagicMock(), self.mem)

    async def asyncTearDown(self):
        self.mem.close()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(f"{DB_DIR / self.name}{suffix}")
            except FileNotFoundError:
                pass

    def add(self, user, *texts):
        for t in texts:
            self.service.add_entry(user, t)

    def panel(self, user=OWNER):
        p = MemoryPanel(user, self.service)
        self.embed = p.refresh()
        return p

    def labels(self, p):
        return [getattr(c, "label", None) for c in p.children if hasattr(c, "label")]

    def button(self, p, label_part):
        return next(c for c in p.children if label_part in (getattr(c, "label", "") or ""))

    def select(self, p):
        return next((c for c in p.children if hasattr(c, "options")), None)

    async def last_embed(self, i):
        return i.response.edit_message.call_args.kwargs["embed"]


class ListTests(PanelBase):
    async def test_empty_state(self):
        p = self.panel()
        self.assertIn("目前沒有任何記憶", self.embed.description)
        self.assertIsNone(self.select(p))            # 沒有條目就不能放空的選單
        self.assertTrue(self.button(p, "清除全部").disabled)

    async def test_lists_entries_with_select_options(self):
        self.add(OWNER, "喜歡貓", "不吃香菜")
        p = self.panel()
        self.assertIn("**1.** 喜歡貓", self.embed.description)
        self.assertIn("**2.** 不吃香菜", self.embed.description)
        options = self.select(p).options
        self.assertEqual([o.label for o in options], ["1. 喜歡貓", "2. 不吃香菜"])
        ids = [i for i, _ in self.service.entries_with_ids(OWNER)]
        self.assertEqual([int(o.value) for o in options], ids)

    async def test_only_own_entries_shown(self):
        self.add(OTHER, "別人的秘密")
        self.add(OWNER, "我的")
        p = self.panel()
        self.assertNotIn("別人的秘密", self.embed.description)
        self.assertEqual(len(self.select(p).options), 1)

    async def test_long_entry_label_trimmed(self):
        with patch.object(constants, "AI_MEMORY_ENTRY_MAX_CHARS", 300):
            self.add(OWNER, "字" * 300)
        self.assertLessEqual(len(self.select(self.panel()).options[0].label), 100)

    async def test_pagination(self):
        with patch.object(constants, "AI_MEMORY_MAX_ENTRIES", 30):
            self.add(OWNER, *[f"記憶{n}" for n in range(1, 26)])
            p = self.panel()
            self.assertEqual(len(self.select(p).options), memory_view.PER_PAGE)
            self.assertIn("第 1/3 頁", self.embed.footer.text)
            self.assertTrue(self.button(p, "◀").disabled)
            i = interaction()
            await p.next_page(i)
            await p.next_page(i)
            embed = await self.last_embed(i)
            self.assertIn("第 3/3 頁", embed.footer.text)
            self.assertIn("**21.** 記憶21", embed.description)     # 編號跨頁連續
            self.assertEqual(len(self.select(p).options), 5)
            self.assertTrue(self.button(p, "▶").disabled)

    async def test_page_clamped_after_deleting_last_on_page(self):
        with patch.object(constants, "AI_MEMORY_MAX_ENTRIES", 30):
            self.add(OWNER, *[f"記憶{n}" for n in range(1, 12)])
            p = self.panel()
            await p.next_page(interaction())
            only = self.service.entries_with_ids(OWNER)[-1][0]
            await p._select_entry(interaction(), only)
            await p.delete(interaction())
            self.assertEqual(p.page, 0)


class DetailTests(PanelBase):
    async def test_select_shows_full_text_and_buttons(self):
        self.add(OWNER, "喜歡貓")
        p = self.panel()
        entry_id = self.service.entries_with_ids(OWNER)[0][0]
        i = interaction()
        await p._select_entry(i, entry_id)
        embed = await self.last_embed(i)
        self.assertEqual((embed.title, embed.description), ("🧠 第 1 條記憶", "喜歡貓"))
        self.assertEqual(set(self.labels(p)), {"🗑 刪除", "✏ 編輯", "↩ 返回"})

    async def test_select_callback_wired_to_value(self):
        self.add(OWNER, "甲", "乙")
        p = self.panel()
        select = self.select(p)
        second_id = self.service.entries_with_ids(OWNER)[1][0]
        with patch.object(type(select), "values", new=[str(second_id)]):
            await select.callback(interaction())
        self.assertEqual((p.mode, p.selected_id), ("detail", second_id))

    async def test_delete_removes_and_returns_to_list(self):
        self.add(OWNER, "甲", "乙")
        p = self.panel()
        await p._select_entry(interaction(), self.service.entries_with_ids(OWNER)[0][0])
        i = interaction()
        await p.delete(i)
        embed = await self.last_embed(i)
        self.assertEqual(self.service.list_entries(OWNER), ["乙"])
        self.assertIn("已刪除", embed.description)
        self.assertEqual(p.mode, "list")

    async def test_back_returns_without_changes(self):
        self.add(OWNER, "甲")
        p = self.panel()
        await p._select_entry(interaction(), self.service.entries_with_ids(OWNER)[0][0])
        await p.back(interaction())
        self.assertEqual((p.mode, self.service.list_entries(OWNER)), ("list", ["甲"]))

    async def test_stale_selection_does_not_crash(self):
        self.add(OWNER, "甲")
        p = self.panel()
        entry_id = self.service.entries_with_ids(OWNER)[0][0]
        await p._select_entry(interaction(), entry_id)
        self.service.clear(OWNER)                       # 別處（例如另一個面板）已清掉
        i = interaction()
        await p.delete(i)
        self.assertIn("找不到", (await self.last_embed(i)).description)
        k = interaction()
        await p._select_entry(k, 12345)                 # 不存在的 id
        self.assertEqual(p.mode, "list")
        self.assertIn("找不到", (await self.last_embed(k)).description)

    async def test_cannot_delete_other_users_entry_by_forged_id(self):
        self.add(OTHER, "別人的")
        foreign_id = self.service.entries_with_ids(OTHER)[0][0]
        p = self.panel()                                # 擁有者是 OWNER
        await p._select_entry(interaction(), foreign_id)
        self.assertEqual(p.mode, "list")                # 被當成不存在
        p.mode, p.selected_id = "detail", foreign_id
        await p.delete(interaction())
        self.assertEqual(self.service.list_entries(OTHER), ["別人的"])

    async def test_edit_opens_prefilled_modal_and_updates(self):
        self.add(OWNER, "喜歡貓")
        p = self.panel()
        entry_id = self.service.entries_with_ids(OWNER)[0][0]
        await p._select_entry(interaction(), entry_id)
        i = interaction()
        await p.edit(i)
        modal = i.response.send_modal.call_args.args[0]
        self.assertEqual(modal.text.default_value, "喜歡貓")
        j = interaction()
        await modal._on_submit(j, "  喜歡狗  ")
        self.assertEqual(self.service.list_entries(OWNER), ["喜歡狗"])
        self.assertIn("已更新", (await self.last_embed(j)).description)

    async def test_edit_rejections(self):
        self.add(OWNER, "甲", "乙")
        p = self.panel()
        entry_id = self.service.entries_with_ids(OWNER)[0][0]
        for bad in ("   ", "乙"):                        # 空白、與其他條重複
            j = interaction()
            await p.submit_edit(j, entry_id, bad)
            self.assertIn("沒有更新", (await self.last_embed(j)).description)
        self.assertEqual(self.service.list_entries(OWNER), ["甲", "乙"])
        await p.submit_edit(interaction(), self.service.entries_with_ids(OWNER)[0][0], "甲" * 500)
        self.assertEqual(len(self.service.list_entries(OWNER)[0]), constants.AI_MEMORY_ENTRY_MAX_CHARS)

    async def test_cannot_edit_other_users_entry(self):
        self.add(OTHER, "別人的")
        foreign_id = self.service.entries_with_ids(OTHER)[0][0]
        p = self.panel()
        await p.submit_edit(interaction(), foreign_id, "被改掉")
        self.assertEqual(self.service.list_entries(OTHER), ["別人的"])


class AddTests(PanelBase):
    async def test_add_via_modal(self):
        p = self.panel()
        i = interaction()
        await p.add(i)
        modal = i.response.send_modal.call_args.args[0]
        self.assertEqual(modal.text.max_length, constants.AI_MEMORY_ENTRY_MAX_CHARS)
        j = interaction()
        await modal._on_submit(j, "愛喝茶")
        self.assertEqual(self.service.list_entries(OWNER), ["愛喝茶"])
        self.assertIn("已新增", (await self.last_embed(j)).description)

    async def test_add_rejections_and_cap(self):
        p = self.panel()
        await p.submit_add(interaction(), "  ")
        self.assertEqual(self.service.list_entries(OWNER), [])
        with patch.object(constants, "AI_MEMORY_MAX_ENTRIES", 1):
            self.add(OWNER, "a")
            p = self.panel()
            self.assertTrue(self.button(p, "新增").disabled)     # 滿了就不能按
            j = interaction()
            await p.submit_add(j, "b")
            self.assertIn("沒有新增", (await self.last_embed(j)).description)


class DangerTests(PanelBase):
    async def test_clear_needs_confirmation(self):
        self.add(OWNER, "甲", "乙")
        p = self.panel()
        i = interaction()
        await p.ask_clear(i)
        self.assertEqual(self.service.list_entries(OWNER), ["甲", "乙"])    # 還沒刪
        self.assertEqual(set(self.labels(p)), {"確認", "取消"})
        await p.confirm(interaction())
        self.assertEqual(self.service.list_entries(OWNER), [])

    async def test_cancel_keeps_everything(self):
        self.add(OWNER, "甲")
        p = self.panel()
        await p.ask_clear(interaction())
        await p.back(interaction())
        self.assertEqual((p.mode, self.service.list_entries(OWNER)), ("list", ["甲"]))

    async def test_disable_is_immediate_and_keeps_memories(self):
        self.add(OWNER, "甲")
        p = self.panel()
        i = interaction()
        await p.toggle(i)                                                   # 只是暫停，不用確認
        embed = await self.last_embed(i)
        self.assertFalse(self.service.is_enabled(OWNER))
        self.assertEqual(self.service.list_entries(OWNER), ["甲"])          # 記憶還在
        self.assertIn("保留", embed.description)
        self.assertIn("**1.** 甲", embed.description)                        # 關閉時仍可看到並管理
        self.assertIsNotNone(self.select(p))
        self.assertTrue(self.button(p, "新增").disabled)                     # 關閉期間不能新增
        self.assertFalse(self.button(p, "清除全部").disabled)

    async def test_can_delete_entries_while_disabled(self):
        self.add(OWNER, "甲", "乙")
        self.service.set_enabled(OWNER, False)
        p = self.panel()
        await p._select_entry(interaction(), self.service.entries_with_ids(OWNER)[0][0])
        await p.delete(interaction())
        self.assertEqual(self.service.list_entries(OWNER), ["乙"])
        self.assertFalse(self.service.is_enabled(OWNER))

    async def test_reenable_restores_memories_without_confirm(self):
        self.add(OWNER, "甲")
        self.service.set_enabled(OWNER, False)
        p = self.panel()
        self.assertIn("關閉", self.embed.description)
        j = interaction()
        await p.toggle(j)
        self.assertTrue(self.service.is_enabled(OWNER))
        self.assertIn("已開啟", (await self.last_embed(j)).description)
        self.assertEqual(self.service.notes_for(OWNER), "- 甲")

    async def test_disabled_and_empty(self):
        self.service.set_enabled(OWNER, False)
        p = self.panel()
        self.assertIn("目前沒有任何記憶", self.embed.description)
        self.assertIsNone(self.select(p))

    async def test_close_panel(self):
        p = self.panel()
        i = interaction()
        await p.close(i)
        self.assertIsNone(i.response.edit_message.call_args.kwargs["view"])
        self.assertTrue(p.is_finished())


class AccessTests(PanelBase):
    async def test_only_owner_can_use_panel(self):
        p = self.panel()
        stranger = interaction(OTHER)
        self.assertFalse(await p.interaction_check(stranger))
        stranger.response.send_message.assert_awaited_once()
        self.assertTrue(stranger.response.send_message.call_args.kwargs["ephemeral"])
        self.assertTrue(await p.interaction_check(interaction(OWNER)))

    async def test_admin_is_not_special(self):
        from utils.interaction_validator import InteractionValidator
        admin = next(iter(InteractionValidator.ADMIN_ID))
        p = self.panel()
        self.assertFalse(await p.interaction_check(interaction(admin)))     # 記憶是個人隱私，連管理員也不能代操作

    async def test_create_returns_ephemeral(self):
        self.add(OWNER, "甲")
        embed, view, ephemeral, content = memory_view.Create.get_components(OWNER, self.service)
        self.assertTrue(ephemeral)
        self.assertIsInstance(view, MemoryPanel)
        self.assertIn("甲", embed.description)


if __name__ == "__main__":
    unittest.main()
