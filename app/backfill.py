"""
Installs the detection functions/triggers and run the rules over ALL existing
transactions (so the alerts table is filled for the dashboard).

Run:  python app/backfill.py
Safe to repeat: it clears fraud_alerts and recomputes them from scratch (takes ~1 minute for 100k rows).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    conn = get_conn()
    with conn, conn.cursor() as cur:
        # No parameters are passed, so psycopg2 leaves the % signs inside the SQL untouched.
        cur.execute((ROOT / "sql" / "functions.sql").read_text(encoding="utf-8"))
        print("[1/3] Installed functions and triggers from sql/functions.sql")

        cur.execute("TRUNCATE fraud_alerts RESTART IDENTITY")
        cur.execute("SELECT COUNT(*) FROM transactions")
        total = cur.fetchone()[0]
        print(f"[2/3] Evaluating the rules for {total:,} transactions ... (please wait)")
        start = time.time()
        cur.execute("SELECT COALESCE(SUM(fn_evaluate_rules(txn_id)), 0) FROM transactions")
        created = cur.fetchone()[0]
        print(f"[3/3] Done in {time.time() - start:.0f}s: {created} alerts created\n")

        cur.execute("""SELECT r.rule_name, a.severity, COUNT(*) FROM fraud_alerts a
                       JOIN fraud_rules r ON r.rule_id = a.rule_id
                       GROUP BY r.rule_name, a.severity ORDER BY r.rule_name""")
        print(f"{'rule':<22}{'severity':<10}{'alerts':>6}")
        for name, sev, n in cur.fetchall():
            print(f"{name:<22}{sev:<10}{n:>6}")
    conn.close()


if __name__ == "__main__":
    main()
