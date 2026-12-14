"""File-backed adapter for the unchanged G3 request, probe and submit contract."""

import json
import sqlite3

from ..airlock import Airlock


class WalAirlock(Airlock):
    """One dedicated SQLite connection per instance, owned by the caller."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        if db.in_transaction or getattr(db, "autocommit", None) is True:
            raise ValueError("use a fresh connection with default transaction handling")
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("WAL mode unavailable")
        db.execute("PRAGMA synchronous=FULL")
        if db.execute("PRAGMA synchronous").fetchone()[0] != 2:
            raise RuntimeError("FULL synchronization unavailable")

        # Initialize once under a writer lock. Recreating a missing receipt
        # table in an existing store could turn a retry into a second effect.
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if version == 0 and not tables:
                db.execute("""CREATE TABLE effects (
                    effect_id INTEGER PRIMARY KEY, caller TEXT, intent_id TEXT,
                    action TEXT, destination TEXT, payload TEXT, UNIQUE (caller, intent_id)
                )""")
                db.execute("""CREATE TABLE receipts (
                    caller TEXT, token TEXT, body TEXT NOT NULL, PRIMARY KEY (caller, token)
                )""")
                db.execute("""CREATE TABLE context (
                    id INTEGER PRIMARY KEY CHECK (id=1), revision INTEGER NOT NULL, frame TEXT
                )""")
                db.execute("INSERT INTO context VALUES (1, 0, NULL)")
                db.execute("PRAGMA user_version=1")
            elif version != 1 or tables != {"context", "effects", "receipts"}:
                raise RuntimeError("incomplete or unsupported ledger schema")
            self.current_frame()

    def current_frame(self) -> dict | None:
        row = self.db.execute("SELECT revision, frame FROM context WHERE id=1").fetchone()
        if row is None:
            raise RuntimeError("missing current context")
        revision, encoded = row
        frame = json.loads(encoded) if encoded is not None else None
        if (frame is None and revision != 0) or (
            frame is not None and frame["revision"] != revision
        ):
            raise RuntimeError("context revision mismatch")
        self.revision, self._current = row
        return frame

    def publish(self, sources: dict[str, str], *, omissions: list[str], pins: dict) -> dict:
        self.db.execute("BEGIN IMMEDIATE")
        previous = None
        try:
            with self.db:
                self.current_frame()
                previous = self.revision, self._current
                frame = super().publish(sources, omissions=omissions, pins=pins)
                write = self.db.execute(
                    "UPDATE context SET revision=?, frame=? WHERE id=1",
                    (self.revision, self._current),
                )
                if write.rowcount != 1:
                    raise RuntimeError("context update lost")
            return frame
        except BaseException:
            # The in-memory publisher stages its frame before SQLite commits.
            if previous is not None:
                self.revision, self._current = previous
            raise

    def _refusal(self, frame: dict) -> str | None:
        # G3 submit holds BEGIN IMMEDIATE through the effect and receipt inserts.
        # Check the authoritative frame under that lock, even on a long-lived connection.
        self.current_frame()
        return super()._refusal(frame)
