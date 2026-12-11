"""The ledger of used approvals: every approval works once.

An approval carries the id of the request it approves. When the registry runs
the approved act, it writes that id here in the same step; a second use finds
the id and is refused. The table lives in a :class:`~led.common.storage.Store`
with its own schema and migration.
"""

from __future__ import annotations

import sqlite3

from led.common.storage import Migration, Schema, Store, utc_now

SCHEMA = Schema(
    "policy_approvals",
    (
        Migration(
            1,
            "create used_approval",
            (
                """CREATE TABLE used_approval (
                    request_id TEXT PRIMARY KEY,
                    digest TEXT NOT NULL,
                    used_at TEXT NOT NULL
                ) STRICT""",
                """CREATE TRIGGER used_approval_no_update BEFORE UPDATE ON used_approval
                   BEGIN SELECT RAISE(ABORT, 'used_approval is append-only'); END""",
                """CREATE TRIGGER used_approval_no_delete BEFORE DELETE ON used_approval
                   BEGIN SELECT RAISE(ABORT, 'used_approval is append-only'); END""",
            ),
        ),
    ),
)


class ApprovalLedger:
    """Which approvals were used. Writing an id is the use."""

    def __init__(self, store: Store) -> None:
        if SCHEMA.name not in {s.name for s in store.schemas}:
            raise ValueError("the store was opened without the approvals schema")
        self._store = store

    def is_used(self, request_id: str) -> bool:
        with self._store.reading() as conn:
            row = conn.execute(
                "SELECT 1 FROM used_approval WHERE request_id = ?", (request_id,)
            ).fetchone()
        return row is not None

    def consume(self, request_id: str, digest: str) -> bool:
        """Record one use. False when the approval was used before."""
        try:
            with self._store.transaction() as conn:
                conn.execute(
                    "INSERT INTO used_approval (request_id, digest, used_at) VALUES (?, ?, ?)",
                    (request_id, digest, utc_now()),
                )
        except sqlite3.IntegrityError:
            return False
        return True
