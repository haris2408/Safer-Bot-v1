import os
import sqlite3
import time

DB_PATH = os.environ.get('SAFER_BOT_PROGRESS_DB', 'safer_progress.db')

PENDING = 'pending'
DONE = 'done'
SKIPPED = 'skipped'
FAILED = 'failed'

SCHEMA = """
CREATE TABLE IF NOT EXISTS mc_progress (
    mc INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at TEXT NOT NULL
)
"""


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


class ProgressStore:
    """Per-MC progress in SQLite. Safe for several processes (WAL, short-lived connections)."""

    def __init__(self, path=None):
        self.path = path or DB_PATH
        conn = self._connect()
        try:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute(SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.execute('PRAGMA busy_timeout=30000')
        return conn

    def _run(self, sql, params=(), many=False, fetch=False):
        conn = self._connect()
        try:
            cursor = conn.executemany(sql, params) if many else conn.execute(sql, params)
            rows = cursor.fetchall() if fetch else None
            rowcount = cursor.rowcount
            conn.commit()
            return rows if fetch else rowcount
        finally:
            conn.close()

    def seed(self, start, end):
        """Create pending rows for every MC in [start, end] that has no row yet."""
        now = _now()
        self._run(
            'INSERT OR IGNORE INTO mc_progress (mc, status, updated_at) VALUES (?, ?, ?)',
            [(mc, PENDING, now) for mc in range(start, end + 1)],
            many=True,
        )

    def pending(self, start, end):
        """MCs in [start, end] still to do (status pending), ascending."""
        rows = self._run(
            'SELECT mc FROM mc_progress WHERE mc BETWEEN ? AND ? AND status = ? ORDER BY mc',
            (start, end, PENDING),
            fetch=True,
        )
        return [row[0] for row in rows]

    def mark(self, mc, status, error=None):
        """Set a status. A failure also increments the attempt counter."""
        inc = 1 if status == FAILED else 0
        self._run(
            'INSERT INTO mc_progress (mc, status, attempts, last_error, updated_at) '
            'VALUES (?, ?, ?, ?, ?) '
            'ON CONFLICT(mc) DO UPDATE SET status = excluded.status, '
            'attempts = mc_progress.attempts + ?, '
            'last_error = excluded.last_error, updated_at = excluded.updated_at',
            (mc, status, inc, error, _now(), inc),
        )

    def mark_many(self, mcs, status):
        now = _now()
        self._run(
            'INSERT INTO mc_progress (mc, status, updated_at) VALUES (?, ?, ?) '
            'ON CONFLICT(mc) DO UPDATE SET status = excluded.status, '
            'last_error = NULL, updated_at = excluded.updated_at',
            [(mc, status, now) for mc in mcs],
            many=True,
        )

    def mark_done_from_sheet(self, sheet_mcs, start, end):
        """Mark MCs already in the sheet (within the range) as done; returns the count."""
        existing = sorted(mc for mc in set(sheet_mcs) if start <= mc <= end)
        self.mark_many(existing, DONE)
        return len(existing)

    def reset_failed(self, start, end):
        """Put failed MCs in [start, end] back to pending (for --retry-failed); returns the count."""
        return self._run(
            'UPDATE mc_progress SET status = ?, updated_at = ? '
            'WHERE mc BETWEEN ? AND ? AND status = ?',
            (PENDING, _now(), start, end, FAILED),
        )

    def release(self, mc):
        """Return an interrupted MC to pending without counting an attempt."""
        self._run(
            'UPDATE mc_progress SET status = ?, updated_at = ? WHERE mc = ? AND status != ?',
            (PENDING, _now(), mc, DONE),
        )

    def counts(self, start, end):
        rows = self._run(
            'SELECT status, COUNT(*) FROM mc_progress WHERE mc BETWEEN ? AND ? GROUP BY status',
            (start, end),
            fetch=True,
        )
        counts = {PENDING: 0, DONE: 0, SKIPPED: 0, FAILED: 0}
        counts.update(dict(rows))
        return counts

    def failed(self, start, end):
        return self._run(
            'SELECT mc, last_error FROM mc_progress WHERE mc BETWEEN ? AND ? AND status = ? ORDER BY mc',
            (start, end, FAILED),
            fetch=True,
        )


def split_range(start, end, parts):
    """Split [start, end] into up to `parts` contiguous, near-equal (start, end) chunks."""
    total = end - start + 1
    parts = max(1, min(parts, total))
    base, remainder = divmod(total, parts)
    chunks = []
    current = start
    for i in range(parts):
        size = base + (1 if i < remainder else 0)
        chunks.append((current, current + size - 1))
        current += size
    return chunks
