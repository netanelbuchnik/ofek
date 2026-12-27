# Ofek

Will this household stay out of overdraft for the next 92 days, and when is a purchase safe?
Ofek answers with a probability, and an AI agent explains it without being allowed to invent a number.

**Measured, not claimed:** on 240 simulated households the engine had never seen, its 80% band
held the real balance 79% of the time. The first version held it 59%. [How that was found and fixed](docs/architecture.md#4-the-forecast-has-to-know-what-it-does-not-know).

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
python -m unittest                  # 15 tests; one also needs Node
python -m evals.calibration         # said vs. came true, about 15 seconds on 6 cores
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
| [`docs/architecture.md`](docs/architecture.md) | Decisions, alternatives, limits |

## Limits

Calibration was measured on simulated households, not on real bank data. The agent loop is tested
with a scripted model, not yet scored on live model answers. One household per database, no sign-in.
A forecast is an estimate, not financial advice.

Built with an AI coding agent.
