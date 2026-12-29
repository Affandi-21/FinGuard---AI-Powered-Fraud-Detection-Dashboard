-- FinGuard: database-level security (GRANT / REVOKE + row-level security).
-- Run as the table owner 'finguard' AFTER schema.sql and functions.sql. Safe to run repeatedly.
-- The roles themselves are created by setup_db.py / setup_security.py (that needs the superuser).
--
--   finguard_api       LOGIN, NOINHERIT  the API's connection. Almost no rights of its own: it may read
--                                         users (to check passwords) and write audit_log (login events).
--   finguard_customer  NOLOGIN           the API switches to it (SET LOCAL ROLE) for customer requests
--   finguard_analyst   NOLOGIN           ... for analyst requests
--   finguard_admin     NOLOGIN           ... for admin requests (member of analyst, so it inherits it)

GRANT USAGE ON SCHEMA public TO finguard_api, finguard_customer, finguard_analyst, finguard_admin;

-- Start from a clean slate so re-running never leaves old rights behind.
REVOKE ALL ON ALL TABLES    IN SCHEMA public FROM finguard_api, finguard_customer, finguard_analyst, finguard_admin;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM finguard_api, finguard_customer, finguard_analyst, finguard_admin;
REVOKE EXECUTE ON FUNCTION fn_transfer(INT, INT, NUMERIC, VARCHAR, VARCHAR, INT) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_evaluate_rules(BIGINT) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_trg_check_rules() FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_audit_alert() FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_audit_rule() FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_register_customer(VARCHAR, VARCHAR, VARCHAR, NUMERIC) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_reset_customer_password(INT, VARCHAR) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_set_account_status(INT, VARCHAR) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_change_own_password(VARCHAR) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION fn_resolved_today() FROM PUBLIC;

-- API connection (before a user is identified): check passwords, record logins
GRANT SELECT ON users TO finguard_api;
GRANT INSERT ON audit_log TO finguard_api;
GRANT USAGE ON SEQUENCE audit_log_log_id_seq TO finguard_api;

-- Customer: read own accounts/transactions (rows limited by RLS below) and call the transfer function
GRANT SELECT ON accounts, transactions TO finguard_customer;
GRANT EXECUTE ON FUNCTION fn_transfer(INT, INT, NUMERIC, VARCHAR, VARCHAR, INT) TO finguard_customer;

-- Analyst: read everything needed for investigation, change ONLY the status of an alert.
-- No access to password hashes (column-level grant), audit_log, or rule editing.
GRANT SELECT ON accounts, transactions, fraud_alerts, fraud_rules TO finguard_analyst;
GRANT SELECT (user_id, full_name, email, role, created_at) ON users TO finguard_analyst;
GRANT UPDATE (status) ON fraud_alerts TO finguard_analyst;
GRANT SELECT ON open_alerts_summary, daily_alert_counts TO finguard_analyst;

-- Admin (inherits everything above): plus the audit log and editing rule thresholds / on-off.
GRANT SELECT ON audit_log TO finguard_admin;
GRANT UPDATE (threshold, is_active) ON fraud_rules TO finguard_admin;

-- Admin only: sign up customers, reset a customer's password, freeze or reactivate accounts.
GRANT EXECUTE ON FUNCTION fn_register_customer(VARCHAR, VARCHAR, VARCHAR, NUMERIC) TO finguard_admin;
GRANT EXECUTE ON FUNCTION fn_reset_customer_password(INT, VARCHAR) TO finguard_admin;
GRANT EXECUTE ON FUNCTION fn_set_account_status(INT, VARCHAR) TO finguard_admin;

-- Everyone who is signed in may change their own password; staff see how many alerts were resolved today.
GRANT EXECUTE ON FUNCTION fn_change_own_password(VARCHAR) TO finguard_customer, finguard_analyst;
GRANT EXECUTE ON FUNCTION fn_resolved_today() TO finguard_analyst;

-- Row-level security: even a query with NO where-clause only returns the rows a role may see.
-- The table owner (finguard: scripts and the SECURITY DEFINER functions) is not subject to it.
ALTER TABLE accounts     ENABLE ROW LEVEL SECURITY;
ALTER TABLE transactions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_all_accounts   ON accounts;
DROP POLICY IF EXISTS customer_own_accounts ON accounts;
DROP POLICY IF EXISTS staff_all_txn        ON transactions;
DROP POLICY IF EXISTS customer_own_txn     ON transactions;

CREATE POLICY staff_all_accounts    ON accounts FOR SELECT TO finguard_analyst USING (true);
CREATE POLICY customer_own_accounts ON accounts FOR SELECT TO finguard_customer
    USING (user_id = fn_app_user());
CREATE POLICY staff_all_txn         ON transactions FOR SELECT TO finguard_analyst USING (true);
CREATE POLICY customer_own_txn      ON transactions FOR SELECT TO finguard_customer
    USING (account_id IN (SELECT account_id FROM accounts WHERE user_id = fn_app_user()));
