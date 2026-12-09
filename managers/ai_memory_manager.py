import time

from core import constants
from .sqlite_utils import SingletonSQLiteManager


class AiMemoryManager(SingletonSQLiteManager):
    """
    個人化記憶。
    - ai_memory：每人一份筆記與開關（長期保存的只有這個）
    - ai_memory_pending：還沒整理的對話原文（暫存區，整理後刪除、過期也刪除）
    """
    DB_NAME = "ai_memory.db"

    def __init__(self, debug=False):
        if not self._init_sqlite_manager(debug):
            return
        self._init_schema()

    def _init_schema(self):
        with self._lock:
            self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_memory (
                user_id TEXT PRIMARY KEY,
                notes TEXT NOT NULL DEFAULT '',
                enabled INTEGER,
                updated_at INTEGER NOT NULL
            )
            """)
            self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_memory_pending (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                user_text TEXT NOT NULL,
                bot_text TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """)
            self.cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_pending_user ON ai_memory_pending (user_id)"
            )
            self.conn.commit()

    # ---- 筆記與開關 ----
    def get_notes(self, user_id: str) -> str:
        with self._lock:
            self.cursor.execute("SELECT notes FROM ai_memory WHERE user_id = ?", (user_id,))
            row = self.cursor.fetchone()
            return row[0] if row else ""

    def set_notes(self, user_id: str, notes: str) -> None:
        with self._lock:
            self.cursor.execute(
                """
                INSERT INTO ai_memory (user_id, notes, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET notes = excluded.notes, updated_at = excluded.updated_at
                """,
                (user_id, notes, int(time.time())),
            )
            self.conn.commit()

    def is_enabled(self, user_id: str) -> bool:
        """沒設定過就用預設值。"""
        with self._lock:
            self.cursor.execute("SELECT enabled FROM ai_memory WHERE user_id = ?", (user_id,))
            row = self.cursor.fetchone()
            if row is None or row[0] is None:
                return constants.AI_MEMORY_DEFAULT_ENABLED
            return bool(row[0])

    def set_enabled(self, user_id: str, enabled: bool) -> None:
        with self._lock:
            self.cursor.execute(
                """
                INSERT INTO ai_memory (user_id, notes, enabled, updated_at) VALUES (?, '', ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET enabled = excluded.enabled
                """,
                (user_id, int(enabled), int(time.time())),
            )
            self.conn.commit()

    # ---- 暫存區 ----
    def add_pending(self, user_id: str, user_text: str, bot_text: str) -> None:
        with self._lock:
            self.cursor.execute(
                "INSERT INTO ai_memory_pending (user_id, user_text, bot_text, created_at) VALUES (?, ?, ?, ?)",
                (user_id, user_text, bot_text, int(time.time())),
            )
            self.conn.commit()

    def pending_count(self, user_id: str) -> int:
        with self._lock:
            self.cursor.execute("SELECT COUNT(*) FROM ai_memory_pending WHERE user_id = ?", (user_id,))
            return self.cursor.fetchone()[0]

    def get_pending(self, user_id: str) -> list[tuple[int, str, str]]:
        """(id, 使用者說的, 機器人回的)，由舊到新。"""
        with self._lock:
            self.cursor.execute(
                "SELECT id, user_text, bot_text FROM ai_memory_pending WHERE user_id = ? ORDER BY id",
                (user_id,),
            )
            return self.cursor.fetchall()

    def delete_pending(self, ids: list[int]) -> None:
        if not ids:
            return
        with self._lock:
            self.cursor.executemany("DELETE FROM ai_memory_pending WHERE id = ?", [(i,) for i in ids])
            self.conn.commit()

    def purge_pending_before(self, timestamp: int) -> None:
        with self._lock:
            self.cursor.execute("DELETE FROM ai_memory_pending WHERE created_at < ?", (timestamp,))
            self.conn.commit()

    # ---- 使用者資料刪除 ----
    def clear_notes(self, user_id: str) -> None:
        """清掉筆記與暫存原文，保留開關設定。"""
        with self._lock:
            self.cursor.execute("UPDATE ai_memory SET notes = '' WHERE user_id = ?", (user_id,))
            self.cursor.execute("DELETE FROM ai_memory_pending WHERE user_id = ?", (user_id,))
            self.conn.commit()
