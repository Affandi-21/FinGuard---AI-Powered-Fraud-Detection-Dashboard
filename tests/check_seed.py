"""
Checks the seed data against the four fraud-rule definitions.

For each rule it runs the rule's SQL over ALL transactions and compares the result with
data/injected_cases.csv:
   missed        = injected transactions that SHOULD be flagged but were not
   false alerts  = flagged transactions that are not part of any injected case

Run:  python tests/check_seed.py        (takes a few seconds to a minute)
"""
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

RULES = {
    "R1": """  -- more than 5 transfers out of one account within 10 minutes
        SELECT txn_id FROM (
          SELECT txn_id, COUNT(*) OVER (PARTITION BY account_id ORDER BY txn_time
                 RANGE BETWEEN INTERVAL '10 minutes' PRECEDING AND CURRENT ROW) AS c
          FROM transactions WHERE txn_type = 'transfer_out') t
        WHERE c > 5""",
    "R2": """  -- amount > 3x the average of the account's earlier transactions (needs >= 5 earlier)
        SELECT txn_id FROM (
          SELECT txn_id, amount,
                 AVG(amount) OVER w AS avg_prev, COUNT(*) OVER w AS n_prev
          FROM transactions
          WINDOW w AS (PARTITION BY account_id ORDER BY txn_time, txn_id
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)) t
        WHERE n_prev >= 5 AND amount > 3 * avg_prev""",
    "R3": """  -- city or device not seen on this account in the previous 30 days
        -- (needs >= 5 earlier transactions made BY the account; transfer_in rows carry no city/device)
        SELECT t.txn_id FROM transactions t
        WHERE t.txn_type <> 'transfer_in'
          AND (SELECT COUNT(*) FROM transactions p
               WHERE p.account_id = t.account_id AND p.txn_type <> 'transfer_in'
                 AND p.txn_time < t.txn_time) >= 5
          AND ( NOT EXISTS (SELECT 1 FROM transactions p WHERE p.account_id = t.account_id
                  AND p.txn_time < t.txn_time AND p.txn_time >= t.txn_time - INTERVAL '30 days'
                  AND p.city = t.city)
             OR NOT EXISTS (SELECT 1 FROM transactions p WHERE p.account_id = t.account_id
                  AND p.txn_time < t.txn_time AND p.txn_time >= t.txn_time - INTERVAL '30 days'
                  AND p.device_id = t.device_id))""",
    "R4": """  -- withdrawal/transfer_out of >= 80% of a deposit (>= 10,000) within 30 minutes after it
        SELECT w.txn_id FROM transactions w
        JOIN transactions d ON d.account_id = w.account_id AND d.txn_type = 'deposit'
             AND d.amount >= 10000 AND w.txn_time > d.txn_time
             AND w.txn_time <= d.txn_time + INTERVAL '30 minutes'
        WHERE w.txn_type IN ('withdrawal', 'transfer_out') AND w.amount >= 0.8 * d.amount""",
}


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
    cur.execute("SELECT COUNT(*) FROM transactions")
    print(f"Transactions in database: {cur.fetchone()[0]:,}\n")
    print(f"{'Rule':<5}{'expected':>9}{'detected':>10}{'missed':>8}{'false alerts':>14}{'time':>8}")
    ok = True
    for rule, query in RULES.items():
        start = time.time()
        cur.execute(query)
        flagged = {r[0] for r in cur.fetchall()}
        exp = expected.get(rule, set())
        detected, missed = exp & flagged, exp - flagged
        false_alerts = flagged - case_rows.get(rule, set())
        ok &= not missed and not false_alerts
        print(f"{rule:<5}{len(exp):>9}{len(detected):>10}{len(missed):>8}{len(false_alerts):>14}"
              f"{time.time() - start:>7.1f}s")
        if false_alerts:
            print("      sample false alert txn_ids:", sorted(false_alerts)[:5])
    conn.close()
    print("\nAll rules detect every injected case with no false alerts." if ok
          else "\nSome rules missed cases or raised false alerts - see the table above.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
