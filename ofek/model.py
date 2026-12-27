"""Domain types and calendar rules. No I/O. Money is always an integer number of agorot."""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta


@dataclass(frozen=True)
class Bill:
    name: str
    amount: int
    day: int
    card: bool = False


@dataclass(frozen=True)
class Household:
    """What a person tells us once. Everything else is learned from the ledger."""
    income: int                      # per month, or per work day when days_high > 0
    income_day: int
    monthly_spend: int               # first guess, replaced by real habits after 3 weeks
    bills: tuple[Bill, ...] = ()
    days_low: int = 0
    days_high: int = 0
    card_day: int = 0                # 0 = no credit card
    deduction_pct: float = 0.0       # taken off every income
    started: date = date(2000, 1, 1)

    @property
    def paid_by_day(self) -> bool:
        return self.days_high > 0


@dataclass(frozen=True)
class Snapshot:
    """Everything the forecast needs to know about the past, already reduced from the ledger."""
    today: date
    liquid: int
    pending: dict[date, int] = field(default_factory=dict)        # card charges not yet taken
    daily_spend: tuple[tuple[date, int], ...] = ()                # one row per day, zeros included
    card_share: float = 0.65
    paid_bills: frozenset[tuple[str, str]] = frozenset()          # (YYYY-MM, bill name)
    salaries: frozenset[str] = frozenset()                        # YYYY-MM already received
    worked: dict[str, int] = field(default_factory=dict)          # YYYY-MM -> days


def on_day(year: int, month: int, day: int) -> date:
    """The given day of a month, clamped: day 31 in February is the 28th or 29th."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def settle_date(bought: date, card_day: int) -> date:
    """When a card purchase leaves the bank. Bought on the charge day itself: next month."""
    this = on_day(bought.year, bought.month, card_day)
    if bought < this:
        return this
    nxt = add_months(bought, 1)
    return on_day(nxt.year, nxt.month, card_day)


def days(start: date, n: int) -> list[date]:
    return [start + timedelta(i) for i in range(n)]
