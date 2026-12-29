# Walkthrough outline (under 5 minutes)

Use a fresh demo database. Do not expose your Gemini key or any personal/payment data in the recording. Narrate in your own words.

| Time | Show | Explain |
|---|---|---|
| 0:00–0:35 | Terminal: `docker compose up --build` (or local Uvicorn); browser /docs and /health | FastAPI + SQLite; simulation; explain whether Gemini is enabled. Prebuild Docker if necessary to keep the video short. |
| 0:35–1:05 | Run `python scripts/verify.py` (or Compose equivalent). Show the initial question answer. | The model can classify a topic, but deterministic rules handle quotes and actions. |
| 1:05–1:55 | Purchase proposal, confirmation and ledger | Explain exact Decimals, the unspent amount, and why a repeat confirmation returns the same transaction. |
| 1:55–2:45 | SIP creation and three dated instalments in verification output | The date advancement here is a demonstration; the background worker normally checks actual due dates. |
| 2:45–3:35 | Trace the displayed demo user ID in /users/{id}/audit, or filter the application logs | Point out request, proposal, confirmation, SIP and instalment events. Show that the ledger has four entries. |
| 3:35–4:25 | Run `python -m unittest discover -s tests -v` (or Compose equivalent) | Show tests passing; mention the precision and GST mutation tests. |
| 4:25–4:55 | Briefly show code: app/money.py and app/service.py | Discuss what you observed in Kuber.AI, why the design differs, and one limitation. |

The script prints the demo user near the top. Copy it into Swagger's audit endpoint. You may prefer to use the terminal rather than switching windows. Record the actual run; don't splice in fake output.
