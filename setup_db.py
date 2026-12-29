"""
FinGuard database setup (local PostgreSQL or the Docker one; run  python setup_env.py  first).

What it does:
  1. Connects to your local PostgreSQL as the 'postgres' superuser
  2. Creates the 'finguard' user and 'finguard' database (skips if they exist)
  3. Runs sql/schema.sql (tables, constraints, indexes, rules, views)
  4. Verifies the result and proves the constraints reject bad data

Run:  python setup_db.py
Host, port, user names and passwords come from PG_URL and API_PG_URL in .env.
Optional in .env or the environment: PG_SUPERUSER, PG_SUPERUSER_PASSWORD (otherwise you are asked for it)
WARNING: re-running wipes and recreates the FinGuard tables (all data is lost).
"""
import getpass
import os
import sys
from pathlib import Path

import app  # noqa: F401  (first: explains a library that Windows blocks)
import psycopg2
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.config import API_PG_URL, PG_URL

_owner, _api = make_url(PG_URL), make_url(API_PG_URL)      # names and passwords come from .env
HOST, PORT = _owner.host, _owner.port or 5432
SUPERUSER = os.getenv("PG_SUPERUSER", "postgres")
APP_USER, APP_PASSWORD, APP_DB = _owner.username, _owner.password, _owner.database
API_ROLE, API_PASSWORD = _api.username, _api.password
DB_ROLES = ["finguard_customer", "finguard_analyst", "finguard_admin"]
SECURITY = Path(__file__).parent / "sql" / "security.sql"
SCHEMA = Path(__file__).parent / "sql" / "schema.sql"
FUNCTIONS = Path(__file__).parent / "sql" / "functions.sql"


def connect(user, password, dbname):
    return psycopg2.connect(host=HOST, port=PORT, user=user, password=password, dbname=dbname)


def ensure_roles(cur):
    """Database roles (needs the superuser). Safe to repeat."""
    for role in DB_ROLES:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
        if not cur.fetchone():
            cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (API_ROLE,))
    if not cur.fetchone():
        cur.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD %s").format(sql.Identifier(API_ROLE)),
                    (API_PASSWORD,))
    cur.execute(sql.SQL("ALTER ROLE {} NOINHERIT PASSWORD %s").format(sql.Identifier(API_ROLE)), (API_PASSWORD,))
    for role in DB_ROLES:                      # the API may SET ROLE to each of them
        cur.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(role), sql.Identifier(API_ROLE)))
    cur.execute("GRANT finguard_analyst TO finguard_admin")      # admin inherits analyst
    cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(APP_DB), sql.Identifier(API_ROLE)))


def create_user_and_database():
    password = os.getenv("PG_SUPERUSER_PASSWORD") or getpass.getpass(
        f"Password of PostgreSQL superuser '{SUPERUSER}': ")
    try:
        admin = connect(SUPERUSER, password, "postgres")
    except psycopg2.OperationalError as e:
        sys.exit(f"\nCould not connect to PostgreSQL at {HOST}:{PORT}.\n"
                 f"Is the server running, and is the password correct?\n\n{e}")
    admin.autocommit = True  # CREATE DATABASE cannot run inside a transaction
    cur = admin.cursor()

    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_USER,))
    if cur.fetchone():
        cur.execute(sql.SQL("ALTER ROLE {} PASSWORD %s").format(sql.Identifier(APP_USER)), (APP_PASSWORD,))
        print(f"[1/4] User '{APP_USER}' already exists - kept, password set to the one in .env")
    else:
        cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(APP_USER)),
                    (APP_PASSWORD,))
        print(f"[1/4] Created user '{APP_USER}'")

    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (APP_DB,))
    if cur.fetchone():
        print(f"[2/4] Database '{APP_DB}' already exists - keeping it")
    else:
        cur.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
            sql.Identifier(APP_DB), sql.Identifier(APP_USER)))
        print(f"[2/4] Created database '{APP_DB}'")
    ensure_roles(cur)
    admin.close()


def load_schema():
    conn = connect(APP_USER, APP_PASSWORD, APP_DB)
    with conn, conn.cursor() as cur:
        cur.execute(SCHEMA.read_text(encoding="utf-8"))
        if FUNCTIONS.exists():
            cur.execute(FUNCTIONS.read_text(encoding="utf-8"))
        if SECURITY.exists():
            cur.execute(SECURITY.read_text(encoding="utf-8"))
    print("[3/4] Loaded sql/schema.sql (tables, indexes, rules, views) and sql/functions.sql (functions, triggers) and sql/security.sql (roles, GRANTs, row-level security)")
    return conn


def verify(conn):
    conn.autocommit = False
    cur = conn.cursor()
    cur.execute("SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY 1")
    tables = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT COUNT(*) FROM fraud_rules")
    rules = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM information_schema.views WHERE table_schema='public'")
    views = cur.fetchone()[0]
    print(f"[4/4] Verification\n      tables ({len(tables)}): {', '.join(tables)}")
    print(f"      fraud rules: {rules}   views: {views}")
    ok = len(tables) == 6 and rules == 4 and views == 2

    # Each bad statement must be REJECTED by the database itself.
    cur.execute("INSERT INTO users(full_name,email,password_hash,role) "
                "VALUES ('T','t@test.com','h','customer') RETURNING user_id")
    uid = cur.fetchone()[0]
    cur.execute("INSERT INTO accounts(user_id,balance) VALUES (%s,100) RETURNING account_id", (uid,))
    acc = cur.fetchone()[0]
    bad = {
        "same email in capitals": "INSERT INTO users(full_name,email,password_hash,role) VALUES ('T2','T@TEST.com','h','customer')",
        "rule threshold out of range": "UPDATE fraud_rules SET threshold = 500 WHERE rule_name = 'DEPOSIT_THEN_DRAIN'",
        "duplicate email": "INSERT INTO users(full_name,email,password_hash,role) VALUES ('T2','t@test.com','h','customer')",
        "invalid role": "INSERT INTO users(full_name,email,password_hash,role) VALUES ('T3','t3@test.com','h','hacker')",
        "negative balance": f"UPDATE accounts SET balance = -1 WHERE account_id = {acc}",
        "zero amount": f"INSERT INTO transactions(account_id,txn_type,amount) VALUES ({acc},'deposit',0)",
        "bad txn type": f"INSERT INTO transactions(account_id,txn_type,amount) VALUES ({acc},'gift',10)",
        "orphan account": "INSERT INTO transactions(account_id,txn_type,amount) VALUES (999999,'deposit',10)",
    }
    for name, stmt in bad.items():
        cur.execute("SAVEPOINT t")
        try:
            cur.execute(stmt)
            print(f"      constraint test FAILED (accepted bad data): {name}")
            ok = False
        except psycopg2.Error:
            print(f"      constraint test passed (rejected): {name}")
        cur.execute("ROLLBACK TO SAVEPOINT t")
    conn.rollback()  # remove the temporary test rows
    return ok


if __name__ == "__main__":
    create_user_and_database()
    connection = load_schema()
    success = verify(connection)
    connection.close()
    print("\nSetup complete. The database is ready." if success else "\nSomething looks wrong - check the messages above.")
    sys.exit(0 if success else 1)
