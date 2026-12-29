"""
Index performance comparison (your proposal's "at least 50% faster" success criterion).

Runs the same queries WITH the indexes and WITHOUT them and prints the timings. The indexes are dropped
inside a transaction that is ROLLED BACK at the end, so nothing is lost even if you press Ctrl+C.
(For ~2 seconds other connections to the transactions table wait - run it when nobody is using the API.)

Run:  python tests/index_benchmark.py
"""
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn  # noqa: E402

INDEXES = ["idx_txn_account_time", "idx_txn_time", "idx_alert_status", "idx_alert_txn", "idx_account_user"]
RUNS = 7


def scan_kinds(node, found=None):
    found = [] if found is None else found
    if "Scan" in node["Node Type"]:
        found.append(node["Node Type"].replace(" Scan", "").replace("Parallel ", ""))
    for child in node.get("Plans", []):
        scan_kinds(child, found)
    return found


def measure_query(cur, sql, params):
    cur.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, params)           # warm-up
    times, plan = [], None
    for _ in range(RUNS):
        cur.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, params)
        plan = cur.fetchone()[0][0]
        times.append(plan["Execution Time"])
    return statistics.median(times), "/".join(sorted(set(scan_kinds(plan["Plan"]))))


def measure_call(cur, sql, params):
    cur.execute(sql, params)                                                  # warm-up
    times = []
    for _ in range(RUNS):
        t = time.perf_counter()
        cur.execute(sql, params)
        cur.fetchall()
        times.append((time.perf_counter() - t) * 1000)
    return statistics.median(times), "function"


def main():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("ANALYZE")
    cur.execute("SELECT COUNT(*) FROM transactions")
    n = cur.fetchone()[0]
    cur.execute("SELECT account_id FROM transactions GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1")
    acc = cur.fetchone()[0]
    cur.execute("SELECT txn_id FROM transactions WHERE account_id = %s AND txn_type = 'withdrawal' "
                "ORDER BY txn_time DESC LIMIT 1", (acc,))
    txn = cur.fetchone()[0]
    conn.commit()

    cases = [
        ("Recent transactions of one account (30 days)", measure_query,
         "SELECT * FROM transactions WHERE account_id = %s AND txn_time >= NOW() - INTERVAL '30 days' "
         "ORDER BY txn_time DESC", (acc,)),
        ("Account history average (rule R2 lookup)", measure_query,
         "SELECT COUNT(*), AVG(amount) FROM transactions WHERE account_id = %s AND txn_time <= NOW()", (acc,)),
        ("Transactions of the last 3 days (dashboard)", measure_query,
         "SELECT DATE(txn_time), COUNT(*) FROM transactions WHERE txn_time >= NOW() - INTERVAL '3 days' GROUP BY 1", ()),
        ("Open alerts, newest first", measure_query,
         "SELECT * FROM fraud_alerts WHERE status = 'open' ORDER BY created_at DESC LIMIT 50", ()),
        ("fn_evaluate_rules() for ONE new transaction", measure_call, "SELECT fn_evaluate_rules(%s)", (txn,)),
    ]

    results = []
    for with_indexes in (True, False):
        if not with_indexes:
            cur.execute("DROP INDEX " + ", ".join(INDEXES))                   # inside a transaction ...
        for name, fn, sql, params in cases:
            ms, kind = fn(cur, sql, params)
            results.append((name, with_indexes, ms, kind))
        if not with_indexes:
            conn.rollback()                                                    # ... so this restores them
    conn.close()

    print(f"\nTransactions in table: {n:,}   (median of {RUNS} runs, milliseconds)\n")
    print(f"{'Query':<48}{'WITHOUT':>10}{'WITH':>9}{'faster':>9}   plan without -> with")
    ok = True
    for i, (name, *_rest) in enumerate(cases):
        w = next(r for r in results if r[0] == name and r[1])
        wo = next(r for r in results if r[0] == name and not r[1])
        pct = (1 - w[2] / wo[2]) * 100
        big = n >= 50_000 and "alerts" not in name
        ok &= (pct >= 50) or not big
        print(f"{name:<48}{wo[2]:>10.2f}{w[2]:>9.2f}{pct:>8.0f}%   {wo[3]} -> {w[3]}")
    print("\nIndexes restored. Target 'at least 50% faster on key queries with 100,000+ rows': "
          + ("MET" if ok else "NOT MET - see table"))
    print("(The alerts table is tiny, so an index barely matters there - the big win is on the 100k-row transactions table.)")


if __name__ == "__main__":
    main()
