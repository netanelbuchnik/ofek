"""Monte Carlo cash-flow forecast. Pure: same inputs and seed give the same answer.

One simulated future = a running balance over HORIZON days. Fixed events (bills, card charges)
are the same in all futures; daily spending and variable income are drawn at random.
"""
from __future__ import annotations

import math
import random
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date

from .model import Household, Snapshot, add_months, days, month_key, on_day, settle_date

HORIZON = 92
PATHS = 600
CONFIDENCE = 0.85
MIN_DAYS_TO_LEARN = 21
WEEKEND = (3, 4)  # Thursday and Friday, when Israeli households shop most


@dataclass(frozen=True)
class Scenario:
    purchase: int = 0
    purchase_day: int = 0
    extra_work_days: int = 0
    spend_factor: float = 1.0


@dataclass(frozen=True)
class Forecast:
    dates: list[date]
    band: list[tuple[float, float, float]]     # P10, P50, P90 of the balance on each day
    odds: float                                # share of futures that never go below zero
    learned: bool                              # spending sampled from real history
    _safe: list[float]                         # money that is spare from day i to the end
    _charge: list[int]

    @property
    def tightest(self) -> int:
        return min(range(len(self.band)), key=lambda i: self.band[i][1])

    def covers(self, day: int) -> bool:
        """Is a purchase on `day` also charged inside the forecast? By card it can land after it."""
        return self._charge[day] < len(self.dates)

    def spare(self, day: int = 0) -> int:
        """What can be bought on `day` and still stay above zero in CONFIDENCE of futures.

        Nothing, if an overdraft is likely anyway: by card the purchase itself lands later and
        would not cause it, but calling it safe would mislead.
        """
        if not self.covers(day) or self._safe[day] < 0:
            return 0
        return max(0, int(self._safe[self._charge[day]]))

    @property
    def cushion(self) -> float:
        """The lowest point ahead in a cautious future. Negative when money is missing."""
        return self._safe[0]

    def earliest(self, amount: int, reserve: int = 0) -> date | None:
        """First day a one-time purchase is safe. Needs two weeks of forecast after it.

        `reserve` is kept aside for what the history cannot show: it has to be there from the day
        of the purchase to the end, before and after the card charge.
        """
        for i in range(len(self.dates) - 14):
            if (self._charge[i] < len(self.dates) - 7 and self._safe[i] >= reserve
                    and self.spare(i) >= amount + reserve):
                return self.dates[i]
        return None


def _quantile(ordered: list[float], p: float) -> float:
    return ordered[min(len(ordered) - 1, int(p * len(ordered)))]


def simulate(snap: Snapshot, home: Household, scenario: Scenario = Scenario(),
             paths: int = PATHS, seed: int = 20270101) -> Forecast:
    rng, today = random.Random(seed), snap.today
    dates = days(today, HORIZON)
    index = {d: i for i, d in enumerate(dates)}
    charge = [index.get(settle_date(d, home.card_day), HORIZON) if home.card_day else i
              for i, d in enumerate(dates)]

    fixed = _fixed_flows(snap, home, dates, index, charge)
    if scenario.purchase:
        at = charge[scenario.purchase_day]
        if at < HORIZON:
            fixed[at] -= scenario.purchase
    paydays = _paydays(snap, home, index)
    habits, learned = _spending(snap, home, rng)
    card_share = snap.card_share if home.card_day else 0.0
    weekend = [d.weekday() in WEEKEND for d in dates]
    keep = 1 - home.deduction_pct / 100

    by_day: list[list[float]] = [[] for _ in dates]
    suffix_min: list[list[float]] = [[] for _ in dates]
    survived = 0
    for _ in range(paths):
        flow, draw = fixed[:], habits()
        for i, worked, month_over in paydays:
            flow[i] += _income(home, scenario, rng, worked, month_over) * keep
        for i in range(1, HORIZON):
            spent = draw(weekend[i]) * scenario.spend_factor
            on_card = spent * card_share
            flow[i] -= spent - on_card
            if charge[i] < HORIZON:
                flow[charge[i]] -= on_card
        balance, path = float(snap.liquid), []
        for i, f in enumerate(flow):
            balance += f
            path.append(balance)
            by_day[i].append(balance)
        low = math.inf
        for i in range(HORIZON - 1, -1, -1):
            low = min(low, path[i])
            suffix_min[i].append(low)
        survived += low >= 0

    band = []
    for col in by_day:
        col.sort()
        band.append((_quantile(col, .1), _quantile(col, .5), _quantile(col, .9)))
    safe = [_quantile(sorted(col), 1 - CONFIDENCE) for col in suffix_min]
    return Forecast(dates, band, survived / paths, learned, safe, charge)


def _fixed_flows(snap, home, dates, index, charge) -> list[float]:
    flow = [0.0] * HORIZON
    for day, amount in snap.pending.items():
        if day in index:
            flow[index[day]] -= amount
    for n in range(4):
        month = add_months(snap.today, n)
        for bill in home.bills:
            due = on_day(month.year, month.month, bill.day)
            if due < snap.today or (month_key(month), bill.name) in snap.paid_bills:
                continue
            i = index.get(max(due, dates[1]))
            if i is None:
                continue
            i = charge[i] if bill.card and home.card_day else i
            if i < HORIZON:
                flow[i] -= bill.amount
    return flow


def _paydays(snap, home, index) -> list[tuple[int, int, bool]]:
    """(day index, days already worked in the paid month, is that month over)."""
    out = []
    for n in range(4):
        month = add_months(snap.today, n)
        pay = on_day(month.year, month.month, home.income_day)
        if month_key(month) in snap.salaries or pay <= home.started:
            continue
        if pay <= snap.today:                       # late salary: expect it tomorrow, up to 5 days
            if (snap.today - pay).days > 5:
                continue
            i = 1
        elif pay in index:
            i = index[pay]
        else:
            continue
        earned_in = add_months(month, -1)
        out.append((i, snap.worked.get(month_key(earned_in), 0), n == 0))
    return out


def _income(home, scenario, rng, worked: int, month_over: bool) -> float:
    if not home.paid_by_day:
        return home.income
    low, high = home.days_low + scenario.extra_work_days, home.days_high + scenario.extra_work_days
    # "15 to 21 days" is what people call usual, not a hard limit: read it as the middle 80%
    guess = max(0.0, rng.gauss((low + high) / 2, (high - low) / 2.56))
    n = (worked or guess) if month_over else max(worked, guess)
    return home.income * round(n)


def _spending(snap, home, rng):
    """Returns (habits, learned). habits() gives one future its own version of the person.

    Two kinds of doubt: which day comes next, and whether the days we saw are typical at all.
    Resampling the history once per future adds the second; without it the band is too narrow
    (see docs/architecture.md, decision 4).
    """
    if len(snap.daily_spend) >= MIN_DAYS_TO_LEARN:
        week = [a for d, a in snap.daily_spend if d.weekday() not in WEEKEND]
        end = [a for d, a in snap.daily_spend if d.weekday() in WEEKEND] or week

        def habits():
            w, e = rng.choices(week, k=len(week)), rng.choices(end, k=len(end))
            return lambda weekend: rng.choice(e if weekend else w)
        return habits, True

    mean, sigma, doubt = home.monthly_spend / 30.4, 0.8, 0.2

    def guess():
        own = mean * math.exp(rng.gauss(0, doubt) - doubt * doubt / 2)
        return lambda weekend: (own * (1.35 if weekend else 0.86)
                                * math.exp(rng.gauss(0, sigma) - sigma * sigma / 2))
    return guess, False


def calibration(pairs: list[tuple[float, bool]], bins=(0, .2, .4, .6, .8, .95, 1.01)):
    """Group (forecast odds, did it happen) and compare what we said with what came true."""
    rows = [[0, 0.0, 0] for _ in bins[:-1]]
    for p, happened in pairs:
        row = rows[max(0, bisect_left(bins, p + 1e-9) - 1)]
        row[0] += 1
        row[1] += p
        row[2] += happened
    brier = sum((p - h) ** 2 for p, h in pairs) / len(pairs)
    return [(n, s / n, k / n) for n, s, k in rows if n], brier
