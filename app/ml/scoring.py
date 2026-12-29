"""Scores transactions with the trained models. Every score goes to MongoDB (model_scores). Only the Isolation
Forest raises alerts (rule_id NULL, severity low or medium); the other two models are there to compare."""
from datetime import datetime

from psycopg2.extras import execute_values
from pymongo import UpdateOne
from pymongo.errors import PyMongoError

from app import mongo
from app.ml.features import as_matrix, load_features
from app.ml.store import model_file, read_models
from app.ml.trees import score

BATCH = 2000


class Scorer:
    def __init__(self):
        self.bundle, self.loaded, self.last_id, self.recent = None, None, None, set()

    def load(self):
        """Loads the model file, and loads it again after a new training run. False = no model file."""
        path = model_file()
        if not path.exists():
            return False
        changed = (path, path.stat().st_mtime)
        if changed != self.loaded:
            self.bundle, self.loaded = read_models(path), changed
        return True

    def score_transactions(self, pg, txn_ids):
        """Returns the number of new model alerts."""
        if not txn_ids or not self.load():
            return 0
        created, b = 0, self.bundle
        for i in range(0, len(txn_ids), BATCH):
            rows = load_features(pg, txn_ids[i:i + BATCH])
            if not rows:
                continue
            X = as_matrix(rows, b["features"])
            scores = {name: score(m, X) for name, m in b["models"].items()}
            ids = [r["txn_id"] for r in rows]
            created += self._write_alerts(pg, ids, scores["isolation_forest"])
            self._write_scores(ids, X, scores)
        return created

    def _write_alerts(self, pg, ids, anomaly):
        limit, medium = self.bundle["thresholds"]["isolation_forest"], self.bundle["medium_from"]
        cur = pg.cursor()
        # A transaction a rule already caught keeps that alert and gets the score added; it needs no second alert.
        execute_values(cur, "UPDATE fraud_alerts a SET anomaly_score = v.score FROM (VALUES %s) v(txn_id, score) "
                            "WHERE a.txn_id = v.txn_id AND a.rule_id IS NOT NULL",
                       [(t, round(float(s), 4)) for t, s in zip(ids, anomaly)], template="(%s::bigint, %s::numeric)")
        flagged = [(t, round(float(s), 4), "medium" if s >= medium else "low") for t, s in zip(ids, anomaly) if s >= limit]
        if not flagged:
            return 0
        made = execute_values(cur, """
            INSERT INTO fraud_alerts (txn_id, anomaly_score, severity, created_at)
            SELECT v.txn_id, v.score, v.severity, t.txn_time FROM (VALUES %s) v(txn_id, score, severity)
            JOIN transactions t ON t.txn_id = v.txn_id
            WHERE NOT EXISTS (SELECT 1 FROM fraud_alerts a WHERE a.txn_id = v.txn_id)
            ON CONFLICT DO NOTHING RETURNING alert_id""", flagged, template="(%s::bigint, %s::numeric, %s::varchar)", fetch=True)
        return len(made)

    def _write_scores(self, ids, X, scores):
        now = datetime.now()
        limits, names = self.bundle["thresholds"], self.bundle["features"]
        docs = [UpdateOne({"_id": t}, {"$set": {
            "model_version": self.bundle["version"], "scored_at": now, "features": dict(zip(names, X[i])),
            "scores": {n: {"score": round(float(s[i]), 4), "threshold": round(limits[n], 4), "flagged": bool(s[i] >= limits[n])}
                       for n, s in scores.items()}}}, upsert=True) for i, t in enumerate(ids)]
        try:
            mongo.get_db().model_scores.bulk_write(docs, ordered=False)
        except PyMongoError:
            pass                                      # alerts matter most; scores are only extra detail

    def score_new(self, pg):
        """Scores what arrived since the last call. Ids can become visible slightly out of order (a slow transfer
        commits after a faster, later one), so the newest 200 ids are always looked at again."""
        cur = pg.cursor()
        cur.execute("SELECT COALESCE(MAX(txn_id), 0) FROM transactions")
        newest = cur.fetchone()[0]
        if self.last_id is None or newest < self.last_id:           # first run, or the database was reset
            self.last_id, self.recent = self._last_scored(newest), set()
            cur.execute("SELECT txn_id FROM transactions WHERE txn_id > %s AND txn_id <= %s", (self.last_id - 200, self.last_id))
            self.recent = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT txn_id FROM transactions WHERE txn_id > %s ORDER BY txn_id", (self.last_id - 200,))
        ids = [r[0] for r in cur.fetchall() if r[0] not in self.recent]
        if not self.load():
            return 0
        created = self.score_transactions(pg, ids)
        self.last_id = max([self.last_id, *ids])
        self.recent = {t for t in self.recent | set(ids) if t > self.last_id - 200}
        return created

    @staticmethod
    def _last_scored(newest):
        """Where to continue after a restart: the newest scored transaction, or 'from now on' if nothing is known."""
        try:
            doc = mongo.get_db().model_scores.find_one({"_id": {"$lte": newest}}, sort=[("_id", -1)])
        except PyMongoError:
            doc = None
        return doc["_id"] if doc else newest
