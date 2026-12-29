"""
Updates an EXISTING FinGuard database - functions, triggers, roles, GRANTs and row-level security -
WITHOUT deleting any data.   Run once:   python setup_security.py
(Fresh installs get all of this from setup_db.py automatically.)
"""
import getpass
import os
import sys

import app  # noqa: F401  (first: explains a library that Windows blocks)
import psycopg2

import setup_db as base


def main():
    password = os.getenv("PG_SUPERUSER_PASSWORD") or getpass.getpass(
        f"Password of PostgreSQL superuser '{base.SUPERUSER}': ")
    try:
        admin = base.connect(base.SUPERUSER, password, base.APP_DB)
    except psycopg2.OperationalError as e:
        sys.exit(f"Could not connect: {e}")
    admin.autocommit = True
    base.ensure_roles(admin.cursor())
    admin.close()
    print("[1/3] Created roles finguard_api, finguard_customer, finguard_analyst, finguard_admin")

    conn = base.connect(base.APP_USER, base.APP_PASSWORD, base.APP_DB)
    with conn, conn.cursor() as cur:
        cur.execute(base.FUNCTIONS.read_text(encoding="utf-8"))
        print("[2/3] Updated sql/functions.sql (SECURITY DEFINER functions, ownership check)")
        cur.execute(base.SECURITY.read_text(encoding="utf-8"))
        print("[3/3] Applied sql/security.sql (GRANT / REVOKE and row-level security)")
    conn.close()

    # quick proof: as the API login role + customer role with no user context, no account rows are visible
    api = psycopg2.connect(host=base.HOST, port=base.PORT, user=base.API_ROLE,
                           password=base.API_PASSWORD, dbname=base.APP_DB)
    cur = api.cursor()
    cur.execute("SET LOCAL ROLE finguard_customer")
    cur.execute("SELECT COUNT(*) FROM accounts")
    seen = cur.fetchone()[0]
    api.rollback()
    api.close()
    print("\nSecurity is active." if seen == 0 else "\nWARNING: row-level security is not working.")
    print("The API now connects as finguard_api. Restart it:  python -m uvicorn app.main:app --reload")
    sys.exit(0 if seen == 0 else 1)


if __name__ == "__main__":
    main()
