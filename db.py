import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from config import settings


def hash_secret(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db() -> None:
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                telegram_id INTEGER UNIQUE,
                link_token TEXT UNIQUE NOT NULL,
                quiet_enabled INTEGER NOT NULL DEFAULT 1,
                quiet_start TEXT DEFAULT '',
                quiet_end TEXT DEFAULT '',
                digest_time TEXT DEFAULT '09:00',
                last_digest_date TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (username) REFERENCES users(username)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                title TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'normal',
                deadline TEXT NOT NULL,
                repeat_rule TEXT NOT NULL DEFAULT 'none',
                completed INTEGER NOT NULL DEFAULT 0,
                pre_notified INTEGER NOT NULL DEFAULT 0,
                notified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (username) REFERENCES users(username)
            )
            """
        )
        _ensure_column(conn, "users", "password_hash", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "users", "quiet_enabled", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "users", "quiet_start", "TEXT DEFAULT ''")
        _ensure_column(conn, "users", "quiet_end", "TEXT DEFAULT ''")
        _ensure_column(conn, "users", "digest_time", "TEXT DEFAULT '09:00'")
        _ensure_column(conn, "users", "last_digest_date", "TEXT DEFAULT ''")

        _ensure_column(conn, "tasks", "pre_notified", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "tasks", "repeat_rule", "TEXT NOT NULL DEFAULT 'none'")

        conn.execute(
            """
            INSERT OR IGNORE INTO users (username, password_hash, telegram_id, link_token)
            VALUES (?, ?, NULL, ?)
            """,
            (settings.default_user, hash_secret("1234"), secrets.token_urlsafe(10)),
        )
