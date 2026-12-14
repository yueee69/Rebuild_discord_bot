import unittest
from types import SimpleNamespace
from unittest import mock

from events.error_handler import CHECK_FAILED_MESSAGE, GENERIC_MESSAGE, ErrorHandler
from events.impl.daily_event import DailyEvent
from nextcord.errors import ApplicationCheckFailure
from utils.general import Toolkit


class FakeUserManager:
    def __init__(self):
        self.meta = {}
        self.reset_calls = 0

    def get_meta(self, key):
        return self.meta.get(key)

    def set_meta(self, key, value):
        self.meta[key] = value

    def reset_daily_activity_if_needed(self):
        self.reset_calls += 1


class DailyEventTest(unittest.IsolatedAsyncioTestCase):
    def make_event(self, shop_fails_times=0):
        self.users = FakeUserManager()
        self.shop_calls = 0
        outer = self

        class Shop:
            def daily_random_goods(self):
                outer.shop_calls += 1
                if outer.shop_calls <= shop_fails_times:
                    raise RuntimeError("db locked")

        self.flags = SimpleNamespace(
            reset_daily_lottery_flags=mock.Mock(), reset_daily_item_pool_flags=mock.Mock()
        )
        return DailyEvent(self.users, Shop(), self.flags, self.flags)

    async def test_failed_step_retried_without_repeating_finished_steps(self):
        event = self.make_event(shop_fails_times=1)
        with mock.patch("traceback.print_exc"):
            self.assertFalse(await event.run_if_needed())  # 商店失敗
            self.assertIsNone(self.users.get_meta(DailyEvent.META_KEY))
            self.assertTrue(await event.run_if_needed())   # 重試成功
        self.assertEqual(self.users.reset_calls, 1)        # 已完成的步驟沒有重做
        self.assertEqual(self.shop_calls, 2)
        self.assertFalse(await event.run_if_needed())      # 今天已完成
        self.assertEqual(self.shop_calls, 2)


class GreetingTest(unittest.TestCase):
    def greeting_at(self, hour):
        with mock.patch.object(Toolkit, "get_period_time", return_value=hour):
            return Toolkit.get_greeting()

    def test_every_hour_has_expected_greeting(self):
        expected = {4: "晚安", 5: "早安", 11: "早安", 12: "午安", 13: "午安", 17: "午安", 18: "晚安", 0: "晚安"}
        for hour, text in expected.items():
            self.assertEqual(self.greeting_at(hour), text, f"{hour} 時")


class ErrorHandlerTest(unittest.IsolatedAsyncioTestCase):
    def make_interaction(self, done=False):
        response = SimpleNamespace(is_done=lambda: done, send_message=mock.AsyncMock())
        followup = SimpleNamespace(send=mock.AsyncMock())
        command = SimpleNamespace(has_error_handler=lambda: False, qualified_name="測試")
        return SimpleNamespace(response=response, followup=followup, application_command=command)

    async def test_unknown_error_gets_generic_message(self):
        handler = ErrorHandler(bot=None)
        interaction = self.make_interaction()
        with mock.patch("traceback.print_exception"):
            await handler.on_application_command_error(interaction, RuntimeError("x"))
        interaction.response.send_message.assert_awaited_once_with(GENERIC_MESSAGE, ephemeral=True)

    async def test_uses_followup_when_already_responded(self):
        handler = ErrorHandler(bot=None)
        interaction = self.make_interaction(done=True)
        with mock.patch("traceback.print_exception"):
            await handler.on_application_command_error(interaction, RuntimeError("x"))
        interaction.followup.send.assert_awaited_once_with(GENERIC_MESSAGE, ephemeral=True)

    async def test_check_failure_message_and_no_traceback(self):
        handler = ErrorHandler(bot=None)
        interaction = self.make_interaction()
        with mock.patch("traceback.print_exception") as printed:
            await handler.on_application_command_error(interaction, ApplicationCheckFailure())
        printed.assert_not_called()
        interaction.response.send_message.assert_awaited_once_with(CHECK_FAILED_MESSAGE, ephemeral=True)

    async def test_send_failure_is_swallowed(self):
        handler = ErrorHandler(bot=None)
        interaction = self.make_interaction()
        interaction.response.send_message.side_effect = RuntimeError("expired")
        with mock.patch("traceback.print_exception"):
            await handler.on_application_command_error(interaction, RuntimeError("x"))  # 不應拋出



class CaptchaStoreTest(unittest.TestCase):
    def test_answer_is_one_time_and_not_in_nonce(self):
        from features import captcha_store
        nonce = captcha_store.put("aB3d")
        self.assertNotIn("aB3d", nonce)
        self.assertEqual(captcha_store.pop(nonce), "aB3d")
        self.assertIsNone(captcha_store.pop(nonce))  # 不能重複使用

    def test_expired_answer_is_rejected(self):
        from features import captcha_store
        nonce = captcha_store.put("zz")
        with mock.patch("time.monotonic", return_value=10**9):
            self.assertIsNone(captcha_store.pop(nonce))


if __name__ == "__main__":
    unittest.main()
