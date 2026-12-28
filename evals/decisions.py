"""Is the advice better than simple rules, and does it survive a world the model does not expect?

Each invented household wants one purchase. Four advisers name the first day to buy. Then 92 days
really happen, and we see who went into overdraft, and who could have bought but was told no.
"""
import argparse
import random
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

from ofek.demo import HOME, live
from ofek.forecast import HORIZON, simulate
from ofek.model import settle_date
from ofek.store import Ledger

START = date(2026, 9, 1)
WORLDS = {
    "steady": "life goes on as before",
    "prices": "daily spending rises 15% from today",
    "surprises": "most months bring an unplanned 800-2,500 expense, in the past too",
    "sudden": "the same expenses, but the past had none, so nothing could be learned",
    "gaps": "the person forgot to log 15% of past purchases",
}
ADVISERS = {
    "balance": "enough in the bank today",
    "average plan": "the middle line stays above zero",
    "ofek": "85% of futures stay above zero",
    "ofek + reserve": "the same, with 3,000 kept aside",
}
RESERVE = 300000


def surprise(led, rng, first, months):
    for m in range(months):
        if rng.random() < .7:
            led.expense(rng.randrange(800, 2501) * 100, first + timedelta(m * 30 + rng.randrange(30)), "surprise")


def one(job):
    seed, world = job
    rng = random.Random(seed)
    today = START + timedelta(75 + rng.randrange(28))
    amount, opening = rng.randrange(1000, 6001) * 100, int(rng.uniform(250000, 1100000))
    thrift, past = rng.uniform(.75, 1.3), rng.randrange(2**32)

    def history():
        led = Ledger()
        led.count("bank", 0, today - timedelta(75))
        then = random.Random(past)
        live(led, HOME, today - timedelta(74), 75, then, thrift)
        if world == "surprises":
            surprise(led, then, today - timedelta(60), 2)
        return led

    truth, seen = history(), history()             # what happened, and what was written down
    if world == "gaps":
        bills = {b.name for b in HOME.bills}
        for seq, cat in seen.db.execute("SELECT seq, category FROM live WHERE kind='expense'").fetchall():
            if cat not in bills and rng.random() < .15:
                seen.void(seq, today)
    for led in (truth, seen):
        led.count("cash", 0, today)
        led.count("bank", opening, today)
    f = simulate(seen.snapshot(today, HOME), HOME, paths=300, seed=seed)

    live(truth, HOME, today + timedelta(1), HORIZON - 1, rng, thrift * (1.15 if world == "prices" else 1))
    if world in ("surprises", "sudden"):
        surprise(truth, rng, today + timedelta(1), 3)
    real = [sum(truth.balances(d).values()) for d in f.dates]
    charge = [(settle_date(d, HOME.card_day) - today).days for d in f.dates]
    last = next(i for i in range(HORIZON) if i == HORIZON - 14 or charge[i] >= HORIZON - 7)

    def fine(line, i):                             # buy on day i: never below zero from then on
        return min(line[i:]) >= 0 and min(line[charge[i]:]) >= amount

    first = lambda ok: next((i for i in range(last) if ok(i)), None)
    middle, best = [b[1] for b in f.band], first(lambda i: fine(real, i))
    says = {"balance": 0 if opening >= amount else None,
            "average plan": first(lambda i: fine(middle, i)),
            "ofek": first(lambda i: f.spare(i) >= amount)}
    kept = f.earliest(amount, RESERVE)
    says["ofek + reserve"] = kept and (kept - today).days
    band = sum(lo <= r <= hi for r, (lo, _, hi) in zip(real[1:], f.band[1:])) / (HORIZON - 1)
    return {name: (day, day is not None and not fine(real, day), best) for name, day in says.items()}, band


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=240)
    p.add_argument("--first-seed", type=int, default=500_000)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--check", action="store_true", help="fail if the promise breaks in the steady world")
    a = p.parse_args()
    with ProcessPoolExecutor(a.workers) as pool:
        for world, what in WORLDS.items():
            jobs = [(s, world) for s in range(a.first_seed, a.first_seed + a.n)]
            rows = list(pool.map(one, jobs, chunksize=8))
            print(f"{world}: {what}. 80% band held {sum(b for _, b in rows) / a.n:.0%}")
            print("  adviser          said a date   then overdraft   said no, but it was possible")
            for name in ADVISERS:
                got = [r[name] for r, _ in rows]
                bad = [b for day, b, _ in got if day is not None]
                missed = sum(day is None and best is not None for day, _, best in got)
                print(f"  {name:14} {len(bad) / a.n:9.0%} {sum(bad) / max(1, len(bad)):14.0%}"
                      f" {missed / a.n:17.0%}")
            print()
            ours = [b for r, _ in rows for day, b, _ in [r["ofek"]] if day is not None]
            if a.check and world == "steady" and sum(ours) / max(1, len(ours)) > .15:
                raise SystemExit("more than 15% of the advice ended in overdraft")


if __name__ == "__main__":
    main()
