"""Lavalink 節點池：取得候選節點 → 探測可用性 → 依延遲排序。

候選來源（依序合併、以 host:port 去重）：
1. 靜態檔 Json/lavalink_nodes.json（可放自架節點，選用）
2. 公開清單 REST API（官方提供，禁止爬網頁；結果快取到檔案，API 掛了還能用上次的）

探測不只看連得上：還會實際搜尋一次 YouTube，搜不到的節點（常見：被 YouTube 封鎖）直接剔除。
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import aiohttp

LIST_API_URL = "https://lavalink-list.ajieblogs.eu.org/All"
LIST_REFRESH_SECONDS = 6 * 3600
VERSION_TIMEOUT = 5
SEARCH_TIMEOUT = 8
PROBE_CONCURRENCY = 8
PROBE_QUERY = "ytsearch:never gonna give you up"


@dataclass
class NodeConfig:
    host: str
    port: int
    password: str
    secure: bool = False
    region: str = "asia"
    latency: float = 0.0  # 探測所得的搜尋延遲（秒），越小越好

    @property
    def name(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def base_url(self) -> str:
        return f"{'https' if self.secure else 'http'}://{self.host}:{self.port}"


def parse_node_list(data) -> list[NodeConfig]:
    """解析公開清單 API / 靜態檔。只收 v4（或靜態檔未標版本者），無效資料略過。"""
    nodes: dict[str, NodeConfig] = {}
    if not isinstance(data, list):
        return []
    for item in data:
        if not isinstance(item, dict):
            continue
        version = item.get("version")
        if version is not None and version != "v4":
            continue
        try:
            config = NodeConfig(
                host=str(item["host"]),
                port=int(item["port"]),
                password=str(item["password"]),
                secure=bool(item.get("secure", False)),
                region=str(item.get("region", "asia")),
            )
        except (KeyError, TypeError, ValueError):
            continue
        nodes.setdefault(config.name, config)
    return list(nodes.values())


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class NodePool:
    def __init__(self, static_path: Path, cache_path: Path, *, api_url: str = LIST_API_URL):
        self.static_path = static_path
        self.cache_path = cache_path
        self.api_url = api_url

    def _static_nodes(self) -> list[NodeConfig]:
        return parse_node_list(_read_json(self.static_path))

    def _cache_age(self) -> float:
        try:
            return time.time() - self.cache_path.stat().st_mtime
        except OSError:
            return float("inf")

    async def _fetch_remote(self, session: aiohttp.ClientSession) -> list[NodeConfig]:
        try:
            async with session.get(self.api_url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    raise aiohttp.ClientError(f"HTTP {resp.status}")
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            print(f"(music) node list fetch failed: {exc}")
            return []
        nodes = parse_node_list(data)
        if nodes:
            try:
                self.cache_path.write_text(json.dumps(data), encoding="utf-8")
            except OSError:
                pass
        return nodes

    async def candidates(self, session: aiohttp.ClientSession) -> list[NodeConfig]:
        remote: list[NodeConfig] = []
        if self._cache_age() > LIST_REFRESH_SECONDS:
            remote = await self._fetch_remote(session)
        if not remote:
            remote = parse_node_list(_read_json(self.cache_path))

        merged: dict[str, NodeConfig] = {}
        for config in [*self._static_nodes(), *remote]:
            merged.setdefault(config.name, config)
        return list(merged.values())

    @staticmethod
    async def probe(config: NodeConfig, session: aiohttp.ClientSession) -> float | None:
        """回傳搜尋延遲（秒）；節點不可用或搜不到 YouTube 則回 None。"""
        headers = {"Authorization": config.password}
        try:
            async with session.get(
                f"{config.base_url}/version", headers=headers,
                timeout=aiohttp.ClientTimeout(total=VERSION_TIMEOUT),
            ) as resp:
                if resp.status != 200 or not (await resp.text()).startswith("4"):
                    return None

            started = time.monotonic()
            async with session.get(
                f"{config.base_url}/v4/loadtracks", headers=headers, params={"identifier": PROBE_QUERY},
                timeout=aiohttp.ClientTimeout(total=SEARCH_TIMEOUT),
            ) as resp:
                if resp.status != 200:
                    return None
                body = await resp.json(content_type=None)
            if body.get("loadType") != "search" or not body.get("data"):
                return None
            return time.monotonic() - started
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, AttributeError):
            return None

    async def healthy(self, limit: int, *, exclude: Iterable[str] = ()) -> list[NodeConfig]:
        """探測所有候選（並行），回傳延遲最低的前 limit 個。"""
        skip = set(exclude)
        async with aiohttp.ClientSession() as session:
            candidates = [c for c in await self.candidates(session) if c.name not in skip]
            semaphore = asyncio.Semaphore(PROBE_CONCURRENCY)

            async def run(config: NodeConfig):
                async with semaphore:
                    latency = await self.probe(config, session)
                    if latency is not None:
                        config.latency = latency
                        return config
                    return None

            results = await asyncio.gather(*(run(c) for c in candidates))
        alive = sorted((c for c in results if c), key=lambda c: c.latency)
        return alive[:limit]
