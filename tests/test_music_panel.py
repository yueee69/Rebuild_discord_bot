import unittest

import nextcord
from types import SimpleNamespace

from features.music.music_service import GuildMusicState, MusicService
from views.music_views import MusicControlView


class PanelLayoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_fifteen_buttons_all_grey_max_five_per_row(self):
        view = MusicControlView(SimpleNamespace(), None)
        self.assertEqual(len(view.children), 15)
        rows = {}
        for item in view.children:
            rows.setdefault(item.row, []).append(item)
            self.assertEqual(item.style, nextcord.ButtonStyle.secondary)
        self.assertEqual(sorted(rows), [0, 1, 2])
        self.assertEqual([c.custom_id for c in rows[0]], ["music_rewind", "music_prev", "music_toggle_pause", "music_skip", "music_forward"])
        self.assertEqual([c.custom_id for c in rows[1]], ["music_vol_down", "music_repeat", "music_volume", "music_shuffle", "music_vol_up"])
        self.assertTrue(all(len(v) <= 5 for v in rows.values()))

    async def test_custom_ids_unique(self):
        ids = [c.custom_id for c in MusicControlView(SimpleNamespace(), None).children]
        self.assertEqual(len(ids), len(set(ids)))

    async def test_paused_label(self):
        playing = MusicControlView(SimpleNamespace(), None, paused=False)
        paused = MusicControlView(SimpleNamespace(), None, paused=True)
        self.assertEqual(playing.toggle_pause.label, "⏸️ 暫停")
        self.assertEqual(paused.toggle_pause.label, "▶️ 繼續")

    async def test_idle_keeps_only_node_info(self):
        view = MusicControlView(SimpleNamespace(), None, has_current=False)
        self.assertEqual([c.custom_id for c in view.children], ["music_node_info"])


class CogImportTests(unittest.TestCase):
    def test_cog_module_imports(self):
        import commands.impl.music  # noqa: F401


class ServiceLogicTests(unittest.TestCase):
    def _svc(self):
        svc = MusicService.__new__(MusicService)
        svc.states = {}
        state = GuildMusicState()
        svc.get_state = lambda gid: state
        return svc, state

    def test_clamp_seek(self):
        self.assertEqual(MusicService.clamp_seek(5000, -10000, 60000), 0)
        self.assertEqual(MusicService.clamp_seek(55000, 10000, 60000), 59000)
        self.assertEqual(MusicService.clamp_seek(10000, 10000, 60000), 20000)

    def test_take_previous(self):
        svc, state = self._svc()
        self.assertIsNone(svc.take_previous(1))
        state.history = ["a", "b"]
        state.current = "c"
        state.queue = ["d"]
        self.assertEqual(svc.take_previous(1), "b")
        self.assertEqual(state.queue, ["c", "d"])
        self.assertEqual(state.history, ["a"])

    def test_shuffle_keeps_items(self):
        svc, state = self._svc()
        state.queue = list(range(20))
        self.assertEqual(svc.shuffle_queue(1), 20)
        self.assertEqual(sorted(state.queue), list(range(20)))


if __name__ == "__main__":
    unittest.main()
