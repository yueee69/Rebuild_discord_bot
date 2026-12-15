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


class FavoriteManagerTests(unittest.TestCase):
    def setUp(self):
        import uuid
        from managers.favorite_song_manager import FavoriteSongManager
        self.name = f"_test_{uuid.uuid4().hex}.db"
        self.mgr = type("F", (FavoriteSongManager,), {"DB_NAME": self.name})()

    def tearDown(self):
        import os
        from pathlib import Path
        self.mgr.close()
        base = Path(__file__).resolve().parent.parent / "database" / self.name
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(f"{base}{suffix}")
            except FileNotFoundError:
                pass

    def test_add_remove_list(self):
        self.assertTrue(self.mgr.add(1, "u1", title="A"))
        self.assertFalse(self.mgr.add(1, "u1", title="A"))
        self.assertTrue(self.mgr.add(1, "u2", title="B"))
        self.assertTrue(self.mgr.add(2, "u1", title="A"))
        self.assertTrue(self.mgr.is_favorite(1, "u1"))
        self.assertEqual(self.mgr.count(1), 2)
        self.assertEqual({s.uri for s in self.mgr.list_songs(1)}, {"u1", "u2"})
        self.assertTrue(self.mgr.remove(1, "u1"))
        self.assertFalse(self.mgr.remove(1, "u1"))
        self.assertFalse(self.mgr.is_favorite(1, "u1"))
        self.assertTrue(self.mgr.is_favorite(2, "u1"))


class TruncateLabelTests(unittest.TestCase):
    def test_icon_kept_whole(self):
        from views.music_views import truncate_track_label
        track = SimpleNamespace(title="x" * 100, source_name="youtube", uri="https://youtu.be/a")
        music = SimpleNamespace(bot=None)
        text = truncate_track_label(music, track, 40)
        icon = MusicService.track_source_icon(track, None)
        self.assertTrue(text.startswith(icon + " "))
        self.assertEqual(len(text), len(icon) + 1 + 40)
        self.assertTrue(text.endswith("…"))


class QueueCapAndIdleTests(unittest.TestCase):
    def test_trim_for_queue(self):
        from features.music.music_service import MAX_QUEUE_SIZE

        state = GuildMusicState()
        state.queue = list(range(MAX_QUEUE_SIZE - 3))
        kept, dropped = MusicService.trim_for_queue(state, list(range(10)))
        self.assertEqual((len(kept), dropped), (3, 7))
        kept, dropped = MusicService.trim_for_queue(state, list(range(10)), extra_slots=1)
        self.assertEqual((len(kept), dropped), (4, 6))
        state.queue = list(range(MAX_QUEUE_SIZE))
        self.assertEqual(MusicService.trim_for_queue(state, [1, 2]), ([], 2))

    def test_idle_logic(self):
        from features.music.music_service import ALONE_LEAVE_SECONDS, IDLE_LEAVE_SECONDS

        state = GuildMusicState()
        ev = MusicService.evaluate_idle
        self.assertIsNone(ev(state, True, 2, 1000))
        # 沒人：到 ALONE 秒才離開；有人回來就重算
        self.assertIsNone(ev(state, True, 0, 1000))
        self.assertIsNone(ev(state, True, 0, 1000 + ALONE_LEAVE_SECONDS - 1))
        self.assertIsNone(ev(state, True, 1, 1000 + ALONE_LEAVE_SECONDS))
        self.assertIsNone(state.alone_since)
        self.assertIsNone(ev(state, True, 0, 2000))
        self.assertEqual(ev(state, True, 0, 2000 + ALONE_LEAVE_SECONDS), "alone")
        # 有人但沒歌：到 IDLE 秒才離開
        state = GuildMusicState()
        self.assertIsNone(ev(state, False, 1, 5000))
        self.assertEqual(ev(state, False, 1, 5000 + IDLE_LEAVE_SECONDS), "idle")
        self.assertIsNone(ev(state, True, 1, 5000 + IDLE_LEAVE_SECONDS + 1))
        self.assertIsNone(state.idle_since)


class DeleteOldPanelTests(unittest.IsolatedAsyncioTestCase):
    async def test_deletes_and_clears(self):
        from unittest.mock import AsyncMock

        from commands.impl.music import Music

        state = GuildMusicState()
        state.panel_message = SimpleNamespace(delete=AsyncMock())
        old = state.panel_message
        await Music.delete_old_panel(state)
        old.delete.assert_awaited_once()
        self.assertIsNone(state.panel_message)

    async def test_delete_failure_is_ignored(self):
        import nextcord
        from unittest.mock import AsyncMock, MagicMock

        from commands.impl.music import Music

        state = GuildMusicState()
        state.panel_message = SimpleNamespace(delete=AsyncMock(side_effect=nextcord.NotFound(MagicMock(status=404), "x")))
        await Music.delete_old_panel(state)
        self.assertIsNone(state.panel_message)
        await Music.delete_old_panel(state)  # 沒有舊面板也不會出錯


class FavoriteViewTests(unittest.IsolatedAsyncioTestCase):
    async def test_page_components(self):
        from managers.favorite_song_manager import FavoriteSong
        from views.favorite_views import FavoriteView

        songs = [FavoriteSong("1", f"u{i}", f"歌{i}", "a", "youtube", 1000, i) for i in range(3)]
        view = FavoriteView(SimpleNamespace(), 1, 0, 0, songs)
        kinds = [type(c).__name__ for c in view.children]
        self.assertEqual(kinds.count("FavoritePlaySelect"), 1)
        self.assertEqual(kinds.count("FavoriteDeleteSelect"), 1)
        self.assertTrue(view.prev_page.disabled and view.next_page.disabled)

    async def test_select_numbering_matches_list(self):
        from managers.favorite_song_manager import FavoriteSong
        from views.favorite_views import FavoriteView, _song_line

        songs = [FavoriteSong("1", f"u{i}", "長" * 150, "a", "youtube", 1000, i) for i in range(3)]
        view = FavoriteView(SimpleNamespace(), 1, 2, 3, songs)
        labels = [o.label for o in next(c for c in view.children if type(c).__name__ == "FavoritePlaySelect").options]
        self.assertTrue(labels[0].startswith("21. ") and labels[2].startswith("23. "))
        self.assertTrue(all(len(x) <= 100 for x in labels))
        self.assertIn("長" * 150, _song_line(21, songs[0]))

    async def test_empty_has_no_selects(self):
        from views.favorite_views import FavoriteView

        view = FavoriteView(SimpleNamespace(), 1, 0, 0, [])
        self.assertEqual([type(c).__name__ for c in view.children].count("FavoritePlaySelect"), 0)


class LoadFailedTests(unittest.IsolatedAsyncioTestCase):
    async def test_track_end_load_failed_is_ignored(self):
        import lavalink

        svc = MusicService.__new__(MusicService)
        called = []

        async def advance(player):
            called.append(player)

        svc._advance_after_event = advance
        event = SimpleNamespace(reason=lavalink.EndReason.LOAD_FAILED, player=object())
        await svc._handle_track_end(event)
        self.assertEqual(called, [])
        event.reason = lavalink.EndReason.FINISHED
        await svc._handle_track_end(event)
        self.assertEqual(len(called), 1)


if __name__ == "__main__":
    unittest.main()
