"""The three models, how they are trained and how they are measured (shared by train.py and kaggle_benchmark.py).
  Isolation Forest  learns what is normal, without fraud labels; the most unusual 2% cross its threshold
  Random Forest     learns from labelled fraud (many independent trees that vote)
  XGBoost           learns from labelled fraud (trees built one after another, each correcting the last)
Training needs scikit-learn and XGBoost (requirements-ml.txt). They are loaded inside the functions, because
Windows blocks them on some computers; everything else here is pure Python."""

LABELS = {"isolation_forest": "Isolation Forest", "random_forest": "Random Forest", "xgboost": "XGBoost"}


def fit_forests(X, y, contamination=0.02, seed=42):
    """{name: fitted model} for the two scikit-learn models."""
    from sklearn.ensemble import IsolationForest, RandomForestClassifier
    return {
        "isolation_forest": IsolationForest(n_estimators=200, contamination=contamination, random_state=seed, n_jobs=-1).fit(X),
        "random_forest": RandomForestClassifier(n_estimators=200, min_samples_leaf=2, class_weight="balanced_subsample",
                                                random_state=seed, n_jobs=-1).fit(X, y),
    }


def fit_xgboost(X, y, seed=42):
    from xgboost import XGBClassifier
    return {"xgboost": XGBClassifier(n_estimators=300, max_depth=5, learning_rate=0.1, subsample=0.9, colsample_bytree=0.9,
                                     scale_pos_weight=float((y == 0).sum() / max(1, (y == 1).sum())) ** 0.5,
                                     eval_metric="aucpr", random_state=seed, n_jobs=-1).fit(X, y)}


def threshold(name, model):
    """The score from which a transaction is flagged."""
    return float(-model.offset_) if name == "isolation_forest" else 0.5


def library_score(name, model, X):
    """The score computed by the library itself (see trees.py for the pure Python version)."""
    return -model.score_samples(X) if name == "isolation_forest" else model.predict_proba(X)[:, 1]


def average_precision(y, scores):
    """Area under the precision-recall curve; equal scores count as one step."""
    pairs = sorted(zip(scores, y), key=lambda p: -p[0])
    total = sum(y)
    area = caught = before = 0
    for i, (s, fraud) in enumerate(pairs):
        caught += fraud
        if i + 1 == len(pairs) or pairs[i + 1][0] != s:
            area += (caught - before) * caught / (i + 1)
            before = caught
    return area / total if total else 0.0


def evaluate(scores, thresholds, y):
    """Metrics from {model name: scores} on data the models have never seen."""
    out, y = {}, [int(v) for v in y]
    for name, s in scores.items():
        s = [float(v) for v in s]
        flagged = [v >= thresholds[name] for v in s]
        tp = sum(1 for f, v in zip(flagged, y) if f and v)
        fp, fn = sum(flagged) - tp, sum(y) - tp
        precision, recall = tp / max(1, tp + fp), tp / max(1, tp + fn)
        out[name] = {"label": LABELS[name], "precision": round(precision, 4), "recall": round(recall, 4),
                     "f1": round(2 * tp / max(1, 2 * tp + fp + fn), 4), "pr_auc": round(average_precision(y, s), 4),
                     "threshold": round(thresholds[name], 4), "true_positives": tp, "false_positives": fp,
                     "false_negatives": fn, "true_negatives": len(y) - tp - fp - fn}
    return out


def print_table(metrics):
    print(f"{'model':<18}{'precision':>10}{'recall':>9}{'F1':>8}{'PR-AUC':>9}{'caught':>9}{'missed':>8}{'false alarms':>14}")
    for m in metrics.values():
        print(f"{m['label']:<18}{m['precision']:>10.3f}{m['recall']:>9.3f}{m['f1']:>8.3f}{m['pr_auc']:>9.3f}"
              f"{m['true_positives']:>9}{m['false_negatives']:>8}{m['false_positives']:>14}")
