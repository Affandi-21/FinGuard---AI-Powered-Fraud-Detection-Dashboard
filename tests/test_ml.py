"""
ML models and the background worker, end to end. Needs:  seed.py, backfill.py and ml/train.py
Run:  python -m pytest tests/test_ml.py -v -s      (uses your MongoDB in a separate database, or a simulator)
"""
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import worker
from app.config import ROOT
from app.db import get_conn
from app.ml.features import FEATURES, load_features
from app.ml.scoring import Scorer
from app.ml.store import latest_run, model_file
from test_mongo import mdb  # noqa: F401  (fixture)

if not model_file().exists():
    pytest.skip("No model file (python app/ml/train.py)", allow_module_level=True)


@pytest.fixture
def account():
    """A committed test account with six ordinary transactions; removed afterwards."""
    conn = get_conn()
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("INSERT INTO users (full_name, email, password_hash, role) VALUES ('ML Test', %s, 'x', 'customer') RETURNING user_id",
                (f"test_{uuid.uuid4().hex[:10]}@test.com",))
    user = cur.fetchone()[0]
    cur.execute("INSERT INTO accounts (user_id, balance) VALUES (%s, 100000) RETURNING account_id", (user,))
    acc = cur.fetchone()[0]
    for i in range(6):
        add(cur, acc, 1000, datetime.now() - timedelta(days=3) + timedelta(hours=i))
    yield cur, acc
    cur.execute("DELETE FROM fraud_alerts WHERE txn_id IN (SELECT txn_id FROM transactions WHERE account_id = %s)", (acc,))
    cur.execute("DELETE FROM transactions WHERE account_id = %s", (acc,))
    cur.execute("DELETE FROM accounts WHERE account_id = %s", (acc,))
    cur.execute("DELETE FROM users WHERE user_id = %s", (user,))
    conn.close()


def add(cur, acc, amount, when, city="Mumbai", device="D-1", kind="withdrawal"):
    cur.execute("INSERT INTO transactions (account_id, txn_type, amount, city, device_id, txn_time) VALUES (%s,%s,%s,%s,%s,%s) RETURNING txn_id",
                (acc, kind, amount, city, device, when))
    return cur.fetchone()[0]


def test_features_describe_the_transaction(account):
    cur, acc = account
    now = datetime.now()
    deposit = add(cur, acc, 2000, now - timedelta(minutes=10), kind="deposit")
    drain = add(cur, acc, 1800, now, city="Dubai")
    f = {r.pop("txn_id"): r for r in load_features(cur.connection, [deposit, drain])}
    d = f[drain]
    assert list(d)[1:] == ["amount", "hour_of_day", "txns_last_hour", "amount_to_avg_ratio", "new_city", "new_device",
                                   "transfers_last_10min", "share_of_recent_deposit"] and set(FEATURES) == set(list(d)[1:])
    assert (d["txns_last_hour"], d["new_city"], d["new_device"], d["share_of_recent_deposit"]) == (2, 1, 0, 0.9)
    assert d["amount_to_avg_ratio"] == pytest.approx(1800 / (8000 / 7))
    assert f[deposit]["new_city"] == 0 and f[deposit]["share_of_recent_deposit"] == 0


def test_all_three_models_were_tested_and_the_recall_target_is_met():
    run = latest_run("synthetic")
    assert set(run["models"]) == {"isolation_forest", "random_forest", "xgboost"}
    assert run["models"]["isolation_forest"]["recall"] >= 0.70                                # the proposal's target
    for m in run["models"].values():
        assert m["true_positives"] + m["false_negatives"] == run["test_fraud"]


def test_model_alert_is_raised_once_and_only_without_a_rule_alert(mdb, account):  # noqa: F811
    cur, acc = account
    pg, scorer = cur.connection, Scorer()
    now = datetime.now()
    normal = add(cur, acc, 1000, now - timedelta(hours=5))
    odd = add(cur, acc, 2900, now.replace(hour=2, minute=0), kind="deposit")                 # large and at night, but under 3x: no rule
    ruled = add(cur, acc, 50000, now)                                                         # R2
    scorer.bundle, scorer.loaded = None, None
    assert scorer.load()
    scorer.bundle["thresholds"]["isolation_forest"] = 0.0                                     # every score is over the limit ...
    created = scorer.score_transactions(pg, [odd, ruled])
    cur.execute("SELECT txn_id, rule_id, severity, anomaly_score, status FROM fraud_alerts WHERE txn_id = ANY(%s) ORDER BY 1", ([normal, odd, ruled],))
    ml_alert, rule_alert = cur.fetchall()
    assert created == 1 and ml_alert[0] == odd and ml_alert[1] is None and ml_alert[2] in ("low", "medium") and ml_alert[4] == "open"
    assert rule_alert[0] == ruled and rule_alert[1] == 2 and 0 < rule_alert[3] < 1            # ... but a rule alert only gets the score
    assert scorer.score_transactions(pg, [odd, ruled]) == 0                                   # repeating adds nothing
    doc = mdb.model_scores.find_one({"_id": ruled})
    assert set(doc["scores"]) == {"isolation_forest", "random_forest", "xgboost"} and doc["features"]["amount"] == 50000


def test_worker_scores_logs_and_emails_a_live_transaction_within_two_seconds(mdb, account):  # noqa: F811
    """Proposal: an alert exists within 2 seconds of a flagged transaction. Here: rule alert, model scores, MongoDB log, e-mail."""
    cur, acc = account
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, args=(stop, 20, True), daemon=True)            # 20 s poll: only NOTIFY can be fast
    thread.start()
    time.sleep(6)                                                                              # start-up: load models, first sync
    try:
        start = time.time()
        txn = add(cur, acc, 50000, datetime.now())
        cur.execute("SELECT alert_id FROM fraud_alerts WHERE txn_id = %s", (txn,))
        alert = cur.fetchone()[0]                                                              # the trigger is part of the insert
        mail = None
        while mail is None and time.time() - start < 10:
            mail = mdb.email_outbox.find_one({"_id": alert})
            time.sleep(0.02)
        took = time.time() - start
        assert mail and mail["simulated"] and "priya@finguard.com" in mail["to"] and "Unusual amount" in mail["subject"]
        assert mdb.model_scores.find_one({"_id": txn}) and mdb.alert_logs.find_one({"_id": alert})["anomaly_score"] > 0
        assert took < 2, f"took {took:.2f} s"
        print(f"\n   -> alert, model scores, log and e-mail after {took:.2f} s")
    finally:
        stop.set()
        thread.join(timeout=25)


def test_api_shows_models_scores_and_emails_to_staff_only(mdb, account):  # noqa: F811
    from app.main import app
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(log_id), 0) FROM audit_log")
    mark = cur.fetchone()[0]
    conn.commit()
    mdb.model_scores.update_one({"_id": 1}, {"$set": {"scores": {}}}, upsert=True)
    with TestClient(app) as c:
        def auth(email, pw):
            return {"Authorization": "Bearer " + c.post("/login", json={"email": email, "password": pw}).json()["access_token"]}
        analyst, customer = auth("priya@finguard.com", "Analyst@123"), auth("customer@finguard.com", "Customer@123")
        for url in ("/models", "/logs/emails", "/logs/scores/1"):
            assert c.get(url, headers=analyst).status_code == 200, url
            assert c.get(url, headers=customer).status_code == 403, url
        assert c.get("/logs/scores/999999999", headers=analyst).status_code == 404
    cur.execute("DELETE FROM audit_log WHERE log_id > %s", (mark,))
    conn.commit()
    conn.close()


def test_pure_python_scores_equal_the_libraries():
    """The exported trees must give the same scores as scikit-learn and XGBoost themselves."""
    try:
        import numpy as np
        from sklearn.metrics import average_precision_score
        from app.ml import models as ml, trees
        rng = np.random.default_rng(1)
        X = np.column_stack([rng.lognormal(7, 1.5, 6000), rng.integers(0, 24, 6000), rng.random((6000, 4))])
        y = ((X[:, 0] > 3000) & (X[:, 1] < 6)).astype(int)
        models = {**ml.fit_forests(X, y), **ml.fit_xgboost(X, y)}
    except Exception as e:                        # noqa: BLE001
        pytest.skip(f"scikit-learn or XGBoost cannot be loaded here: {str(e)[:80]}")
    for name, export in (("isolation_forest", trees.from_isolation_forest), ("random_forest", trees.from_random_forest),
                         ("xgboost", trees.from_xgboost)):
        ours, theirs = trees.score(export(models[name]), X.tolist()), ml.library_score(name, models[name], X)
        assert np.abs(np.array(ours) - theirs).max() < 1e-5, name
        assert ml.average_precision(y.tolist(), theirs.tolist()) == pytest.approx(average_precision_score(y, theirs))


def test_everything_except_training_works_while_windows_blocks_the_libraries():
    """Starts Python with every library that FinGuard can do without blocked, as Windows Application Control does."""
    code = """
import sys
class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('numpy', 'pandas', 'scipy', 'sklearn', 'xgboost', 'joblib', 'cryptography', 'httptools', 'websockets', 'greenlet'):
            raise ImportError(f'DLL load failed while importing {name}: An Application Control policy has blocked this file.')
sys.meta_path.insert(0, Block())
import app.main, app.worker, app.seed, app.backfill
from app.ml import train
from app.ml.store import read_models, INCLUDED_FILE
from app.ml.trees import score
exported, _, _ = train.train([[1.0] * 8], [0])
assert exported == {}
models = read_models(INCLUDED_FILE)['models']
assert all(0 <= score(m, [[1000, 12, 1, 1, 0, 0, 0, 0]])[0] <= 1 for m in models.values()) and len(models) == 3
print('fine')
"""
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip().endswith("fine"), r.stderr
    assert r.stdout.count("blocked by Windows Application Control") == 2
