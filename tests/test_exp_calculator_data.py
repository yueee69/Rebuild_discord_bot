import hashlib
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


SHA = hashlib.sha256(CSV.encode("utf-8")).hexdigest()
FILE = f"quests-data.{SHA}.csv"
NEW_CSV = "章,名稱,節,名稱,經驗值\n1,序章,1,第一個,100\n"  # 新來源：只有一列表頭


class FakeSite:
    """模擬 manifest＋CSV 兩個網址，並記錄每個網址被抓幾次。"""

    def __init__(self, csv_text=CSV, file=FILE, sha=SHA):
        self.csv_text, self.file, self.sha = csv_text, file, sha
        self.calls: dict[str, int] = {}
        self.fail = False

    def get(self, url, timeout=None):
        self.calls[url] = self.calls.get(url, 0) + 1
        if self.fail:
            raise requests.ConnectionError("down")
        response = mock.Mock()
        response.raise_for_status = mock.Mock()
        if url == constants.CHARACTER_EXP_QUEST_MANIFEST_URL:
            response.json.return_value = {"files": {"questsData": {"file": self.file, "sha256": self.sha}}}
        else:
            response.content = self.csv_text.encode("utf-8")
        return response

    def count(self, suffix):
        return sum(n for url, n in self.calls.items() if url.endswith(suffix))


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
        calc._csv_state.update(text=None, fetched_at=0.0, file=None)
        calc._quest_cache.update(key=None, quests=())
        self.site = FakeSite()
        patcher = mock.patch.object(calc.requests, "get", side_effect=lambda *a, **k: self.site.get(*a, **k))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_csv_url_is_built_from_manifest_file_name(self):
        calc.get_quest_csv(now=0)
        self.assertIn(constants.CHARACTER_EXP_QUEST_BASE_URL + FILE, self.site.calls)

    def test_single_header_row_format_keeps_first_quest(self):
        self.assertEqual([(q.chapter, q.section) for q in calc.parse_quests(NEW_CSV)], [(1, 1)])

    def test_fresh_cache_does_not_hit_network(self):
        calc.get_quest_csv(now=1000)
        calc.get_quest_csv(now=1060)
        self.assertEqual(sum(self.site.calls.values()), 2)  # manifest 與 CSV 各一次

    def test_expired_cache_unchanged_file_skips_csv_download(self):
        calc.get_quest_csv(now=0)
        calc.get_quest_csv(now=constants.CHARACTER_EXP_CSV_TTL_SECONDS + 1)
        self.assertEqual(self.site.count("manifest.json"), 2)
        self.assertEqual(self.site.count(".csv"), 1)

    def test_new_file_name_triggers_download_of_new_csv(self):
        calc.get_quest_csv(now=0)
        sha2 = hashlib.sha256(NEW_CSV.encode()).hexdigest()
        self.site.csv_text, self.site.sha, self.site.file = NEW_CSV, sha2, f"quests-data.{sha2}.csv"
        text = calc.get_quest_csv(now=constants.CHARACTER_EXP_CSV_TTL_SECONDS + 1)
        self.assertEqual(text, NEW_CSV)

    def test_hash_mismatch_keeps_old_data(self):
        calc.get_quest_csv(now=0)
        self.site.csv_text, self.site.file, self.site.sha = NEW_CSV, "quests-data.bbb.csv", "0" * 64
        with mock.patch("builtins.print"):
            text = calc.get_quest_csv(now=constants.CHARACTER_EXP_CSV_TTL_SECONDS + 1)
        self.assertEqual(text, CSV)

    def test_unparseable_csv_keeps_old_data(self):
        calc.get_quest_csv(now=0)
        junk = "完全不同的格式\n"
        self.site.csv_text, self.site.file = junk, "quests-data.ccc.csv"
        self.site.sha = hashlib.sha256(junk.encode()).hexdigest()
        with mock.patch("builtins.print"):
            self.assertEqual(calc.get_quest_csv(now=constants.CHARACTER_EXP_CSV_TTL_SECONDS + 1), CSV)

    def test_unsafe_manifest_file_name_is_rejected(self):
        self.site.file = "../../evil.csv"
        with self.assertRaises(ValueError):
            calc.get_quest_csv(now=0)

    def test_network_failure_falls_back_to_stale_data(self):
        calc.get_quest_csv(now=0)
        self.site.fail = True
        with mock.patch("builtins.print"):
            self.assertEqual(calc.get_quest_csv(now=10**9), CSV)

    def test_disk_cache_survives_restart(self):
        calc.get_quest_csv(now=0)
        calc._csv_state.update(text=None, fetched_at=0.0, file=None)  # 模擬重啟
        self.site.fail = True  # 快取仍新鮮，不該連網
        self.assertEqual(calc.get_quest_csv(now=60), CSV)

    def test_legacy_or_foreign_disk_cache_is_discarded(self):
        cache = constants.CHARACTER_EXP_CSV_CACHE_FILE
        # 舊版快取：沒有 source／file（例如來自已棄用的舊來源）
        cache.write_text(json.dumps({"fetched_at": 0, "csv": "舊來源內容"}), encoding="utf-8")
        text = calc.get_quest_csv(now=60)  # 若沿用快取就會回傳舊內容且不連網
        self.assertEqual(text, CSV)
        self.assertGreater(self.site.count("manifest.json"), 0)

    def test_cache_from_other_source_is_discarded(self):
        cache = constants.CHARACTER_EXP_CSV_CACHE_FILE
        cache.write_text(json.dumps({
            "source": "https://old.example/manifest.json", "file": "x.csv", "fetched_at": 0, "csv": "別的來源",
        }), encoding="utf-8")
        self.assertEqual(calc.get_quest_csv(now=60), CSV)

    def test_no_data_and_no_network_raises(self):
        self.site.fail = True
        with self.assertRaises(requests.ConnectionError):
            calc.get_quest_csv(now=0)

    def test_load_main_quests_merges_override_file_and_picks_up_edits(self):
        override = constants.CHARACTER_EXP_OVERRIDE_FILE
        self.assertEqual(len(calc.load_main_quests()), 3)
        override.write_text(json.dumps([{"chapter": 2, "section": 1, "skip": True}]), encoding="utf-8")
        self.assertEqual(len(calc.load_main_quests()), 2)  # 改檔後不需重啟
        override.write_text("{壞掉的 json", encoding="utf-8")
        with mock.patch("builtins.print"):
            self.assertEqual(len(calc.load_main_quests()), 3)  # 格式錯誤：忽略覆寫，不崩


EXAMPLE = Path(__file__).resolve().parent.parent / "docs" / "quest_overrides.example.jsonc"


class CommentTest(unittest.TestCase):
    def test_strips_line_and_block_comments_but_not_inside_strings(self):
        text = '// 說明\n[ /* 區塊 */ {"chapter": 1, "section": 1, "name": "a//b /*c*/", "exp": 5}, // 尾註解\n  {"chapter": 1, "section": 2, "skip": true}\n]'
        data = json.loads(calc.strip_json_comments(text))
        self.assertEqual(data[0]["name"], "a//b /*c*/")
        self.assertEqual(len(data), 2)

    def test_example_file_is_valid_and_empty_as_shipped(self):
        self.assertEqual(json.loads(calc.strip_json_comments(EXAMPLE.read_text(encoding="utf-8"))), [])

    def test_uncommenting_examples_gives_valid_entries(self):
        lines = [
            ln.replace("// {", "{", 1) if ln.strip().startswith("// {") else ln
            for ln in EXAMPLE.read_text(encoding="utf-8").splitlines()
        ]
        data = json.loads(calc.strip_json_comments("\n".join(lines)))
        self.assertEqual(len(data), 4)
        with mock.patch("builtins.print") as printed:
            calc.apply_overrides(calc.parse_quests(CSV), data)
        printed.assert_not_called()  # 範例本身不會產生任何警告（新增任務有 exp）


if __name__ == "__main__":
    unittest.main()
