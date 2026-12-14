import re
import unittest
from pathlib import Path

from core import constants

IMPL = Path(__file__).resolve().parent.parent / "commands" / "impl"
GAME_FILES = (
    "assign_role create_role daily_shop exchange_fortune item_card_check "
    "lottery lottery_history nick pay rank role_display user_info"
).split()


class CommandGuildTests(unittest.TestCase):
    def test_game_commands_use_game_guild_list(self):
        for name in GAME_FILES:
            text = (IMPL / f"{name}.py").read_text(encoding="utf8")
            self.assertIn("guild_ids=constants.GAME_COMMAND_GUILDS", text, name)
            self.assertNotIn("guild_ids=constants.ENABLE_COMMAND_USE_GUILDS", text, name)

    def test_exp_calculator_uses_general_list(self):
        text = (IMPL / "character_exp_calculator.py").read_text(encoding="utf8")
        self.assertIn("guild_ids=constants.ENABLE_COMMAND_USE_GUILDS", text)

    def test_game_guilds_subset_of_enabled(self):
        self.assertTrue(set(constants.GAME_COMMAND_GUILDS) <= set(constants.ENABLE_COMMAND_USE_GUILDS))


if __name__ == "__main__":
    unittest.main()
