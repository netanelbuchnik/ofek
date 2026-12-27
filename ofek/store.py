"""Append-only ledger in SQLite. Nothing is updated or deleted: a mistake is voided by a new row."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from .model import Household, Snapshot, month_key, settle_date

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
  seq         INTEGER PRIMARY KEY,
  kind        TEXT NOT NULL CHECK (kind IN ('income','expense','move','count','work','void')),
  account     TEXT CHECK (account IN ('bank','cash')),
  amount      INTEGER NOT NULL DEFAULT 0,       -- agorot, signed: money out is negative
  category    TEXT NOT NULL DEFAULT '',
  note        TEXT NOT NULL DEFAULT '',
  occurred_on TEXT NOT NULL,                    -- when it happened
  settles_on  TEXT NOT NULL,                    -- when it reaches the account
  phase       INTEGER NOT NULL DEFAULT 1,       -- 0 = card charge, lands before the day starts
  voids       INTEGER REFERENCES entries(seq)
);
CREATE INDEX IF NOT EXISTS entries_settle ON entries(account, settles_on, phase, seq);
CREATE UNIQUE INDEX IF NOT EXISTS entries_void_once ON entries(voids) WHERE voids IS NOT NULL;
CREATE TRIGGER IF NOT EXISTS no_update BEFORE UPDATE ON entries
  BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON entries
  BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END;
CREATE VIEW IF NOT EXISTS live AS
  SELECT * FROM entries e WHERE kind <> 'void'
  AND NOT EXISTS (SELECT 1 FROM entries v WHERE v.voids = e.seq);
"""

# A 'count' is the person saying "I looked, there is X". The balance is the latest count
# plus everything that settled after it.
BALANCE = """
WITH counts AS (
  SELECT account, amount, settles_on, phase, seq,
         ROW_NUMBER() OVER (PARTITION BY account ORDER BY settles_on DESC, phase DESC, seq DESC) AS rn
  FROM live WHERE kind = 'count' AND settles_on <= :today
)
SELECT a.account,
       COALESCE(c.amount, 0) + COALESCE(SUM(e.amount), 0) AS balance
FROM (SELECT 'bank' AS account UNION ALL SELECT 'cash') a
LEFT JOIN counts c ON c.account = a.account AND c.rn = 1
LEFT JOIN live e ON e.account = a.account AND e.kind <> 'count' AND e.settles_on <= :today
  AND (c.seq IS NULL OR (e.settles_on, e.phase, e.seq) > (c.settles_on, c.phase, c.seq))
GROUP BY a.account
"""

# Every calendar day in the window, including days with no spending: a zero is information.
DAILY = """
WITH RECURSIVE cal(d) AS (SELECT :first UNION ALL SELECT date(d, '+1 day') FROM cal WHERE d < :today)
SELECT cal.d, COALESCE(-SUM(e.amount), 0),  COALESCE(-SUM(CASE WHEN e.phase = 0 THEN e.amount END), 0)
FROM cal LEFT JOIN live e ON e.occurred_on = cal.d AND e.kind = 'expense'
  AND e.category NOT IN (SELECT value FROM json_each(:bills))
GROUP BY cal.d ORDER BY cal.d
"""

# This window next to the one before it, per category.
TREND = """
SELECT category,
       -SUM(CASE WHEN occurred_on >  :mid THEN amount ELSE 0 END) AS now,
       -SUM(CASE WHEN occurred_on <= :mid THEN amount ELSE 0 END) AS before
FROM live WHERE kind = 'expense' AND occurred_on > :start AND occurred_on <= :today
GROUP BY category ORDER BY now DESC
"""


class Ledger:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, isolation_level=None)
        # without recursive_triggers, REPLACE deletes the old row and no_delete never fires
        self.db.executescript("PRAGMA foreign_keys = ON; PRAGMA recursive_triggers = ON;" + SCHEMA)

    def _add(self, kind, occurred: date, account=None, amount=0, category="", note="",
             settles: date | None = None, phase=1, voids=None) -> int:
        return self.db.execute(
            "INSERT INTO entries(kind,account,amount,category,note,occurred_on,settles_on,phase,voids)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (kind, account, amount, category, note, occurred.isoformat(),
             (settles or occurred).isoformat(), phase, voids)).lastrowid

    def count(self, account: str, amount: int, on: date) -> int:
        return self._add("count", on, account, amount)

    def income(self, amount: int, on: date, category="other", account="bank") -> int:
        return self._add("income", on, account, amount, category)

    def expense(self, amount: int, on: date, category: str, pay="bank", note="", card_day=0) -> int:
        if amount <= 0:
            raise ValueError("an expense must be positive")
        if pay == "card":
            if not card_day:
                raise ValueError("this household has no card")
            return self._add("expense", on, "bank", -amount, category, note,
                             settle_date(on, card_day), phase=0)
        return self._add("expense", on, pay, -amount, category, note)

    def move(self, amount: int, on: date, source: str, target: str) -> None:
        with self.db:
            self.db.execute("BEGIN")
            self._add("move", on, source, -amount)
            self._add("move", on, target, amount)

    def work(self, on: date) -> int:
        return self._add("work", on)

    def void(self, seq: int, on: date) -> int:
        row = self.db.execute("SELECT kind FROM live WHERE seq = ?", (seq,)).fetchone()
        if row is None:
            raise ValueError("nothing to void: no such entry, or it is already voided")
        if row[0] == "move":                       # half a move would create money
            raise ValueError("a move has two rows: record the opposite move instead")
        return self._add("void", on, voids=seq)

    def balances(self, today: date) -> dict[str, int]:
        return dict(self.db.execute(BALANCE, {"today": today.isoformat()}))

    def pending(self, today: date) -> dict[date, int]:
        rows = self.db.execute(
            "SELECT settles_on, -SUM(amount) FROM live WHERE phase = 0 AND settles_on > ?1"
            " AND occurred_on <= ?1 GROUP BY settles_on", (today.isoformat(),))
        return {date.fromisoformat(d): a for d, a in rows}

    def trend(self, today: date, window: int = 30) -> list[tuple[str, int, int]]:
        return self.db.execute(TREND, {
            "today": today.isoformat(), "mid": (today - timedelta(window)).isoformat(),
            "start": (today - timedelta(2 * window)).isoformat()}).fetchall()

    def snapshot(self, today: date, home: Household, window: int = 60) -> Snapshot:
        import json
        iso, names = today.isoformat(), json.dumps([b.name for b in home.bills])
        first = self.db.execute("SELECT MIN(occurred_on) FROM live WHERE kind='expense'"
                                " AND occurred_on <= ?", (iso,)).fetchone()[0]
        daily = []
        if first:
            start = max(date.fromisoformat(first), today - timedelta(window - 1))
            daily = self.db.execute(DAILY, {"first": start.isoformat(), "today": iso,
                                            "bills": names}).fetchall()
        total, card = sum(r[1] for r in daily), sum(r[2] for r in daily)
        months = lambda q: {r[0]: r[1] for r in self.db.execute(q, (iso,))}
        return Snapshot(
            today=today,
            liquid=sum(self.balances(today).values()),
            pending=self.pending(today),
            daily_spend=tuple((date.fromisoformat(d), a) for d, a, _ in daily),
            card_share=card / total if total else 0.65,
            paid_bills=frozenset(self.db.execute(
                "SELECT substr(occurred_on,1,7), category FROM live WHERE kind='expense'"
                " AND category IN (SELECT value FROM json_each(?))", (names,))),
            salaries=frozenset(months("SELECT substr(occurred_on,1,7), 1 FROM live"
                                      " WHERE kind='income' AND category='salary' AND occurred_on<=?")),
            worked=months("SELECT substr(occurred_on,1,7), COUNT(*) FROM live"
                          " WHERE kind='work' AND occurred_on<=? GROUP BY 1"))
