# Relay

Relay is a local order-cancellation and refund-recovery simulation. Phase 2 uses independent SQLite files for the order transaction and the simulated provider ledger. The scripted R07 case approves the white keyboard in order O7 for 250000 paise.

## Run on Windows

From the repository root with Python 3.11:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m relay.demo seed
.\.venv\Scripts\python -m relay.demo run
.\.venv\Scripts\python -m relay.demo resume
.\.venv\Scripts\python -m relay.demo resume
.\.venv\Scripts\python -m pytest -q
```

Seed creates local/R07 and refuses to overwrite an existing scenario. For another run, pass the same fresh --directory path to each demo command. An unused Phase 1 fixture can start directly with run.

On its first run, R07 intentionally exits with code 73 after the provider commits and before it returns a receipt. At that point orders.db contains a cancelled W1 and one pending operation. provider.db contains one receipt. Both resumes report completion with the same receipt ID. B1 stays unchanged. The subprocess acceptance test inspects both files before the first resume and after each resume.

## Recovery rules

Cancellation and its pending refund operation commit together. A case can recover its operation using its stored offer. The provider binds each operation key to one line and amount. Recovery looks up that key before spending either of its two durable submission reservations. A matching receipt completes the refund even after both reservations are spent. An unavailable lookup, mismatched receipt or exhausted budget with no receipt leaves the cancellation in place and reports “refund pending review”.

This phase uses one recovery driver per case and a scripted customer decision. Separate cases can race for the same line. The simulated provider retains its keys and exposes committed receipts immediately. Graph checkpoints and interactive approval belong to Phase 3.

## Checkpointed CLI

Run creates the scenario if needed. Each case has a persistent SQLite checkpoint thread. Use a fresh directory for a new run. To pause for a human decision:

```powershell
python -m relay.demo run --interactive --directory local/manual
python -m relay.demo inspect --directory local/manual
python -m relay.demo resume --directory local/manual --decision approve --offer-id DISPLAYED_ID
```

Use reject to decline. Resume without a decision displays the pending offer or continues interrupted execution. Inspect reads order and ledger evidence. RELAY_CUSTOMER selects the simulated session customer (default C7).

## Bounded interpretation

Use --request with run to enter a cancellation. An ambiguous request pauses before an offer. Resume with --choice W1 (or another displayed line ID), inspect the new offer, then approve its ID. The resolver supports a line ID or item type with optional color. The CLI requires human approval for custom requests and local-model runs.

For Ollama, set MODEL_URL to the server base URL and MODEL_ID to an installed model, then pass --model local. The first structured model turn requests the customer-scoped lookup. A later proposal must agree with the deterministic resolver. Four model turns, four lookups, one malformed-output retry and a 45-second request timeout bound execution. The scripted adapter is the offline default.
