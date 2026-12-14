import nextcord
from nextcord import Interaction

from features.music.music_service import MusicService
from .BASIC_VIEW import BASIC_VIEW
from .music_views import component_kwargs, edit_kwargs, message_components

FAVORITE_PAGE_SIZE = 10
MAX_FAVORITES_PER_USER = 100
MAX_ADD_FROM_PLAYLIST = 25


def _song_line(index: int, song) -> str:
    duration = MusicService.format_duration(song.duration_ms) if song.duration_ms else "--:--"
    title = song.title if len(song.title) <= 50 else song.title[:49] + "…"
    author = f" - {song.author}" if song.author else ""
    return f"{index}. [{title}]({song.uri}){author} `{duration}`"


class FavoritePage:
    def __init__(self, music, user: nextcord.abc.User, page: int = 0, content: str | None = None):
        self.music = music
        self.user = user
        self.content = content
        total = music.favorites.count(user.id)
        self.max_page = max(0, (total - 1) // FAVORITE_PAGE_SIZE)
        self.page = max(0, min(page, self.max_page))
        self.total = total
        self.songs = music.favorites.list_songs(
            user.id, limit=FAVORITE_PAGE_SIZE, offset=self.page * FAVORITE_PAGE_SIZE
        )

    def build_embed(self) -> nextcord.Embed:
        embed = nextcord.Embed(title=f"❤️ {self.user.display_name} 的最愛歌曲", color=nextcord.Colour.red())
        if not self.songs:
            embed.description = "還沒有最愛歌曲。\n按下「➕ 新增」貼上連結，或在音樂面板按 ❤️ 最愛。"
        else:
            start = self.page * FAVORITE_PAGE_SIZE
            embed.description = "\n".join(_song_line(start + i, s) for i, s in enumerate(self.songs, start=1))
        embed.set_footer(text=f"第 {self.page + 1}/{self.max_page + 1} 頁｜共 {self.total}/{MAX_FAVORITES_PER_USER} 首")
        return embed

    def get_components(self) -> BASIC_VIEW:
        return BASIC_VIEW.views(
            embed=self.build_embed(),
            view=FavoriteView(self.music, self.user.id, self.page, self.max_page, self.songs),
            ephemeral=True,
            content=self.content,
        )


def _options(songs, offset: int) -> list[nextcord.SelectOption]:
    return [
        nextcord.SelectOption(
            label=f"{offset + i}. {song.title}"[:100],
            description=(song.author or "")[:100] or None,
            value=str(i - 1),
        )
        for i, song in enumerate(songs, start=1)
    ]


class FavoriteView(nextcord.ui.View):
    def __init__(self, music, owner_id: int, page: int, max_page: int, songs: list):
        super().__init__(timeout=180)
        self.music = music
        self.owner_id = owner_id
        self.page = page
        self.max_page = max_page
        self.songs = songs

        if songs:
            offset = page * FAVORITE_PAGE_SIZE + 1
            self.add_item(FavoritePlaySelect(_options(songs, offset)))
            self.add_item(FavoriteDeleteSelect(_options(songs, offset)))

        self.prev_page.disabled = page <= 0
        self.next_page.disabled = page >= max_page

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("這是別人的最愛清單，請自己輸入 `/最愛歌曲`。", ephemeral=True)
        return False

    async def show_page(self, interaction: Interaction, page: int, content: str | None = None):
        await interaction.response.edit_message(
            **edit_kwargs(FavoritePage(self.music, interaction.user, page, content).get_components())
        )

    @nextcord.ui.button(label="◀ 上一頁", style=nextcord.ButtonStyle.secondary, row=2)
    async def prev_page(self, button: nextcord.ui.Button, interaction: Interaction):
        await self.show_page(interaction, self.page - 1)

    @nextcord.ui.button(label="下一頁 ▶", style=nextcord.ButtonStyle.secondary, row=2)
    async def next_page(self, button: nextcord.ui.Button, interaction: Interaction):
        await self.show_page(interaction, self.page + 1)

    @nextcord.ui.button(label="➕ 新增", style=nextcord.ButtonStyle.secondary, row=2)
    async def add_song(self, button: nextcord.ui.Button, interaction: Interaction):
        await interaction.response.send_modal(FavoriteAddModal(self.music, self.page))


class FavoritePlaySelect(nextcord.ui.Select):
    def __init__(self, options):
        super().__init__(placeholder="▶ 選一首來播放（或加入佇列）", options=options, row=0)

    async def callback(self, interaction: Interaction):
        view: FavoriteView = self.view
        song = view.songs[int(self.values[0])]
        if not interaction.guild:
            await interaction.response.send_message("請在伺服器內使用。", ephemeral=True)
            return
        await interaction.response.defer()
        await view.music.play_link(interaction, song.uri)


class FavoriteDeleteSelect(nextcord.ui.Select):
    def __init__(self, options):
        super().__init__(
            placeholder="🗑️ 選擇要從最愛刪除的歌（可多選）",
            options=options,
            min_values=1,
            max_values=len(options),
            row=1,
        )

    async def callback(self, interaction: Interaction):
        view: FavoriteView = self.view
        removed = sum(
            1 for value in self.values if view.music.favorites.remove(interaction.user.id, view.songs[int(value)].uri)
        )
        await view.show_page(interaction, view.page, content=f"✅ 已刪除 {removed} 首最愛歌曲。")


class FavoriteAddModal(nextcord.ui.Modal):
    def __init__(self, music, page: int):
        super().__init__("新增最愛歌曲")
        self.music = music
        self.page = page
        self.link = nextcord.ui.TextInput(
            label="歌曲連結（YouTube / Spotify）",
            placeholder="https://...",
            required=True,
            max_length=500,
        )
        self.add_item(self.link)

    async def callback(self, interaction: Interaction):
        await interaction.response.defer()
        favorites = self.music.favorites
        remaining = MAX_FAVORITES_PER_USER - favorites.count(interaction.user.id)

        message = None
        try:
            tracks, playlist_name = await self.music.service.lookup_tracks(self.link.value.strip())
        except Exception as exc:
            tracks, playlist_name = [], None
            message = f"❌ 查詢歌曲失敗：{exc}"

        if message is None and not tracks:
            message = "❌ 找不到可加入的歌曲。"
        elif message is None and remaining <= 0:
            message = f"❌ 最愛已達上限 {MAX_FAVORITES_PER_USER} 首，請先刪除一些。"
        elif message is None:
            added = 0
            for track in tracks[:min(remaining, MAX_ADD_FROM_PLAYLIST)]:
                uri = getattr(track, "uri", None) or getattr(track, "identifier", None)
                if uri and favorites.add(
                    interaction.user.id,
                    uri,
                    title=getattr(track, "title", "") or "",
                    author=getattr(track, "author", "") or "",
                    source=str(getattr(track, "source_name", "") or ""),
                    duration_ms=getattr(track, "duration", 0) or 0,
                ):
                    added += 1
            if added:
                note = f"（歌單只取前 {MAX_ADD_FROM_PLAYLIST} 首）" if playlist_name and len(tracks) > MAX_ADD_FROM_PLAYLIST else ""
                message = f"✅ 已加入 {added} 首到最愛。{note}"
            else:
                message = "這些歌已經在你的最愛裡了。"

        await interaction.edit_original_message(
            **edit_kwargs(FavoritePage(self.music, interaction.user, self.page, message).get_components())
        )
