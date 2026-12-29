import json
import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app.calendar import iso_now

log = logging.getLogger("gold.audit")
log.setLevel(logging.INFO)

SCHEMA = """
CREATE TABLE IF NOT EXISTS operations (
    user_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
    response TEXT NOT NULL, PRIMARY KEY(user_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, kind TEXT NOT NULL,
    payload TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL, result TEXT
);
CREATE INDEX IF NOT EXISTS proposal_user ON proposals(user_id, state);
CREATE TABLE IF NOT EXISTS sips (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, budget_paise INTEGER NOT NULL CHECK(budget_paise>0),
    frequency TEXT NOT NULL CHECK(frequency IN ('daily','weekly','monthly')),
    anchor INTEGER NOT NULL CHECK(anchor BETWEEN 1 AND 31),
    first_due TEXT NOT NULL, next_due TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('active','paused','cancelled')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sip_due ON sips(status,next_due);
CREATE TABLE IF NOT EXISTS ledger (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, operation_id TEXT NOT NULL UNIQUE,
    sip_id TEXT REFERENCES sips(id), due_date TEXT,
    budget_paise INTEGER NOT NULL, price_paise INTEGER NOT NULL,
    gold_units INTEGER NOT NULL, value_paise INTEGER NOT NULL,
    gst_paise INTEGER NOT NULL, charged_paise INTEGER NOT NULL,
    unspent_paise INTEGER NOT NULL, created_at TEXT NOT NULL,
    CHECK(gold_units>0), CHECK(charged_paise=value_paise+gst_paise),
    CHECK(budget_paise=charged_paise+unspent_paise),
    CHECK(unspent_paise>=0), UNIQUE(sip_id,due_date)
);
CREATE INDEX IF NOT EXISTS ledger_user ON ledger(user_id,created_at);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL,
    user_id TEXT NOT NULL, request_id TEXT NOT NULL, event TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_user ON audit(user_id,seq);
"""


def as_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.read() as con:
            con.executescript(SCHEMA)

    def connect(self):
        con = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=15000")
        return con

    @contextmanager
    def tx(self):
        con = self.connect()
        events = []
        try:
            con.execute("BEGIN IMMEDIATE")
            yield con, events
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()
        # Emit only committed events; durable audit is still readable after a restart.
        for entry in events:
            log.info(as_json(entry))

    @contextmanager
    def read(self):
        con = self.connect()
        try:
            yield con
        finally:
            con.close()


def audit(con, events, user, request_id, event, detail):
    ts = iso_now()
    seq = con.execute("INSERT INTO audit(timestamp,user_id,request_id,event,detail) VALUES(?,?,?,?,?)",
                      (ts, user, request_id, event, as_json(detail))).lastrowid
    events.append({"seq": seq, "timestamp": ts, "user_id": user, "request_id": request_id, "event": event, "detail": detail})
