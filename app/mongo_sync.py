"""
Copies every fraud alert to MongoDB with its detection features.

app/worker.py runs this sync together with the ML scoring and the simulated e-mails; use this file for one-off jobs.

How it works
  * PostgreSQL announces each new alert with NOTIFY (only after the transaction commits).
  * This worker LISTENs for that signal, then logs every alert that is not yet in MongoDB.
  * It also re-checks every 30 seconds, so nothing is missed if the worker or MongoDB was down for a while.
  * Status changes made by analysts also send a NOTIFY, so MongoDB mirrors them within a second.
  * Later status changes (open -> reviewing -> confirmed/dismissed) are mirrored into status_history.
  * Writing is idempotent (the alert_id is the document _id), so running it twice never creates duplicates.

Commands
    python app/mongo_sync.py --check     test the MongoDB connection and show what is stored
    python app/mongo_sync.py --once      log everything that is missing, then exit
    python app/mongo_sync.py --rebuild   delete alert_logs and rebuild it from PostgreSQL
"""
import argparse
import select
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402,F401  (first: explains a library that Windows blocks)
import psycopg2  # noqa: E402
from psycopg2.extras import RealDictCursor
from pymongo.errors import BulkWriteError, PyMongoError

from app import mongo  # noqa: E402
from app.db import get_conn  # noqa: E402

BATCH = 500

# One row per alert, with the features an analyst cares about.
# "last hour" / "last 10 minutes" counts INCLUDE the flagged transaction itself, like the rules do.
FEATURE_QUERY = """
SELECT a.alert_id, a.txn_id, a.rule_id, COALESCE(r.rule_name, 'ML_MODEL') AS rule_name,
       a.severity, a.status, a.anomaly_score, a.created_at,
       t.account_id, t.txn_type, t.amount, t.city, t.device_id, t.txn_time,
       u.user_id AS customer_id, u.full_name AS customer,
       (SELECT array_agg(COALESCE(r2.rule_name, 'ML_MODEL') ORDER BY a2.alert_id)
          FROM fraud_alerts a2 LEFT JOIN fraud_rules r2 ON r2.rule_id = a2.rule_id
         WHERE a2.txn_id = a.txn_id) AS rules_fired,
       f.earlier_txn_count, f.avg_amount_prior,
       f.earlier_last_hour + 1 AS txns_last_hour,
       f.earlier_transfers_10min + (t.txn_type = 'transfer_out')::int AS transfers_last_10min,
       (t.city IS NOT NULL AND t.txn_type <> 'transfer_in' AND NOT EXISTS (
            SELECT 1 FROM transactions x WHERE x.account_id = t.account_id AND x.txn_time < t.txn_time
               AND x.txn_time >= t.txn_time - INTERVAL '30 days' AND x.city = t.city)) AS new_city,
       (t.device_id IS NOT NULL AND t.txn_type <> 'transfer_in' AND NOT EXISTS (
            SELECT 1 FROM transactions x WHERE x.account_id = t.account_id AND x.txn_time < t.txn_time
               AND x.txn_time >= t.txn_time - INTERVAL '30 days' AND x.device_id = t.device_id)) AS new_device
FROM fraud_alerts a
JOIN transactions t ON t.txn_id = a.txn_id
JOIN accounts ac    ON ac.account_id = t.account_id
JOIN users u        ON u.user_id = ac.user_id
LEFT JOIN fraud_rules r ON r.rule_id = a.rule_id
CROSS JOIN LATERAL (
    SELECT COUNT(*) AS earlier_txn_count, AVG(x.amount) AS avg_amount_prior,
           COUNT(*) FILTER (WHERE x.txn_time >= t.txn_time - INTERVAL '1 hour') AS earlier_last_hour,
           COUNT(*) FILTER (WHERE x.txn_type = 'transfer_out'
                              AND x.txn_time >= t.txn_time - INTERVAL '10 minutes') AS earlier_transfers_10min
    FROM transactions x
    WHERE x.account_id = t.account_id AND x.txn_time <= t.txn_time
      AND (x.txn_time, x.txn_id) < (t.txn_time, t.txn_id)) f
WHERE a.alert_id = ANY(%s)
ORDER BY a.alert_id
"""


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def build_document(row):
    """PostgreSQL row -> MongoDB document (flexible, nested, one per alert)."""
    f = lambda v: float(v) if v is not None else None            # noqa: E731  (Decimal -> float)
    avg = f(row["avg_amount_prior"])
    amount = f(row["amount"])
    ratio = round(amount / avg, 3) if avg and row["earlier_txn_count"] else None
    now = datetime.now()
    return {
        "_id": row["alert_id"], "alert_id": row["alert_id"], "txn_id": row["txn_id"],
        "account_id": row["account_id"], "customer_id": row["customer_id"], "customer": row["customer"],
        "rule": {"id": row["rule_id"], "name": row["rule_name"]},
        "rules_fired_for_txn": row["rules_fired"],
        "severity": row["severity"], "status": row["status"], "anomaly_score": f(row["anomaly_score"]),
        "transaction": {"type": row["txn_type"], "amount": amount, "city": row["city"],
                        "device_id": row["device_id"], "time": row["txn_time"]},
        "features": {
            "amount": amount, "hour_of_day": row["txn_time"].hour, "day_of_week": row["txn_time"].weekday(),
            "earlier_txn_count": row["earlier_txn_count"], "avg_amount_prior": round(avg, 2) if avg else None,
            "amount_to_avg_ratio": ratio, "txns_last_hour": row["txns_last_hour"],
            "transfers_last_10min": row["transfers_last_10min"],
            "new_city": bool(row["new_city"]), "new_device": bool(row["new_device"]),
        },
        "status_history": [{"status": row["status"], "at": row["created_at"]}],
        "created_at": row["created_at"], "logged_at": now,
    }


def missing_alert_ids(pg, db):
    cur = pg.cursor()
    cur.execute("SELECT alert_id FROM fraud_alerts ORDER BY alert_id")
    in_pg = [r[0] for r in cur.fetchall()]
    in_mongo = {d["_id"] for d in db.alert_logs.find({}, {"_id": 1})}
    return [i for i in in_pg if i not in in_mongo]


def log_alerts(pg, db, alert_ids):
    """Insert one document per alert id (one round trip per batch). Safe to repeat: a document that
    already exists is skipped, never overwritten, so statuses and history are preserved."""
    logged = 0
    for i in range(0, len(alert_ids), BATCH):
        chunk = alert_ids[i:i + BATCH]
        cur = pg.cursor(cursor_factory=RealDictCursor)
        cur.execute(FEATURE_QUERY, (chunk,))
        docs = [build_document(row) for row in cur.fetchall()]
        if not docs:
            continue
        try:
            logged += len(db.alert_logs.insert_many(docs, ordered=False).inserted_ids)
        except BulkWriteError as e:                       # some already existed (e.g. two workers raced): fine
            if any(err.get("code") != 11000 for err in e.details["writeErrors"]):
                raise
            logged += e.details["nInserted"]
    return logged


def refresh_statuses(pg, db):
    """Mirror status changes of alerts that are still open/reviewing into status_history."""
    watching = {d["_id"]: d["status"] for d in db.alert_logs.find({"status": {"$in": ["open", "reviewing"]}},
                                                                    {"status": 1})}
    if not watching:
        return 0
    cur = pg.cursor()
    cur.execute("SELECT alert_id, status FROM fraud_alerts WHERE alert_id = ANY(%s)", (list(watching),))
    changed = 0
    for alert_id, new_status in cur.fetchall():
        if new_status != watching[alert_id]:
            db.alert_logs.update_one({"_id": alert_id}, {
                "$set": {"status": new_status},
                "$push": {"status_history": {"status": new_status, "at": datetime.now()}}})
            changed += 1
    return changed


def sync_once(pg=None, db=None):
    """Log everything that is missing and mirror status changes. Returns (logged, status_updates)."""
    own_pg = pg is None
    pg = pg or get_conn()
    pg.autocommit = True                                          # read-only job: always see the latest commits
    db = db if db is not None else mongo.get_db()
    try:
        mongo.ensure_indexes(db)
        ids = missing_alert_ids(pg, db)
        return log_alerts(pg, db, ids), refresh_statuses(pg, db)
    finally:
        if own_pg:
            pg.close()


def watch(stop_event, poll_seconds=30, quiet=False, retry_seconds=5, before_sync=None, after_sync=None):
    """LISTEN for new alerts and status changes (instant); also re-check every poll_seconds as a safety net.
    After a MongoDB / PostgreSQL outage it retries every retry_seconds and catches up by itself.
    before_sync(pg) runs even while MongoDB is down; after_sync(pg, db) only after a successful sync."""
    listener, work = None, None
    first = True
    while not stop_event.is_set():
        try:
            if listener is None or listener.closed:
                listener = get_conn()
                listener.autocommit = True
                listener.cursor().execute("LISTEN finguard_alerts")
                if before_sync:
                    listener.cursor().execute("LISTEN finguard_txns")
            if work is None or work.closed:
                work = get_conn()
                work.autocommit = True
            if before_sync:
                before_sync(work)
            logged, updated = sync_once(work)
            if after_sync:
                after_sync(work, mongo.get_db())
            if (logged or updated or first) and not quiet:
                log(f"logged {logged} new alert(s), updated {updated} status(es)")
            first = False
        except (PyMongoError, psycopg2.Error) as e:
            if not quiet:
                log(f"waiting for the databases ({type(e).__name__}) - will retry")
            for c in (listener, work):
                try:
                    c and c.close()
                except psycopg2.Error:
                    pass
            listener = work = None
            stop_event.wait(retry_seconds)
            continue
        # Wait for a NOTIFY (wakes at once) or until the safety-net poll is due. Waiting in 1-second slices
        # keeps Ctrl+C and stop requests responsive (a long blocking select would not be on Windows).
        deadline = time.time() + poll_seconds
        while not stop_event.is_set() and time.time() < deadline:
            if select.select([listener], [], [], 1.0)[0]:
                listener.poll()
                del listener.notifies[:]
                break
    for c in (listener, work):
        try:
            c and c.close()
        except psycopg2.Error:
            pass


def check():
    try:
        client = mongo.get_client()
        info = client.server_info()
    except PyMongoError as e:
        print("MongoDB is NOT reachable.\n  URL:", mongo.safe_url(), "\n ", type(e).__name__)
        print("  Start MongoDB (or fix MONGO_URL in .env) and try again.")
        return 1
    db = mongo.get_db()
    mongo.ensure_indexes(db)
    probe = db.alert_logs.insert_one({"_id": -1, "probe": True})            # prove we can write and delete
    db.alert_logs.delete_one({"_id": probe.inserted_id})
    print(f"MongoDB {info['version']} reachable at {mongo.safe_url()}")
    print(f"database '{mongo.MONGO_DB}': alert_logs={db.alert_logs.count_documents({})} documents, "
          f"model_runs={db.model_runs.count_documents({})} documents; indexes created, write test OK")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Log fraud alerts to MongoDB")
    ap.add_argument("--check", action="store_true", help="test the MongoDB connection")
    ap.add_argument("--once", action="store_true", help="sync once and exit")
    ap.add_argument("--rebuild", action="store_true", help="drop alert_logs and rebuild it")
    args = ap.parse_args()
    if args.check:
        sys.exit(check())
    if not mongo.is_available():
        print(f"MongoDB is not reachable at {mongo.safe_url()}. Run:  python app/mongo_sync.py --check")
        sys.exit(1)
    if args.rebuild:
        mongo.get_db().alert_logs.drop()
        log("alert_logs dropped")
    if args.once or args.rebuild:
        logged, updated = sync_once()
        log(f"logged {logged} alert(s), updated {updated} status(es)")
        return
    ap.print_help()


if __name__ == "__main__":
    main()
