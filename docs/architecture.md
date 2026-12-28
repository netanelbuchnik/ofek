# Architecture

One rule shapes the system: **the model picks tools and words, code produces numbers.**
A request goes question → model → tool call → checked arguments → snapshot from SQL → simulation →
JSON → model → answer → number check → person.

## 1. The ledger is append-only

Rows are never changed; a mistake is voided by a new row, and database triggers enforce it. The
balance at any past date can be recomputed, and an AI-made entry can always be traced and reversed.
Cost: every read filters voided rows. For one household this is nothing; for many, store a daily balance.

People do not log everything, so a `count` row ("I looked, there is X") resets the balance. The query
takes the latest count per account and adds what settled later. Card purchases carry two dates: when
they happened (for habits) and when they are charged (for the balance).

A test replays 60 random histories the slow, obvious way and compares every balance with the SQL.

## 2. Simulation, not a language model or a neural network

The question is about a probability, and there are about 60 days of history per person. That is too
little to train on and enough to resample. Simulation also answers "what if" by changing an input,
and gives the same answer twice. A language model asked for the odds would give a plausible number.

## 3. "Safe" means the rest of the period, not the day

A purchase is safe on a day if at least 85% of futures stay above zero **from its charge date to the
end**. That is the 15th percentile of each path's future minimum. One backward pass gives it for all
days, so finding the earliest date needs no further simulations. If an overdraft is likely before the
charge anyway, nothing is called safe, even though the purchase would not be its cause. The test checks the date is exact:
one day sooner fails.

## 4. The forecast has to know what it does not know

The first engine looked right and passed its tests. Calibration showed its 80% band held only 59%.

| Version | 80% band held | Brier |
|---|---|---|
| Resample past days | 59% | 0.021 |
| + each future resamples the history first | 66% | 0.020 |
| + "15 to 21 days" read as usual, not as a hard limit | 79% | 0.021 |

Resampling days covers which day comes next. It does not cover that the 60 days seen may be untypical,
and that error does not average out: it grows with time. Note the Brier score did not move. It only
scores the overdraft question, where most households are clear cases, so one metric would have hidden
the fault. (200 households, seeds not used while tuning. The final engine on 240: 79%, Brier 0.020.)

## 5. Good odds are not yet good advice

Calibration asks whether the probabilities are true. `evals/decisions.py` asks what happens to people who
follow them, next to two simple rules, in five worlds. Four of them break an assumption of the model.
(480 households per world. The README has the table; the fifth world, 15% of past purchases never logged,
gives 11% overdrafts against 35% for the average plan.)

- Surprises that already happened are learned: resampling the history carries them forward. 6% overdraft.
- Surprises that never happened cannot be learned: 31%, and the 80% band held only 50%. More simulations
  would not help, because the missing thing is not in the data.

So the tools now say how large an unplanned expense would still be safe, and a purchase can be planned with
money kept aside. With 3,000 aside the 31% becomes 9%. The person chooses the amount, because the cost is
real: in the steady world the share told no for nothing rises from 21% to 36%. A hidden default would have
made the numbers here look better by fitting the model to surprises that I invented.

## 6. The agent loop is written by hand

An SDK runner is shorter. This loop has three things inside it: a person approves writes, every step is
traced, and the answer is checked. Any number that appears in no tool result is sent back once, then
shown with a warning. The check is simple and has gaps: it cannot see a real number used in the wrong
place, and it rejects correct sums. Asking a second model to judge would catch more and cost a call.

## 7. One toolbox, two doors

The agent and the MCP server share schemas, argument checks and code. The MCP server offers only read
tools, because it has no way to ask the person. Permission is a property of the tool, not of the prompt.

No RAG: the relevant data is small and structured, and SQL returns it exactly. Search over documents
would become useful with bank letters or contracts.

## 8. Two engines

The web app must work offline with data that stays in the browser, so it has its own JavaScript engine.
The price is duplicate logic. One test runs both on the same households and requires equal results
where nothing is random and close results elsewhere.

## If this served 100,000 households

- Postgres with a household id on each row and row-level security; the ledger design stays.
- Simulation is pure and independent per household: run it in stateless workers, cache by
  (ledger position, date), recompute when a row is added. It takes roughly 0.2 seconds in Python, so vectorise first.
- Rate limits and a cost budget per household for the model; the forecast works when the model is down.
- Log predictions and score them against what happened. That replaces simulated calibration.
