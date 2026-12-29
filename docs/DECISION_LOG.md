# Decision log

1. **Keep FastAPI and SQLite.** I considered a separate database and a task queue, but a take-home project should be easy to run. SQLite gives this demo persistent state and real transaction boundaries without another service. I would move to PostgreSQL for multi-instance production use.

2. **Use the LLM for interpretation, not arithmetic.** In the teardown, Kuber.AI quoted around 0.27 g for ₹10 at an example rate of ₹7,500/g, which did not add up. I chose a small Gemini topic classifier with an allowlist and local templates rather than allowing a model to call transaction tools or generate prices. The trade-off is less expressive answers.

3. **Show a quote before buying.** Executing directly from every message containing "buy" would be convenient but risky: a question can look like a command. I chose a short-lived proposal and separate confirmation. It also gives idempotency a concrete operation to attach to.

4. **Store paise and gold units as integers.** I rejected float and SQLite REAL. Decimal is used to compute quotes, and database constraints check that the stored monetary components reconcile. I decided to leave any unallocated rounding remainder unspent. This differs from the app's displayed ₹10 checkout; I cannot infer their internal accounting from the UI.

5. **Treat duplicate retries as the same operation, not the same text forever.** Identical text can be sent for intentional new purchases. A request key is scoped to a user and bound to its payload; a proposal can only be confirmed once. I also reuse equivalent pending proposals and prevent an identical active SIP from being created twice. One key per retry is part of the client contract.

6. **Persist the schedule instead of creating one in-memory timer per SIP.** A scheduler restart should not lose dates. I use a worker that queries due plans and atomically posts the instalment and advances the date. This is simpler than introducing another scheduler dependency. UTC timestamps are stored, calendar dates are in IST.

7. **Preserve the 31st as the anchor.** Updating a billing day to the 28th every February would change the user's plan unintentionally. I clamp only the individual month's date, then restore the intended day in the next month. For an explicit past start I ask for a future or current date, rather than backdating charges.

8. **Fail closed when the price is unavailable.** Using the last cached price silently seemed like an easy way to keep the flow running, but could lead to a misleading executable quote. A configured demo rate is sufficient for evaluation. In HTTP mode I return a retryable error and leave SIPs pending; no placeholder prices enter the ledger.

9. **Keep a durable audit trail.** Console logs alone disappear on a restart, and a successful payment row doesn't explain the preceding conversation. I made audit entries part of the same transaction as successful actions and emit them as JSON afterward. This adds storage and calls for privacy safeguards in production, but makes the assignment's user journey reconstructable.

10. **Test literal numbers and concurrent requests.** I rejected tests that calculate expected amounts with the same helper, since both sides can then have the same bug. Expected values are literal; tests include quantity precision, GST ties, month-end schedules, concurrent confirmations and due ticks, and a restart. I tried breaking the rounding logic to check whether the tests really detect it.
