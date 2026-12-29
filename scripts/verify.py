"""Run against a started server with DEMO_MODE=1 and a fresh demo database."""
import json
import os
from datetime import date, timedelta
from uuid import uuid4
import httpx

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")
USER = "demo-" + uuid4().hex[:8]
c = httpx.Client(base_url=BASE, timeout=20, trust_env=False)


def show(title, result):
    print("\n" + title)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def post(path, data, key=None):
    r = c.post(path, json=data, headers={"Idempotency-Key": key} if key else {})
    r.raise_for_status()
    return r.json()


def chat(message, key):
    return post(f"/users/{USER}/chat", {"message": message}, key)


def confirm(p, key):
    return post(f"/users/{USER}/confirm", {"proposal_id": p["proposal_id"]}, key)


def main():
    health = c.get("/health").json()
    assert health["demo_tick_enabled"], "Start with DEMO_MODE=1"
    print("User:", USER)
    show("Health", health)
    show("1. Question", chat("Should I buy gold or put it in an FD?", "question"))
    proposal = chat("Buy gold worth 333.33 rupees", "buy")
    show("2. Purchase quote", proposal)
    assert not c.get(f"/users/{USER}/ledger").json()["transactions"]
    tx = confirm(proposal, "confirm")
    show("3. Purchase confirmation", tx)
    assert tx == confirm(proposal, "confirm") == confirm(proposal, "confirm-retry")
    sip = confirm(chat("SIP of Rs 100 daily", "sip"), "sip-confirm")
    show("4. SIP created", sip)
    start = date.fromisoformat(sip["sip"]["first_due"])
    # The demo tick uses a simulated date. It processes ALL due plans.
    # Use a fresh demo DB to avoid advancing any unrelated user.
    for i in range(3):
        due = start + timedelta(days=i)
        result = post("/demo/tick", {"as_of": due.isoformat()})
        mine = [x for x in result["executed"] if x["user_id"] == USER]
        assert len(mine) == 1, (due, mine)
        show(f"5.{i+1} Instalment ({due})", mine[0])
    again = post("/demo/tick", {"as_of": (start + timedelta(days=2)).isoformat()})
    assert not [x for x in again["executed"] if x["user_id"] == USER]
    ledger = c.get(f"/users/{USER}/ledger").json()["transactions"]
    assert len(ledger) == 4
    show("6. Ledger (exactly four entries)", ledger)
    events = c.get(f"/users/{USER}/audit").json()["events"]
    assert sum(e["event"] == "sip_instalment_completed" for e in events) == 3
    assert sum(e["event"] == "purchase_completed" for e in events) == 1
    show("7. Trace (ordered audit events)", [{"seq":e["seq"],"timestamp":e["timestamp"],"user_id":e["user_id"],"request_id":e["request_id"],"event":e["event"]} for e in events])
    show("8. Pause and cancel", chat("Pause my SIP", "pause"))
    cancelled = post(f"/users/{USER}/sips/{sip['sip']['sip_id']}/control", {"action":"cancel"}, "cancel")
    assert cancelled["status"] == "cancelled"
    print("\nPASS: purchase, duplicate retries, 3 SIP instalments, audit trace, pause/cancel")


if __name__ == "__main__":
    main()
