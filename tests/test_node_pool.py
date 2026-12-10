import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.music.node_pool import NodeConfig, NodePool, parse_node_list


class ParseTest(unittest.TestCase):
    def test_keeps_v4_and_unversioned_static_entries(self):
        data = [
            {"host": "a.com", "port": 443, "password": "x", "secure": True, "version": "v4"},
            {"host": "b.com", "port": 80, "password": "x", "version": "v3"},
            {"host": "c.com", "port": 80, "password": "x", "version": "unknown"},
            {"host": "d.com", "port": 2333, "password": "x"},  # 靜態檔沒標版本
            {"host": "a.com", "port": 443, "password": "x", "version": "v4"},  # 重複
            {"host": "bad"},  # 缺欄位
            "garbage",
        ]
        names = [c.name for c in parse_node_list(data)]
        self.assertEqual(names, ["a.com:443", "d.com:2333"])

    def test_non_list_returns_empty(self):
        self.assertEqual(parse_node_list({"a": 1}), [])
        self.assertEqual(parse_node_list(None), [])


class HealthyTest(unittest.IsolatedAsyncioTestCase):
    def make_pool(self, static=None, cache=None):
        tmp = Path(tempfile.mkdtemp())
        static_path = tmp / "static.json"
        cache_path = tmp / "cache.json"
        if static is not None:
            static_path.write_text(json.dumps(static), encoding="utf-8")
        if cache is not None:
            cache_path.write_text(json.dumps(cache), encoding="utf-8")
        return NodePool(static_path, cache_path)

    async def test_sorted_by_latency_and_dead_nodes_removed(self):
        cache = [
            {"host": f"n{i}.com", "port": 80, "password": "p", "version": "v4"} for i in range(4)
        ]
        pool = self.make_pool(cache=cache)
        latencies = {"n0.com:80": 0.9, "n1.com:80": None, "n2.com:80": 0.3, "n3.com:80": 0.6}

        async def fake_probe(config, session):
            return latencies[config.name]

        with mock.patch.object(NodePool, "probe", staticmethod(fake_probe)), \
                mock.patch.object(NodePool, "_cache_age", return_value=0):
            result = await pool.healthy(2)
        self.assertEqual([c.name for c in result], ["n2.com:80", "n3.com:80"])

    async def test_exclude_and_static_merge(self):
        pool = self.make_pool(
            static=[{"host": "mine.com", "port": 2333, "password": "p"}],
            cache=[{"host": "pub.com", "port": 80, "password": "p", "version": "v4"}],
        )

        async def fake_probe(config, session):
            return 0.1

        with mock.patch.object(NodePool, "probe", staticmethod(fake_probe)), \
                mock.patch.object(NodePool, "_cache_age", return_value=0):
            result = await pool.healthy(5, exclude={"pub.com:80"})
        self.assertEqual([c.name for c in result], ["mine.com:2333"])

    async def test_list_api_failure_falls_back_to_cache(self):
        pool = self.make_pool(cache=[{"host": "old.com", "port": 80, "password": "p", "version": "v4"}])

        async def fail_fetch(self, session):
            return []

        async def fake_probe(config, session):
            return 0.1

        with mock.patch.object(NodePool, "_fetch_remote", fail_fetch), \
                mock.patch.object(NodePool, "probe", staticmethod(fake_probe)), \
                mock.patch.object(NodePool, "_cache_age", return_value=10**9):
            result = await pool.healthy(3)
        self.assertEqual([c.name for c in result], ["old.com:80"])

    def test_node_config_urls(self):
        self.assertEqual(NodeConfig("h", 443, "p", True).base_url, "https://h:443")
        self.assertEqual(NodeConfig("h", 80, "p").name, "h:80")


if __name__ == "__main__":
    unittest.main()
