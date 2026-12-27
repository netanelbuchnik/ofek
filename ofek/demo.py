"""An invented household with a known way of behaving. Used by the demo and by the calibration test."""
from __future__ import annotations

import random
from datetime import date, timedelta

from .forecast import simulate
from .model import Bill, Household, add_months, month_key, on_day
from .store import Ledger

HOME = Household(income=54000, income_day=10, days_low=15, days_high=21, card_day=2,
                 monthly_spend=390000, bills=(
                     Bill("housing", 310000, 1), Bill("kindergarten", 95000, 5),
                     Bill("utilities", 52000, 12), Bill("insurance", 24000, 20, card=True)))


def live(ledger: Ledger, home: Household, first: date, n: int, rng: random.Random, thrift=1.0) -> None:
    """Append `n` days of life. `thrift` scales how much this household really spends."""
    for k in range(n):
        d = first + timedelta(k)
        for b in home.bills:
            if on_day(d.year, d.month, b.day) == d:
                ledger.expense(b.amount, d, b.name, "card" if b.card else "bank", card_day=home.card_day)
        if on_day(d.year, d.month, home.income_day) == d:
            key = month_key(add_months(d, -1))
            worked = ledger.db.execute("SELECT COUNT(*) FROM live WHERE kind='work'"
                                       " AND substr(occurred_on,1,7)=?", (key,)).fetchone()[0]
            ledger.income(home.income * (worked or 18), d, "salary")
        if d.weekday() in (6, 0, 1, 2, 3) and rng.random() < .82:
            ledger.work(d)
        buy = lambda lo, hi, cat, pay="card": ledger.expense(
            int(rng.uniform(lo, hi) * 100 * thrift), d, cat, pay, card_day=home.card_day)
        if d.weekday() == 3:
            buy(230, 420, "food")
        if rng.random() < .42:
            buy(14, 74, "food", "cash" if rng.random() < .3 else "card")
        if rng.random() < .20:
            buy(40, 210, "transport")
        if rng.random() < .13:
            buy(60, 320, rng.choice(("shopping", "leisure", "children", "health")))


def household(today: date, seed: int = 7, cushion: int = 180000) -> tuple[Ledger, Household]:
    """The demo. The opening balance is set so that a cautious future has `cushion` left at its
    lowest point, whatever the date."""
    ledger = _lived(today, seed, 0)
    f = simulate(ledger.snapshot(today, HOME), HOME)
    return _lived(today, seed, round(cushion - f.cushion)), HOME


def _lived(today: date, seed: int, opening: int) -> Ledger:
    ledger, start = Ledger(), today - timedelta(75)
    ledger.count("bank", opening, start)
    ledger.count("cash", 90000, start)
    live(ledger, HOME, start + timedelta(1), 75, random.Random(seed))
    return ledger
