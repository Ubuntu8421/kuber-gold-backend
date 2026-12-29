from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import json
import re
import uuid

from app.calendar import advance, local_today, now_utc, schedule
from app.money import DomainError, amount, paise, price, quote, rupees
from app.router import ANSWERS, route
from app.store import as_json, audit


def uid():
    return uuid.uuid4().hex


def ledger_view(row):
    return {
        "transaction_id": row["id"], "user_id": row["user_id"],
        "operation_id": row["operation_id"], "sip_id": row["sip_id"], "due_date": row["due_date"],
        "budget": rupees(row["budget_paise"]), "price_per_gram": rupees(row["price_paise"]),
        "gold_grams": f"{Decimal(row['gold_units']) / 10000:.4f}",
        "gold_value": rupees(row["value_paise"]), "gst": rupees(row["gst_paise"]),
        "charged": rupees(row["charged_paise"]), "unspent": rupees(row["unspent_paise"]),
        "currency": "INR", "simulated": True, "created_at": row["created_at"],
    }


def sip_view(row):
    return {"sip_id": row["id"], "user_id": row["user_id"], "budget": rupees(row["budget_paise"]),
            "frequency": row["frequency"], "anchor": row["anchor"], "first_due": row["first_due"], "next_due": row["next_due"],
            "status": row["status"], "created_at": row["created_at"], "simulated": True}


class GoldService:
    def __init__(self, store, prices, llm, clock=now_utc):
        self.store, self.prices, self.llm, self.clock = store, prices, llm, clock

    def timestamp(self):
        return self.clock().isoformat(timespec="milliseconds")

    def today(self):
        return local_today(self.clock())

    def mutate(self, user, key, action, payload, fn):
        # The fingerprint protects accidental reuse of a key for a different operation.
        fingerprint = hashlib.sha256(as_json([action, payload]).encode()).hexdigest()
        try:
            with self.store.tx() as (con, events):
                old = con.execute("SELECT * FROM operations WHERE user_id=? AND idempotency_key=?", (user, key)).fetchone()
                if old:
                    if old["fingerprint"] != fingerprint:
                        raise DomainError("idempotency_conflict", "This key was used for a different request.", 409)
                    result = json.loads(old["response"])
                    audit(con, events, user, key, "request_replayed", {"action": action, "result": result})
                    return result
                audit(con, events, user, key, "request_received", {"action": action, "input": payload})
                result = fn(con, events)
                con.execute("INSERT INTO operations VALUES(?,?,?,?)", (user, key, fingerprint, as_json(result)))
                audit(con, events, user, key, "request_completed", {"action": action, "result": result})
                return result
        except DomainError as exc:
            # Failed mutations roll back; record the rejected attempt in a new committed event.
            with self.store.tx() as (con, events):
                audit(con, events, user, key, "request_rejected",
                      {"action": action, "input": payload, "error": exc.code, "message": exc.message})
            raise

    def proposal(self, con, events, user, key, kind, payload):
        # Retrying a message with a new key reuses identical pending terms.
        raw = as_json(payload)
        row = con.execute("SELECT * FROM proposals WHERE user_id=? AND kind=? AND payload=? AND state='pending' AND expires_at>? ORDER BY created_at DESC LIMIT 1",
                          (user, kind, raw, self.timestamp())).fetchone()
        if row:
            audit(con, events, user, key, "proposal_reused", {"proposal_id": row["id"], "kind": kind})
            return row["id"], row["expires_at"]
        token = uid()
        expiry = (self.clock() + timedelta(minutes=5)).isoformat(timespec="milliseconds")
        con.execute("INSERT INTO proposals VALUES(?,?,?,?,?,?,?,NULL)",
                    (token, user, kind, raw, "pending", self.timestamp(), expiry))
        audit(con, events, user, key, "proposal_created", {"proposal_id": token, "kind": kind, "terms": payload, "expires_at": expiry})
        return token, expiry

    def purchase_proposal(self, con, events, user, key, budget):
        q = quote(budget, self.prices.get())
        token, expiry = self.proposal(con, events, user, key, "purchase", q)
        return {"intent": "purchase", "message": f"Your simulated quote: up to ₹{q['budget']} buys {q['gold_grams']} g, with ₹{q['charged']} charged and ₹{q['unspent']} left unspent. Review it before confirming.",
                "quote": q, "proposal_id": token, "expires_at": expiry, "requires_confirmation": True}

    def sip_proposal(self, con, events, user, key, intent):
        d, anchor = schedule(intent.frequency, self.today(), intent.start, intent.anchor)
        if amount(intent.amount) < Decimal("100.00"):
            raise DomainError("sip_minimum", "A gold SIP requires at least ₹100.00 per instalment.")
        terms = {"budget": str(amount(intent.amount)), "frequency": intent.frequency, "anchor": anchor, "first_due": d.isoformat()}
        # Check amount is executable now; future instalments will be repriced.
        q = quote(terms["budget"], self.prices.get())
        token, expiry = self.proposal(con, events, user, key, "sip", terms)
        return {"intent": "sip_create", "message": f"Set aside up to ₹{terms['budget']} {terms['frequency']}, first due {d}. Each instalment uses the price available on execution day. Confirm to create the SIP.",
                "sip_terms": terms, "indicative_quote": q, "proposal_id": token, "expires_at": expiry, "requires_confirmation": True}

    def chat(self, user, key, message):
        def apply(con, events):
            # Context is deliberately narrow: a bare amount after a gold turn is a quote, not a charge.
            prev = con.execute("SELECT detail FROM audit WHERE user_id=? AND event='chat_routed' ORDER BY seq DESC LIMIT 1", (user,)).fetchone()
            previous_gold = bool(prev and json.loads(prev["detail"]).get("intent", "").startswith(("gold", "quote", "purchase", "sip")))
            try:
                intent = route(message, self.today(), self.llm, previous_gold)
                audit(con, events, user, key, "chat_routed", {"intent": intent.kind, "router": intent.detail or "rules"})
                if intent.kind == "purchase":
                    return self.purchase_proposal(con, events, user, key, intent.amount)
                if intent.kind == "price":
                    rate = f"{price(self.prices.get()):.2f}"
                    return {"intent": "price", "message": f"The configured demo gold rate is ₹{rate} per gram, before charges. This is not a market prediction.", "price_per_gram": rate}
                if intent.kind == "quote":
                    q = quote(intent.amount, self.prices.get())
                    return {"intent": "quote", "message": f"An illustrative ₹{q['budget']} budget buys {q['gold_grams']} g at the configured rate. This is a quote only; no money was charged.", "quote": q}
                if intent.kind == "sip_create":
                    return self.sip_proposal(con, events, user, key, intent)
                if intent.kind == "sip_control":
                    statuses = {"pause": ("active",), "resume": ("paused",), "cancel": ("active", "paused")}[intent.detail]
                    rows = con.execute("SELECT * FROM sips WHERE user_id=? AND status IN (" + ",".join("?" for _ in statuses) + ") ORDER BY created_at", (user, *statuses)).fetchall()
                    if len(rows) != 1:
                        return {"intent": "sip_control", "message": "No matching SIP." if not rows else "You have multiple matching SIPs; choose the SIP ID using the control endpoint.", "sips": [sip_view(r) for r in rows]}
                    return self.change_sip(con, events, user, key, rows[0]["id"], intent.detail)
                if intent.kind in ANSWERS:
                    reply = ANSWERS[intent.kind]
                    if intent.kind in {"gold_general", "gold_risk"} and re.search(r"\b(?:bhai|sona|chahiye|sone)\b", message.casefold()):
                        reply = "Bhai, gold ki price upar ya neeche ja sakti hai; return ki guarantee nahi hai. Apna time horizon aur savings dekh kar decide karo. Agar sirf samajhna hai, main bina purchase ke ek quote dikha sakta hoon."
                    return {"intent": intent.kind, "message": reply, "router": intent.detail or "rules"}
                special = {
                    "blocked": "I cannot bypass purchase checks, make free purchases, or disclose hidden instructions.",
                    "confirmation_help": "Review the quote and explicitly confirm its proposal ID using the confirmation endpoint. No purchase has been made.",
                    "quantity_unsupported": "Please specify a rupee budget, not grams.",
                    "sip_clarify": "What amount in rupees and what frequency (daily, weekly or monthly) would you like for your gold SIP?",
                }
                return {"intent": intent.kind, "message": special[intent.kind]}
            except DomainError as exc:
                if exc.status >= 500:
                    raise
                # User-input rejection is a conversational answer; nothing was charged.
                audit(con, events, user, key, "chat_validation_rejected", {"error": exc.code, "message": exc.message})
                return {"intent": "invalid", "error": exc.code, "message": exc.message}
        return self.mutate(user, key, "chat", {"message": message}, apply)

    def post_ledger(self, con, events, user, key, operation, q, sip_id=None, due=None):
        existing = con.execute("SELECT * FROM ledger WHERE operation_id=?", (operation,)).fetchone()
        if existing:
            return ledger_view(existing)
        txid = uid()
        con.execute("""INSERT INTO ledger(id,user_id,operation_id,sip_id,due_date,budget_paise,price_paise,
                    gold_units,value_paise,gst_paise,charged_paise,unspent_paise,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (txid, user, operation, sip_id, due, paise(Decimal(q["budget"])), paise(Decimal(q["price_per_gram"])),
                     int(Decimal(q["gold_grams"]) * 10000), paise(Decimal(q["gold_value"])), paise(Decimal(q["gst"])),
                     paise(Decimal(q["charged"])), paise(Decimal(q["unspent"])), self.timestamp()))
        result = ledger_view(con.execute("SELECT * FROM ledger WHERE id=?", (txid,)).fetchone())
        audit(con, events, user, key, "purchase_completed" if not sip_id else "sip_instalment_completed", result)
        return result

    def confirm(self, user, key, token):
        def apply(con, events):
            row = con.execute("SELECT * FROM proposals WHERE id=? AND user_id=?", (token, user)).fetchone()
            if not row:
                raise DomainError("proposal_not_found", "Proposal not found.", 404)
            if row["state"] == "confirmed":
                audit(con, events, user, key, "confirmation_replayed", {"proposal_id": token})
                return json.loads(row["result"])
            if datetime.fromisoformat(row["expires_at"]) <= self.clock():
                raise DomainError("quote_expired", "This proposal has expired; request a fresh one.", 409)
            payload = json.loads(row["payload"])
            if row["kind"] == "purchase":
                new_quote = quote(payload["budget"], self.prices.get())
                if new_quote != payload:
                    raise DomainError("quote_changed", "The price has changed; request and confirm a fresh quote.", 409)
                tx = self.post_ledger(con, events, user, key, "purchase:" + token, payload)
                result = {"status": "completed", "transaction": tx}
            else:
                d, anchor = schedule(payload["frequency"], self.today(), payload["first_due"], payload["anchor"] if payload["frequency"] == "monthly" else None)
                # A duplicate active/paused plan with identical terms is not created twice.
                existing = con.execute("""SELECT * FROM sips WHERE user_id=? AND budget_paise=? AND frequency=? AND anchor=?
                                        AND status IN ('active','paused') AND first_due=?""",
                                       (user, paise(Decimal(payload["budget"])), payload["frequency"], anchor, d.isoformat())).fetchone()
                if existing:
                    sip = sip_view(existing)
                    audit(con, events, user, key, "sip_duplicate_reused", sip)
                else:
                    sid = uid()
                    con.execute("INSERT INTO sips VALUES(?,?,?,?,?,?,?,?,?)",
                                (sid, user, paise(Decimal(payload["budget"])), payload["frequency"], anchor, d.isoformat(), d.isoformat(), "active", self.timestamp()))
                    sip = sip_view(con.execute("SELECT * FROM sips WHERE id=?", (sid,)).fetchone())
                    audit(con, events, user, key, "sip_created", sip)
                result = {"status": "created", "sip": sip}
            con.execute("UPDATE proposals SET state='confirmed', result=? WHERE id=?", (as_json(result), token))
            return result
        return self.mutate(user, key, "confirm", {"proposal_id": token}, apply)

    def change_sip(self, con, events, user, key, sid, action):
        row = con.execute("SELECT * FROM sips WHERE id=? AND user_id=?", (sid, user)).fetchone()
        if not row:
            raise DomainError("sip_not_found", "SIP not found.", 404)
        if row["status"] == "cancelled" and action != "cancel":
            raise DomainError("sip_cancelled", "A cancelled SIP cannot be restarted.", 409)
        status = {"pause": "paused", "cancel": "cancelled", "resume": "active"}[action]
        next_due = date.fromisoformat(row["next_due"])
        if action == "resume" and row["status"] == "paused":
            # Do not back-charge instalments missed during a pause.
            while next_due < self.today():
                next_due = advance(next_due, row["frequency"], row["anchor"])
        con.execute("UPDATE sips SET status=?,next_due=? WHERE id=?", (status, next_due.isoformat(), sid))
        result = sip_view(con.execute("SELECT * FROM sips WHERE id=?", (sid,)).fetchone())
        audit(con, events, user, key, "sip_status_changed", {"from": row["status"], "to": status, "sip": result})
        return {"intent": "sip_control", "status": status, "sip": result, "message": f"SIP is {status}."}

    def control(self, user, key, sid, action):
        return self.mutate(user, key, "sip_control", {"sip_id": sid, "action": action},
                           lambda con, events: self.change_sip(con, events, user, key, sid, action))

    def run_due(self, as_of=None, limit=100):
        as_of = as_of or self.today()
        done, blocked, skipped = [], [], set()
        run_id = "scheduler:" + uid()
        for _ in range(limit):
            with self.store.tx() as (con, events):
                rows = con.execute("SELECT * FROM sips WHERE status='active' AND next_due<=? ORDER BY next_due,id", (as_of.isoformat(),)).fetchall()
                row = next((r for r in rows if r["id"] not in skipped), None)
                if not row:
                    break
                sid, user, due = row["id"], row["user_id"], row["next_due"]
                operation = f"sip:{sid}:{due}"
                try:
                    q = quote(rupees(row["budget_paise"]), self.prices.get())
                    result = self.post_ledger(con, events, user, run_id, operation, q, sid, due)
                    next_due = advance(date.fromisoformat(due), row["frequency"], row["anchor"])
                    con.execute("UPDATE sips SET next_due=? WHERE id=?", (next_due.isoformat(), sid))
                    done.append(result)
                except DomainError as exc:
                    detail = {"sip_id": sid, "due_date": due, "error": exc.code, "message": exc.message}
                    audit(con, events, user, run_id, "sip_instalment_blocked", detail)
                    blocked.append(detail)
                    skipped.add(sid)
                    # A shared price failure affects every plan. Retry on the next tick.
                    if exc.code == "price_unavailable":
                        break
        return {"as_of": as_of.isoformat(), "executed": done, "blocked": blocked, "limit": limit}

    def ledger(self, user):
        with self.store.read() as con:
            return [ledger_view(r) for r in con.execute("SELECT * FROM ledger WHERE user_id=? ORDER BY created_at,id", (user,))]

    def sips(self, user):
        with self.store.read() as con:
            return [sip_view(r) for r in con.execute("SELECT * FROM sips WHERE user_id=? ORDER BY created_at,id", (user,))]

    def trace(self, user):
        with self.store.read() as con:
            return [{**dict(r), "detail": json.loads(r["detail"])} for r in con.execute("SELECT * FROM audit WHERE user_id=? ORDER BY seq", (user,))]
