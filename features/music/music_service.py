import asyncio
import contextlib
import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Awaitable, Callable, Optional

import aiohttp
import lavalink
import nextcord
from nextcord import Interaction

from core import constants
from .node_pool import NodeConfig, NodePool


class RepeatMode(Enum):
    NORMAL = "一般播放"
    SINGLE = "單曲循環"
    RANDOM = "隨機播放"


@dataclass
class QueuedTrack:
    track: lavalink.AudioTrack
    requester_id: int
    requester_name: str
    failed_nodes: set[str] = field(default_factory=set)


@dataclass
class GuildMusicState:
    queue: list[QueuedTrack] = field(default_factory=list)
    current: Optional[QueuedTrack] = None
    history: list[QueuedTrack] = field(default_factory=list)
    repeat_mode: RepeatMode = RepeatMode.NORMAL
    volume: int = 50
    panel_message: Optional[nextcord.Message] = None
    alone_since: Optional[float] = None   # 頻道裡只剩機器人的起算時間
    idle_since: Optional[float] = None    # 沒有歌可播的起算時間


PanelRefreshCallback = Callable[[nextcord.Guild], Awaitable[None]]
LAVALINK_VOLUME_DIVISOR = 2
MAX_QUEUE_SIZE = 500            # 單一伺服器佇列上限
ALONE_LEAVE_SECONDS = 180       # 語音頻道沒人後多久自動離開
IDLE_LEAVE_SECONDS = 300        # 沒有歌可播後多久自動離開
MAX_ACTIVE_NODES = 3            # 同時維持幾個健康節點（多一個就多一份備援）
NODE_MAINTAIN_INTERVAL = 300    # 背景檢查/補節點的間隔（秒）


class LavalinkVoiceClient(nextcord.VoiceProtocol):
    def __init__(self, client: nextcord.Client, channel: nextcord.abc.Connectable):
        super().__init__(client, channel)
        self._voice_state_received = asyncio.Event()
        self._voice_server_received = asyncio.Event()

    @property
    def lavalink_client(self) -> lavalink.Client:
        client = getattr(self.client, "lavalink", None)
        if not isinstance(client, lavalink.Client):
            raise RuntimeError("Lavalink client has not been initialized.")
        return client

    async def on_voice_state_update(self, data: dict) -> None:
        await self.lavalink_client.voice_update_handler({"t": "VOICE_STATE_UPDATE", "d": data})
        self._voice_state_received.set()

    async def on_voice_server_update(self, data: dict) -> None:
        await self.lavalink_client.voice_update_handler({"t": "VOICE_SERVER_UPDATE", "d": data})
        self._voice_server_received.set()

    async def connect(self, *, timeout: float, reconnect: bool) -> None:
        await self.channel.guild.change_voice_state(channel=self.channel, self_deaf=True)
        await asyncio.wait_for(
            asyncio.gather(self._voice_state_received.wait(), self._voice_server_received.wait()),
            timeout=timeout,
        )

    async def disconnect(self, *, force: bool) -> None:
        with contextlib.suppress(nextcord.HTTPException):
            await self.channel.guild.change_voice_state(channel=None)
        self.cleanup()


class ManualQueuePlayer(lavalink.DefaultPlayer):
    async def handle_event(self, event):
        return None


class MusicService:
    SOURCE_EMOJIS = {
        "spotify": ("spotify", 1524523714476114061, "[Spotify]"),
        "youtube": ("youtube", 1524523785355788479, "[YouTube]"),
        "default": "[Music]",
    }

    def __init__(self, bot):
        self.bot = bot
        self.client: lavalink.Client | None = None
        self.node_ready = asyncio.Event()
        self.node_error: str | None = None
        self.states: dict[int, GuildMusicState] = {}
        self.panel_refresh_callback: PanelRefreshCallback | None = None
        self._event_hooks_registered = False
        self.pool = NodePool(constants.LAVALINK_NODES_FILE, constants.LAVALINK_NODES_CACHE_FILE)
        self._node_configs: dict[str, NodeConfig] = {}
        self._refresh_lock = asyncio.Lock()
        self._node_disconnect_counts: dict[str, int] = {}
        self._maintain_task = self.bot.loop.create_task(self._maintain_loop())

    def close(self):
        self._maintain_task.cancel()

    # ---------- 節點池維護 ----------

    async def _maintain_loop(self):
        """啟動時立刻建立節點，之後定期補足健康節點、清掉死節點。"""
        await self.bot.wait_until_ready()
        while True:
            try:
                await self._refresh_nodes()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"(music) node maintenance failed: {exc}")
            await asyncio.sleep(NODE_MAINTAIN_INTERVAL)

    def _ready_nodes(self) -> list[lavalink.Node]:
        return [node for node in self._configured_nodes() if node.available and node.session_id]

    async def _refresh_nodes(self, *, force: bool = False):
        """探測候選節點，讓 client 上維持 MAX_ACTIVE_NODES 個可用節點。"""
        async with self._refresh_lock:
            client = self._get_or_create_client()
            ready = self._ready_nodes()
            if len(ready) >= MAX_ACTIVE_NODES and not force:
                return

            have = {node.name for node in ready}
            fresh = await self.pool.healthy(MAX_ACTIVE_NODES - len(have), exclude=have)

            # 移除已死、沒人在用的節點，避免 client 不斷嘗試重連死節點
            for node in list(client.node_manager.nodes):
                if node.name in self._node_configs and not node.available and not getattr(node, "players", None):
                    await self._drop_lavalink_node(node)
                    self._node_configs.pop(node.name, None)

            for config in fresh:
                if config.name in {n.name for n in client.node_manager.nodes}:
                    continue
                self._node_configs[config.name] = config
                client.add_node(
                    host=config.host, port=config.port, password=config.password,
                    region=config.region, name=config.name, ssl=config.secure, connect=True,
                )

            if not self._ready_nodes() and fresh:
                with contextlib.suppress(RuntimeError):
                    await self._wait_for_any_node_ready(timeout=10)

            if self._ready_nodes():
                self.node_ready.set()
                self.node_error = None
                print(f"(music) Lavalink nodes ready: {[n.name for n in self._ready_nodes()]}")
            else:
                self.node_ready.clear()
                self.node_error = "目前沒有可用的音樂節點"
                print("(music) no healthy Lavalink node found")

    async def _wait_for_any_node_ready(self, timeout: float = 10) -> lavalink.Node:
        deadline = self.bot.loop.time() + timeout
        while self.bot.loop.time() < deadline:
            node = self._select_ready_node()
            if node:
                return node
            await asyncio.sleep(0.25)
        raise RuntimeError(f"No Lavalink node became ready within {timeout:g}s.")

    async def _drop_lavalink_node(self, node: lavalink.Node):
        with contextlib.suppress(Exception):
            await node.destroy()
        if self.client and node in self.client.node_manager.nodes:
            with contextlib.suppress(Exception):
                self.client.node_manager.remove(node)

    def _configured_nodes(self) -> list[lavalink.Node]:
        if not self.client:
            return []
        return [node for node in self.client.node_manager.nodes if node.name in self._node_configs]

    def _get_lavalink_node(self) -> lavalink.Node | None:
        return self._select_ready_node() or next(iter(self._configured_nodes()), None)

    def get_lavalink_node_info(self, node: lavalink.Node | None = None) -> dict:
        node = node or self._select_ready_node() or self._get_lavalink_node()
        if not node:
            return {
                "name": "N/A",
                "url": "N/A",
                "host": "N/A",
                "port": "N/A",
                "secure": "N/A",
                "region": "N/A",
                "available": False,
                "session_id": None,
                "players": 0,
                "playing_players": 0,
                "uptime_ms": 0,
                "penalty": 0,
            }

        config = self._node_configs.get(node.name)
        stats = node.stats

        return {
            "name": node.name,
            "url": config.base_url if config else "unknown",
            "host": config.host if config else "unknown",
            "port": config.port if config else "unknown",
            "secure": config.secure if config else False,
            "region": node.region,
            "available": bool(node.available),
            "session_id": node.session_id,
            "players": getattr(stats, "players", 0),
            "playing_players": getattr(stats, "playing_players", 0),
            "uptime_ms": getattr(stats, "uptime", 0),
            "penalty": getattr(getattr(stats, "penalty", None), "total", 0),
        }

    def _select_ready_node(self, *, exclude_names: set[str] | None = None) -> lavalink.Node | None:
        """在可用節點中挑負載（penalty）最低者。"""
        exclude_names = exclude_names or set()
        candidates = [node for node in self._ready_nodes() if node.name not in exclude_names]
        if not candidates:
            return None
        return min(candidates, key=lambda node: getattr(getattr(node.stats, "penalty", None), "total", 0))

    def _select_next_ready_node(
        self,
        current: lavalink.Node | None = None,
        *,
        exclude_names: set[str] | None = None,
    ) -> lavalink.Node | None:
        """優先換到「不是目前這個」的可用節點，沒有就退而求其次。"""
        exclude_names = set(exclude_names or set())
        if current:
            node = self._select_ready_node(exclude_names=exclude_names | {current.name})
            if node:
                return node
        return self._select_ready_node(exclude_names=exclude_names)

    def _is_node_ready(self) -> bool:
        return self._select_ready_node() is not None

    def _mark_node_unavailable(self, error: Exception | str):
        if not self._is_node_ready():
            self.node_ready.clear()
        self.node_error = str(error)

    def _get_or_create_client(self) -> lavalink.Client:
        if self.client:
            return self.client

        user_id = self._bot_user_id()
        client = getattr(self.bot, "lavalink", None)
        if not isinstance(client, lavalink.Client):
            client = lavalink.Client(user_id=user_id, player=ManualQueuePlayer)
            self.bot.lavalink = client

        self.client = client
        self._register_event_hooks(client)
        return client

    def _bot_user_id(self) -> int:
        user = self.bot.user
        if user:
            return user.id

        app_id = getattr(self.bot, "application_id", None)
        if app_id:
            return int(app_id)

        raise RuntimeError("Bot user is not ready yet; reload the music cog after the bot is ready.")

    def _register_event_hooks(self, client: lavalink.Client):
        if self._event_hooks_registered:
            return

        old_hooks = getattr(self.bot, "_music_lavalink_event_hooks", None)
        if old_hooks:
            for event, hook in old_hooks:
                client.remove_event_hooks(events=[event], hooks=[hook])

        hooks = [
            (lavalink.TrackEndEvent, self._handle_track_end),
            (lavalink.TrackExceptionEvent, self._handle_track_exception),
            (lavalink.TrackStuckEvent, self._handle_track_stuck),
            (lavalink.NodeDisconnectedEvent, self._handle_node_disconnected),
            (lavalink.NodeReadyEvent, self._handle_node_ready),
        ]
        client.add_event_hook(self._handle_track_end, event=lavalink.TrackEndEvent)
        client.add_event_hook(self._handle_track_exception, event=lavalink.TrackExceptionEvent)
        client.add_event_hook(self._handle_track_stuck, event=lavalink.TrackStuckEvent)
        client.add_event_hook(self._handle_node_disconnected, event=lavalink.NodeDisconnectedEvent)
        client.add_event_hook(self._handle_node_ready, event=lavalink.NodeReadyEvent)
        self.bot._music_lavalink_event_hooks = hooks
        self._event_hooks_registered = True

    async def connect_to_author_voice(self, interaction: Interaction) -> lavalink.DefaultPlayer | None:
        if not await self.ensure_node_ready(interaction):
            return None

        voice = getattr(interaction.user, "voice", None)
        if not voice or not voice.channel:
            await interaction.followup.send("❌ 請先加入一個語音頻道。", ephemeral=True)
            return None

        player = self.client.player_manager.create(interaction.guild.id, cls=ManualQueuePlayer)
        voice_client = interaction.guild.voice_client
        bot_voice = getattr(interaction.guild.me, "voice", None)

        if bot_voice and bot_voice.channel and not voice_client:
            await interaction.guild.change_voice_state(channel=None)
            await asyncio.sleep(0.5)

        if voice_client and not isinstance(voice_client, LavalinkVoiceClient):
            await interaction.followup.send("❌ 目前語音連線不是 Lavalink 播放器，請先讓機器人離開後再試。", ephemeral=True)
            return None

        if voice_client and voice_client.channel.id != voice.channel.id:
            await voice_client.disconnect(force=True)
            voice_client = None

        if not voice_client:
            try:
                await voice.channel.connect(cls=LavalinkVoiceClient)
            except (asyncio.TimeoutError, nextcord.ClientException, nextcord.HTTPException) as exc:
                await interaction.followup.send(f"❌ 加入語音頻道失敗：`{exc}`", ephemeral=True)
                return None

        return player

    async def ensure_node_ready(self, interaction: Interaction) -> bool:
        if self.node_ready.is_set() and self._is_node_ready():
            return True

        try:
            await asyncio.wait_for(self._refresh_nodes(force=True), timeout=30)
        except (asyncio.TimeoutError, RuntimeError) as exc:
            self.node_error = str(exc) or "節點檢查逾時"

        if self._is_node_ready():
            return True

        print(f"(music) no node for request: {self.node_error}")
        await interaction.followup.send(
            "❌ 目前找不到可用的音樂節點（公開節點偶爾會集體下線），請過幾分鐘再試。", ephemeral=True
        )
        return False

    async def ensure_same_voice(self, interaction: Interaction) -> bool:
        player = self.get_player(interaction)
        if not player or not player.channel_id:
            await self.send_interaction_error(interaction, "❌ 機器人目前不在語音頻道。")
            return False

        user_voice = getattr(interaction.user, "voice", None)
        if not user_voice or not user_voice.channel:
            await self.send_interaction_error(interaction, "❌ 請先加入機器人所在的語音頻道。")
            return False

        if user_voice.channel.id != player.channel_id:
            channel = interaction.guild.get_channel(player.channel_id)
            channel_name = channel.name if channel else str(player.channel_id)
            await self.send_interaction_error(interaction, f"❌ 請到 `{channel_name}` 語音頻道後再操作。")
            return False

        return True

    async def send_interaction_error(self, interaction: Interaction, message: str):
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    def get_player(self, interaction: Interaction) -> lavalink.DefaultPlayer | None:
        if not interaction.guild or not self.client:
            return None
        return self.client.player_manager.get(interaction.guild.id)

    def get_state(self, guild_id: int) -> GuildMusicState:
        if guild_id not in self.states:
            self.states[guild_id] = GuildMusicState()
        return self.states[guild_id]

    async def fetch_tracks(
        self,
        player: lavalink.DefaultPlayer,
        link: str,
        interaction: Interaction,
    ) -> tuple[list[lavalink.AudioTrack], str | None]:
        try:
            result = await self._get_tracks_with_retry(player, link)
        except Exception as exc:
            await interaction.followup.send(f"❌ 查詢歌曲失敗：`{exc}`", ephemeral=True)
            return [], None

        if result.load_type == lavalink.LoadType.ERROR:
            error = result.error.message if result.error else "未知錯誤"
            await interaction.followup.send(f"❌ Lavalink 載入歌曲失敗：`{error}`", ephemeral=True)
            return [], None

        if result.load_type == lavalink.LoadType.EMPTY or not result.tracks:
            await interaction.followup.send("❌ 找不到可播放的歌曲。", ephemeral=True)
            return [], None

        if result.load_type == lavalink.LoadType.PLAYLIST:
            playlist_name = result.playlist_info.name or "playlist"
            return list(result.tracks), playlist_name

        return [result.tracks[0]], None

    async def lookup_tracks(self, link: str) -> tuple[list[lavalink.AudioTrack], str | None]:
        """不需要語音連線的查詢（供最愛清單新增用）。失敗會丟 RuntimeError。"""
        if not self.client:
            raise RuntimeError("音樂系統尚未就緒")

        last_error: Exception | None = None
        tried: set[str] = set()
        for _ in range(max(1, MAX_ACTIVE_NODES)):
            node = self._select_ready_node(exclude_names=tried)
            if not node:
                break
            tried.add(node.name)
            try:
                result = await self.client.get_tracks(link, node=node)
            except (aiohttp.ClientError, lavalink.LavalinkError, OSError, asyncio.TimeoutError) as exc:
                last_error = exc
                self._mark_node_unavailable(exc)
                continue
            if result.load_type == lavalink.LoadType.ERROR:
                raise RuntimeError(result.error.message if result.error else "Lavalink 載入失敗")
            if result.load_type == lavalink.LoadType.EMPTY or not result.tracks:
                return [], None
            if result.load_type == lavalink.LoadType.PLAYLIST:
                return list(result.tracks), result.playlist_info.name or "playlist"
            return [result.tracks[0]], None

        raise RuntimeError(f"沒有可用的 Lavalink 節點{f'：{last_error}' if last_error else ''}")

    async def start_track(
        self,
        guild: nextcord.Guild,
        player: lavalink.DefaultPlayer,
        queued: QueuedTrack,
        *,
        reset_failures: bool = True,
    ):
        if queued is None:
            raise ValueError("start_track 需要一首歌")
        state = self.get_state(guild.id)
        state.current = queued
        if reset_failures:
            queued.failed_nodes.clear()
        queued.track.requester = queued.requester_id
        await self._play_with_retry(player, queued.track, volume=self.effective_volume(state.volume))

    async def _get_tracks_with_retry(self, player: lavalink.DefaultPlayer, link: str) -> lavalink.LoadResult:
        last_error: Exception | None = None
        tried_nodes: set[str] = set()

        for _ in range(max(1, MAX_ACTIVE_NODES)):
            node = player.node or self._select_ready_node(exclude_names=tried_nodes)
            if not node:
                break

            tried_nodes.add(node.name)
            try:
                result = await self.client.get_tracks(link, node=node)
                if result.load_type != lavalink.LoadType.ERROR:
                    return result
                message = result.error.message if result.error else "Lavalink load error"
                last_error = lavalink.LavalinkError(message)
            except (aiohttp.ClientError, lavalink.LavalinkError, OSError, asyncio.TimeoutError) as exc:
                last_error = exc

            self._mark_node_unavailable(last_error)
            await self._recover_node(player, exclude_names=tried_nodes)

        if last_error:
            raise last_error
        raise RuntimeError("No available Lavalink node.")

    async def _play_with_retry(self, player: lavalink.DefaultPlayer, track: lavalink.AudioTrack, *, volume: int):
        try:
            await player.play(track, volume=volume)
        except (aiohttp.ClientError, lavalink.LavalinkError, OSError, asyncio.TimeoutError) as exc:
            self._mark_node_unavailable(exc)
            await self._recover_node(player)
            await player.play(track, volume=volume)

    async def _recover_node(self, player: lavalink.DefaultPlayer, *, exclude_names: set[str] | None = None):
        node = self._select_next_ready_node(player.node, exclude_names=exclude_names)
        if not node:
            await self._refresh_nodes(force=True)
            node = self._select_next_ready_node(player.node, exclude_names=exclude_names)
        if not node:
            raise RuntimeError("沒有可用的 Lavalink 節點。")

        if player.node != node:
            await player.change_node(node)
        self.node_ready.set()
        self.node_error = None

    async def play_next(self, guild: nextcord.Guild, player: lavalink.DefaultPlayer):
        state = self.get_state(guild.id)
        if state.current:
            state.history.append(state.current)
            state.history = state.history[-10:]

        if state.repeat_mode == RepeatMode.SINGLE and state.current:
            await self.start_track(guild, player, state.current)
            return

        if not state.queue:
            state.current = None
            player.current = None
            return

        await self.start_track(guild, player, self.pop_next_track(state))

    async def stop_and_clear(self, guild: nextcord.Guild, player: lavalink.DefaultPlayer):
        state = self.get_state(guild.id)
        state.queue.clear()
        state.current = None
        await self.disconnect_player(guild, player)

    async def disconnect_player(self, guild: nextcord.Guild, player: lavalink.DefaultPlayer):
        voice_client = guild.voice_client
        if voice_client:
            await voice_client.disconnect(force=True)
        else:
            await guild.change_voice_state(channel=None)
        if self.client:
            await self.client.player_manager.destroy(player.guild_id)

    @staticmethod
    def trim_for_queue(state: GuildMusicState, tracks: list, extra_slots: int = 0) -> tuple[list, int]:
        """依佇列上限裁切要加入的歌；extra_slots 是「不佔佇列、直接播放」的那一首。回傳 (保留的歌, 被丟掉的數量)。"""
        room = max(0, MAX_QUEUE_SIZE - len(state.queue)) + extra_slots
        return tracks[:room], max(0, len(tracks) - room)

    @staticmethod
    def evaluate_idle(state: GuildMusicState, has_current: bool, humans: int, now: float) -> str | None:
        """更新閒置計時並回傳該離開的原因（'alone' / 'idle'），不用離開則回傳 None。"""
        state.alone_since = (state.alone_since or now) if humans == 0 else None
        state.idle_since = (state.idle_since or now) if not has_current else None
        if state.alone_since is not None and now - state.alone_since >= ALONE_LEAVE_SECONDS:
            return "alone"
        if state.idle_since is not None and now - state.idle_since >= IDLE_LEAVE_SECONDS:
            return "idle"
        return None

    def remove_queue_indexes(self, guild_id: int, indexes: list[int]) -> list[QueuedTrack]:
        state = self.get_state(guild_id)
        removed = []
        for index in sorted(set(indexes), reverse=True):
            if 0 <= index < len(state.queue):
                removed.append(state.queue.pop(index))
        return list(reversed(removed))

    def clear_queue(self, guild_id: int) -> int:
        state = self.get_state(guild_id)
        count = len(state.queue)
        state.queue.clear()
        return count

    def shuffle_queue(self, guild_id: int) -> int:
        state = self.get_state(guild_id)
        random.shuffle(state.queue)
        return len(state.queue)

    def take_previous(self, guild_id: int) -> QueuedTrack | None:
        """取出上一首並把目前這首放回佇列最前面；沒有歷史則回傳 None。"""
        state = self.get_state(guild_id)
        if not state.history:
            return None
        previous = state.history.pop()
        if state.current:
            state.queue.insert(0, state.current)
        return previous

    @staticmethod
    def clamp_seek(position_ms: int, delta_ms: int, duration_ms: int) -> int:
        return max(0, min(position_ms + delta_ms, max(0, duration_ms - 1000)))

    def jump_to_queue_index(self, guild_id: int, index: int) -> QueuedTrack | None:
        state = self.get_state(guild_id)
        if 0 <= index < len(state.queue):
            return state.queue.pop(index)
        return None

    @staticmethod
    def pop_next_track(state: GuildMusicState) -> QueuedTrack:
        if state.repeat_mode == RepeatMode.RANDOM and len(state.queue) > 1:
            return state.queue.pop(random.randrange(len(state.queue)))
        return state.queue.pop(0)

    @staticmethod
    def effective_volume(user_volume: int) -> int:
        if user_volume <= 0:
            return 0
        return max(1, user_volume // LAVALINK_VOLUME_DIVISOR)

    @staticmethod
    def next_repeat_mode(mode: RepeatMode) -> RepeatMode:
        modes = [RepeatMode.NORMAL, RepeatMode.SINGLE, RepeatMode.RANDOM]
        return modes[(modes.index(mode) + 1) % len(modes)]

    async def _handle_track_end(self, event: lavalink.TrackEndEvent):
        print(f"(music) track ended: reason={event.reason.value}")
        if event.reason in (lavalink.EndReason.REPLACED, lavalink.EndReason.CLEANUP, lavalink.EndReason.STOPPED):
            return
        # 載入失敗時 Lavalink 會先送 TrackException 再送 TrackEnd(loadFailed)：
        # 換節點重試／跳下一首都交給 exception 處理，這裡不能再跳一次，否則會跟重試搶著改 current。
        if event.reason == lavalink.EndReason.LOAD_FAILED:
            return

        await self._advance_after_event(event.player)

    async def _handle_track_exception(self, event: lavalink.TrackExceptionEvent):
        if await self._retry_current_on_next_node(event.player):
            return
        await self._advance_after_event(event.player)

    async def _handle_track_stuck(self, event: lavalink.TrackStuckEvent):
        if await self._retry_current_on_next_node(event.player):
            return
        await self._advance_after_event(event.player)

    async def _retry_current_on_next_node(self, player: lavalink.DefaultPlayer) -> bool:
        guild = self.bot.get_guild(player.guild_id)
        if not guild:
            return False

        state = self.get_state(guild.id)
        current = state.current
        if not current:
            return False

        if player.node:
            current.failed_nodes.add(player.node.name)

        if len(current.failed_nodes) >= max(len(self._configured_nodes()), 1):
            print("(music) all Lavalink nodes failed for current track; advancing queue.")
            return False

        try:
            await self._recover_node(player, exclude_names=current.failed_nodes)
            # 切換節點期間如果已經換歌／停止，就不要再重播舊的那首
            if state.current is not current:
                return True
            await self.start_track(guild, player, current, reset_failures=False)
            print(f"(music) retried current track on Lavalink node: {player.node.name}")
            return True
        except (aiohttp.ClientError, lavalink.LavalinkError, OSError, asyncio.TimeoutError, RuntimeError) as exc:
            self._mark_node_unavailable(exc)
            print(f"(music) failed to retry current track on next Lavalink node: {exc}")
            return False

    async def _handle_node_disconnected(self, event: lavalink.NodeDisconnectedEvent):
        if event.node.name not in self._node_configs:
            return
        if not self._select_ready_node(exclude_names={event.node.name}):
            self.node_ready.clear()

        reason = event.reason or "websocket disconnected"
        self.node_error = f"{event.node.name}: {reason}"
        count = self._node_disconnect_counts.get(event.node.name, 0) + 1
        self._node_disconnect_counts[event.node.name] = count
        if count == 3 or count % 5 == 0:
            print(f"(music) Lavalink node unstable: {self.node_error} ({count} disconnects)")

    async def _handle_node_ready(self, event: lavalink.NodeReadyEvent):
        if event.node.name not in self._node_configs:
            return
        self.node_ready.set()
        self.node_error = None
        count = self._node_disconnect_counts.get(event.node.name, 0)
        if count >= 3:
            print(f"(music) Lavalink node recovered: {event.node.name} resumed={event.resumed}")

    async def _advance_after_event(self, player: lavalink.DefaultPlayer):
        guild = self.bot.get_guild(player.guild_id)
        if not guild:
            return

        try:
            await self.play_next(guild, player)
        except (aiohttp.ClientError, lavalink.LavalinkError, OSError) as exc:
            self._mark_node_unavailable(exc)
            print(f"(music) failed to advance queue: {exc}")
            return

        if self.panel_refresh_callback:
            await self.panel_refresh_callback(guild)

    @staticmethod
    def track_link(track: lavalink.AudioTrack) -> str:
        title = getattr(track, "title", "未知歌曲")
        uri = getattr(track, "uri", None)
        return f"[{title}]({uri})" if uri else title

    @classmethod
    def track_display(cls, track: lavalink.AudioTrack, bot=None) -> str:
        return f"{cls.track_source_icon(track, bot)} {cls.track_link(track)}"

    @classmethod
    def track_label(cls, track: lavalink.AudioTrack, bot=None) -> str:
        title = getattr(track, "title", "未知歌曲")
        return f"{cls.track_source_icon(track, bot)} {title}"

    @classmethod
    def track_source_icon(cls, track: lavalink.AudioTrack, bot=None) -> str:
        source_name = str(getattr(track, "source_name", "") or getattr(track, "source", "")).lower()
        uri = str(getattr(track, "uri", "") or "").lower()

        if "spotify" in source_name or "open.spotify.com" in uri:
            return cls.resolve_source_emoji("spotify", bot)
        if "youtube" in source_name or "youtu" in uri:
            return cls.resolve_source_emoji("youtube", bot)
        return cls.SOURCE_EMOJIS["default"]

    @classmethod
    def resolve_source_emoji(cls, source: str, bot=None) -> str:
        setting = cls.SOURCE_EMOJIS.get(source)
        if isinstance(setting, tuple):
            _, emoji_id, fallback = setting
            emoji = bot.get_emoji(emoji_id) if bot else None
            return str(emoji) if emoji else fallback
        return setting or cls.SOURCE_EMOJIS["default"]

    @staticmethod
    def format_duration(milliseconds: int) -> str:
        seconds = int(milliseconds / 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"
