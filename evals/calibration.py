"""When Ofek says 80%, does it happen 80% of the time?

Invents households, forecasts each one, then lets 92 more days really happen and compares.
Each household spends differently from what it told us at setup, as people do.
"""
import argparse
import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date, timedelta

from ofek.demo import HOME, live
from ofek.forecast import HORIZON, calibration, simulate
from ofek.store import Ledger

START = date(2026, 9, 1)


def one(seed: int):
    rng = random.Random(seed)
    first = START + timedelta(rng.randrange(28))
    today, led = first + timedelta(75), Ledger()
    thrift = rng.uniform(.75, 1.3)
    led.count("bank", 0, first)
    live(led, HOME, first + timedelta(1), 75, rng, thrift)
    led.count("cash", 0, today)
    led.count("bank", int(rng.uniform(250000, 1100000)), today)
    snap = led.snapshot(today, HOME)
    learned = simulate(snap, HOME, paths=300, seed=seed)
    setup = simulate(replace(snap, daily_spend=()), HOME, paths=300, seed=seed)
    live(led, HOME, today + timedelta(1), HORIZON - 1, rng, thrift)
    real = []
    for i in range(HORIZON):
        real.append(sum(led.balances(today + timedelta(i)).values()))
    ok = min(real) >= 0
    inside = lambda f: sum(lo <= r <= hi for r, (lo, _, hi) in zip(real[1:], f.band[1:])) / (HORIZON - 1)
    return (learned.odds, ok, inside(learned)), (setup.odds, ok, inside(setup))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=240)
    p.add_argument("--first-seed", type=int, default=100_000, help="not the seeds used while tuning")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--max-brier", type=float, default=None)
    a = p.parse_args()
    with ProcessPoolExecutor(a.workers) as pool:
        rows = list(pool.map(one, range(a.first_seed, a.first_seed + a.n), chunksize=8))
    base = sum(r[0][1] for r in rows) / a.n
    print(f"{a.n} households, {base:.0%} really stayed out of overdraft\n")
    for name, k in (("learned habits", 0), ("setup guess only", 1)):
        table, brier = calibration([r[k][:2] for r in rows])
        print(f"{name}: Brier {brier:.3f} (always saying {base:.0%} scores {base * (1 - base):.3f}), "
              f"P10-P90 band held {sum(r[k][2] for r in rows) / a.n:.0%} (target 80%)")
        print("  said   came true   households")
        for n, said, happened in table:
            print(f"  {said:4.0%}   {happened:6.0%}      {n:6d}")
        print()
        if k == 0 and a.max_brier and brier > a.max_brier:
            raise SystemExit(f"Brier {brier:.3f} is worse than {a.max_brier}")


if __name__ == "__main__":
    main()
