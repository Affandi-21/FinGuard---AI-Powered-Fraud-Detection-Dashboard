"""
Admin-only customer sign-up, account management, passwords, and the problems fixed in the review.
Run:  python -m pytest tests/test_customers.py -v        (needs seeded data)
Everything the tests create is deleted again.
"""
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app import config, mongo
from app.db import get_api_conn, get_conn
from app.main import app

PASSWORD = "Welcome123"
HERE = {"city": "Pune", "device_id": "D-1"}


@pytest.fixture(scope="module")
def client():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT (SELECT COALESCE(MAX(log_id), 0) FROM audit_log), (SELECT MAX(user_id) FROM users)")
    log_mark, user_mark = cur.fetchone()
    conn.commit()
    with TestClient(app) as c:
        yield c
    cur.execute("DELETE FROM audit_log WHERE log_id > %s", (log_mark,))
    mine = "SELECT txn_id FROM transactions JOIN accounts USING (account_id) WHERE user_id > %s"
    cur.execute(f"DELETE FROM fraud_alerts WHERE txn_id IN ({mine})", (user_mark,))
    cur.execute(f"DELETE FROM transactions WHERE txn_id IN ({mine})", (user_mark,))
    cur.execute("DELETE FROM accounts WHERE user_id > %s", (user_mark,))
    cur.execute("DELETE FROM users WHERE user_id > %s", (user_mark,))
    conn.commit()
    conn.close()


def login(client, email, password):
    r = client.post("/login", json={"email": email, "password": password})
    return {"Authorization": "Bearer " + r.json()["access_token"]} if r.status_code == 200 else None


@pytest.fixture(scope="module")
def admin(client):
    return login(client, "admin@finguard.com", "Admin@123")


@pytest.fixture(scope="module")
def analyst(client):
    return login(client, "priya@finguard.com", "Analyst@123")


def details(**changes):
    return {"full_name": "Test Customer", "email": f"test_{uuid.uuid4().hex[:10]}@test.com", "password": PASSWORD,
            "opening_balance": "2500.50", **changes}


def register(client, admin, **changes):
    body = details(**changes)
    r = client.post("/customers", json=body, headers=admin)
    assert r.status_code == 201, r.text
    return body, r.json()


# ----------------------------------------------------------------------------- sign-up
def test_admin_signs_up_a_customer_who_can_then_log_in_and_transfer(client, admin):
    body, new = register(client, admin)
    assert "password" not in new
    me = login(client, body["email"], PASSWORD)
    accounts = client.get("/accounts", headers=me).json()
    assert [(a["account_id"], a["balance"], a["currency"], a["status"]) for a in accounts] == [(new["account_id"], 2500.5, "INR", "active")]
    history = client.get("/transactions", headers=me).json()["items"]
    assert [(t["txn_type"], t["amount"]) for t in history] == [("deposit", 2500.5)]        # the ledger explains the balance
    r = client.post("/transfer", headers=me, json={"from_account": new["account_id"], "to_account": 1, "amount": "0.50", **HERE})
    assert r.status_code == 200 and r.json()["new_balance"] == 2500
    conn = get_conn()                                                                          # give the seeded account its money back
    conn.cursor().execute("UPDATE accounts SET balance = balance - 0.50 WHERE account_id = 1")
    conn.cursor().execute("DELETE FROM transactions WHERE txn_id = %s", (r.json()["txn_id"] + 1,))
    conn.commit()
    conn.close()
    log = client.get("/audit", params={"contains": f"registered customer {new['user_id']} "}, headers=admin).json()["items"]
    assert len(log) == 1 and log[0]["full_name"] == "System Admin"


def test_only_the_admin_can_sign_up_customers(client, analyst, admin):
    customer = login(client, register(client, admin)[0]["email"], PASSWORD)
    body = details()
    assert client.post("/customers", json=body).status_code == 401                            # not signed in: no public sign-up
    for headers in (analyst, customer):
        assert client.post("/customers", json=body, headers=headers).status_code == 403
        assert client.get("/customers", headers=headers).status_code == 403
        assert client.patch("/accounts/1", json={"status": "frozen"}, headers=headers).status_code == 403
        assert client.post("/customers/4/password", json={"password": PASSWORD}, headers=headers).status_code == 403
    assert login(client, body["email"], PASSWORD) is None


@pytest.mark.parametrize("role", [None, "finguard_customer", "finguard_analyst"])
@pytest.mark.parametrize("call", ["fn_register_customer('X', 'x@x.com', 'h', 0)", "fn_reset_customer_password(4, 'h')",
                                  "fn_set_account_status(1, 'frozen')"])
def test_the_database_itself_refuses_everyone_but_the_admin(role, call):
    conn = get_api_conn()
    cur = conn.cursor()
    if role:
        cur.execute(f"SET LOCAL ROLE {role}")
    with pytest.raises(psycopg2.errors.InsufficientPrivilege):
        cur.execute("SELECT " + call)
    conn.close()


def test_an_email_can_be_used_once_whatever_its_capitals(client, admin):
    body, _ = register(client, admin)
    for email in (body["email"], body["email"].upper(), f"  {body['email']} ", "Customer@FinGuard.com"):
        assert client.post("/customers", json=details(email=email), headers=admin).status_code == 409


@pytest.mark.parametrize("bad", [{"email": "no-at-sign"}, {"email": "a\x00b@test.com"}, {"full_name": " "}, {"full_name": "A\x00B"},
                                 {"password": "short1"}, {"password": "onlyletters"}, {"password": "12345678"},
                                 {"password": "a1" + "é" * 40}, {"opening_balance": -1}, {"opening_balance": "1.234"}])
def test_invalid_sign_up_details_give_422(client, admin, bad):
    assert client.post("/customers", json=details(**bad), headers=admin).status_code == 422


def test_role_cannot_be_chosen_at_sign_up(client, admin):
    body, _ = register(client, admin, role="admin")
    assert client.get("/me", headers=login(client, body["email"], PASSWORD)).json()["role"] == "customer"


def test_customer_list_and_search(client, admin):
    _, new = register(client, admin, full_name="Zz_100% Unique", opening_balance=0)
    found = client.get("/customers", params={"search": "zz_100%"}, headers=admin).json()
    assert found["total"] == 1 and found["items"][0]["accounts"][0]["account_id"] == new["account_id"]
    assert "password_hash" not in found["items"][0]
    assert client.get("/customers", params={"search": "%"}, headers=admin).json()["total"] < 5      # % is not a wildcard


# ----------------------------------------------------------------------------- account status and passwords
def test_frozen_account_cannot_send_until_reactivated(client, admin):
    body, new = register(client, admin)
    other = register(client, admin)[1]["account_id"]
    me = login(client, body["email"], PASSWORD)
    send = {"from_account": new["account_id"], "to_account": other, "amount": 1, **HERE}
    assert client.patch(f"/accounts/{new['account_id']}", json={"status": "frozen"}, headers=admin).status_code == 200
    r = client.post("/transfer", json=send, headers=me)
    assert r.status_code == 400 and "active" in r.json()["detail"]
    client.patch(f"/accounts/{new['account_id']}", json={"status": "active"}, headers=admin)
    assert client.post("/transfer", json=send, headers=me).status_code == 200
    log = client.get("/audit", params={"contains": f"account {new['account_id']} status"}, headers=admin).json()
    assert log["total"] == 2
    assert client.patch("/accounts/2147483647", json={"status": "frozen"}, headers=admin).status_code == 404
    assert client.patch("/accounts/99999999999", json={"status": "frozen"}, headers=admin).status_code == 422


def test_admin_resets_a_customer_password_but_never_a_staff_password(client, admin):
    body, new = register(client, admin)
    assert client.post(f"/customers/{new['user_id']}/password", json={"password": "Another456"}, headers=admin).status_code == 204
    assert login(client, body["email"], PASSWORD) is None and login(client, body["email"], "Another456")
    assert client.post("/customers/2/password", json={"password": "Another456"}, headers=admin).status_code == 404     # user 2 is an analyst


def test_customer_changes_own_password(client, admin):
    body, _ = register(client, admin)
    me = login(client, body["email"], PASSWORD)
    change = lambda old, new: client.post("/me/password", json={"current_password": old, "new_password": new}, headers=me).status_code  # noqa: E731
    assert change("wrong", "Changed789") == 400 and change(PASSWORD, PASSWORD) == 400 and change(PASSWORD, "weak") == 422
    assert change(PASSWORD, "Changed789") == 204
    assert login(client, body["email"], PASSWORD) is None and login(client, body["email"], "Changed789")


# ----------------------------------------------------------------------------- problems found in the review
def test_a_burst_of_requests_is_queued_not_refused(client, analyst):
    with ThreadPoolExecutor(80) as pool:
        codes = list(pool.map(lambda _: client.get("/transactions", params={"limit": 100}, headers=analyst).status_code, range(240)))
    assert set(codes) == {200}


def test_the_api_recovers_from_dropped_database_connections(client, analyst):
    assert client.get("/me", headers=analyst).status_code == 200
    conn = get_api_conn()                                  # a role may end its own sessions
    cur = conn.cursor()
    cur.execute("SELECT COUNT(pg_terminate_backend(pid)) FROM pg_stat_activity "
                "WHERE usename = current_user AND datname = current_database() AND pid <> pg_backend_pid()")
    assert cur.fetchone()[0] >= 1
    conn.close()
    assert client.get("/me", headers=analyst).status_code == 200


def test_strange_characters_at_login_give_a_clear_answer(client):
    assert client.post("/login", json={"email": "a\x00b@test.com", "password": "x"}).status_code == 422
    assert client.post("/login", json={"email": "admin@finguard.com", "password": "a\x00b"}).status_code == 401
    assert client.post("/login", json={"email": "' OR 1=1 --@test.com", "password": "x"}).status_code in (401, 422)


@pytest.mark.parametrize("rule,value,ok", [(1, 0.5, False), (1, 5.5, False), (1, 101, False), (2, 1, False), (3, 366, False),
                                           (4, 500, False), (4, 80, True)])
def test_rule_thresholds_must_make_sense(client, admin, rule, value, ok):
    assert client.put(f"/rules/{rule}", json={"threshold": value}, headers=admin).status_code == (200 if ok else 422)


@pytest.mark.parametrize("secret", ["", "short", "change-me-to-a-long-random-string"])
def test_the_api_refuses_a_weak_jwt_secret(monkeypatch, secret):
    monkeypatch.setattr(config, "JWT_SECRET", secret)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        config.check_jwt_secret()


def test_mongodb_password_is_hidden_in_messages():
    assert mongo.safe_url("mongodb+srv://ann:s3cret@c.example.net/?w=1") == "mongodb+srv://ann:***@c.example.net/?w=1"
    assert mongo.safe_url("mongodb://localhost:27017") == "mongodb://localhost:27017"


def test_dashboard_counts_todays_transactions_and_reviews(client, analyst):
    cards = client.get("/stats", headers=analyst).json()["cards"]
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM transactions WHERE txn_time::date = CURRENT_DATE")
    assert cards["transactions_today"] == cur.fetchone()[0]
    cur.execute("SELECT alert_id FROM fraud_alerts WHERE status = 'open' ORDER BY 1 LIMIT 1")
    alert = cur.fetchone()[0]
    conn.commit()
    try:
        assert client.patch(f"/alerts/{alert}", json={"status": "dismissed"}, headers=analyst).status_code == 200
        assert client.get("/stats", headers=analyst).json()["cards"]["resolved_today"] == cards["resolved_today"] + 1
    finally:
        cur.execute("UPDATE fraud_alerts SET status = 'open' WHERE alert_id = %s", (alert,))
        conn.commit()
        conn.close()
