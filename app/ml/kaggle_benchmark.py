"""
Benchmark on real card transactions: the Kaggle credit card fraud dataset of the ULB Machine Learning Group.
Download creditcard.csv from https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud into the data folder, then:

    python app/ml/kaggle_benchmark.py                     (needs requirements-ml.txt; one to two minutes)
    python app/ml/kaggle_benchmark.py path/to/creditcard.csv

Its columns are anonymised (V1..V28), so these models are only measured here; they never score FinGuard transactions.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from app.config import ROOT  # noqa: E402
from app.ml import models as ml  # noqa: E402
from app.ml.store import save_run  # noqa: E402


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "creditcard.csv"
    if not path.exists():
        sys.exit(f"{path} not found. See the instructions at the top of this file.")
    try:
        import pandas as pd
        from sklearn.model_selection import train_test_split
        import xgboost  # noqa: F401
    except Exception as e:                        # noqa: BLE001  (missing, or blocked by Windows)
        sys.exit(f"The benchmark has to train on this data, but a library could not be loaded: {' '.join(str(e).split())[-200:]}\n"
                 "Nothing is lost: the web app shows the results that came with the project.")
    data = pd.read_csv(path)
    found = len(data)
    data = data.drop_duplicates()                     # identical rows could land in both training and test data
    y = data.pop("Class").to_numpy(dtype=int)
    X = data.drop(columns="Time").to_numpy(dtype=float)
    print(f"{found:,} transactions, {found - len(data):,} exact duplicates removed, {y.sum()} fraudulent ({y.mean():.2%})")
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.3, stratify=y, random_state=42)
    print(f"Training on {len(y_train):,}, testing on {len(y_test):,} ...\n")
    models = {**ml.fit_forests(X_train, y_train), **ml.fit_xgboost(X_train, y_train)}
    metrics = ml.evaluate({n: ml.library_score(n, m, X_test) for n, m in models.items()},
                          {n: ml.threshold(n, m) for n, m in models.items()}, y_test)
    ml.print_table(metrics)
    print()
    save_run({"dataset": "kaggle_ulb", "version": datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"),
              "train_rows": len(y_train), "test_rows": len(y_test), "train_fraud": int(y_train.sum()),
              "test_fraud": int(y_test.sum()), "contamination": 0.02, "split": "30% of the transactions held out", "models": metrics})


if __name__ == "__main__":
    main()
