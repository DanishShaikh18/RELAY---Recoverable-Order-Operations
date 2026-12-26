# Relay

Relay is a Python order operations demo built with LangGraph. It cancels an eligible order line and submits a simulated full refund. Its main scenario stops the process after the provider ledger records the refund but before Relay receives the response. On restart, Relay checks the ledger and completes the existing operation using the same provider key.

The demo seeds order O7 with a white keyboard (W1, 250000 paise) and a black keyboard (B1, 300000 paise). The scripted R07 run demonstrates one cancelled line, one refund receipt, an unchanged second line and recovery across process restarts.

## How it works

1. The customer requests cancellation of an order line.
2. Relay checks the customer-owned order and displays the selected line, amount and offer ID.
3. The customer approves or rejects the offer. Before cancellation, Relay checks the offer and item version again.
4. One SQLite transaction cancels the eligible line and saves a pending refund operation.
5. A separate simulated provider writes a ledger receipt using the operation ID as an idempotency key.
6. If the provider response is lost, Relay looks up that key after restart. A matching receipt completes the operation. If the provider status is unavailable or mismatched, the case goes to review.

Order records, the provider ledger and LangGraph checkpoints live in separate SQLite files. Refund submission has a two-attempt limit. Cancellation remains recorded when Relay cannot confirm the refund result.

## Run the crash demo

Use Python 3.11 and PowerShell from a fresh clone:

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\Activate.ps1
python -m relay.demo run --case R07 --model scripted
~~~

The run command intentionally exits with code 73 after the simulated provider commit. Inspect the saved state, then resume twice:

~~~powershell
python -m relay.demo inspect --case R07
python -m relay.demo resume --case R07
python -m relay.demo resume --case R07
python -m relay.demo inspect --case R07
~~~

At the crash, inspection shows W1 cancelled, B1 unshipped, a pending operation and one provider receipt for 250000 paise. Both resumes return the same receipt. The final inspection shows the operation completed.

Use a fresh --directory value, such as local/run2, for another scenario. Relay does not overwrite an existing case.

## Use a local model

Relay can use a local Ollama model to interpret a cancellation request. The model receives a read-only lookup scoped to the customer. Relay checks the proposed item against the order and asks for approval before making changes. Ambiguous or unsupported requests pause for a line choice.

Set the endpoint for your running Ollama server and an installed model ID:

~~~powershell
$env:MODEL_URL = "http://127.0.0.1:11434"
$env:MODEL_ID = "qwen3-vl:2b-instruct"
python -m relay.demo run --directory local/model-demo --model local --request "Cancel the white keyboard only"
~~~

Check the displayed line and amount. Approve using the offer ID printed by the command:

~~~powershell
python -m relay.demo resume --directory local/model-demo --decision approve --offer-id DISPLAYED_ID
python -m relay.demo inspect --directory local/model-demo
~~~

The local model is optional. The scripted crash demo runs without an inference server.

## Skills and tools used

- Python for the CLI, scenario runner and provider simulator
- LangGraph for persistent checkpoints, approval interrupts and case resumption
- SQLite for order transactions, the provider ledger and checkpoints
- Idempotency and ledger reconciliation for recovery after uncertain submissions
- Pydantic and deterministic validation for structured model proposals
- Ollama for local model inference
- Pytest and Ruff for tests, formatting and linting

## Evaluation

Run the checks and scripted benchmark from the repository root:

~~~powershell
python -m pytest -q
python -m ruff format --check relay tests
python -m ruff check .
python -m pip check
python -m relay.evaluate --model scripted
~~~

The evaluator prints per-case results and a summary for a single-submission baseline and the recovery graph. It checks final line states, operation ownership, provider receipts and customer responses across 24 scenarios. Its provider fault cases use scripted timeouts. The local-model evaluation command is python -m relay.evaluate --model local. It requires the configured Ollama server and model.
