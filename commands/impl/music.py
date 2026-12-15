import nextcord
from nextcord import Interaction, SlashOption
import time

from nextcord.ext import application_checks, commands, tasks

from core import constants
from features.music.music_service import (
    ALONE_LEAVE_SECONDS,
    IDLE_LEAVE_SECONDS,
    MAX_QUEUE_SIZE,
    MusicService,
    QueuedTrack,
    RepeatMode,
)
from commands.base_command import Cog_Extension
from managers.favorite_song_manager import FavoriteSongManager
from views.favorite_views import FavoritePage
from views.music_views import (
    MusicControlView,
    MusicPanelPage,
    MusicQueuePage,
    component_kwargs,
    edit_kwargs,
    message_components,
)


class Music(Cog_Extension):
    def __init__(self, bot):
        super().__init__(bot)
        self.service = MusicService(bot)
        self.service.panel_refresh_callback = self.refresh_panel
        self.favorites = FavoriteSongManager()

    def cog_unload(self):
        self.idle_watch.cancel()
        self.service.close()

    @tasks.loop(seconds=30)
    async def idle_watch(self):
        """沒人聽（頻道只剩機器人）或沒歌可播太久時自動離開，省節點資源。"""
        client = self.service.client
        if not client:
            return
        now = time.monotonic()
        for guild in list(self.bot.guilds):
            player = client.player_manager.get(guild.id)
            state = self.service.get_state(guild.id)
            channel = guild.get_channel(player.channel_id) if player and player.channel_id else None
            if not player or not channel:
                state.alone_since = state.idle_since = None
                continue

            humans = sum(1 for member in channel.members if not member.bot)
            reason = self.service.evaluate_idle(state, bool(state.current), humans, now)
            if not reason:
                continue

            state.alone_since = state.idle_since = None
            notice_channel = state.panel_message.channel if state.panel_message else None
            try:
                await self.service.stop_and_clear(guild, player)
                await self.refresh_panel(guild)
                if notice_channel:
                    text = (
                        f"ℹ️ 語音頻道已經沒人超過 {ALONE_LEAVE_SECONDS // 60} 分鐘，我先離開了。"
                        if reason == "alone"
                        else f"ℹ️ 閒置超過 {IDLE_LEAVE_SECONDS // 60} 分鐘沒有歌曲可播，我先離開了。"
                    )
                    await notice_channel.send(text)
            except Exception as exc:
                print(f"(music) auto leave failed for guild {guild.id}: {exc}")

    @commands.Cog.listener()
    async def on_ready(self):
        # 重啟後讓舊的控制面板按鈕繼續有回應（會依現況回覆，例如「機器人目前不在語音頻道」）
        if not getattr(self, "_panel_view_registered", False):
            self.bot.add_view(MusicControlView(self, None))
            self._panel_view_registered = True
            if not self.idle_watch.is_running():
                self.idle_watch.start()

    @nextcord.slash_command(name="加入語音", description="讓機器人加入你目前所在的語音頻道")
    @application_checks.guild_only()
    async def join_voice(self, interaction: Interaction):
        await interaction.response.defer(ephemeral=True)
        player = await self.service.connect_to_author_voice(interaction)
        if not player:
            return

        channel = interaction.guild.get_channel(player.channel_id) if player.channel_id else None
        channel_name = channel.name if channel else "目前語音頻道"
        await interaction.followup.send(
            **component_kwargs(message_components(f"✅ 成功加入 `{channel_name}` 語音頻道！"))
        )

    @nextcord.slash_command(name="點歌", description="透過連結播放或加入佇列")
    @application_checks.guild_only()
    async def play(
        self,
        interaction: Interaction,
        link: str = SlashOption(name="連結", description="貼上 YouTube 或是 Spotify 歌曲連結", required=True),
    ):
        await interaction.response.defer()
        await self.play_link(interaction, link)

    @nextcord.slash_command(name="最愛歌曲", description="管理並播放你的最愛歌曲")
    @application_checks.guild_only()
    async def favorite_songs(self, interaction: Interaction):
        await interaction.response.send_message(
            **component_kwargs(FavoritePage(self, interaction.user).get_components())
        )

    async def play_link(self, interaction: Interaction, link: str):
        """/點歌 與最愛清單共用：呼叫前必須已經 defer。"""
        player = await self.service.connect_to_author_voice(interaction)
        if not player:
            return

        tracks, playlist_name = await self.service.fetch_tracks(player, link, interaction)
        if not tracks:
            return

        state = self.service.get_state(interaction.guild.id)
        queued_tracks = [
            QueuedTrack(
                track=track,
                requester_id=interaction.user.id,
                requester_name=interaction.user.display_name,
            )
            for track in tracks
        ]

        if state.current and player.current:
            queued_tracks, dropped = self.service.trim_for_queue(state, queued_tracks)
            if not queued_tracks:
                await interaction.followup.send(
                    **component_kwargs(message_components(f"❌ 佇列已滿（上限 {MAX_QUEUE_SIZE} 首），請先等歌播完或移除一些。"))
                )
                return
            state.queue.extend(queued_tracks)
            message = self.build_add_tracks_message(queued_tracks, playlist_name)
            if dropped:
                message += f"\nℹ️ 佇列上限 {MAX_QUEUE_SIZE} 首，有 {dropped} 首沒有加入。"
            await interaction.followup.send(**component_kwargs(message_components(message, ephemeral=False)))
            await self.refresh_panel(interaction.guild)
            return

        if state.current and not player.current:
            state.current = None

        queued_tracks, dropped = self.service.trim_for_queue(state, queued_tracks, extra_slots=1)
        first_track = queued_tracks.pop(0)
        state.queue.extend(queued_tracks)
        await self.service.start_track(interaction.guild, player, first_track)
        await self.delete_old_panel(state)
        state.panel_message = await interaction.channel.send(
            **edit_kwargs(
                MusicPanelPage(
                    self,
                    interaction.guild,
                    content=self.build_start_tracks_message(first_track, queued_tracks, playlist_name)
                    + (f"\nℹ️ 佇列上限 {MAX_QUEUE_SIZE} 首，有 {dropped} 首沒有加入。" if dropped else ""),
                ).get_components()
            )
        )
        await interaction.followup.send(
            **component_kwargs(message_components("✅ 已建立音樂控制面板。"))
        )

    @nextcord.slash_command(name="音樂面板", description="顯示目前播放狀態與控制面板")
    @application_checks.guild_only()
    async def music_panel(self, interaction: Interaction):
        state = self.service.get_state(interaction.guild.id)
        if state.current and not await self.service.ensure_same_voice(interaction):
            return

        await self.delete_old_panel(state)
        state.panel_message = await interaction.channel.send(
            **edit_kwargs(MusicPanelPage(self, interaction.guild).get_components())
        )
        await interaction.response.send_message(**component_kwargs(message_components("✅ 已重新建立音樂控制面板。")))

    @nextcord.slash_command(name="音量", description="調整音樂音量")
    @application_checks.guild_only()
    async def volume(
        self,
        interaction: Interaction,
        value: int = SlashOption(name="音量", description="0-100", min_value=0, max_value=100, required=True),
    ):
        if not await self.service.ensure_same_voice(interaction):
            return

        await self.set_volume(interaction, value)

    @nextcord.slash_command(name="離開語音", description="停止播放並離開語音頻道")
    @application_checks.guild_only()
    async def leave_voice(self, interaction: Interaction):
        if not await self.service.ensure_same_voice(interaction):
            return

        player = self.service.get_player(interaction)
        if not player:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 我目前不在語音頻道。")))
            return

        await self.service.stop_and_clear(interaction.guild, player)
        await interaction.response.send_message(**component_kwargs(message_components("✅ 已停止播放並離開語音頻道。")))
        await self.refresh_panel(interaction.guild)

    async def toggle_pause(self, interaction: Interaction):
        player = self.service.get_player(interaction)
        if not player:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 我目前不在語音頻道。")))
            return

        await player.set_pause(not player.paused)
        action = "暫停" if player.paused else "繼續播放"
        await interaction.response.edit_message(
            **edit_kwargs(
                MusicPanelPage(
                    self,
                    interaction.guild,
                    content=f"✅ 音樂已{action}！\n操作者：{interaction.user.display_name}",
                ).get_components()
            )
        )

    async def skip(self, interaction: Interaction):
        player = self.service.get_player(interaction)
        if not player:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 我目前不在語音頻道。")))
            return

        state = self.service.get_state(interaction.guild.id)
        if state.repeat_mode == RepeatMode.SINGLE and state.current:
            current = state.current
            await interaction.response.defer()
            await self.service.start_track(interaction.guild, player, current)
            await self.refresh_panel(interaction.guild)
            await interaction.followup.send(
                **component_kwargs(
                    message_components(f"✅ 單曲循環中，已重新播放：{MusicService.track_display(current.track, self.bot)}")
                )
            )
            return

        if not state.queue:
            await interaction.response.send_message(**component_kwargs(message_components("ℹ️ 目前佇列沒有下一首，音樂會繼續播放。")))
            await self.refresh_panel(interaction.guild)
            return

        await interaction.response.defer()
        if state.current:
            state.history.append(state.current)
            state.history = state.history[-10:]

        next_track = self.service.pop_next_track(state)
        await self.service.start_track(interaction.guild, player, next_track)
        await self.refresh_panel(interaction.guild)
        await interaction.followup.send(
            **component_kwargs(message_components(f"✅ 已跳過目前歌曲\n正在播放：{MusicService.track_display(next_track.track, self.bot)}"))
        )

    async def previous(self, interaction: Interaction):
        player = self.service.get_player(interaction)
        if not player:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 我目前不在語音頻道。")))
            return

        state = self.service.get_state(interaction.guild.id)
        if not state.current:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 目前沒有正在播放的歌曲。")))
            return

        # 播超過 5 秒或沒有歷史：重頭播放目前這首
        current = state.current
        if (player.position or 0) > 5000 or not state.history:
            await interaction.response.defer()
            await self.service.start_track(interaction.guild, player, current)
            await self.refresh_panel(interaction.guild)
            return

        previous = self.service.take_previous(interaction.guild.id)
        await interaction.response.defer()
        await self.service.start_track(interaction.guild, player, previous)
        await self.refresh_panel(interaction.guild)
        await interaction.followup.send(
            **component_kwargs(message_components(f"✅ 回到上一首：{MusicService.track_display(previous.track, self.bot)}"))
        )

    async def seek_by(self, interaction: Interaction, delta_ms: int):
        player = self.service.get_player(interaction)
        track = player.current if player else None
        if not track:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 目前沒有正在播放的歌曲。")))
            return
        if getattr(track, "stream", False) or not getattr(track, "is_seekable", True):
            await interaction.response.send_message(**component_kwargs(message_components("❌ 直播或不支援跳轉的歌曲無法快轉。")))
            return

        target = MusicService.clamp_seek(player.position or 0, delta_ms, track.duration)
        await player.seek(target)
        label = "快轉" if delta_ms > 0 else "快退"
        await interaction.response.edit_message(
            **edit_kwargs(
                MusicPanelPage(
                    self,
                    interaction.guild,
                    content=f"✅ 已{label} {abs(delta_ms) // 1000} 秒，目前位置 {MusicService.format_duration(target)}\n操作者：{interaction.user.display_name}",
                ).get_components()
            )
        )

    async def step_volume(self, interaction: Interaction, delta: int):
        state = self.service.get_state(interaction.guild.id)
        await self.set_volume(interaction, max(0, min(100, state.volume + delta)), edit_panel=True)

    async def shuffle_queue(self, interaction: Interaction):
        state = self.service.get_state(interaction.guild.id)
        if len(state.queue) < 2:
            await interaction.response.send_message(**component_kwargs(message_components("ℹ️ 佇列少於 2 首，不需要打亂。")))
            return

        count = self.service.shuffle_queue(interaction.guild.id)
        await interaction.response.edit_message(
            **edit_kwargs(
                MusicPanelPage(
                    self,
                    interaction.guild,
                    content=f"✅ 已打亂佇列（{count} 首）\n操作者：{interaction.user.display_name}",
                ).get_components()
            )
        )

    async def toggle_favorite(self, interaction: Interaction):
        state = self.service.get_state(interaction.guild.id)
        if not state.current:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 目前沒有正在播放的歌曲。")))
            return

        track = state.current.track
        uri = getattr(track, "uri", None) or getattr(track, "identifier", None)
        if not uri:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 這首歌沒有可記錄的連結，無法加入最愛。")))
            return

        user_id = interaction.user.id
        title = getattr(track, "title", "未知歌曲")
        if self.favorites.remove(user_id, uri):
            message = f"💔 已從你的最愛移除：{title}"
        else:
            self.favorites.add(
                user_id,
                uri,
                title=title,
                author=getattr(track, "author", "") or "",
                source=str(getattr(track, "source_name", "") or ""),
                duration_ms=getattr(track, "duration", 0) or 0,
            )
            message = f"❤️ 已加入你的最愛：{title}"
        await interaction.response.send_message(**component_kwargs(message_components(message)))

    async def toggle_repeat(self, interaction: Interaction):
        state = self.service.get_state(interaction.guild.id)
        state.repeat_mode = self.service.next_repeat_mode(state.repeat_mode)
        await interaction.response.edit_message(
            **edit_kwargs(
                MusicPanelPage(
                    self,
                    interaction.guild,
                    content=f"✅ 成功把播放模式改為 `{state.repeat_mode.value}`\n操作者：{interaction.user.display_name}",
                ).get_components()
            )
        )

    async def show_queue(self, interaction: Interaction):
        state = self.service.get_state(interaction.guild.id)
        if not state.queue:
            await interaction.response.send_message(**component_kwargs(message_components("ℹ️ 目前佇列是空的。")))
            return

        await interaction.response.send_message(**component_kwargs(MusicQueuePage(self, interaction.guild, 0).get_components()))

    async def show_history(self, interaction: Interaction):
        state = self.service.get_state(interaction.guild.id)
        if not state.history:
            await interaction.response.send_message(**component_kwargs(message_components("ℹ️ 目前還沒有播放歷史。")))
            return

        lines = [
            f"{idx}. {MusicService.track_display(item.track, self.bot)} | {item.requester_name}"
            for idx, item in enumerate(reversed(state.history[-10:]), start=1)
        ]
        await interaction.response.send_message(**component_kwargs(message_components("\n".join(lines))))

    async def stop_and_disconnect(self, interaction: Interaction):
        player = self.service.get_player(interaction)
        if not player:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 我目前不在語音頻道。")))
            return

        await self.service.stop_and_clear(interaction.guild, player)
        await interaction.response.edit_message(
            **edit_kwargs(MusicPanelPage(self, interaction.guild, content="✅ 已停止播放並離開語音頻道。").get_components())
        )

    async def show_node_info(self, interaction: Interaction):
        player = self.service.get_player(interaction)
        node = player.node if player and player.node else None
        info = self.service.get_lavalink_node_info(node)
        uptime = MusicService.format_duration(info["uptime_ms"]) if info["uptime_ms"] else "N/A"
        session = info["session_id"] or "N/A"

        embed = nextcord.Embed(title="Lavalink 節點資訊", color=nextcord.Colour.blurple())
        embed.add_field(name="Node", value=str(info["name"]), inline=True)
        embed.add_field(name="Region", value=str(info["region"]), inline=True)
        embed.add_field(name="Available", value="Yes" if info["available"] else "No", inline=True)
        embed.add_field(name="Server URL", value=f"`{info['url']}`", inline=False)
        embed.add_field(name="Host", value=f"`{info['host']}`", inline=True)
        embed.add_field(name="Port", value=f"`{info['port']}`", inline=True)
        embed.add_field(name="Secure", value=str(info["secure"]), inline=True)
        embed.add_field(name="Session ID", value=f"`{session}`", inline=False)
        embed.add_field(name="Players", value=str(info["players"]), inline=True)
        embed.add_field(name="Playing", value=str(info["playing_players"]), inline=True)
        embed.add_field(name="Uptime", value=uptime, inline=True)
        embed.add_field(name="Penalty", value=f"{float(info['penalty']):.2f}", inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def set_volume(self, interaction: Interaction, value: int, edit_panel: bool = False):
        if value < 0 or value > 100:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 請輸入 0 到 100 的整數。")))
            return

        player = self.service.get_player(interaction)
        if not player:
            await interaction.response.send_message(**component_kwargs(message_components("❌ 我目前不在語音頻道。")))
            return

        state = self.service.get_state(interaction.guild.id)
        state.volume = value
        await player.set_volume(MusicService.effective_volume(value))

        content = f"✅ 成功修改音量！\n{interaction.user.display_name} 把音量修改到了 **{value if value != 0 else '靜音'}**"
        if edit_panel and not interaction.response.is_done():
            await interaction.response.edit_message(
                **edit_kwargs(MusicPanelPage(self, interaction.guild, content=content).get_components())
            )
        elif not interaction.response.is_done():
            await interaction.response.send_message(**component_kwargs(message_components(content)))
        else:
            await interaction.followup.send(**component_kwargs(message_components(content)))

        if not edit_panel:
            await self.refresh_panel(interaction.guild)

    @staticmethod
    async def delete_old_panel(state):
        """建立新面板前先刪掉舊的，避免頻道裡留著一堆失效／重複的面板。"""
        old = state.panel_message
        state.panel_message = None
        if not old:
            return
        try:
            await old.delete()
        except (nextcord.NotFound, nextcord.Forbidden, nextcord.HTTPException):
            pass  # 已經被刪掉或沒權限刪，不影響建立新面板

    async def refresh_panel(self, guild: nextcord.Guild):
        state = self.service.get_state(guild.id)
        if not state.panel_message:
            return

        try:
            await state.panel_message.edit(
                **edit_kwargs(MusicPanelPage(self, guild).get_components())
            )
        except nextcord.NotFound:
            state.panel_message = None
        except nextcord.HTTPException as exc:
            if getattr(exc, "status", None) == 401 or getattr(exc, "code", None) == 50027:
                state.panel_message = None
                return
            raise

    def build_add_tracks_message(self, tracks: list[QueuedTrack], playlist_name: str | None) -> str:
        if playlist_name:
            return f"✅ 成功加入歌單 `{playlist_name}`，共 {len(tracks)} 首歌。"

        return f"✅ 成功加入佇列：{MusicService.track_display(tracks[0].track, self.bot)}"

    def build_start_tracks_message(
        self,
        current: QueuedTrack,
        queued_tracks: list[QueuedTrack],
        playlist_name: str | None,
    ) -> str:
        if playlist_name:
            return (
                f"✅ 開始播放歌單 `{playlist_name}`\n"
                f"正在播放：{MusicService.track_display(current.track, self.bot)}\n"
                f"已加入佇列：{len(queued_tracks)} 首"
            )

        return f"✅ 開始播放：{MusicService.track_display(current.track, self.bot)}"



def setup(bot):
    bot.add_cog(Music(bot))
