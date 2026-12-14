import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from core import constants
from features import character_exp_calculator as calc

CSV = (
    ",,,,,,,,\n"
    "章,名稱,節,名稱,經驗值,備註,需求,,\n"
    "1,序章,1,第一個,100,,,,\n"
    ",,2,第二個,200,,,,\n"
    ",,3,被跳過的,300,skip,,,\n"
    "2,第二章,1,第三個,400,,,,\n"
)


class ParseTest(unittest.TestCase):
    def test_parse_skips_flagged_rows_and_carries_chapter(self):
        quests = calc.parse_quests(CSV)
        self.assertEqual([(q.chapter, q.section, q.exp) for q in quests], [(1, 1, 100), (1, 2, 200), (2, 1, 400)])
        self.assertEqual(quests[1].chapter_name, "序章")


class OverrideTest(unittest.TestCase):
    def base(self):
        return calc.parse_quests(CSV)

    def result(self, overrides):
        return [(q.chapter, q.section, q.exp) for q in calc.apply_overrides(self.base(), overrides)]

    def test_no_overrides_is_identity(self):
        self.assertEqual(self.result([]), [(1, 1, 100), (1, 2, 200), (2, 1, 400)])

    def test_change_exp_keeps_names(self):
        out = calc.apply_overrides(self.base(), [{"chapter": 1, "section": 2, "exp": 999}])
        self.assertEqual(out[1].exp, 999)
        self.assertEqual(out[1].section_name, "第二個")

    def test_skip_removes_quest(self):
        self.assertEqual(self.result([{"chapter": 1, "section": 1, "skip": True}]), [(1, 2, 200), (2, 1, 400)])

    def test_add_new_quest_is_sorted_in(self):
        out = self.result([{"chapter": 1, "section": 5, "exp": 50, "name": "新增"}])
        self.assertEqual(out, [(1, 1, 100), (1, 2, 200), (1, 5, 50), (2, 1, 400)])

    def test_invalid_entries_are_ignored_not_fatal(self):
        bad = [
            "字串", {"chapter": "x", "section": 1, "exp": 5}, {"chapter": 1, "section": 1, "exp": -3},
            {"chapter": 9, "section": 9},  # 新增卻沒給 exp
            {"chapter": 1, "section": 1, "exp": 777},  # 這筆有效
        ]
        with mock.patch("builtins.print"):
            self.assertEqual(self.result(bad), [(1, 1, 777), (1, 2, 200), (2, 1, 400)])


class SourceTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        for name, value in (
            ("CHARACTER_EXP_CSV_CACHE_FILE", tmp / "cache.json"),
            ("CHARACTER_EXP_OVERRIDE_FILE", tmp / "override.json"),
        ):
            patcher = mock.patch.object(constants, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tmp
        calc._csv_state.update(text=None, fetched_at=0.0)
        calc._quest_cache.update(key=None, quests=())

    def fake_get(self, text=CSV):
        response = mock.Mock(text=text)
        response.raise_for_status = mock.Mock()
        return mock.patch.object(calc.requests, "get", return_value=response)

    def test_fresh_cache_does_not_refetch(self):
        with self.fake_get() as get:
            calc.get_quest_csv(now=1000)
            calc.get_quest_csv(now=1000 + 60)
        self.assertEqual(get.call_count, 1)

    def test_expired_cache_refetches(self):
        with self.fake_get() as get:
            calc.get_quest_csv(now=1000)
            calc.get_quest_csv(now=1000 + constants.CHARACTER_EXP_CSV_TTL_SECONDS + 1)
        self.assertEqual(get.call_count, 2)

    def test_network_failure_falls_back_to_stale_data(self):
        with self.fake_get():
            calc.get_quest_csv(now=0)
        with mock.patch.object(calc.requests, "get", side_effect=requests.ConnectionError("down")):
            text = calc.get_quest_csv(now=10**9)
        self.assertEqual(text, CSV)

    def test_disk_cache_survives_restart(self):
        with self.fake_get():
            calc.get_quest_csv(now=0)
        calc._csv_state.update(text=None, fetched_at=0.0)  # 模擬重啟
        with mock.patch.object(calc.requests, "get", side_effect=AssertionError("不該連網")):
            self.assertEqual(calc.get_quest_csv(now=60), CSV)

    def test_no_data_and_no_network_raises(self):
        with mock.patch.object(calc.requests, "get", side_effect=requests.ConnectionError("down")):
            with self.assertRaises(requests.ConnectionError):
                calc.get_quest_csv(now=0)

    def test_load_main_quests_merges_override_file_and_picks_up_edits(self):
        override = constants.CHARACTER_EXP_OVERRIDE_FILE
        with self.fake_get():
            self.assertEqual(len(calc.load_main_quests()), 3)
            override.write_text(json.dumps([{"chapter": 2, "section": 1, "skip": True}]), encoding="utf-8")
            self.assertEqual(len(calc.load_main_quests()), 2)  # 改檔後不需重啟
            override.write_text("{壞掉的 json", encoding="utf-8")
            with mock.patch("builtins.print"):
                self.assertEqual(len(calc.load_main_quests()), 3)  # 格式錯誤：忽略覆寫，不崩


if __name__ == "__main__":
    unittest.main()
