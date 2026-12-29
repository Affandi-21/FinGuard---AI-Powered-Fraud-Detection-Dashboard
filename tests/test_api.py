"""
API tests (FastAPI TestClient against your real database).

Run from the project folder:   python -m pytest tests/test_api.py -v
Needs the seeded data and alerts first:   python app/seed.py   then   python app/backfill.py

The tests create their own customers (e-mail starting with 'test_') and delete everything they
created at the end, including the audit_log rows. Seeded data is not modified.
"""
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import bcrypt
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "Test@1234"
HERE = {"city": "Mumbai", "device_id": "D-1"}


# ----------------------------------------------------------------------------- fixtures
@pytest.fixture(scope="module", autouse=True)
def audit_cleanup():
    """Remembers the newest audit_log row before ANY test runs and deletes everything added after it
    (test logins, failed logins, rule edits, transfers, alert reviews)."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(log_id), 0) FROM audit_log")
    mark = cur.fetchone()[0]
    conn.commit()
    yield
    cur.execute("DELETE FROM audit_log WHERE log_id > %s", (mark,))
    cur.execute("UPDATE fraud_rules SET threshold = 5 WHERE rule_name = 'RAPID_TRANSFERS' AND threshold <> 5")
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def env():
    """Two committed test customers (A has 2 accounts, B has 1) and cleanup afterwards."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(log_id), 0) FROM audit_log")
    audit_mark = cur.fetchone()[0]
    pw_hash = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt()).decode()
    out = {"emails": {}, "users": [], "accounts": {}}
    for name, n_acc in (("A", 2), ("B", 1)):
        email = f"test_{name.lower()}_{uuid.uuid4().hex[:8]}@test.com"
        cur.execute("INSERT INTO users (full_name, email, password_hash, role) VALUES (%s,%s,%s,'customer') "
                    "RETURNING user_id", (f"Test {name}", email, pw_hash))
        uid = cur.fetchone()[0]
        accs = []
        for _ in range(n_acc):
            cur.execute("INSERT INTO accounts (user_id, balance) VALUES (%s, 1000) RETURNING account_id", (uid,))
            accs.append(cur.fetchone()[0])
        out["emails"][name], out["accounts"][name] = email, accs
        out["users"].append(uid)
    conn.commit()
    out["conn"] = conn
    yield out
    # ---- cleanup
    all_acc = out["accounts"]["A"] + out["accounts"]["B"]
    cur.execute("DELETE FROM fraud_alerts WHERE txn_id IN (SELECT txn_id FROM transactions WHERE account_id = ANY(%s))", (all_acc,))
    cur.execute("DELETE FROM transactions WHERE account_id = ANY(%s)", (all_acc,))
    cur.execute("DELETE FROM audit_log WHERE log_id > %s", (audit_mark,))      # test logins, transfers, reviews
    cur.execute("DELETE FROM accounts WHERE account_id = ANY(%s)", (all_acc,))
    cur.execute("DELETE FROM users WHERE user_id = ANY(%s)", (out["users"],))
    conn.commit()
    conn.close()


def login(client, email, password):
    r = client.post("/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def admin(client):
    return login(client, "admin@finguard.com", "Admin@123")


@pytest.fixture(scope="module")
def analyst(client):
    return login(client, "priya@finguard.com", "Analyst@123")


@pytest.fixture(scope="module")
def cust_a(client, env):
    return login(client, env["emails"]["A"], PASSWORD)


@pytest.fixture(scope="module")
def cust_b(client, env):
    return login(client, env["emails"]["B"], PASSWORD)


def balances(client, headers):
    return {a["account_id"]: float(a["balance"]) for a in client.get("/accounts", headers=headers).json()}


# ----------------------------------------------------------------------------- authentication
def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["database"] == "connected" and body["mongodb"] in ("connected", "unavailable")


def test_login_returns_token_and_role(client):
    r = client.post("/login", json={"email": "ADMIN@finguard.com", "password": "Admin@123"})   # e-mail is case-insensitive
    body = r.json()
    assert r.status_code == 200 and body["role"] == "admin" and body["token_type"] == "bearer"
    assert len(body["access_token"].split(".")) == 3            # a JWT has three parts


def test_wrong_password_and_unknown_user_are_rejected_and_audited(client, admin):
    assert client.post("/login", json={"email": "admin@finguard.com", "password": "nope"}).status_code == 401
    assert client.post("/login", json={"email": "ghost@nowhere.com", "password": "x"}).status_code == 401
    items = client.get("/audit", params={"contains": "failed login"}, headers=admin).json()["items"]
    assert any("ghost@nowhere.com" in i["action"] for i in items)


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer garbage"}, {"Authorization": "Bearer a.b.c"}])
def test_missing_or_invalid_token_gives_401(client, headers):
    assert client.get("/me", headers=headers).status_code == 401
    assert client.get("/alerts", headers=headers).status_code == 401


def test_me(client, analyst):
    me = client.get("/me", headers=analyst).json()
    assert me["email"] == "priya@finguard.com" and me["role"] == "analyst"


# ----------------------------------------------------------------------------- role-based access
@pytest.mark.parametrize("method,url", [("get", "/alerts"), ("get", "/stats"), ("get", "/rules"),
                                        ("get", "/audit"), ("patch", "/alerts/1"), ("put", "/rules/1")])
def test_customer_is_forbidden_on_staff_endpoints(client, cust_a, method, url):
    body = None if method == "get" else {"status": "reviewing", "threshold": 9}
    assert client.request(method.upper(), url, headers=cust_a, json=body).status_code == 403


def test_analyst_reads_but_cannot_edit_rules_or_see_audit(client, analyst):
    assert client.get("/alerts", headers=analyst).status_code == 200
    assert client.get("/stats", headers=analyst).status_code == 200
    assert client.get("/rules", headers=analyst).status_code == 200
    assert client.put("/rules/1", json={"threshold": 9}, headers=analyst).status_code == 403
    assert client.get("/audit", headers=analyst).status_code == 403


def test_staff_cannot_make_transfers(client, analyst, admin, env):
    body = {"from_account": env["accounts"]["A"][0], "to_account": env["accounts"]["A"][1], "amount": 10, **HERE}
    assert client.post("/transfer", json=body, headers=analyst).status_code == 403
    assert client.post("/transfer", json=body, headers=admin).status_code == 403


def test_admin_edits_a_rule_and_it_is_audited(client, admin):
    try:
        r = client.put("/rules/1", json={"threshold": 6}, headers=admin)
        assert r.status_code == 200 and float(r.json()["threshold"]) == 6
        items = client.get("/audit", params={"contains": "RAPID_TRANSFERS threshold"}, headers=admin).json()["items"]
        assert items and items[0]["full_name"] == "System Admin" and "5" in items[0]["action"] and "6" in items[0]["action"]
    finally:
        client.put("/rules/1", json={"threshold": 5}, headers=admin)
    assert client.put("/rules/1", json={}, headers=admin).status_code == 422
    assert client.put("/rules/999", json={"threshold": 5}, headers=admin).status_code == 404


# ----------------------------------------------------------------------------- customers: accounts and transfers
def test_customer_sees_only_own_accounts_and_transactions(client, env, cust_a):
    assert set(balances(client, cust_a)) == set(env["accounts"]["A"])
    items = client.get("/transactions", params={"limit": 500}, headers=cust_a).json()["items"]
    assert all(i["account_id"] in env["accounts"]["A"] for i in items)
    assert all("alerts" not in i for i in items)                 # customers never see fraud flags
    # asking for someone else's account just returns nothing
    other = env["accounts"]["B"][0]
    assert client.get("/transactions", params={"account_id": other}, headers=cust_a).json()["total"] == 0


def test_transfer_success_updates_both_balances(client, env, cust_a):
    a1, a2 = env["accounts"]["A"]
    before = balances(client, cust_a)
    r = client.post("/transfer", json={"from_account": a1, "to_account": a2, "amount": "100.50",
                                       "city": "Mumbai", "device_id": "D-1"}, headers=cust_a)
    assert r.status_code == 200 and float(r.json()["new_balance"]) == before[a1] - 100.50
    after = balances(client, cust_a)
    assert after[a1] == before[a1] - 100.50 and after[a2] == before[a2] + 100.50
    types = {i["account_id"]: i["txn_type"] for i in client.get("/transactions", params={"limit": 2}, headers=cust_a).json()["items"]}
    assert set(types.values()) == {"transfer_out", "transfer_in"}


def test_transfer_from_someone_elses_account_is_403(client, env, cust_a):
    body = {"from_account": env["accounts"]["B"][0], "to_account": env["accounts"]["A"][0], "amount": 10, **HERE}
    assert client.post("/transfer", json=body, headers=cust_a).status_code == 403


def test_overdraft_returns_400_and_changes_nothing(client, env, cust_a):
    a1, a2 = env["accounts"]["A"]
    before = balances(client, cust_a)
    r = client.post("/transfer", json={"from_account": a1, "to_account": a2, "amount": 999999, **HERE}, headers=cust_a)
    assert r.status_code == 400 and "Insufficient funds" in r.json()["detail"]
    assert balances(client, cust_a) == before


@pytest.mark.parametrize("bad", [{"amount": -5}, {"amount": 0}, {"amount": "abc"}, {"amount": 10.999},
                                 {"to_account": None}, {"from_account": "x"},
                                 {"city": None}, {"city": "  "}, {"device_id": None}, {"device_id": ""}])
def test_invalid_transfer_bodies_give_422(client, env, cust_a, bad):
    body = {"from_account": env["accounts"]["A"][0], "to_account": env["accounts"]["A"][1], "amount": 10, **HERE, **bad}
    assert client.post("/transfer", json=body, headers=cust_a).status_code == 422


def test_transfer_to_missing_account_or_same_account_is_400(client, env, cust_a):
    a1 = env["accounts"]["A"][0]
    assert client.post("/transfer", json={"from_account": a1, "to_account": 99999999, "amount": 1, **HERE}, headers=cust_a).status_code == 400
    assert client.post("/transfer", json={"from_account": a1, "to_account": a1, "amount": 1, **HERE}, headers=cust_a).status_code == 400


# ----------------------------------------------------------------------------- end to end: API -> function -> trigger -> alerts
def test_rapid_transfers_through_the_api_raise_alerts_staff_can_see(client, env, cust_b, analyst):
    b, target = env["accounts"]["B"][0], env["accounts"]["A"][0]
    for _ in range(7):
        assert client.post("/transfer", json={"from_account": b, "to_account": target, "amount": 10,
                                              "city": "Mumbai", "device_id": "D-1"}, headers=cust_b).status_code == 200
    r = client.get("/alerts", params={"account_id": b, "rule": "RAPID_TRANSFERS"}, headers=analyst).json()
    assert r["total"] == 2                                       # the 6th and 7th transfer
    assert all(i["severity"] == "high" and i["status"] == "open" and i["rule_name"] == "RAPID_TRANSFERS" for i in r["items"])
    assert client.get("/transactions", params={"account_id": b, "limit": 1}, headers=analyst).json()["items"][0]["alerts"] == 1


# ----------------------------------------------------------------------------- alert workflow
def make_alert(env):
    """Direct DB insert of 6 normal transactions + 1 big one for account A1 -> the trigger creates an R2 alert."""
    conn, acc = env["conn"], env["accounts"]["A"][0]
    cur = conn.cursor()
    start = datetime.now() - timedelta(days=5)
    for i in range(6):
        cur.execute("INSERT INTO transactions (account_id, txn_type, amount, city, device_id, txn_time) "
                    "VALUES (%s,'withdrawal',50,'Mumbai','D-1',%s)", (acc, start + timedelta(hours=i)))
    cur.execute("INSERT INTO transactions (account_id, txn_type, amount, city, device_id, txn_time) "
                "VALUES (%s,'withdrawal',900,'Mumbai','D-1',%s) RETURNING txn_id", (acc, start + timedelta(days=1)))
    txn = cur.fetchone()[0]
    cur.execute("SELECT alert_id FROM fraud_alerts WHERE txn_id = %s", (txn,))
    alert_id = cur.fetchone()[0]
    conn.commit()
    return alert_id


def test_alert_review_workflow_and_audit(client, env, analyst, admin):
    alert_id = make_alert(env)
    detail = client.get(f"/alerts/{alert_id}", headers=analyst).json()
    assert detail["rule_name"] == "UNUSUAL_AMOUNT" and detail["status"] == "open"
    assert 1 <= len(detail["recent_transactions"]) <= 10 and detail["recent_transactions"][0]["txn_id"] == detail["txn_id"]

    assert client.patch(f"/alerts/{alert_id}", json={"status": "reviewing"}, headers=analyst).status_code == 200
    assert client.patch(f"/alerts/{alert_id}", json={"status": "confirmed"}, headers=analyst).status_code == 200
    r = client.patch(f"/alerts/{alert_id}", json={"status": "dismissed"}, headers=analyst)      # already final
    assert r.status_code == 409
    assert client.patch(f"/alerts/{alert_id}", json={"status": "open"}, headers=analyst).status_code == 422
    assert client.patch("/alerts/99999999", json={"status": "reviewing"}, headers=analyst).status_code == 404
    assert client.get("/alerts/99999999", headers=analyst).status_code == 404

    items = client.get("/audit", params={"contains": f"alert {alert_id} status"}, headers=admin).json()["items"]
    assert [i["action"].split("status ")[1] for i in items][::-1] == ["open -> reviewing", "reviewing -> confirmed"]
    assert all(i["full_name"] == "Priya Sharma" for i in items)       # the trigger knew who acted


# ----------------------------------------------------------------------------- dashboard data
def test_stats_match_the_database(client, analyst, env):
    s = client.get("/stats", headers=analyst).json()
    cur = env["conn"].cursor()
    cur.execute("SELECT COUNT(*) FILTER (WHERE status IN ('open','reviewing')), COUNT(*) FROM fraud_alerts")
    open_alerts, total_alerts = cur.fetchone()
    env["conn"].commit()
    assert s["cards"]["open_alerts"] == open_alerts
    assert sum(x["alerts"] for x in s["alerts_by_rule"]) == total_alerts == sum(x["alerts"] for x in s["alerts_by_severity"])
    assert {x["rule"] for x in s["alerts_by_rule"]} >= {"RAPID_TRANSFERS", "UNUSUAL_AMOUNT"}
    assert len(s["alerts_per_day"]) > 1


def test_alert_filters_and_pagination(client, analyst):
    page = client.get("/alerts", params={"status": "open", "severity": "high", "limit": 5}, headers=analyst).json()
    assert len(page["items"]) <= 5 and page["total"] >= len(page["items"])
    assert all(i["status"] == "open" and i["severity"] == "high" for i in page["items"])
    p2 = client.get("/alerts", params={"limit": 5, "offset": 5}, headers=analyst).json()["items"]
    p1 = client.get("/alerts", params={"limit": 5, "offset": 0}, headers=analyst).json()["items"]
    assert not {a["alert_id"] for a in p1} & {a["alert_id"] for a in p2}
    assert client.get("/alerts", params={"status": "bogus"}, headers=analyst).status_code == 422
    assert client.get("/alerts", params={"limit": 5000}, headers=analyst).status_code == 422
    dated = client.get("/transactions", params={"date_from": "2020-01-01", "date_to": "2020-01-02"}, headers=analyst).json()
    assert dated["total"] == 0
