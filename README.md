# Ofek

Will this household stay out of overdraft for the next 92 days, and when is a purchase safe?
Ofek answers with a probability, and an AI agent explains it without being allowed to invent a number.

**Measured, not claimed:** on 240 simulated households the engine had never seen, its 80% band
held the real balance 79% of the time. The first version held it 59%. [How that was found and fixed](docs/architecture.md#4-the-forecast-has-to-know-what-it-does-not-know).

**Does the advice help?** 480 simulated households asked when to buy something. Share that went into
overdraft after following each adviser:

| | Enough in the bank today | Average plan | Ofek | Ofek, 3,000 kept aside |
|---|---|---|---|---|
| Life goes on as before | 67% | 17% | **3%** | 0% |
| Prices rise 15% | 70% | 28% | **9%** | 0% |
| Surprise expenses, some already seen | 75% | 34% | **6%** | 0% |
| Surprise expenses, none seen before | 75% | 52% | **31%** | 9% |

Caution has a price: in the first row Ofek told 21% of households no although a purchase would have
worked, against 6% for the average plan. [What this showed](docs/architecture.md#5-good-odds-are-not-yet-good-advice).

```mermaid
flowchart LR
  CLI[Command line] --> A[Agent loop]
  A <--> M[Claude]
  C[Any MCP client] --> S[MCP server]
  A --> T[Toolbox: schemas, checks, permissions]
  S -->|read tools only| T
  T --> F[Monte Carlo forecast]
  T --> L[(SQLite ledger, append-only)]
  L -->|snapshot| F
  W[Web app, own JS engine] -.same answers, tested.- F
```

## Run it

Python 3.12. The engine, MCP server and tests need no packages. All data is an invented household.

```sh
python -m ofek status
python -m ofek buy 2400
python -m unittest                  # one test also needs Node
python -m evals.calibration         # said vs. came true, about 15 seconds on 6 cores
python -m evals.decisions --n 480   # is the advice better than simple rules
```

The agent needs `pip install anthropic` and credentials:
`ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`

```sh
python -m ofek ask "Can I buy a 2,400 laptop next month?"
```

As an MCP server, run from this folder: `python -m ofek mcp`. The web app is `web/index.html`; open it in a browser.

## Where to look

| File | What it shows |
|---|---|
| [`ofek/forecast.py`](ofek/forecast.py) | Simulation, bootstrap from real habits, uncertainty about the habits themselves |
| [`ofek/store.py`](ofek/store.py) | Append-only ledger, balance as one window-function query, recursive CTE |
| [`ofek/agent.py`](ofek/agent.py) | Tool loop, human approval for writes, check for invented numbers |
| [`ofek/mcp.py`](ofek/mcp.py) | MCP over stdio, written from the protocol |
| [`evals/calibration.py`](evals/calibration.py) | Whether 80% means 80% |
| [`evals/decisions.py`](evals/decisions.py) | Whether the advice beats simple rules, in five different worlds |
| [`docs/architecture.md`](docs/architecture.md) | Decisions, alternatives, limits |

## How it was built: directing an AI agent

I directed this project and an AI coding agent wrote the code. Working this way let one student take a
whole system, from database to web app, to a tested state quickly. Speed is only useful if the result
can be trusted, so the work around the agent matters more than the typing:

- **Clear boundaries.** The model picks tools and words, code produces numbers, a person approves writes.
- **Measure before believing.** The first forecast looked right and passed its tests. Measuring it showed
  an 80% band that held 59%; after the fix it holds 79%.
- **Passing tests are not the finish line.** With every test green, I asked for a full review. It found
  eight faults, the worst one calling a purchase safe while an overdraft was already likely. All were
  fixed, and new tests now guard against the main ones.
- **Decisions in writing.** [`docs/architecture.md`](docs/architecture.md) gives the reasons, the
  alternatives and the limits.
- **Checked on every change.** The tests and the calibration run automatically on each push.

## Limits

Everything was measured on simulated households, not on real bank data. A kind of expense that never
happened before is invisible to the forecast; keeping money aside helps, but does not remove the risk. The agent loop is tested
with a scripted model, not yet scored on live model answers. One household per database, no sign-in.
A forecast is an estimate, not financial advice.
