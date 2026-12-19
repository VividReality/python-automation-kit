"""Idempotency store: process each event at most once, even if a webhook is delivered twice."""
import sqlite3
from datetime import datetime, timezone


class IdempotencyStore:
    def __init__(self, path=":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("CREATE TABLE IF NOT EXISTS processed (key TEXT PRIMARY KEY, at TEXT)")
        self.conn.commit()

    def seen(self, key):
        return self.conn.execute("SELECT 1 FROM processed WHERE key = ?", (key,)).fetchone() is not None

    def mark(self, key):
        """Atomically mark key; returns False if it was already marked."""
        try:
            self.conn.execute("INSERT INTO processed (key, at) VALUES (?, ?)",
                              (key, datetime.now(timezone.utc).isoformat()))
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            self.conn.rollback()  # release the write lock held by the failed INSERT
            return False

    def unmark(self, key):
        self.conn.execute("DELETE FROM processed WHERE key = ?", (key,))
        self.conn.commit()

    def close(self):
        self.conn.close()
