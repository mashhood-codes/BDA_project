"""SQLite for single-instance Docker; PostgreSQL for persistent managed hosting."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
        shop TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS datasets (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        payload TEXT NOT NULL, uploaded_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS inventory (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        sku TEXT NOT NULL, description TEXT NOT NULL, on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
        reorder_level INTEGER NOT NULL CHECK (reorder_level >= 0), updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, sku))""",
    """CREATE TABLE IF NOT EXISTS preferences (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        source TEXT NOT NULL DEFAULT 'demo')""",
]

class Database:
    def __init__(self, url, path):
        self.url, self.path = url, path
        self.postgres = bool(url)
        if not self.postgres:
            Path(path).parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self):
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row
            conn = psycopg.connect(self.url, row_factory=dict_row)
        else:
            conn = sqlite3.connect(self.path, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def sql(self, statement):
        return statement.replace("?", "%s") if self.postgres else statement

    def init(self):
        with self.connect() as c:
            for sql in SCHEMA:
                c.execute(sql)

    def one(self, sql, params=()):
        with self.connect() as c:
            return c.execute(self.sql(sql), params).fetchone()

    def all(self, sql, params=()):
        with self.connect() as c:
            return c.execute(self.sql(sql), params).fetchall()

    def execute(self, sql, params=()):
        with self.connect() as c:
            return c.execute(self.sql(sql), params).rowcount
