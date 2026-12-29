"""
MongoDB access for FinGuard.

PostgreSQL holds the money and the alerts (strict, relational, ACID).
MongoDB holds the flexible, fast-growing extras - one 'alert_logs' document per alert with the
detection features and status history, one 'model_scores' document per scored transaction, one 'model_runs'
document per ML training run, and one 'email_outbox' document per simulated alert e-mail.

The rest of the system never depends on MongoDB: if it is down, transfers, rules and alerts keep
working and only the "detection log" views are unavailable.
"""
import re
from datetime import datetime

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

from app.config import MONGO_DB, MONGO_URL

_client = None


def get_client():
    global _client
    if _client is None:
        # short timeouts: a missing MongoDB must fail fast, never freeze the API
        _client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=2500, connectTimeoutMS=2500)
    return _client


def safe_url(url=None):
    """The MongoDB address without its password, for messages."""
    return re.sub(r"://([^:/@]+):[^@]*@", r"://\1:***@", url or MONGO_URL)


def set_client(client):
    """Replace the client (used by the tests)."""
    global _client
    _client = client


def get_db():
    return get_client()[MONGO_DB]


def is_available():
    try:
        get_client().admin.command("ping")
        return True
    except PyMongoError:
        return False


def ensure_indexes(db=None):
    db = db if db is not None else get_db()
    db.alert_logs.create_index([("txn_id", ASCENDING)])
    db.alert_logs.create_index([("account_id", ASCENDING), ("created_at", DESCENDING)])
    db.alert_logs.create_index([("rule.name", ASCENDING), ("created_at", DESCENDING)])
    db.alert_logs.create_index([("status", ASCENDING)])
    db.model_runs.create_index([("trained_at", DESCENDING)])
    db.email_outbox.create_index([("sent_at", DESCENDING)])


def get_alert_log(alert_id, db=None):
    db = db if db is not None else get_db()
    return db.alert_logs.find_one({"_id": int(alert_id)})


def summary_by_rule(db=None):
    """MongoDB aggregation pipeline: what do the alerts of each rule look like?"""
    db = db if db is not None else get_db()
    pipeline = [
        {"$group": {
            "_id": "$rule.name",
            "alerts": {"$sum": 1},
            "avg_amount": {"$avg": "$features.amount"},
            "avg_amount_to_avg_ratio": {"$avg": "$features.amount_to_avg_ratio"},
            "max_transfers_last_10min": {"$max": "$features.transfers_last_10min"},
            "new_city_alerts": {"$sum": {"$cond": ["$features.new_city", 1, 0]}},
            "new_device_alerts": {"$sum": {"$cond": ["$features.new_device", 1, 0]}},
            "confirmed_fraud": {"$sum": {"$cond": [{"$eq": ["$status", "confirmed"]}, 1, 0]}},
        }},
        {"$sort": {"alerts": -1}},
    ]
    out = []
    for row in db.alert_logs.aggregate(pipeline):
        row["rule"] = row.pop("_id")
        for k in ("avg_amount", "avg_amount_to_avg_ratio"):
            row[k] = round(row[k], 2) if row.get(k) is not None else None
        out.append(row)
    return out


def log_model_run(metrics, db=None):
    """Store one ML training run (precision, recall, F1, parameters ...)."""
    db = db if db is not None else get_db()
    doc = {"trained_at": datetime.now(), **metrics}
    db.model_runs.insert_one(doc)
    return doc


def latest_model_run(dataset, db=None):
    db = db if db is not None else get_db()
    return db.model_runs.find_one({"dataset": dataset}, {"_id": 0}, sort=[("trained_at", DESCENDING)])
