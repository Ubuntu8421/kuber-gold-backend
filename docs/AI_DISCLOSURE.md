# AI disclosure

ChatGPT assisted with the teardown wording, implementation, API design, tests, project setup and documentation. The application optionally uses Google's Gemini API for read-only information-topic classification; it is not responsible for the actual purchase calculations or database writes.

The teardown was based on the actual app session and payment screenshots. The source code and commit history reflect the assistant-assisted development steps. No claim is made that every line was written manually by me.

## A concrete correction from development

An early example suggested a quantity calculation like this:

```python
quantity = (amount / gold_price).quantize(
    Decimal("0.0001"), rounding=ROUND_DOWN
)
```

That is exact arithmetic, but as a purchase calculation it is incomplete. It does not account for GST or what should happen to the money left over after rounding the quantity. A user could be shown a quantity which is not correctly reconciled with the charged amount.

The implementation instead does the following (see app/money.py for the full calculation):

```python
qty = (budget / (1 + GST) / rate).quantize(UNIT, rounding=ROUND_DOWN)
value = (qty * rate).quantize(CENT, rounding=ROUND_HALF_UP)
tax = (value * GST).quantize(CENT, rounding=ROUND_HALF_UP)
charged = value + tax
unspent = budget - charged
```

It also reduces the quantity if currency rounding could exceed the budget. This lets the caller see exactly how much gold is allocated, how much tax is simulated, and what was left unspent. The ledger constraints and the tests check those relationships. The observed ₹10 app screen did not establish how its internal ledger stores rounding, so the simulation explicitly chooses its own policy.

A second actual issue appeared during verification: the first HTTP verify script inherited a SOCKS proxy configuration in the execution environment and failed before contacting the local server. The corrected local verification client uses `httpx.Client(..., trust_env=False)`. The next HTTP verification succeeded.

## AI Usage Disclosure

ChatGPT was used as a development assistant for backend implementation, architectural decisions, debugging, test development and documentation.

I configured the development environment, executed the application locally, manually verified the API workflows, ran all 27 automated tests and completed the end-to-end verification.

The implementation uses deterministic financial calculations, explicit transaction confirmation, idempotency controls, persistent transaction records and a fallback mechanism for external AI service failures.

## Local verification and improvement

During manual testing, the Gemini API returned HTTP 503.Error handling was improved to log the HTTP status while
preserving the local fallback without logging API credentials.

A regression test was added to verify this behaviour.All 27 automated tests passed successfully.

Implementation and debugging were supported by AI tools.I personally executed and verified the tests locally.