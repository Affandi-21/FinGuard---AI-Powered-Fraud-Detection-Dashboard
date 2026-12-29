"""
Trains Isolation Forest, Random Forest and XGBoost on the synthetic transactions and reports how well they do
on held-out accounts. Needs the seeded data:  python app/seed.py  and  python app/backfill.py  first.

Training needs scikit-learn and XGBoost (requirements-ml.txt). If one of them is missing or blocked by Windows, the
models delivered with the project (models/included_models.json, trained with these libraries on the same kind of
data) take its place and are tested on YOUR data, so all three models always work.

Run:  python app/ml/train.py                 (about a minute)
      python app/ml/train.py --included      do not train, use the delivered models
      python app/ml/train.py --alert-days 0  do not raise model alerts for past transactions

Labels come from data/injected_cases.csv. 30% of the accounts are kept for testing: their transactions are never
trained on. Afterwards the Isolation Forest scores the transactions of the last --alert-days days, so the
dashboard has model alerts to show; new transactions are scored by app/worker.py.
"""
import argparse
import csv
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from pymongo.errors import PyMongoError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from app import is_policy_block, mongo  # noqa: E402
from app.config import ROOT  # noqa: E402
from app.db import get_conn  # noqa: E402
from app.ml import models as ml  # noqa: E402
from app.ml import trees  # noqa: E402
from app.ml.features import FEATURES, as_matrix, load_features  # noqa: E402
from app.ml.scoring import Scorer  # noqa: E402
from app.ml.store import INCLUDED_FILE, read_models, save_models, save_run  # noqa: E402

TEST_SHARE = 0.3
SEED = 42
RULES = ("R1", "R2", "R3", "R4")


def read_labels():
    f = ROOT / "data" / "injected_cases.csv"
    if not f.exists():
        sys.exit("data/injected_cases.csv not found - run  python app/seed.py  first.")
    with open(f, newline="") as fh:
        return {int(r["txn_id"]): r["rule"] for r in csv.DictReader(fh) if r["expect_alert"] == "1"}


def split_accounts(accounts, fraud_rule):
    """Chooses the test accounts: 30% of the fraud accounts of EACH rule and 30% of the others."""
    rng, test, done = random.Random(SEED), set(), set()
    groups = [sorted({a for a, r in zip(accounts, fraud_rule) if r == rule}) for rule in RULES] + [sorted(set(accounts))]
    for group in groups:
        group = [a for a in group if a not in done]
        test.update(rng.sample(group, round(len(group) * TEST_SHARE)))
        done.update(group)
    return test


def train(X, y):
    """Trains what this computer can train. Returns ({name: exported model}, thresholds, medium_from or None)."""
    exported, thresholds, medium_from = {}, {}, None
    try:
        import numpy as np
        X, y = np.array(X), np.array(y)
        models = ml.fit_forests(X, y)
        exported["isolation_forest"] = trees.from_isolation_forest(models["isolation_forest"])
        exported["random_forest"] = trees.from_random_forest(models["random_forest"])
        thresholds = {n: ml.threshold(n, m) for n, m in models.items()}
        medium_from = float(np.quantile(ml.library_score("isolation_forest", models["isolation_forest"], X), 0.995))
    except Exception as e:                        # noqa: BLE001  (missing, or blocked by Windows)
        explain("scikit-learn", e)
        exported, thresholds = {}, {}
    try:
        import numpy as np
        exported["xgboost"] = trees.from_xgboost(ml.fit_xgboost(np.array(X), np.array(y))["xgboost"])
        thresholds["xgboost"] = 0.5
    except Exception as e:                        # noqa: BLE001
        explain("XGBoost", e)
    return exported, thresholds, medium_from


def explain(library, error):
    reason = " ".join(str(error).split())
    print(f"      {library} cannot be used on this computer now"
          f"{' (blocked by Windows Application Control)' if is_policy_block(reason) else ': ' + reason[-160:]}.\n"
          "      The delivered model is used instead.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--alert-days", type=int, default=3, help="raise model alerts for the last N days (default 3)")
    ap.add_argument("--included", action="store_true", help="do not train, use the delivered models")
    args = ap.parse_args()
    labels = read_labels()
    pg = get_conn()
    pg.autocommit = True
    start = time.time()
    print("[1/4] Computing the features of every transaction ...")
    rows = load_features(pg)
    if not rows or not set(labels) <= {r["txn_id"] for r in rows}:
        sys.exit("The database does not match data/injected_cases.csv - run  python app/seed.py  and  python app/backfill.py  again.")
    accounts = [r["account_id"] for r in rows]
    fraud_rule = [labels.get(r["txn_id"], "") for r in rows]
    y, X = [int(r != "") for r in fraud_rule], as_matrix(rows)
    print(f"      {len(rows):,} transactions, {sum(y)} fraudulent, in {time.time() - start:.0f} s")

    # The delivered models were tested on the accounts listed in their file. Using the same ones keeps the test fair
    # for them too: they were never trained on these accounts.
    included = read_models(INCLUDED_FILE) if INCLUDED_FILE.exists() else None
    test_accounts = set(included["test_accounts"]) if included else split_accounts(accounts, fraud_rule)
    test = [a in test_accounts for a in accounts]
    train_rows = [i for i, t in enumerate(test) if not t]
    test_rows = [i for i, t in enumerate(test) if t]
    y_test = [y[i] for i in test_rows]
    if args.included:
        print("[2/4] Using the delivered models")
        exported, thresholds, medium_from = {}, {}, None
    else:
        print(f"[2/4] Training on {len(train_rows):,} transactions ({sum(y) - sum(y_test)} fraudulent) ...")
        exported, thresholds, medium_from = train([X[i] for i in train_rows], [y[i] for i in train_rows])
    trained_here = sorted(exported)
    missing = [n for n in ml.LABELS if n not in exported]
    if missing and not included:
        sys.exit("The delivered models (models/included_models.json) are missing. Copy that file from the project zip.")
    for name in missing:
        exported[name], thresholds[name] = included["models"][name], included["thresholds"][name]
    if medium_from is None:
        medium_from = included["medium_from"]

    print(f"[3/4] Testing on {len(test_rows):,} transactions of accounts the models have never seen ({sum(y_test)} fraudulent)\n")
    X_test = [X[i] for i in test_rows]
    scores = {name: trees.score(exported[name], X_test) for name in ml.LABELS}
    metrics = ml.evaluate(scores, thresholds, y_test)
    for name, m in metrics.items():
        caught = {rule: [s >= thresholds[name] for s, i in zip(scores[name], test_rows) if fraud_rule[i] == rule] for rule in RULES}
        m["recall_by_rule"] = {rule: round(sum(c) / len(c), 3) for rule, c in caught.items() if c}
        m["trained_here"] = name in trained_here
    ml.print_table(metrics)
    reached = metrics["isolation_forest"]["recall"] >= 0.70
    print(f"\n      Proposal target, Isolation Forest recall of at least 70%: {'MET' if reached else 'NOT MET'}\n")

    version = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    save_models({"version": version, "features": FEATURES, "thresholds": thresholds, "medium_from": medium_from,
                 "test_accounts": sorted(test_accounts), "models": exported})
    save_run({"dataset": "synthetic", "version": version, "features": FEATURES, "train_rows": len(train_rows),
              "test_rows": len(test_rows), "train_fraud": sum(y) - sum(y_test), "test_fraud": sum(y_test),
              "contamination": 0.02, "split": "30% of the accounts held out", "models": metrics})

    print(f"[4/4] Raising model alerts for the last {args.alert_days} day(s) ...")
    cur = pg.cursor()
    cur.execute("DELETE FROM fraud_alerts WHERE rule_id IS NULL AND status = 'open'")     # from an earlier model; reviewed ones stay
    cur.execute("UPDATE fraud_alerts SET anomaly_score = NULL WHERE rule_id IS NOT NULL")
    try:
        mongo.get_db().model_scores.drop()
        mongo.get_db().alert_logs.delete_many({"rule.id": None, "status": "open"})
    except PyMongoError:
        pass
    # recent transactions, plus every transaction that already has a rule alert (so its page can show the scores)
    cur.execute("SELECT txn_id FROM transactions WHERE txn_time >= CURRENT_DATE - %s UNION SELECT txn_id FROM fraud_alerts", (args.alert_days,))
    print(f"      {Scorer().score_transactions(pg, [r[0] for r in cur.fetchall()])} model alerts created")
    pg.close()


if __name__ == "__main__":
    main()
