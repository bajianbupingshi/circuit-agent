"""SQLite 持久化：WAL + 单写者纪律 + 版本化迁移（stdlib sqlite3，零新依赖）。

并发纪律（docs/design_full_agent.md §3.1）：
- 全部写经同一把 threading.Lock + 共享写连接（写频率仅 step 边界级）；
- 读用按需短连接，WAL 下读写不互斥；
- 异步调用方应把写包在 asyncio.to_thread 中（本模块保持同步）。
"""
from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class Database:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.Lock()
        self._write = sqlite3.connect(self.path, check_same_thread=False)
        self._write.row_factory = sqlite3.Row
        for pragma in (
            "PRAGMA journal_mode=WAL",
            "PRAGMA busy_timeout=5000",
            "PRAGMA foreign_keys=ON",
        ):
            self._write.execute(pragma)
        self._migrate()

    def _migrate(self) -> None:
        self._write.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {r["version"] for r in self._write.execute("SELECT version FROM schema_migrations")}
        for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            m = re.match(r"(\d+)", sql_file.stem)
            if m is None:
                raise RuntimeError(f"migration 文件名必须以数字版本号开头: {sql_file.name}")
            version = int(m.group(1))
            if version in applied:
                continue
            with self._write_lock:
                self._write.executescript(sql_file.read_text(encoding="utf-8"))
                self._write.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(?, datetime('now'))",
                    (version,),
                )
                self._write.commit()

    def execute(self, sql: str, params: tuple = ()) -> int | None:
        """写操作（单写者锁串行），返回 lastrowid。"""
        with self._write_lock:
            cur = self._write.execute(sql, params)
            self._write.commit()
            return cur.lastrowid

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        """读操作（按需短连接，WAL 下不与写互斥）。"""
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def query_one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        self._write.close()
