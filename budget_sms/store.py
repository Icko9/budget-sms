"""SQLite storage. One writer (single replica), WAL mode, money in minor units."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .parser import Transaction

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY,
    owner         TEXT    NOT NULL,          -- whose phone, from the token
    bank          TEXT    NOT NULL,
    status        TEXT    NOT NULL,          -- success / failed
    amount_minor  INTEGER NOT NULL,
    currency      TEXT    NOT NULL,
    balance_minor INTEGER,
    merchant      TEXT    NOT NULL,
    location      TEXT,
    category      TEXT    NOT NULL,
    is_hold       INTEGER NOT NULL DEFAULT 0,
    occurred_at   TEXT    NOT NULL,          -- ISO 8601 with offset
    received_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    dedupe_key    TEXT    NOT NULL UNIQUE,
    actual_synced INTEGER NOT NULL DEFAULT 0  -- 1 once pushed to Actual Budget
);
CREATE INDEX IF NOT EXISTS ix_tx_owner_time ON transactions(owner, occurred_at);

-- Categories the LLM picked, one row per merchant, so each costs one call.
CREATE TABLE IF NOT EXISTS merchant_categories (
    merchant   TEXT PRIMARY KEY,             -- upper case, trimmed
    category   TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- What counts as spending: settled card payments, no verification holds.
CREATE VIEW IF NOT EXISTS spending AS
SELECT * FROM transactions WHERE status = 'success' AND is_hold = 0;
"""


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def insert(self, owner: str, tx: Transaction, category: str) -> bool:
        """True if inserted, False if it was a duplicate."""
        cur = self.db.execute(
            """INSERT OR IGNORE INTO transactions
               (owner, bank, status, amount_minor, currency, balance_minor, merchant,
                location, category, is_hold, occurred_at, dedupe_key)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (owner, tx.bank, tx.status, tx.amount_minor, tx.currency, tx.balance_minor,
             tx.merchant, tx.location, category, int(tx.is_hold),
             tx.occurred_at.isoformat(), tx.dedupe_key),
        )
        self.db.commit()
        return cur.rowcount == 1

    @staticmethod
    def _merchant_key(merchant: str) -> str:
        return merchant.strip().upper()

    def known_category(self, merchant: str) -> str | None:
        row = self.db.execute("SELECT category FROM merchant_categories WHERE merchant = ?",
                              (self._merchant_key(merchant),)).fetchone()
        return row["category"] if row else None

    def remember_category(self, merchant: str, category: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO merchant_categories (merchant, category) VALUES (?, ?)",
                        (self._merchant_key(merchant), category))
        self.db.commit()

    def set_category(self, dedupe_key: str, category: str) -> None:
        """Only before the row reaches Actual, so Actual stays the place to fix it later."""
        self.db.execute("UPDATE transactions SET category = ? WHERE dedupe_key = ? AND actual_synced = 0",
                        (category, dedupe_key))
        self.db.commit()

    def query(self, owner: str | None, since: str | None, until: str | None,
              spending_only: bool) -> list[dict]:
        table = "spending" if spending_only else "transactions"
        sql, args = f"SELECT * FROM {table} WHERE 1=1", []
        if owner:
            sql += " AND owner = ?"
            args.append(owner)
        if since:
            sql += " AND occurred_at >= ?"
            args.append(since)
        if until:
            sql += " AND occurred_at < ?"
            args.append(until)
        sql += " ORDER BY occurred_at"
        return [dict(r) for r in self.db.execute(sql, args)]

    def pending_actual(self, owners: list[str] | None = None) -> list[dict]:
        """Spending rows that haven't reached Actual Budget yet, oldest first.
        With owners, only their rows: someone with no Actual account stays here."""
        sql = "SELECT * FROM spending WHERE actual_synced = 0"
        args: list = []
        if owners is not None:
            sql += f" AND owner IN ({','.join('?' * len(owners))})"
            args = list(owners)
        return [dict(r) for r in self.db.execute(sql + " ORDER BY occurred_at", args)]

    def mark_actual(self, ids: list[int]) -> None:
        self.db.executemany("UPDATE transactions SET actual_synced = 1 WHERE id = ?",
                            [(i,) for i in ids])
        self.db.commit()
