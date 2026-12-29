"""
Compares the fraud_alerts table with the injected ground truth (data/injected_cases.csv).
Run AFTER:  python app/seed.py   and   python app/backfill.py
Run:  python tests/check_detection.py
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CODE = {"RAPID_TRANSFERS": "R1", "UNUSUAL_AMOUNT": "R2", "NEW_CITY_OR_DEVICE": "R3", "DEPOSIT_THEN_DRAIN": "R4"}


def main():
    labels = ROOT / "data" / "injected_cases.csv"
    if not labels.exists():
        sys.exit("data/injected_cases.csv not found - run python app/seed.py first.")
    expected, case_rows = {}, {}
    with open(labels) as f:
        for r in csv.DictReader(f):
            case_rows.setdefault(r["rule"], set()).add(int(r["txn_id"]))
            if r["expect_alert"] == "1":
                expected.setdefault(r["rule"], set()).add(int(r["txn_id"]))

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT a.txn_id, r.rule_name FROM fraud_alerts a JOIN fraud_rules r USING (rule_id)")
    alerts = {}
    for txn_id, rule_name in cur.fetchall():
        alerts.setdefault(CODE[rule_name], set()).add(txn_id)
    cur.execute("SELECT COUNT(*) FROM fraud_alerts")
    total = cur.fetchone()[0]
    conn.close()
    if total == 0:
        sys.exit("fraud_alerts is empty - run python app/backfill.py first.")

    print(f"Alerts in database: {total}\n")
    print(f"{'Rule':<5}{'expected':>9}{'detected':>10}{'missed':>8}{'false alerts':>14}")
    ok = True
    for rule in ("R1", "R2", "R3", "R4"):
        exp, got = expected.get(rule, set()), alerts.get(rule, set())
        missed, false_alerts = exp - got, got - case_rows.get(rule, set())
        ok &= not missed and not false_alerts
        print(f"{rule:<5}{len(exp):>9}{len(exp & got):>10}{len(missed):>8}{len(false_alerts):>14}")
    print("\nThe alerts table matches the ground truth exactly." if ok else "\nMismatch - see the table above.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
