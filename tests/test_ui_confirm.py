import types
import unittest
from unittest import mock

from views import card_confirm
from views.PAGE_EMBED_CREATER import EmbedPaginator


def fake_interaction(user_id=1, message=None):
    response = types.SimpleNamespace(
        send_message=mock.AsyncMock(), edit_message=mock.AsyncMock(), is_done=lambda: False
    )
    return types.SimpleNamespace(
        user=types.SimpleNamespace(id=user_id), response=response, message=message,
        edit_original_message=mock.AsyncMock(),
    )


class CardConfirmTest(unittest.IsolatedAsyncioTestCase):
    def patch_cards(self, count):
        item = types.SimpleNamespace(nick_card=count)
        return mock.patch.object(card_confirm, "ItemManager", return_value=types.SimpleNamespace(get_user=lambda uid: item))

    async def test_no_cards_skips_prompt_and_runs_original_flow(self):
        on_confirm = mock.AsyncMock()
        interaction = fake_interaction()
        with self.patch_cards(0):
            await card_confirm.confirm_card_use(interaction, "nick", "改名", on_confirm)
        on_confirm.assert_awaited_once_with(interaction)
        interaction.response.send_message.assert_not_awaited()

    async def test_prompt_shows_remaining_cards_ephemeral(self):
        on_confirm = mock.AsyncMock()
        interaction = fake_interaction()
        with self.patch_cards(3):
            await card_confirm.confirm_card_use(interaction, "nick", "將改名", on_confirm)
        on_confirm.assert_not_awaited()  # 還沒確認，不能執行
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertIn("目前持有 3 張，使用後剩 2 張", kwargs["embed"].description)

    async def test_confirm_runs_flow_and_removes_old_menu(self):
        on_confirm = mock.AsyncMock()
        source = types.SimpleNamespace(delete=mock.AsyncMock())
        view = card_confirm.CardConfirmView(1, on_confirm, source)
        interaction = fake_interaction()
        await view.confirm.callback(interaction)
        on_confirm.assert_awaited_once_with(interaction)
        source.delete.assert_awaited_once()

    async def test_cancel_does_not_run_flow(self):
        on_confirm = mock.AsyncMock()
        view = card_confirm.CardConfirmView(1, on_confirm)
        interaction = fake_interaction()
        await view.cancel.callback(interaction)
        on_confirm.assert_not_awaited()
        self.assertIn("沒有消耗", interaction.response.edit_message.await_args.kwargs["content"])

    async def test_only_owner_can_press(self):
        view = card_confirm.CardConfirmView(1, mock.AsyncMock())
        stranger = fake_interaction(user_id=2)
        self.assertFalse(await view.interaction_check(stranger))
        self.assertTrue(await view.interaction_check(fake_interaction(user_id=1)))


class PaginatorTest(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_disables_buttons_and_edits_original(self):
        interaction = fake_interaction()
        view = EmbedPaginator([{"item": "a"}] * 12, "t", "", None, None, 5, interaction, True)
        await view.on_timeout()
        self.assertTrue(all(item.disabled for item in view.children))
        interaction.edit_original_message.assert_awaited_once_with(view=view)

    async def test_empty_data_shows_page_one_of_one(self):
        view = EmbedPaginator([], "t", "", None, None, 5, None, False)
        self.assertEqual(view.max_page, 0)
        self.assertEqual(view.get_page_content().footer.text, "頁數: 1 / 1")


if __name__ == "__main__":
    unittest.main()
