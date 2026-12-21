# Relay

A local crash-recovery demo for order cancellations. Phase 1 seeds synthetic order O7 and specifies the R07 recovery contract. The order database is created during seeding. Provider and checkpoint files belong to later phases.

## Run on Windows

From the repository root with Python 3.11:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m relay.demo seed
.\.venv\Scripts\python -m pytest -q
```

Seed creates local/R07/orders.db and refuses to replace an existing directory. Use --directory with a fresh path to repeat. Tests use isolated temporary directories.

## Phase 1 acceptance

The seed test must pass. R07 is an intentionally failing acceptance test until Phase 2 implements cancellation and provider submission. Its run command starts from a seeded, unused fixture. The scripted driver must read the scenario input without exposing expected results to the workflow, approve the displayed offer only when its line and amount match, and terminate the process with exit code 73 immediately after the first provider commit. The parent inspects both databases before restarting. Each resume runs in a fresh interpreter and checks the customer response, operation, receipt and both lines.

Tested on Windows with CPython 3.11.18.
