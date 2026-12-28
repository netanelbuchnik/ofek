"""The one place that says what a model may do. The agent and the MCP server both use it."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Callable

from .forecast import Scenario, simulate
from .model import Household
from .store import Ledger

TYPES = {"number": (int, float), "integer": int, "string": str}


class ToolError(ValueError):
    """A mistake the model can read and correct."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: dict
    run: Callable[..., dict]
    required: tuple[str, ...] = ()
    writes: bool = False

    @property
    def schema(self) -> dict:
        return {"type": "object", "properties": self.properties,
                "required": list(self.required), "additionalProperties": False}

    def check(self, args) -> dict:
        if not isinstance(args, dict):
            raise ToolError("arguments must be an object")
        for name in self.required:
            if name not in args:
                raise ToolError(f"missing argument: {name}")
        for name, value in args.items():
            rule = self.properties.get(name)
            if rule is None:
                raise ToolError(f"unknown argument: {name}")
            if isinstance(value, bool) or not isinstance(value, TYPES[rule["type"]]):
                raise ToolError(f"{name} must be a {rule['type']}")
            if "minimum" in rule and not rule["minimum"] <= value <= rule["maximum"]:
                raise ToolError(f"{name} must be between {rule['minimum']} and {rule['maximum']}")
            if "enum" in rule and value not in rule["enum"]:
                raise ToolError(f"{name} must be one of {rule['enum']}")
        return args


def shekels(agorot: float) -> int:
    return round(agorot / 100)


def percent(p: float) -> int:
    """Never claim certainty: 600 simulated futures cannot show 0% or 100%."""
    return min(99, max(1, round(p * 100)))


class Toolbox:
    def __init__(self, ledger: Ledger, home: Household, today: date):
        self.ledger, self.home, self.today = ledger, home, today
        amount = {"type": "number", "minimum": 1, "maximum": 10_000_000, "description": "in shekels"}
        self.tools = {t.name: t for t in (
            Tool("get_status", "Balances, money that is safe to spend, odds of 92 days without "
                 "overdraft, the largest unplanned expense that would still be safe, and the tightest "
                 "day ahead.", {}, self._status),
            Tool("earliest_purchase", "First date a one-time purchase is safe: at least 85% of "
                 "simulated futures stay above zero. The simulation knows only the kinds of expense already "
                 "seen; keep_reserve leaves money aside for surprises.",
                 {"amount": amount, "keep_reserve": amount}, self._earliest, ("amount",)),
            Tool("what_if", "Odds of 92 days without overdraft after a change. Combine changes freely.", {
                "purchase": amount,
                "purchase_in_days": {"type": "integer", "minimum": 0, "maximum": 77},
                "extra_work_days_per_month": {"type": "integer", "minimum": 0, "maximum": 15},
                "daily_spending_change_pct": {"type": "number", "minimum": -90, "maximum": 200},
            }, self._what_if),
            Tool("spending_by_category", "Spending in the last 30 days next to the 30 days before.",
                 {}, self._spending),
            Tool("add_expense", "Record an expense that already happened today. The person is asked "
                 "to approve it first.", {
                     "amount": amount, "category": {"type": "string"},
                     "pay": {"type": "string", "enum": ["card", "bank", "cash"]},
                 }, self._add, ("amount", "category", "pay"), writes=True),
        )}

    def call(self, name: str, args) -> str:
        tool = self.tools.get(name)
        if tool is None:
            raise ToolError(f"unknown tool: {name}")
        return json.dumps(tool.run(**tool.check(args)), ensure_ascii=False)

    def _forecast(self, scenario=Scenario()):
        return simulate(self.ledger.snapshot(self.today, self.home), self.home, scenario)

    def _status(self):
        f, b = self._forecast(), self.ledger.balances(self.today)
        low = f.band[f.tightest]
        return {"today": self.today.isoformat(), "bank": shekels(b["bank"]), "cash": shekels(b["cash"]),
                "card_not_charged_yet": shekels(sum(self.ledger.pending(self.today).values())),
                "safe_to_spend_now": shekels(f.spare()),
                "surprise_it_can_absorb": shekels(max(0, f.cushion)), "odds_no_overdraft_pct": percent(f.odds),
                "tightest_day": {"date": f.dates[f.tightest].isoformat(),
                                 "cautious": shekels(low[0]), "likely": shekels(low[1])},
                "based_on_real_habits": f.learned}

    def _earliest(self, amount, keep_reserve=0):
        d = self._forecast().earliest(round(amount * 100), round(keep_reserve * 100))
        return {"possible": d is not None, "date": d and d.isoformat(),
                "days_from_now": d and (d - self.today).days}

    def _what_if(self, purchase=0, purchase_in_days=0, extra_work_days_per_month=0,
                 daily_spending_change_pct=0):
        if extra_work_days_per_month and not self.home.paid_by_day:
            raise ToolError("this household has a fixed salary, extra work days change nothing")
        f = self._forecast(Scenario(round(purchase * 100), purchase_in_days,
                                    extra_work_days_per_month, 1 + daily_spending_change_pct / 100))
        if purchase and not f.covers(purchase_in_days):
            raise ToolError("the card charge for this purchase comes after the 92-day forecast ends, "
                            "so its effect is unknown; try an earlier day")
        return {"odds_no_overdraft_pct": percent(f.odds), "odds_before_pct": percent(self._forecast().odds),
                "surprise_it_can_absorb": shekels(max(0, f.cushion))}

    def _spending(self):
        return {"categories": [{"category": c, "last_30_days": shekels(a), "previous_30_days": shekels(b)}
                               for c, a, b in self.ledger.trend(self.today)]}

    def _add(self, amount, category, pay):
        for bill in self.home.bills:               # this category marks the month's bill as paid
            if category == bill.name and amount * 100 < bill.amount / 2:
                raise ToolError(f"{category} is a monthly bill of {shekels(bill.amount)}; "
                                "use another category for a smaller expense")
        try:
            self.ledger.expense(round(amount * 100), self.today, category[:40], pay,
                                card_day=self.home.card_day)
        except ValueError as e:
            raise ToolError(str(e)) from e
        return {"recorded": True}
