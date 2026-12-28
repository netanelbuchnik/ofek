import json
import random
import shutil
import subprocess
import unittest
from datetime import date, timedelta
from pathlib import Path

from ofek.forecast import Scenario, simulate
from ofek.model import Bill, Household, Snapshot, settle_date
from ofek.store import Ledger

D = date
FIXED = Household(income=800000, income_day=1, monthly_spend=0, card_day=10, started=D(2027, 1, 1),
                  bills=(Bill("rent", 300000, 5), Bill("insurance", 20000, 20, card=True)))


class Calendar(unittest.TestCase):
    def test_card_settlement(self):
        for bought, day, want in ((D(2027, 1, 9), 10, D(2027, 1, 10)), (D(2027, 1, 10), 10, D(2027, 2, 10)),
                                  (D(2027, 1, 31), 31, D(2027, 2, 28)), (D(2026, 12, 20), 2, D(2027, 1, 2))):
            self.assertEqual(settle_date(bought, day), want)


class LedgerRules(unittest.TestCase):
    def test_sql_balance_equals_a_plain_replay(self):
        """The window-function query against the obvious slow way, on 60 random histories."""
        for seed in range(60):
            rng, led, log, seqs = random.Random(seed), Ledger(), [], []
            for _ in range(80):
                on, acc = D(2027, 1, 1) + timedelta(rng.randrange(60)), rng.choice(("bank", "cash"))
                amount, kind = rng.randrange(1, 90000), rng.choice(("count", "income", "bank", "card", "void"))
                if kind == "void" and seqs:
                    s = seqs.pop(rng.randrange(len(seqs)))
                    led.void(s, on)
                    log = [e for e in log if e[2] != s]
                    continue
                if kind == "count":
                    s = led.count(acc, amount, on)
                    log.append((on, 1, s, acc, amount, True))
                elif kind == "card":
                    s = led.expense(amount, on, "x", "card", card_day=10)
                    log.append((settle_date(on, 10), 0, s, "bank", -amount, False))
                elif kind == "bank":
                    s = led.expense(amount, on, "x", acc)
                    log.append((on, 1, s, acc, -amount, False))
                else:
                    s = led.income(amount, on, account=acc)
                    log.append((on, 1, s, acc, amount, False))
                seqs.append(s)
            for today in (D(2027, 1, 15), D(2027, 2, 10), D(2027, 4, 1)):
                want = {"bank": 0, "cash": 0}
                for on, _, _, acc, amount, is_count in sorted(log):
                    if on <= today:
                        want[acc] = amount if is_count else want[acc] + amount
                self.assertEqual(led.balances(today), want, (seed, today))

    def test_append_only(self):
        led = Ledger()
        s = led.count("bank", 100, D(2027, 1, 1))
        for sql in ("UPDATE entries SET amount = 5", "DELETE FROM entries",
                    "REPLACE INTO entries(seq,kind,account,amount,occurred_on,settles_on)"
                    " VALUES (1,'count','bank',9,'2027-01-01','2027-01-01')"):
            with self.assertRaises(Exception):
                led.db.execute(sql)
        led.void(s, D(2027, 1, 1))
        with self.assertRaises(Exception):
            led.void(s, D(2027, 1, 1))

        self.assertEqual(led.balances(D(2027, 1, 1))["bank"], 0)

    def test_only_a_live_single_row_can_be_voided(self):
        led, day = Ledger(), D(2027, 1, 1)
        v = led.void(led.count("bank", 100, day), day)
        led.move(500, day, "bank", "cash")
        for seq in (v, v + 1, 999):                # a void, half a move, nothing
            with self.assertRaises(ValueError):
                led.void(seq, day)
        self.assertEqual(sum(led.balances(day).values()), 0)

    def test_days_without_spending_count(self):
        led = Ledger()
        led.expense(3000, D(2027, 1, 1), "food")
        led.expense(9900, D(2027, 1, 5), "rent")
        snap = led.snapshot(D(2027, 1, 10), FIXED)
        self.assertEqual([a for _, a in snap.daily_spend], [3000] + [0] * 9)


class Forecasting(unittest.TestCase):
    snap = Snapshot(D(2027, 1, 2), 510000)

    def test_known_answers(self):
        f = simulate(self.snap, FIXED)
        at = lambda *d: f.band[f.dates.index(D(*d))][1]
        self.assertEqual([at(2027, 1, 4), at(2027, 1, 5), at(2027, 2, 1), at(2027, 2, 10)],
                         [510000, 210000, 1010000, 690000])
        self.assertEqual((f.odds, f.spare()), (1.0, 210000))

    def test_earliest_is_exact(self):
        """Buying on the date keeps 85% of futures positive; one day sooner does not."""
        f = simulate(self.snap, FIXED)
        i = f.dates.index(f.earliest(500000))
        self.assertGreaterEqual(simulate(self.snap, FIXED, Scenario(500000, i)).odds, .85)
        self.assertLess(simulate(self.snap, FIXED, Scenario(500000, i - 1)).odds, .85)

    def test_a_reserve_is_really_kept(self):
        """A surprise as big as the reserve, on any day after the purchase, still ends well."""
        f = simulate(self.snap, FIXED)
        plain, kept = f.earliest(500000), f.earliest(500000, 200000)
        self.assertGreater(kept, plain)
        i, charged = f.dates.index(kept), settle_date(kept, FIXED.card_day)
        line = [b[1] - 500000 * (d >= charged) for d, b in zip(f.dates, f.band)]
        self.assertGreaterEqual(min(line[i:]), 200000)

    def test_nothing_is_safe_while_an_overdraft_is_coming(self):
        """Rent on the 5th fails; a card purchase now is charged on the 10th, after the salary."""
        home = Household(900000, 7, 0, (Bill("rent", 300000, 5),), card_day=10, started=D(2027, 1, 1))
        f = simulate(Snapshot(D(2027, 1, 2), 100000), home)
        self.assertEqual((f.odds, f.spare(), f.earliest(10000)), (0, 0, D(2027, 1, 7)))

    def test_changes_push_the_right_way_and_repeat(self):
        home = Household(50000, 10, 300000, FIXED.bills, days_low=8, days_high=16, card_day=10, deduction_pct=10,
                         started=D(2027, 1, 1))
        odds = lambda **k: simulate(Snapshot(D(2027, 1, 2), 460000), home, Scenario(**k)).odds
        base = odds()
        self.assertTrue(0 < base < 1)
        self.assertGreater(odds(extra_work_days=4), base)
        self.assertGreater(odds(spend_factor=.7), base)
        self.assertLess(odds(purchase=80000), base)
        self.assertEqual(odds(), base)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_same_answers_as_the_browser_engine(self):
        """The web app has its own JavaScript engine. Both must agree, or one of them is wrong."""
        js = """const src=require('fs').readFileSync(process.argv[1],'utf8').replace('N=600','N=6000');
        const E=new Function(src+';return E')();
        const mk=(o,b,sp,inc)=>E.simulate([{type:'count',acc:'bank',amount:o,date:'2027-01-01',at:1}],
          {start:'2027-01-01',inc,bills:b,card:10,spend:sp,tithe:10},'2027-01-02');
        const B=[{n:'a',a:3000,day:5,pay:'bank'},{n:'b',a:200,day:20,pay:'card'},{n:'c',a:90,day:31,pay:'card'}];
        const f=mk(5100,B,0,{type:'fixed',a:8000,day:1}),g=mk(4600,[{n:'rent',a:3000,day:5,pay:'bank'}],3000,{type:'day',a:500,lo:8,hi:16,day:10});
        console.log(JSON.stringify({days:[[3000,0],[3000,2000],[5000,1000]].map(a=>f.earliest(...a)),exact:f.band.map(b=>b[1]),band:g.band,odds:g.ok}))"""
        engine = Path(__file__).parents[1] / "web" / "engine.js"
        got = json.loads(subprocess.run(["node", "-e", js, str(engine)], capture_output=True,
                                        text=True, check=True).stdout)
        home = Household(800000, 1, 0, (Bill("a", 300000, 5), Bill("b", 20000, 20, True),
                                        Bill("c", 9000, 31, True)), card_day=10, deduction_pct=10,
                         started=D(2027, 1, 1))
        same = simulate(self.snap, home)
        self.assertEqual([same.dates.index(same.earliest(a, b)) for a, b in
                          ((300000, 0), (300000, 200000), (500000, 100000))], got["days"])
        for (_, p50, _), want in zip(same.band, got["exact"], strict=True):
            self.assertAlmostEqual(p50 / 100, want, places=4)
        rnd = Household(50000, 10, 300000, (Bill("rent", 300000, 5),), days_low=8, days_high=16, card_day=10, deduction_pct=10,
                        started=D(2027, 1, 1))
        f = simulate(Snapshot(D(2027, 1, 2), 460000), rnd, paths=6000)
        self.assertTrue(.05 < f.odds < .95, f.odds)              # otherwise the next line proves little
        self.assertAlmostEqual(f.odds, got["odds"], delta=.03)
        gaps = [a / 100 - b for mine, theirs in zip(f.band, got["band"], strict=True)
                for a, b in zip(mine, theirs)]
        self.assertLess(max(map(abs, gaps)), 300)                # sampling noise
        self.assertLess(abs(sum(gaps) / len(gaps)), 80)          # but no systematic difference


if __name__ == "__main__":
    unittest.main()
