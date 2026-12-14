import time
from dataclasses import dataclass

from .sqlite_utils import SingletonSQLiteManager


@dataclass(frozen=True)
class FavoriteSong:
    user_id: str
    uri: str
    title: str
    author: str
    source: str
    duration_ms: int
    created_at: int


class FavoriteSongManager(SingletonSQLiteManager):
    """用戶最愛的歌曲。每位用戶、每個 uri 只會有一筆。"""
    DB_NAME = "favorites.db"

    def __init__(self, debug=False):
        if not self._init_sqlite_manager(debug):
            return
        self._init_schema()

    def _init_schema(self):
        with self._lock:
            self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS favorite_songs (
                user_id TEXT NOT NULL,
                uri TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT '',
                duration_ms INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL,
                PRIMARY KEY (user_id, uri)
            )
            """)
            self.cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_favorite_user_time ON favorite_songs (user_id, created_at DESC)"
            )
            self.conn.commit()

    def add(self, user_id, uri: str, title: str = "", author: str = "", source: str = "", duration_ms: int = 0) -> bool:
        """加入最愛。已存在則回傳 False。"""
        with self._lock:
            self.cursor.execute(
                """
                INSERT OR IGNORE INTO favorite_songs
                    (user_id, uri, title, author, source, duration_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (str(user_id), uri, title, author, source, int(duration_ms or 0), int(time.time())),
            )
            self.conn.commit()
            return self.cursor.rowcount > 0

    def remove(self, user_id, uri: str) -> bool:
        with self._lock:
            self.cursor.execute(
                "DELETE FROM favorite_songs WHERE user_id = ? AND uri = ?", (str(user_id), uri)
            )
            self.conn.commit()
            return self.cursor.rowcount > 0

    def is_favorite(self, user_id, uri: str) -> bool:
        with self._lock:
            self.cursor.execute(
                "SELECT 1 FROM favorite_songs WHERE user_id = ? AND uri = ?", (str(user_id), uri)
            )
            return self.cursor.fetchone() is not None

    def count(self, user_id) -> int:
        with self._lock:
            self.cursor.execute("SELECT COUNT(*) FROM favorite_songs WHERE user_id = ?", (str(user_id),))
            return int(self.cursor.fetchone()[0])

    def list_songs(self, user_id, limit: int = 20, offset: int = 0) -> list[FavoriteSong]:
        with self._lock:
            self.cursor.execute(
                """
                SELECT user_id, uri, title, author, source, duration_ms, created_at
                FROM favorite_songs WHERE user_id = ?
                ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?
                """,
                (str(user_id), limit, offset),
            )
            return [FavoriteSong(*row) for row in self.cursor.fetchall()]
