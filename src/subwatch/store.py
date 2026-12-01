"""Local SQLite cache: which emails were already read, and the receipt fields found in them."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .emailparse import Receipt


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS seen (
                account TEXT, folder TEXT, uidvalidity TEXT, uid INTEGER,
                PRIMARY KEY (account, folder, uidvalidity, uid)
            );
            CREATE TABLE IF NOT EXISTS receipts (
                msg_id TEXT PRIMARY KEY, account TEXT, data TEXT
            );
            """
        )

    def seen_uids(self, account: str, folder: str, uidvalidity: str) -> set[int]:
        rows = self.db.execute(
            "SELECT uid FROM seen WHERE account=? AND folder=? AND uidvalidity=?",
            (account, folder, uidvalidity),
        )
        return {r[0] for r in rows}

    def mark_seen(self, account: str, folder: str, uidvalidity: str, uids: list[int]) -> None:
        self.db.executemany(
            "INSERT OR IGNORE INTO seen VALUES (?,?,?,?)",
            [(account, folder, uidvalidity, u) for u in uids],
        )
        self.db.commit()

    def save(self, r: Receipt) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO receipts VALUES (?,?,?)",
            (r.msg_id, r.account, json.dumps(r.to_json())),
        )

    def commit(self) -> None:
        self.db.commit()

    def receipts(self) -> list[Receipt]:
        return [Receipt.from_json(json.loads(d)) for (d,) in self.db.execute("SELECT data FROM receipts")]

    def forget(self, account: str | None = None) -> None:
        """Forget what was read so the next scan reads everything again."""
        if account:
            self.db.execute("DELETE FROM seen WHERE account=?", (account,))
            self.db.execute("DELETE FROM receipts WHERE account=?", (account,))
        else:
            self.db.execute("DELETE FROM seen")
            self.db.execute("DELETE FROM receipts")
        self.db.commit()
