import time
from dataclasses import dataclass

from .sqlite_utils import SingletonSQLiteManager


@dataclass(frozen=True)
class UsageRecord:
    user_id: str
    kind: str            # "summary" / "chat"
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    day_key: str         # 例如 "2026-12-10"（依 TIME_ZONE 換算）
    month_key: str       # 例如 "2026-12"


class AiUsageManager(SingletonSQLiteManager):
    """
    AI 用量紀錄。只存「每次呼叫一筆流水帳」，
    每日次數、每月花費都用查詢即時加總，不另存計數器，所以不會算歪。
    """
    DB_NAME = "ai_usage.db"

    def __init__(self, debug=False):
        if not self._init_sqlite_manager(debug):
            return
        self._init_schema()

    def _init_schema(self):
        with self._lock:
            self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_usage_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL DEFAULT 0,
                output_tokens INTEGER NOT NULL DEFAULT 0,
                cache_read_tokens INTEGER NOT NULL DEFAULT 0,
                cache_write_tokens INTEGER NOT NULL DEFAULT 0,
                cost_usd REAL NOT NULL DEFAULT 0,
                day_key TEXT NOT NULL,
                month_key TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """)
            self.cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_usage_user_day ON ai_usage_log (user_id, kind, day_key)"
            )
            self.cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_usage_month ON ai_usage_log (month_key)"
            )
            self.conn.commit()

    def add_record(self, record: UsageRecord) -> int:
        with self._lock:
            self.cursor.execute(
                """
                INSERT INTO ai_usage_log (
                    user_id, kind, model, input_tokens, output_tokens,
                    cache_read_tokens, cache_write_tokens, cost_usd,
                    day_key, month_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.user_id, record.kind, record.model,
                    record.input_tokens, record.output_tokens,
                    record.cache_read_tokens, record.cache_write_tokens,
                    record.cost_usd, record.day_key, record.month_key,
                    int(time.time()),
                ),
            )
            self.conn.commit()
            return self.cursor.lastrowid

    def delete_record(self, record_id: int) -> None:
        with self._lock:
            self.cursor.execute("DELETE FROM ai_usage_log WHERE id = ?", (record_id,))
            self.conn.commit()

    def count_user_calls(self, user_id: str, kind: str, day_key: str) -> int:
        with self._lock:
            self.cursor.execute(
                "SELECT COUNT(*) FROM ai_usage_log WHERE user_id = ? AND kind = ? AND day_key = ?",
                (user_id, kind, day_key),
            )
            return self.cursor.fetchone()[0]

    def month_cost(self, month_key: str) -> float:
        with self._lock:
            self.cursor.execute(
                "SELECT COALESCE(SUM(cost_usd), 0) FROM ai_usage_log WHERE month_key = ?",
                (month_key,),
            )
            return float(self.cursor.fetchone()[0])

    def last_call_time(self, user_id: str) -> int | None:
        with self._lock:
            self.cursor.execute(
                "SELECT MAX(created_at) FROM ai_usage_log WHERE user_id = ?",
                (user_id,),
            )
            return self.cursor.fetchone()[0]
