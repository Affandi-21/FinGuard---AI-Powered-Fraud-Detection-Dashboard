"""
Security tests: the DATABASE enforces who can see and do what, independent of the API code.

Each test connects as the API login role (finguard_api), switches to a database role the way the
API does (SET LOCAL ROLE) and then runs raw SQL - as a buggy API or a stolen connection might.
Everything runs inside a transaction that is rolled back. Nothing is changed.

Run:  python -m pytest tests/test_security.py -v      (needs seeded data + alerts)
"""
import sys
from contextlib import contextmanager
from pathlib import Path

import psycopg2
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_api_conn, get_conn  # noqa: E402


# ----------------------------------------------------------------------------- helpers
@contextmanager
def session(role=None, user_id=None):
    conn = get_api_conn()
    cur = conn.cursor()
    if role:
        cur.execute(f"SET LOCAL ROLE {role}")
    if user_id is not None:
        cur.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
    try:
        yield cur
    finally:
        conn.rollback()
        conn.close()


def denied(sql, role=None, user_id=None, params=None):
    """True if the database refuses the statement for lack of privilege."""
    with session(role, user_id) as cur:
        try:
            cur.execute(sql, params)
        except psycopg2.errors.InsufficientPrivilege:
            return True
    return False


@pytest.fixture(scope="module")
def facts():
    """Seed facts read as the table owner."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM users WHERE email = 'customer@finguard.com'")
    uid = cur.fetchone()[0]
    cur.execute("SELECT account_id FROM accounts WHERE user_id = %s ORDER BY 1", (uid,))
    own = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT account_id FROM accounts WHERE user_id <> %s ORDER BY 1 LIMIT 1", (uid,))
    foreign = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM accounts")
    n_accounts = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM transactions WHERE account_id = ANY(%s)", (own,))
    n_own_txn = cur.fetchone()[0]
    cur.execute("SELECT user_id FROM users WHERE email = 'priya@finguard.com'")
    analyst_id = cur.fetchone()[0]
    cur.execute("SELECT alert_id FROM fraud_alerts WHERE status = 'open' ORDER BY alert_id LIMIT 1")
    alert_id = cur.fetchone()[0]
    conn.close()
    return dict(uid=uid, own=own, foreign=foreign, n_accounts=n_accounts, n_own_txn=n_own_txn,
                analyst_id=analyst_id, alert_id=alert_id)


# ----------------------------------------------------------------------------- the API login role itself
def test_api_login_role_has_almost_no_rights():
    for table in ("accounts", "transactions", "fraud_alerts", "fraud_rules"):
        assert denied(f"SELECT * FROM {table}"), f"finguard_api should not read {table}"
    assert not denied("SELECT user_id, password_hash FROM users")            # needed to check passwords at login
    assert not denied("INSERT INTO audit_log (user_id, action) VALUES (NULL, 'x')")
    assert denied("SELECT * FROM audit_log")                                  # write-only
    assert denied("UPDATE users SET role = 'admin'")
    assert denied("DELETE FROM users")


# ----------------------------------------------------------------------------- customer
def test_customer_rls_returns_only_own_rows_even_without_a_where_clause(facts):
    with session("finguard_customer", facts["uid"]) as cur:
        cur.execute("SELECT account_id FROM accounts ORDER BY 1")           # no WHERE on purpose
        assert [r[0] for r in cur.fetchall()] == facts["own"]
        cur.execute("SELECT COUNT(*) FROM transactions")
        assert cur.fetchone()[0] == facts["n_own_txn"]
        cur.execute("SELECT COUNT(*) FROM accounts WHERE account_id = %s", (facts["foreign"],))
        assert cur.fetchone()[0] == 0


def test_customer_without_user_context_sees_nothing_fail_closed(facts):
    with session("finguard_customer") as cur:                                # app.user_id not set
        cur.execute("SELECT COUNT(*) FROM accounts")
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT COUNT(*) FROM transactions")
        assert cur.fetchone()[0] == 0


@pytest.mark.parametrize("sql", [
    "SELECT * FROM fraud_alerts", "SELECT * FROM fraud_rules", "SELECT * FROM audit_log",
    "SELECT * FROM users", "SELECT password_hash FROM users", "SELECT * FROM open_alerts_summary",
    "UPDATE accounts SET balance = 99999999", "DELETE FROM transactions",
    "INSERT INTO transactions (account_id, txn_type, amount) VALUES (1, 'deposit', 1)",
    "UPDATE fraud_alerts SET status = 'dismissed'", "TRUNCATE transactions", "DROP TABLE accounts",
])
def test_customer_is_refused_everything_outside_their_own_data(facts, sql):
    assert denied(sql, "finguard_customer", facts["uid"]), f"customer was allowed: {sql}"


def test_customer_transfer_ownership_is_enforced_by_the_database_itself(facts):
    own = facts["own"][0]
    with session("finguard_customer", facts["uid"]) as cur:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege, match="own accounts"):
            cur.execute("SELECT fn_transfer(%s, %s, 1)", (facts["foreign"], own))     # someone else's account
    with session("finguard_customer", facts["uid"]) as cur:                          # own account works
        cur.execute("SELECT fn_transfer(%s, %s, 1, 'Mumbai', 'D-1')", (own, facts["foreign"]))
        assert cur.fetchone()[0] > 0
    with session("finguard_customer") as cur:                                        # no identity -> refused
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute("SELECT fn_transfer(%s, %s, 1)", (own, facts["foreign"]))


def test_customer_cannot_call_internal_functions(facts):
    assert denied("SELECT fn_evaluate_rules(1)", "finguard_customer", facts["uid"])


# ----------------------------------------------------------------------------- analyst
def test_analyst_sees_all_rows_but_never_password_hashes(facts):
    with session("finguard_analyst", facts["analyst_id"]) as cur:
        cur.execute("SELECT COUNT(*) FROM accounts")
        assert cur.fetchone()[0] == facts["n_accounts"]
        cur.execute("SELECT full_name, email, role FROM users LIMIT 1")
        assert cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM open_alerts_summary")
        assert cur.fetchone()[0] > 0
    assert denied("SELECT password_hash FROM users", "finguard_analyst", facts["analyst_id"])
    assert denied("SELECT * FROM users", "finguard_analyst", facts["analyst_id"])      # * includes password_hash


def test_analyst_can_change_only_the_alert_status(facts):
    a, u = facts["alert_id"], facts["analyst_id"]
    with session("finguard_analyst", u) as cur:
        cur.execute("UPDATE fraud_alerts SET status = 'reviewing' WHERE alert_id = %s", (a,))
        assert cur.rowcount == 1
    assert denied("UPDATE fraud_alerts SET severity = 'low'", "finguard_analyst", u)
    assert denied("UPDATE fraud_alerts SET txn_id = 1", "finguard_analyst", u)
    assert denied("DELETE FROM fraud_alerts", "finguard_analyst", u)
    assert denied("INSERT INTO fraud_alerts (txn_id, severity) VALUES (1, 'low')", "finguard_analyst", u)


@pytest.mark.parametrize("sql", [
    "UPDATE fraud_rules SET threshold = 999", "UPDATE fraud_rules SET is_active = FALSE",
    "SELECT * FROM audit_log", "UPDATE accounts SET balance = 1", "DELETE FROM transactions",
    "INSERT INTO users (full_name, email, password_hash, role) VALUES ('x','x@x','x','admin')",
    "SELECT fn_transfer(1, 2, 1)", "SELECT fn_evaluate_rules(1)",
])
def test_analyst_is_refused_admin_and_money_operations(facts, sql):
    assert denied(sql, "finguard_analyst", facts["analyst_id"]), f"analyst was allowed: {sql}"


# ----------------------------------------------------------------------------- admin
def test_admin_inherits_analyst_rights_and_adds_rules_and_audit(facts):
    with session("finguard_admin", 1) as cur:
        cur.execute("SELECT COUNT(*) FROM accounts")                                  # via inherited analyst policy
        assert cur.fetchone()[0] == facts["n_accounts"]
        cur.execute("SELECT COUNT(*) FROM audit_log")
        cur.execute("UPDATE fraud_rules SET threshold = 6 WHERE rule_name = 'RAPID_TRANSFERS'")
        assert cur.rowcount == 1


def test_admin_is_still_limited(facts):
    for sql in ("SELECT password_hash FROM users", "DELETE FROM transactions", "DROP TABLE fraud_rules",
                "UPDATE accounts SET balance = 1", "UPDATE fraud_rules SET rule_name = 'x'",
                "SELECT fn_transfer(1, 2, 1)", "TRUNCATE audit_log"):
        assert denied(sql, "finguard_admin", 1), f"admin was allowed: {sql}"


def test_triggers_still_write_the_audit_trail_for_roles_without_audit_rights(facts):
    """Analysts cannot touch audit_log, yet their alert reviews are audited, because the trigger
    function is SECURITY DEFINER. An admin session in the same transaction can read the row."""
    a = facts["alert_id"]
    with session("finguard_admin", 1) as cur:
        cur.execute("UPDATE fraud_alerts SET status = 'reviewing' WHERE alert_id = %s", (a,))
        cur.execute("SELECT user_id, action FROM audit_log WHERE action LIKE %s ORDER BY log_id DESC LIMIT 1",
                    (f"alert {a} status%",))
        row = cur.fetchone()
        assert row and row[0] == 1 and "open -> reviewing" in row[1]


# ----------------------------------------------------------------------------- catalogue checks
def test_security_objects_exist():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT relname, relrowsecurity FROM pg_class WHERE relname IN ('accounts','transactions','users')")
    rls = dict(cur.fetchall())
    assert rls["accounts"] and rls["transactions"]
    cur.execute("SELECT COUNT(*) FROM pg_policies WHERE tablename IN ('accounts','transactions')")
    assert cur.fetchone()[0] == 4
    cur.execute("SELECT rolname, rolcanlogin, rolsuper FROM pg_roles WHERE rolname LIKE 'finguard\\_%' ORDER BY 1")
    roles = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    assert roles["finguard_api"] == (True, False)
    assert all(roles[r] == (False, False) for r in ("finguard_customer", "finguard_analyst", "finguard_admin"))
    cur.execute("SELECT proname FROM pg_proc WHERE prosecdef AND proname LIKE 'fn\\_%' ORDER BY 1")
    assert {r[0] for r in cur.fetchall()} >= {"fn_transfer", "fn_evaluate_rules", "fn_audit_alert", "fn_audit_rule"}
    conn.close()
