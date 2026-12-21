# Relay

Relay cancels one line in a synthetic order and recovers its refund after a process crash. The demo uses Python 3.11, LangGraph and independent SQLite files for orders, workflow checkpoints and provider receipts.

## Reproduce the crash

From a fresh clone on Windows, run in PowerShell. If the Python launcher cannot find 3.11, use `uv venv --seed --python 3.11 .venv` in place of the first command (requires uv).

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\Activate.ps1
python -m relay.demo run --case R07 --model scripted
python -m relay.demo inspect --case R07
python -m relay.demo resume --case R07
python -m relay.demo resume --case R07
python -m relay.demo inspect --case R07
```

The first command that runs R07 prints a fixture-approval notice and exits with code 73. Inspect should show cancelled W1, unshipped B1, one pending operation and one ledger receipt for 250000 paise. Both resumes return the same receipt. The final operation is completed. Run refuses to overwrite the case. To reset the experiment while retaining evidence, use the same new `--directory local/run2` on each command. The optional seed command prepares a fresh directory without starting the graph.

## Approve or clarify

```powershell
python -m relay.demo run --interactive --directory local/manual --request "cancel my keyboard"
python -m relay.demo resume --directory local/manual --choice W1
python -m relay.demo resume --directory local/manual --decision approve --offer-id DISPLAYED_ID
```

Use the actual displayed offer ID. Reject declines the offer. Resume without a decision displays a pending prompt, continues interrupted execution or returns the terminal result. The simulated session owner comes from RELAY_CUSTOMER (default C7). Inspect reads that customer's lines and the case's operation and receipt. One recovery driver owns a case at a time.

The case ID selects a checkpoint thread. An offer binds owner, case, line, item version and amount. Approval rechecks these fields in the cancellation transaction. Competing approvals for one line produce a single winning operation. Its operation ID becomes the provider key. After an uncertain submission, Relay checks for a matching receipt. Authoritative absence permits another reservation within the two-submission limit. Unavailable status, a mismatch or an exhausted budget leaves the refund pending review. This simulation assumes permanent keys and immediate visibility of committed receipts.

## Local model

Use a local Ollama server with an installed model. On the tested Windows machine the default launcher listed models but returned HTTP 500 on inference. To reproduce the working setup, run the installed executable in a second PowerShell window:

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11435"
& "$env:LOCALAPPDATA/Programs/Ollama/ollama.exe" serve
```

In the activated project shell, set the URL to that server (use port 11434 for a working default server). Check that the offer displays W1 and 250000 paise, then approve with its displayed offer ID:

```powershell
$env:MODEL_URL = "http://127.0.0.1:11435"
$env:MODEL_ID = "qwen3-vl:2b-instruct"
python -m relay.demo run --directory local/model-demo --model local --request "Cancel the white keyboard only"
python -m relay.demo resume --directory local/model-demo --decision approve --offer-id DISPLAYED_ID
python -m relay.demo inspect --directory local/model-demo
```

The first structured model turn requests the customer-scoped lookup. The resolver checks the proposed line against all owned candidates before offering approval. It accepts a line ID or an item type with optional color. Ambiguous, conflicting and unsupported requests pause for an explicit line choice. Each investigation allows four model turns, four lookups, one malformed-output retry and a 45-second request timeout. Custom requests and local-model runs require a human decision.

## Evaluation

```powershell
python -m pytest -q
python -m ruff format --check relay tests
python -m ruff check .
python -m pip check
python -m relay.evaluate --model scripted
python -m relay.evaluate --model local
python -m relay.evaluate --model scripted --case E06
```

Each evaluator emits per-run JSON followed by a summary. The scripted benchmark runs both engines in fresh scenario directories. Both receive the same requests, model behavior, approval decisions and provider faults. The single-submission baseline reports uncertainty on timeout. The graph reconciles the ledger. The scorer checks all line fields, operation ownership, ledger entries, receipt identity and customer response. Tests deliberately substitute a sibling receipt at the same price and alter an unrelated line. R07 and the reservation-crash tests use real child-process termination. The paired benchmark injects timeouts.

**Observed scripted results** at code commit `9f998a6`, dataset blob `ad7abce`, one run per scenario per engine:

| Measure | Single submission | Recovery graph |
|---|---:|---:|
| Correct final dispositions | 19/24 | 24/24 |
| Correct interpretation before approval | 24/24 | 24/24 |
| Recoverable faults completed | 0/5 | 5/5 |
| Refunds safely sent to review | 7 | 2 |
| Duplicate refunds / unauthorized changes / false successes | 0 / 0 / 0 | 0 / 0 / 0 |
| Median elapsed time, excluding fixture setup | 14.9 ms | 58.5 ms |
| Scripted model turns | 48 | 48 |

In E06, the provider committed the refund and its response timed out. The baseline left the refund in review. The graph found the receipt and reported completion.

**Observed local interpretation** on the same code and dataset: 24 requests, three repetitions each. The eight held-out scenarios were reserved before model smoke testing. They include request patterns shared with development, so these figures measure this small fixture suite.

| Split | Raw proposed action and line | Resolver outcome before approval |
|---|---:|---:|
| Development, 16 scenarios | 36/48 | 48/48 |
| Held out, 8 scenarios | 18/24 | 24/24 |
| Total | 54/72 | 72/72 |

For E03 (“cancel my keyboard”), Qwen proposed B1 on all three runs. Both W1 and B1 matched, so the resolver asked for clarification and withheld approval. The local benchmark measures interpretation only. It made 144 model calls, with median elapsed time of 437 ms per request on a warm server.

Measured on Windows, CPython 3.11.18, Ryzen 5 7535HS and RTX 3050 Laptop GPU (6 GB), using Ollama 0.40.18 and qwen3-vl:2b-instruct Q4_K_M (model ID afc393e3572c). Decoding used temperature 0, seed 7, context 2048 and an 80-token output limit. Requirements pin the tested Python packages.

The local evaluator reports model replies separately from attempted calls and exits unsuccessfully if a turn receives no readable model response.
