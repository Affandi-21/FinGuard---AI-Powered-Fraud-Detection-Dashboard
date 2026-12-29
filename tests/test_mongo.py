"""
MongoDB tests: alert logging.

Uses your real MongoDB if it is reachable (in a separate database called 'finguard_test_...', which is
deleted afterwards). If MongoDB is not running it falls back to 'mongomock', an in-memory stand-in.
The first test prints which one was used.

Run:  python -m pytest tests/test_mongo.py -v -s       (needs seeded data + alerts: seed.py, backfill.py)
"""
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import mongo, mongo_sync  # noqa: E402
from app.db import get_conn  # noqa: E402


TEST_DB = f"finguard_test_{uuid.uuid4().hex[:6]}"


@pytest.fixture(scope="module")
def mdb():
    """A clean Mongo test database; real MongoDB when available, otherwise mongomock."""
    try:
        client = MongoClient(mongo.MONGO_URL, serverSelectionTimeoutMS=1500)
        client.admin.command("ping")
        kind = f"REAL MongoDB {client.server_info()['version']}"
    except PyMongoError:
        import mongomock
        client, kind = mongomock.MongoClient(), "mongomock (simulator - start MongoDB to test the real thing)"
    mongo.set_client(client)
    mongo.MONGO_DB = TEST_DB
    client.drop_database(TEST_DB)
    db = mongo.get_db()
    db.kind = kind
    yield db
    client.drop_database(TEST_DB)
    mongo.set_client(None)
    mongo.MONGO_DB = "finguard"


@pytest.fixture(scope="module")
def pg():
    conn = get_conn()
    conn.autocommit = True
    yield conn
    conn.close()


def alert_ids(pg, rule=None, status=None):
    cur = pg.cursor()
    cur.execute("SELECT a.alert_id FROM fraud_alerts a LEFT JOIN fraud_rules r USING (rule_id) "
                "WHERE (%s IS NULL OR r.rule_name = %s) AND (%s IS NULL OR a.status = %s) ORDER BY 1",
                (rule, rule, status, status))
    return [r[0] for r in cur.fetchall()]


# ------------------------------------------------------------------------------------ syncing
def test_sync_logs_every_alert(mdb, pg, capsys):
    with capsys.disabled():
        print(f"\n   -> MongoDB used for these tests: {mdb.kind}")
    logged, updated = mongo_sync.sync_once(pg, mdb)
    n = len(alert_ids(pg))
    assert logged == n == mdb.alert_logs.count_documents({}) and n >= 125
    doc = mdb.alert_logs.find_one({"_id": alert_ids(pg)[0]})
    assert {"alert_id", "txn_id", "account_id", "customer", "rule", "rules_fired_for_txn", "severity", "status",
            "transaction", "features", "status_history", "created_at", "logged_at"} <= set(doc)
    assert doc["status_history"][0]["status"] == doc["status"] == "open"


def test_sync_is_idempotent(mdb, pg):
    before = mdb.alert_logs.count_documents({})
    assert mongo_sync.sync_once(pg, mdb) == (0, 0)
    assert mdb.alert_logs.count_documents({}) == before


@pytest.mark.parametrize("rule,check", [
    ("RAPID_TRANSFERS", lambda f: f["transfers_last_10min"] >= 6),                       # > 5 in 10 minutes
    ("UNUSUAL_AMOUNT", lambda f: f["amount_to_avg_ratio"] > 3 and f["earlier_txn_count"] >= 5),
    ("NEW_CITY_OR_DEVICE", lambda f: f["new_city"] or f["new_device"]),
    ("DEPOSIT_THEN_DRAIN", lambda f: f["amount"] >= 8000 and f["txns_last_hour"] >= 2),   # the deposit + this
])
def test_features_explain_why_each_rule_fired(mdb, pg, rule, check):
    docs = list(mdb.alert_logs.find({"rule.name": rule}))
    assert len(docs) >= 25
    assert all(check(d["features"]) for d in docs), f"features do not support rule {rule}"
    assert all(rule in d["rules_fired_for_txn"] for d in docs)


def test_every_feature_is_present_and_typed(mdb):
    for d in mdb.alert_logs.find().limit(30):
        f = d["features"]
        assert isinstance(f["new_city"], bool) and isinstance(f["new_device"], bool)
        assert 0 <= f["hour_of_day"] <= 23 and 0 <= f["day_of_week"] <= 6
        assert isinstance(f["amount"], float) and f["txns_last_hour"] >= 1


def test_status_changes_are_mirrored_with_history(mdb, pg):
    alert = alert_ids(pg, status="open")[0]
    cur = pg.cursor()
    try:
        cur.execute("UPDATE fraud_alerts SET status = 'reviewing' WHERE alert_id = %s", (alert,))
        assert mongo_sync.refresh_statuses(pg, mdb) == 1
        cur.execute("UPDATE fraud_alerts SET status = 'confirmed' WHERE alert_id = %s", (alert,))
        assert mongo_sync.refresh_statuses(pg, mdb) == 1
        doc = mdb.alert_logs.find_one({"_id": alert})
        assert doc["status"] == "confirmed"
        assert [h["status"] for h in doc["status_history"]] == ["open", "reviewing", "confirmed"]
        assert mongo_sync.refresh_statuses(pg, mdb) == 0                  # closed alerts are no longer watched
    finally:                                                               # restore PostgreSQL and the audit log
        cur.execute("UPDATE fraud_alerts SET status = 'open' WHERE alert_id = %s", (alert,))
        cur.execute("DELETE FROM audit_log WHERE action LIKE %s", (f"alert {alert} status%",))
        mdb.alert_logs.update_one({"_id": alert}, {"$set": {"status": "open", "status_history": [
            {"status": "open", "at": datetime.now()}]}})


def test_summary_aggregation(mdb):
    rows = {r["rule"]: r for r in mongo.summary_by_rule(mdb)}
    assert set(rows) - {"ML_MODEL"} == {"RAPID_TRANSFERS", "UNUSUAL_AMOUNT", "NEW_CITY_OR_DEVICE", "DEPOSIT_THEN_DRAIN"}
    assert rows["RAPID_TRANSFERS"]["alerts"] == 50 and rows["RAPID_TRANSFERS"]["max_transfers_last_10min"] >= 6
    assert rows["UNUSUAL_AMOUNT"]["avg_amount_to_avg_ratio"] > 3
    assert rows["NEW_CITY_OR_DEVICE"]["new_city_alerts"] + rows["NEW_CITY_OR_DEVICE"]["new_device_alerts"] >= 25


def test_model_run_log_and_indexes(mdb):
    mongo.log_model_run({"model": "IsolationForest", "version": "test", "precision": 0.5, "recall": 0.8}, mdb)
    assert mdb.model_runs.find_one({"version": "test"})["recall"] == 0.8
    names = {i["name"] for i in mdb.alert_logs.list_indexes()}
    assert len(names) >= 5                                                  # _id + 4 indexes created by ensure_indexes


# ------------------------------------------------------------------------------------ real time
def test_worker_logs_a_new_alert_within_seconds_via_notify(mdb, pg):
    """End to end: commit a suspicious transaction -> PostgreSQL NOTIFY -> worker -> MongoDB document."""
    stop = threading.Event()
    worker = threading.Thread(target=mongo_sync.watch, args=(stop, 10, True), daemon=True)   # 10 s poll: only NOTIFY can be this fast
    worker.start()
    time.sleep(1.5)                                                         # let it LISTEN
    conn = get_conn()
    cur = conn.cursor()
    uid = acc = None
    try:
        cur.execute("INSERT INTO users (full_name, email, password_hash, role) VALUES ('Notify Test', %s, 'x', 'customer') "
                    "RETURNING user_id", (f"test_{uuid.uuid4().hex[:10]}@test.com",))
        uid = cur.fetchone()[0]
        cur.execute("INSERT INTO accounts (user_id, balance) VALUES (%s, 5000) RETURNING account_id", (uid,))
        acc = cur.fetchone()[0]
        start = datetime.now() - timedelta(days=2)
        for i in range(6):
            cur.execute("INSERT INTO transactions (account_id, txn_type, amount, city, device_id, txn_time) "
                        "VALUES (%s, 'withdrawal', 50, 'Mumbai', 'D-1', %s)", (acc, start + timedelta(hours=i)))
        cur.execute("INSERT INTO transactions (account_id, txn_type, amount, city, device_id, txn_time) "
                    "VALUES (%s, 'withdrawal', 900, 'Mumbai', 'D-1', %s) RETURNING txn_id", (acc, start + timedelta(days=1)))
        txn = cur.fetchone()[0]
        conn.commit()
        t0, doc = time.time(), None
        while time.time() - t0 < 8 and doc is None:
            doc = mdb.alert_logs.find_one({"txn_id": txn})
            time.sleep(0.1)
        assert doc is not None, "alert was not logged to MongoDB within 8 seconds"
        assert time.time() - t0 < 5                                         # NOTIFY, not the 30 s poll
        assert doc["rule"]["name"] == "UNUSUAL_AMOUNT" and doc["features"]["amount_to_avg_ratio"] > 3
        print(f"\n   -> logged to MongoDB {time.time() - t0:.2f} s after the commit")
    finally:
        stop.set()
        worker.join(timeout=15)
        conn.rollback()
        if acc:
            cur.execute("DELETE FROM fraud_alerts WHERE txn_id IN (SELECT txn_id FROM transactions WHERE account_id = %s)", (acc,))
            cur.execute("DELETE FROM transactions WHERE account_id = %s", (acc,))
            cur.execute("DELETE FROM accounts WHERE account_id = %s", (acc,))
        if uid:
            cur.execute("DELETE FROM users WHERE user_id = %s", (uid,))
        conn.commit()
        conn.close()


# ------------------------------------------------------------------------------------ API + outage
@pytest.fixture(scope="module")
def api(mdb):
    from fastapi.testclient import TestClient
    from app.main import app
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(log_id), 0) FROM audit_log")
    mark = cur.fetchone()[0]
    conn.commit()
    with TestClient(app) as c:
        def auth(email, pw):
            return {"Authorization": "Bearer " + c.post("/login", json={"email": email, "password": pw}).json()["access_token"]}
        c.analyst, c.customer = auth("priya@finguard.com", "Analyst@123"), auth("customer@finguard.com", "Customer@123")
        yield c
    cur.execute("DELETE FROM audit_log WHERE log_id > %s", (mark,))             # only what these tests added
    conn.commit()
    conn.close()


def test_api_returns_the_detection_log(api, pg):
    aid = alert_ids(pg, rule="RAPID_TRANSFERS")[0]
    r = api.get(f"/logs/alerts/{aid}", headers=api.analyst)
    assert r.status_code == 200 and r.json()["rule"]["name"] == "RAPID_TRANSFERS" and r.json()["features"]["transfers_last_10min"] >= 6
    assert api.get("/logs/alerts/99999999", headers=api.analyst).status_code == 404
    s = api.get("/logs/summary", headers=api.analyst).json()
    assert s["documents"] >= 125 and len(s["by_rule"]) >= 4


def test_customers_cannot_read_detection_logs(api, pg):
    assert api.get(f"/logs/alerts/{alert_ids(pg)[0]}", headers=api.customer).status_code == 403
    assert api.get("/logs/summary", headers=api.customer).status_code == 403
    assert api.get("/logs/summary").status_code == 401


def test_mongodb_outage_does_not_break_fraud_detection(api, pg, mdb):
    """MongoDB goes down: the logs return 503, but alerts, transfers and the dashboard data keep working."""
    working = mongo.get_client()
    mongo.set_client(MongoClient("mongodb://127.0.0.1:1", serverSelectionTimeoutMS=300))   # nothing listens there
    try:
        assert api.get("/logs/summary", headers=api.analyst).status_code == 503
        assert api.get(f"/logs/alerts/{alert_ids(pg)[0]}", headers=api.analyst).status_code == 503
        assert api.get("/health").json()["mongodb"] == "unavailable"
        assert api.get("/alerts", headers=api.analyst).status_code == 200                   # PostgreSQL side unaffected
        assert api.get("/stats", headers=api.analyst).status_code == 200
        with pytest.raises(PyMongoError):
            mongo_sync.sync_once(pg, mongo.get_db())                                         # worker fails cleanly, can retry
    finally:
        mongo.set_client(working)
    assert api.get("/logs/summary", headers=api.analyst).status_code == 200                # and recovers by itself


def test_check_command_reports_status(mdb, capsys):
    assert mongo_sync.check() == 0
    out = capsys.readouterr().out
    assert "reachable" in out and "write test OK" in out


def test_worker_mirrors_an_analyst_review_within_seconds_via_notify(mdb, pg):
    """An analyst changes a status in PostgreSQL -> the audit trigger sends NOTIFY -> MongoDB shows it at once."""
    mongo_sync.sync_once(pg, mdb)
    alert = alert_ids(pg, status="open")[0]
    stop = threading.Event()
    worker = threading.Thread(target=mongo_sync.watch, args=(stop, 20, True), daemon=True)   # 20 s poll: only NOTIFY can be fast
    worker.start()
    time.sleep(1.5)
    cur = pg.cursor()
    try:
        cur.execute("UPDATE fraud_alerts SET status = 'reviewing' WHERE alert_id = %s", (alert,))
        t0, doc = time.time(), None
        while time.time() - t0 < 8:
            doc = mdb.alert_logs.find_one({"_id": alert})
            if doc["status"] == "reviewing":
                break
            time.sleep(0.1)
        assert doc["status"] == "reviewing" and time.time() - t0 < 5
        assert [h["status"] for h in doc["status_history"]] == ["open", "reviewing"]
        print(f"\n   -> status change mirrored to MongoDB {time.time() - t0:.2f} s later")
    finally:
        stop.set()
        worker.join(timeout=25)
        cur.execute("UPDATE fraud_alerts SET status = 'open' WHERE alert_id = %s", (alert,))
        cur.execute("DELETE FROM audit_log WHERE action LIKE %s", (f"alert {alert} status%",))
        mdb.alert_logs.update_one({"_id": alert}, {"$set": {"status": "open", "status_history": [
            {"status": "open", "at": datetime.now()}]}})
