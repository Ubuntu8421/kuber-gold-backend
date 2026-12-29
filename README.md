# Digital gold conversation API

A small Python backend for the Simplify Money Gen AI internship assignment. I used the Kuber.AI purchase journey as the starting point: ask a question, see a quote, confirm a purchase, then set up a recurring plan.

**This is a simulation.** It never collects real money, calls a payment gateway, buys gold or claims to be a financial advisor. The ₹12,589.55/g default is the illustrative rate from my teardown, not a live market price. The pricing rules here are deliberately simplified.

## Run it

With Docker and Docker Compose installed, from the repository root:

```bash
docker compose up --build
```

Open http://localhost:8000/docs for the interactive API and http://localhost:8000/health for the health check. The SQLite database persists in a named Docker volume.

In another terminal:

```bash
docker compose exec api python scripts/verify.py
docker compose exec api python -m unittest discover -s tests -v
```

The verification script creates a new demo user, answers a question, shows and confirms a purchase, checks duplicate confirmation, creates a daily SIP, executes exactly three instalments, prints the ledger and audit trace, then pauses and cancels the plan. **Use a fresh demo database**: the manual tick advances all due plans, not only the demo user.

If Docker is unavailable, Python 3.12 works locally:

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell (instead of source):
# .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Start the app (Linux/macOS):

```bash
DEMO_MODE=1 python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Windows PowerShell:

```powershell
$env:DEMO_MODE = "1"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, activate the same virtual environment and run:

```bash
python scripts/verify.py
python -m unittest discover -s tests -v
```

Tests use temporary databases and a controlled clock. They do not touch the demo database. The optional Pytest runner is supported if `requirements-dev.txt` is installed: `python -m pytest -q`.

## Enable Gemini (optional, recommended for the interview demo)

No paid service or key is required to run the core flow. To enable semantic classification, obtain your own Gemini API key in Google AI Studio. For Docker, copy `.env.example` to `.env` and set `GEMINI_API_KEY`; restart Compose. For local execution, set the environment variable before starting Uvicorn. The default model is configurable with `GEMINI_MODEL`.

The model is used only for information-topic classification. It returns a JSON enum; the application chooses the corresponding grounded answer. All purchase/SIP commands, amounts, dates, permission to confirm and calculations are handled in code. This keeps the app useful if the LLM fails and avoids giving the LLM control over a transaction. It does not generate arbitrary free-form financial advice. The local rules handle the expected examples and common variations. No actual Gemini key was used in the automated verification; the HTTP integration is tested with mocked responses and timeout.

API reference: https://ai.google.dev/api/generate-content and https://ai.google.dev/gemini-api/docs/structured-output

## API shape

All write requests require an `Idempotency-Key` header. Use a new key for each intentional operation, and reuse it on a retry. Reusing a key with a different body returns 409. Monetary fields are strings so JSON clients do not lose precision.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health | Demo status and configuration |
| POST | /users/{user_id}/chat | Send a message; get reply, quote or proposal |
| POST | /users/{user_id}/confirm | Confirm a specific unexpired proposal |
| GET | /users/{user_id}/ledger | Completed simulated transactions |
| GET | /users/{user_id}/sips | User's recurring plans |
| POST | /users/{user_id}/sips/{sip_id}/control | Pause, resume or cancel |
| GET | /users/{user_id}/audit | Durable chronological JSON audit log |
| POST | /demo/tick | Run due plans as of a demo date (only with DEMO_MODE=1) |

Example:

```bash
curl -X POST http://localhost:8000/users/mandar/chat \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: quote-1' \
  -d '{"message":"Buy gold worth 333.33 rupees"}'
```

The response includes a quote, proposal ID and expiry. Copy the returned ID into the next request:

```bash
curl -X POST http://localhost:8000/users/mandar/confirm \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: confirm-1' \
  -d '{"proposal_id":"<actual proposal_id from response>"}'
```

Repeat exactly or confirm the same proposal with another key: the same transaction is returned, not another charge. A new, separately confirmed proposal is a separate intentional purchase. A standalone question or quotation never creates a ledger entry.

## Rules I chose

* Purchase budget ₹10–₹100,000 inclusive. SIP budget minimum ₹100 (based on the post-purchase card in the app). Amounts must use at most two decimals; invalid and ambiguous requests return a useful message.
* Quote uses an illustrative 3% GST assumption, integer paise for stored money, and integer units of 0.0001 g for stored gold. Quantity rounds down; allocated value and GST round half-up to two decimals. The remainder stays unspent. Example: ₹333.33 at ₹12,589.55/g -> 0.0257 g, ₹323.55 value, ₹9.71 GST, ₹333.26 simulated charge, ₹0.07 unspent. This is not a claim about the real provider's tax or rounding treatment.
* Explicit confirmation is required for both a one-time purchase and a SIP mandate. Purchase quotes expire after five minutes and must be requested again if the price changes.
* Daily/weekly/monthly plans execute in the Asia/Kolkata calendar. Without a date, the first instalment is one period later; an explicit monthly anchor uses the first matching day on or after today. Monthly plans anchored on the 31st use the last valid day in short months and return to the 31st later.
* Past start dates are rejected. Pause stops future execution; resume skips dates missed during the pause; cancel is final. A late scheduler catches up active missed instalments using the current price, not fictional historical prices. The worker checks every 15 seconds and processes at most 100 instalments per tick.
* The default price is fixed for reproducibility. Set `GOLD_PRICE_URL` to a trusted endpoint returning `{"price_per_gram":"12589.55"}` to exercise an external source. If it fails, quotes/confirmations return 503 with no charge, and due SIPs remain pending for retry. There is no silent stale-price fallback.
* Scope: gold questions and gold SIPs. Tax filing and non-financial requests are redirected. Hinglish examples are supported; not a full multilingual assistant. Prompt-injection text has no access to secrets, payment execution or application code.

## Where to read the code

```text
app/router.py       deterministic command parsing + optional Gemini classification
app/money.py        Decimal calculations and amount validation
app/pricing.py      configured or HTTP price source
app/calendar.py     monthly anchor and start-date rules
app/store.py        SQLite schema, transactions and durable audit
app/service.py      quotes, confirmation, ledger, SIPs and idempotency
app/main.py         FastAPI routes and scheduler
tests/              arithmetic, adversarial inputs, sequences and failure tests
scripts/verify.py   runs the full workflow against a live local server
docs/               decision log, AI disclosure, limitations and walkthrough
```

## Trace a user

Each accepted command, routing outcome, proposal, confirmation, replay, rejected input and instalment is recorded in the audit table with a timestamp, user ID, request ID and event data. Events are emitted as JSON to application logs after commit. IDs link the chat, proposal, plan and ledger rows.

```bash
curl http://localhost:8000/users/mandar/audit
docker compose logs api
```

The audit endpoint reads durable records, including events before a restart. For production, genuine identity, access control and sensitive-data redaction are necessary; do not enter real financial data in this demo.

## Verification

Locally run on Python 3.12, FastAPI 0.141.1, Uvicorn 0.52.1 and HTTPX 0.28.1: 26 automated tests passed initially. Subsequent local verification on Windows passed all 27 tests, including a new HTTP 503 fallback regression test. The core dependencies use those tested versions; tzdata is included for Windows and minimal containers. The full HTTP verify script passed against a running Uvicorn server (one purchase, three SIP instalments, retries and audit). Mutating gold precision from four to three decimal places and changing GST rounding from half-up to down caused the money tests to fail; restoring the code made the suite pass. The Docker image could not be executed in the development environment because Docker was not installed. Docker instructions are provided, not represented as tested.

Further details: [Decision log](docs/DECISION_LOG.md), [AI disclosure](docs/AI_DISCLOSURE.md), [Unfinished work](docs/UNFINISHED.md), [Walkthrough](docs/WALKTHROUGH.md).
