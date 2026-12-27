import json
import subprocess
import sys
import unittest
from datetime import date
from types import SimpleNamespace as NS

from ofek.agent import Agent, AgentStopped, invented_numbers
from ofek.demo import household
from ofek.tools import Toolbox, ToolError

TODAY = date(2027, 1, 20)


def script(*turns):
    """A stand-in for the model that plays fixed turns and records what it was sent."""
    turns, sent = list(turns), []

    def create(**kw):
        sent.append(json.loads(json.dumps(kw["messages"], default=vars)))
        t = turns.pop(0)
        t = t(sent) if callable(t) else t
        if isinstance(t, str):
            return NS(stop_reason="end_turn", content=[NS(type="text", text=t)])
        if isinstance(t, NS):
            return t
        return NS(stop_reason="tool_use", content=[
            NS(type="tool_use", id=f"c{i}", name=n, input=a) for i, (n, a) in enumerate(t)])
    create.sent = sent
    return create


class AgentLoop(unittest.TestCase):
    def setUp(self):
        self.box = Toolbox(*household(TODAY), TODAY)

    def test_parallel_calls_return_in_one_message(self):
        c = script([("get_status", {}), ("earliest_purchase", {"amount": 2400})], "Fine.")
        a = Agent(self.box, c).ask("Can I buy a 2400 laptop?")
        self.assertEqual([s.tool for s in a.steps], ["get_status", "earliest_purchase"])
        self.assertEqual([r["tool_use_id"] for r in c.sent[1][-1]["content"]], ["c0", "c1"])

    def test_bad_arguments_go_back_as_errors(self):
        c = script([("earliest_purchase", {"amount": -5})], [("earliest_purchase", {"cost": 5})],
                   [("drop_table", {})], "Sorry.")
        a = Agent(self.box, c).ask("?")
        self.assertEqual([s.ok for s in a.steps], [False] * 3)
        self.assertTrue(c.sent[-1][-1]["content"][0]["is_error"])

    def test_invented_number_is_sent_back_once(self):
        a = Agent(self.box, script([("get_status", {})], "You have 123,456.", "I cannot tell.")).ask("?")
        self.assertTrue(a.grounded)
        b = Agent(self.box, script([("get_status", {})], "You have 123,456.", "Yes, 123,456.")).ask("?")
        self.assertEqual((b.grounded, b.invented), (False, ["123,456"]))

    def test_writes_need_a_person(self):
        call = [("add_expense", {"amount": 18, "category": "food", "pay": "cash"})]
        before = self.box.ledger.balances(TODAY)["cash"]
        self.assertFalse(Agent(self.box, script(call, "No.")).ask("?").steps[0].ok)
        self.assertEqual(self.box.ledger.balances(TODAY)["cash"], before)
        Agent(self.box, script(call, "Done."), approve=lambda *_: True).ask("?")
        self.assertEqual(self.box.ledger.balances(TODAY)["cash"], before - 1800)

    def test_refusal_and_runaway_loops_stop(self):
        cut = NS(stop_reason="max_tokens", content=[NS(type="tool_use", id="x", name="add_expense", input={})])
        for turns in ([cut], [[("get_status", {})]] * 9):
            with self.assertRaises(AgentStopped):
                Agent(self.box, script(*turns)).ask("?")

    def test_number_check(self):
        ev = '{"date": "2027-02-02", "bank": 5183, "odds": 95}'
        self.assertEqual(invented_numbers("On 2.2 you have about 5,180, odds 95%", ev), [])
        self.assertEqual(invented_numbers("On 3.2 you have 6,000", ev), ["3.2", "6,000"])


class Tools(unittest.TestCase):
    def test_a_purchase_charged_after_the_forecast_is_not_called_safe(self):
        box = Toolbox(*household(TODAY), TODAY)
        with self.assertRaises(ToolError):
            box.call("what_if", {"purchase": 500000, "purchase_in_days": 77})
        self.assertEqual(json.loads(box.call("what_if", {"purchase": 500000, "purchase_in_days": 20}))
                         ["odds_no_overdraft_pct"], 1)

    def test_a_small_expense_cannot_mark_a_bill_as_paid(self):
        day = date(2027, 1, 8)                     # utilities, 520, are due on the 12th
        box = Toolbox(*household(day), day)
        with self.assertRaises(ToolError):
            box.call("add_expense", {"amount": 1, "category": "utilities", "pay": "cash"})
        box.call("add_expense", {"amount": 540, "category": "utilities", "pay": "bank"})

    def test_the_demo_makes_sense_on_any_date(self):
        for day in (date(2026, 12, 30), date(2027, 2, 28), date(2027, 6, 1), date(2027, 10, 11)):
            box = Toolbox(*household(day), day)
            self.assertIn(json.loads(box.call("get_status", {}))["odds_no_overdraft_pct"], range(86, 100))

    def test_command_line_errors_are_one_line(self):
        for amount in ("abc", "-5", "nan"):
            r = subprocess.run([sys.executable, "-m", "ofek", "buy", amount], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stderr.count("\n"), r.stderr[:6]), (1, 1, "error:"))


class Mcp(unittest.TestCase):
    def test_broken_messages_do_not_end_the_session(self):
        call = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":%s}'
        bad = [call % "[1]", call % '{"name":[]}', call % '{"name":"\\ud800"}', "[" * 200000,
               '{"id":' + "9" * 5000 + "}", "5"]
        out = subprocess.run([sys.executable, "-m", "ofek", "mcp"], capture_output=True, text=True,
                             encoding="utf-8", check=True,
                             input="\n".join(bad) + '\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n').stdout
        r = [json.loads(x) for x in out.splitlines()]
        self.assertEqual(len(r), len(bad) + 1)
        self.assertTrue(all("error" in x for x in r[:-1]))
        self.assertEqual(r[-1], {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_a_real_session_over_stdio(self):
        ask = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
               {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
               {"id": 3, "method": "tools/call", "params": {"name": "earliest_purchase", "arguments": {"amount": 900}}},
               {"id": 4, "method": "tools/call", "params": {"name": "add_expense", "arguments": {}}},
               {"id": 5, "method": "tools/call", "params": {"name": "what_if", "arguments": {"purchase": "x"}}},
               {"id": 6, "method": "nope"}]
        lines = "\n".join(json.dumps({"jsonrpc": "2.0"} | m) for m in ask) + "\nnot json\n"
        out = subprocess.run([sys.executable, "-m", "ofek", "mcp"], input=lines, capture_output=True,
                             text=True, encoding="utf-8", check=True).stdout
        r = [json.loads(x) for x in out.splitlines()]
        self.assertEqual([x["id"] for x in r], [1, 2, 3, 4, 5, 6, None])
        self.assertEqual({t["name"] for t in r[1]["result"]["tools"]},
                         {"get_status", "earliest_purchase", "what_if", "spending_by_category"})
        self.assertIn("possible", r[2]["result"]["content"][0]["text"])
        self.assertEqual((r[3]["error"]["code"], r[4]["result"]["isError"], r[5]["error"]["code"]),
                         (-32602, True, -32601))


if __name__ == "__main__":
    unittest.main()
