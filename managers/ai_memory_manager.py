import time

from core import constants
from .sqlite_utils import SingletonSQLiteManager


class AiMemoryManager(SingletonSQLiteManager):
    """
    個人化記憶，只存長期要留的東西：
    - ai_memory_entries：每人一條條的短記憶
    - ai_memory：每人的開關
    對話原文只放在記憶體（features/memory.py），不寫入資料庫。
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
                enabled INTEGER,
                updated_at INTEGER NOT NULL
            )
            """)
            self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_memory_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """)
            self.cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_entries_user ON ai_memory_entries (user_id)"
            )
            self._migrate_legacy()
            self.conn.commit()

    def _migrate_legacy(self):
        """舊版（整份筆記 + 資料庫暫存區）→ 新版。原文暫存區直接刪除，舊筆記一行轉成一條。"""
        self.cursor.execute("DROP TABLE IF EXISTS ai_memory_pending")
        self.cursor.execute("PRAGMA table_info(ai_memory)")
        if "notes" not in [row[1] for row in self.cursor.fetchall()]:
            return
        self.cursor.execute("SELECT user_id, notes FROM ai_memory WHERE notes != ''")
        now = int(time.time())
        for user_id, notes in self.cursor.fetchall():
            for line in notes.splitlines():
                line = line.strip().lstrip("-・* ").strip()
                if line:
                    self.cursor.execute(
                        "INSERT INTO ai_memory_entries (user_id, text, created_at) VALUES (?, ?, ?)",
                        (user_id, line[:constants.AI_MEMORY_ENTRY_MAX_CHARS], now),
                    )
        self.cursor.execute("UPDATE ai_memory SET notes = ''")

    # ---- 開關 ----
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
                INSERT INTO ai_memory (user_id, enabled, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at
                """,
                (user_id, int(enabled), int(time.time())),
            )
            self.conn.commit()

    # ---- 條目 ----
    def list_entries(self, user_id: str) -> list[tuple[int, str]]:
        """(id, 內容)，由舊到新。"""
        with self._lock:
            self.cursor.execute(
                "SELECT id, text FROM ai_memory_entries WHERE user_id = ? ORDER BY id", (user_id,)
            )
            return self.cursor.fetchall()

    def add_entries(self, user_id: str, texts: list[str]) -> None:
        now = int(time.time())
        with self._lock:
            self.cursor.executemany(
                "INSERT INTO ai_memory_entries (user_id, text, created_at) VALUES (?, ?, ?)",
                [(user_id, t, now) for t in texts],
            )
            self.conn.commit()

    def delete_entries(self, user_id: str, ids: list[int]) -> None:
        """只刪屬於這個人的條目（user_id 條件確保不會誤刪別人的）。"""
        with self._lock:
            self.cursor.executemany(
                "DELETE FROM ai_memory_entries WHERE id = ? AND user_id = ?", [(i, user_id) for i in ids]
            )
            self.conn.commit()

    def update_entry(self, user_id: str, entry_id: int, text: str) -> None:
        """只改屬於這個人的條目。"""
        with self._lock:
            self.cursor.execute(
                "UPDATE ai_memory_entries SET text = ? WHERE id = ? AND user_id = ?", (text, entry_id, user_id)
            )
            self.conn.commit()

    def trim_to(self, user_id: str, max_entries: int) -> None:
        """超過上限就刪最舊的。"""
        with self._lock:
            self.cursor.execute(
                """
                DELETE FROM ai_memory_entries WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM ai_memory_entries WHERE user_id = ? ORDER BY id DESC LIMIT ?
                )
                """,
                (user_id, user_id, max_entries),
            )
            self.conn.commit()

    def clear_entries(self, user_id: str) -> None:
        with self._lock:
            self.cursor.execute("DELETE FROM ai_memory_entries WHERE user_id = ?", (user_id,))
            self.conn.commit()
