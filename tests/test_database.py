"""
Database tests: fn_transfer, rollback safety, the rule trigger, audit triggers and concurrency.

Run from the project folder:   python -m pytest tests/test_database.py -v

Most tests run inside a database transaction that is ROLLED BACK at the end, so they leave no trace.
The few tests that need real commits (rollback and concurrency checks) create their own test users
(e-mail starting with 'test_') and delete everything they created afterwards.
Your seeded data is never touched. Needs: python app/backfill.py (or setup_db.py) run once before.
"""
import random
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import psycopg2
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn  # noqa: E402


# ----------------------------------------------------------------------------- helpers / fixtures
def new_user(cur):
    cur.execute("INSERT INTO users (full_name, email, password_hash, role) "
                "VALUES ('Test User', %s, 'x', 'customer') RETURNING user_id",
                (f"test_{uuid.uuid4().hex[:12]}@test.com",))
    return cur.fetchone()[0]


def new_account(cur, user_id, balance=10000):
    cur.execute("INSERT INTO accounts (user_id, balance) VALUES (%s, %s) RETURNING account_id",
                (user_id, balance))
    return cur.fetchone()[0]


def add_txn(cur, acc, txn_type, amount, when, city="Mumbai", device="D-1"):
    cur.execute("INSERT INTO transactions (account_id, txn_type, amount, city, device_id, txn_time) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING txn_id", (acc, txn_type, amount, city, device, when))
    return cur.fetchone()[0]


def rules_hit(cur, txn_id):
    cur.execute("SELECT r.rule_name FROM fraud_alerts a JOIN fraud_rules r USING (rule_id) "
                "WHERE a.txn_id = %s ORDER BY 1", (txn_id,))
    return [r[0] for r in cur.fetchall()]


def balance(cur, acc):
    cur.execute("SELECT balance FROM accounts WHERE account_id = %s", (acc,))
    return float(cur.fetchone()[0])


def history(cur, acc, n=6, amount=100, city="Mumbai", device="D-1", days_ago=3):
    """n ordinary earlier transactions, one per hour, starting `days_ago` days back."""
    start = datetime.now() - timedelta(days=days_ago)
    for i in range(n):
        add_txn(cur, acc, "withdrawal", amount, start + timedelta(hours=i), city, device)


@pytest.fixture
def cur():
    """A cursor inside a transaction that is rolled back after the test."""
    conn = get_conn()
    c = conn.cursor()
    yield c
    conn.rollback()
    conn.close()


@pytest.fixture
def committed():
    """Factory for COMMITTED test accounts (needed to observe rollbacks / concurrency). Cleans up."""
    conn = get_conn()
    c = conn.cursor()
    made = {"users": [], "accounts": []}

    def make(n=2, bal=1000):
        uid = new_user(c)
        made["users"].append(uid)
        accs = [new_account(c, uid, bal) for _ in range(n)]
        made["accounts"] += accs
        conn.commit()
        return uid, accs

    yield make
    conn.rollback()
    if made["accounts"]:
        a, u = made["accounts"], made["users"]
        c.execute("DELETE FROM fraud_alerts WHERE txn_id IN (SELECT txn_id FROM transactions WHERE account_id = ANY(%s))", (a,))
        c.execute("DELETE FROM transactions WHERE account_id = ANY(%s)", (a,))
        c.execute("DELETE FROM audit_log WHERE user_id = ANY(%s)", (u,))
        c.execute("DELETE FROM accounts WHERE account_id = ANY(%s)", (a,))
        c.execute("DELETE FROM users WHERE user_id = ANY(%s)", (u,))
        conn.commit()
    conn.close()


# ----------------------------------------------------------------------------- transfers
def test_transfer_moves_money_and_writes_both_legs(cur):
    uid = new_user(cur)
    a, b = new_account(cur, uid, 5000), new_account(cur, uid, 1000)
    cur.execute("SELECT fn_transfer(%s, %s, 1200, 'Mumbai', 'D-9', %s)", (a, b, uid))
    out_id = cur.fetchone()[0]
    assert balance(cur, a) == 3800 and balance(cur, b) == 2200
    cur.execute("SELECT txn_type, city, device_id FROM transactions WHERE account_id IN (%s,%s) ORDER BY txn_id", (a, b))
    assert cur.fetchall() == [("transfer_out", "Mumbai", "D-9"), ("transfer_in", None, None)]
    cur.execute("SELECT COUNT(*) FROM audit_log WHERE user_id = %s AND action LIKE %s", (uid, f"%txn {out_id})"))
    assert cur.fetchone()[0] == 1


def test_overdraft_is_rejected_and_nothing_changes(committed):
    uid, (a, b) = committed(2, 1000)
    conn = get_conn()
    c = conn.cursor()
    with pytest.raises(psycopg2.Error, match="Insufficient funds"):
        c.execute("SELECT fn_transfer(%s, %s, 5000, 'Mumbai', 'D-1', %s)", (a, b, uid))
    conn.rollback()
    assert balance(c, a) == 1000 and balance(c, b) == 1000
    c.execute("SELECT COUNT(*) FROM transactions WHERE account_id IN (%s,%s)", (a, b))
    assert c.fetchone()[0] == 0
    conn.close()


def test_failure_in_the_middle_rolls_back_the_first_update(committed):
    """Atomicity: the debit succeeds, the second statement violates CHECK (balance >= 0), all is undone."""
    _, (a, b) = committed(2, 1000)
    conn = get_conn()
    c = conn.cursor()
    c.execute("UPDATE accounts SET balance = balance - 500 WHERE account_id = %s", (a,))   # fine
    with pytest.raises(psycopg2.errors.CheckViolation):
        c.execute("UPDATE accounts SET balance = balance - 5000 WHERE account_id = %s", (b,))  # negative
    conn.rollback()
    assert balance(c, a) == 1000 and balance(c, b) == 1000
    conn.close()


@pytest.mark.parametrize("case", ["negative", "zero", "same_account", "missing_account", "frozen"])
def test_invalid_transfers_are_rejected(committed, case):
    uid, (a, b) = committed(2, 1000)
    conn = get_conn()
    c = conn.cursor()
    args = {"negative": (a, b, -5), "zero": (a, b, 0), "same_account": (a, a, 10),
            "missing_account": (a, 99999999, 10), "frozen": (a, b, 10)}[case]
    if case == "frozen":
        c.execute("UPDATE accounts SET status = 'frozen' WHERE account_id = %s", (b,))
        conn.commit()
    with pytest.raises(psycopg2.Error):
        c.execute("SELECT fn_transfer(%s, %s, %s)", args)
    conn.rollback()
    assert balance(c, a) == 1000
    conn.close()


# ----------------------------------------------------------------------------- trigger / rules
def test_normal_transaction_raises_no_alert(cur):
    acc = new_account(cur, new_user(cur))
    history(cur, acc)
    t = add_txn(cur, acc, "withdrawal", 120, datetime.now())
    assert rules_hit(cur, t) == []


def test_trigger_R2_unusual_amount(cur):
    acc = new_account(cur, new_user(cur))
    history(cur, acc, amount=100)
    t = add_txn(cur, acc, "withdrawal", 1000, datetime.now())          # 10x the average
    assert rules_hit(cur, t) == ["UNUSUAL_AMOUNT"]
    cur.execute("SELECT severity, status FROM fraud_alerts WHERE txn_id = %s", (t,))
    assert cur.fetchone() == ("high", "open")


def test_R2_needs_five_earlier_transactions(cur):
    acc = new_account(cur, new_user(cur))
    history(cur, acc, n=4, amount=100)
    assert rules_hit(cur, add_txn(cur, acc, "withdrawal", 5000, datetime.now())) == []


def test_trigger_R3_new_city_and_new_device(cur):
    acc = new_account(cur, new_user(cur))
    history(cur, acc)
    assert rules_hit(cur, add_txn(cur, acc, "withdrawal", 100, datetime.now(), city="Dubai")) == ["NEW_CITY_OR_DEVICE"]
    assert rules_hit(cur, add_txn(cur, acc, "withdrawal", 100, datetime.now(), device="D-NEW")) == ["NEW_CITY_OR_DEVICE"]
    assert rules_hit(cur, add_txn(cur, acc, "withdrawal", 100, datetime.now())) == []   # known city + device


def test_trigger_R4_deposit_then_drain(cur):
    acc = new_account(cur, new_user(cur), 50000)
    t0 = datetime.now() - timedelta(hours=1)
    add_txn(cur, acc, "deposit", 12000, t0)
    drain = add_txn(cur, acc, "withdrawal", 11000, t0 + timedelta(minutes=10))
    assert rules_hit(cur, drain) == ["DEPOSIT_THEN_DRAIN"]
    late = add_txn(cur, acc, "withdrawal", 11000, t0 + timedelta(minutes=45))      # outside 30 minutes
    assert rules_hit(cur, late) == []


def test_trigger_R1_rapid_transfers_via_fn_transfer(cur):
    uid = new_user(cur)
    a, b = new_account(cur, uid, 100000), new_account(cur, uid, 0)
    outs = []
    for _ in range(7):
        cur.execute("SELECT fn_transfer(%s, %s, 100, 'Mumbai', 'D-1', %s)", (a, b, uid))
        outs.append(cur.fetchone()[0])
    assert [rules_hit(cur, t) for t in outs] == [[]] * 5 + [["RAPID_TRANSFERS"]] * 2   # 6th and 7th


def test_inactive_rule_is_not_enforced(cur):
    cur.execute("UPDATE fraud_rules SET is_active = FALSE WHERE rule_name = 'UNUSUAL_AMOUNT'")
    acc = new_account(cur, new_user(cur))
    history(cur, acc)
    assert rules_hit(cur, add_txn(cur, acc, "withdrawal", 5000, datetime.now())) == []


def test_threshold_is_read_from_the_rules_table(cur):
    cur.execute("UPDATE fraud_rules SET threshold = 20 WHERE rule_name = 'UNUSUAL_AMOUNT'")
    acc = new_account(cur, new_user(cur))
    history(cur, acc, amount=100)
    assert rules_hit(cur, add_txn(cur, acc, "withdrawal", 1000, datetime.now())) == []   # 10x < 20x


def test_alerts_are_never_duplicated(cur):
    acc = new_account(cur, new_user(cur))
    history(cur, acc)
    t = add_txn(cur, acc, "withdrawal", 1000, datetime.now())
    cur.execute("SELECT fn_evaluate_rules(%s)", (t,))
    assert cur.fetchone()[0] == 0
    assert rules_hit(cur, t) == ["UNUSUAL_AMOUNT"]


# ----------------------------------------------------------------------------- audit triggers
def test_alert_review_and_rule_change_are_audited(cur):
    uid = new_user(cur)
    acc = new_account(cur, uid)
    history(cur, acc)
    t = add_txn(cur, acc, "withdrawal", 1000, datetime.now())
    cur.execute("SELECT set_config('app.user_id', %s, true)", (str(uid),))
    cur.execute("UPDATE fraud_alerts SET status = 'reviewing' WHERE txn_id = %s", (t,))
    cur.execute("UPDATE fraud_rules SET threshold = 4 WHERE rule_name = 'UNUSUAL_AMOUNT'")
    cur.execute("SELECT action FROM audit_log WHERE user_id = %s ORDER BY log_id", (uid,))
    actions = [r[0] for r in cur.fetchall()]
    assert any("open -> reviewing" in x for x in actions)
    assert any("UNUSUAL_AMOUNT threshold 3 -> 4" in x for x in actions)


# ----------------------------------------------------------------------------- concurrency
def test_100_concurrent_transfers_keep_every_balance_correct(committed):
    uid, accs = committed(6, 2000)
    rng = random.Random(1)
    jobs = []
    for _ in range(100):
        a, b = rng.sample(accs, 2)                 # random pairs, so A->B and B->A overlap constantly
        jobs.append((a, b, rng.randint(50, 500)))

    def run(job):
        conn = get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT fn_transfer(%s, %s, %s, 'Mumbai', 'D-1', %s)", (*job, uid))
            conn.commit()
            return "ok"
        except psycopg2.Error as e:
            conn.rollback()
            return e.pgcode                         # P0001 = business rule (e.g. insufficient funds)
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(run, jobs))

    assert "40P01" not in results, "deadlock detected"
    assert set(results) <= {"ok", "P0001"}, f"unexpected errors: {set(results)}"
    successes = results.count("ok")
    assert successes > 50

    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT account_id, balance FROM accounts WHERE account_id = ANY(%s)", (accs,))
    balances = {r[0]: float(r[1]) for r in c.fetchall()}
    assert sum(balances.values()) == 6 * 2000                  # no money created or destroyed
    assert min(balances.values()) >= 0
    c.execute("SELECT account_id, SUM(CASE WHEN txn_type='transfer_in' THEN amount ELSE -amount END) "
              "FROM transactions WHERE account_id = ANY(%s) GROUP BY account_id", (accs,))
    for acc, net in c.fetchall():                              # ledger agrees with balance for every account
        assert balances[acc] == 2000 + float(net)
    c.execute("SELECT COUNT(*) FILTER (WHERE txn_type='transfer_out'), COUNT(*) FILTER (WHERE txn_type='transfer_in') "
              "FROM transactions WHERE account_id = ANY(%s)", (accs,))
    assert c.fetchone() == (successes, successes)
    conn.close()
