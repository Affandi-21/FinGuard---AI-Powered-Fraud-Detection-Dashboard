-- FinGuard: transfer function, fraud-rule engine, triggers.
-- Safe to run many times (CREATE OR REPLACE / DROP IF EXISTS). Loaded by setup_db.py and backfill.py.
-- NOTE: never run this through a client that substitutes % characters (psycopg2 with parameters).

-- One alert per (transaction, rule). ML alerts have rule_id NULL, and NULLs count as distinct.
CREATE UNIQUE INDEX IF NOT EXISTS uq_alert_txn_rule ON fraud_alerts (txn_id, rule_id);
-- ... so a partial index keeps it to one ML alert per transaction.
CREATE UNIQUE INDEX IF NOT EXISTS uq_alert_txn_ml ON fraud_alerts (txn_id) WHERE rule_id IS NULL;

-- Ann@x.com and ann@x.com are the same person: e-mails are unique regardless of capitals.
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email_lower ON users (lower(email));

-- Sensible threshold ranges, so a typing mistake cannot silently switch a rule off (same ranges as app/routers/rules.py).
ALTER TABLE fraud_rules DROP CONSTRAINT IF EXISTS ck_rule_threshold;
ALTER TABLE fraud_rules ADD CONSTRAINT ck_rule_threshold CHECK (CASE rule_name
    WHEN 'RAPID_TRANSFERS'    THEN threshold BETWEEN 1 AND 100 AND threshold = trunc(threshold)
    WHEN 'UNUSUAL_AMOUNT'     THEN threshold BETWEEN 1.1 AND 100
    WHEN 'NEW_CITY_OR_DEVICE' THEN threshold BETWEEN 1 AND 365 AND threshold = trunc(threshold)
    WHEN 'DEPOSIT_THEN_DRAIN' THEN threshold BETWEEN 1 AND 100
    ELSE threshold > 0 END);

-- Who is acting? The API sets this per request:  SELECT set_config('app.user_id', '5', true);
-- Row-level-security policies and audit triggers read it. NULL (not set) means "nobody".
CREATE OR REPLACE FUNCTION fn_app_user() RETURNS INT
LANGUAGE sql STABLE AS $$ SELECT NULLIF(current_setting('app.user_id', true), '')::INT $$;

-- ---------------------------------------------------------------------------------------------
-- 1. fn_transfer: move money between two accounts as ONE atomic unit.
--    Any error (RAISE or a CHECK violation such as balance >= 0) aborts the caller's transaction
--    and every change made by this function is rolled back.
-- ---------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_transfer(
    p_from   INT,
    p_to     INT,
    p_amount NUMERIC,
    p_city   VARCHAR DEFAULT NULL,
    p_device VARCHAR DEFAULT NULL,
    p_user   INT     DEFAULT NULL      -- who performed it (written to audit_log)
) RETURNS BIGINT AS $$
DECLARE
    v_from accounts%ROWTYPE;
    v_to   accounts%ROWTYPE;
    v_out  BIGINT;
BEGIN
    IF p_amount IS NULL OR p_amount <= 0 THEN
        RAISE EXCEPTION 'Transfer amount must be positive';
    END IF;
    IF p_from = p_to THEN
        RAISE EXCEPTION 'Cannot transfer to the same account';
    END IF;
    -- Enforced by the DATABASE (not only by the API): a customer may only move money out of their
    -- OWN account. current_setting('role') is the role the API switched to with SET ROLE.
    IF current_setting('role', true) = 'finguard_customer'
       AND NOT EXISTS (SELECT 1 FROM accounts WHERE account_id = p_from AND user_id = fn_app_user()) THEN
        RAISE EXCEPTION 'You can only transfer from your own accounts' USING ERRCODE = '42501';
    END IF;

    -- Lock both rows in a FIXED order (lowest id first) so two opposite transfers
    -- (A->B and B->A at the same time) can never deadlock.
    PERFORM 1 FROM accounts WHERE account_id IN (p_from, p_to) ORDER BY account_id FOR UPDATE;

    SELECT * INTO v_from FROM accounts WHERE account_id = p_from;
    SELECT * INTO v_to   FROM accounts WHERE account_id = p_to;
    IF v_from.account_id IS NULL OR v_to.account_id IS NULL THEN
        RAISE EXCEPTION 'Account not found';
    END IF;
    IF v_from.status <> 'active' OR v_to.status <> 'active' THEN
        RAISE EXCEPTION 'Both accounts must be active';
    END IF;
    IF v_from.balance < p_amount THEN
        RAISE EXCEPTION 'Insufficient funds: balance %, requested %', v_from.balance, p_amount;
    END IF;

    UPDATE accounts SET balance = balance - p_amount WHERE account_id = p_from;
    UPDATE accounts SET balance = balance + p_amount WHERE account_id = p_to;

    -- The sender's leg carries the city/device. The receiver did not originate the
    -- transaction, so its leg has NULL city/device (keeps rule R3 clean).
    INSERT INTO transactions (account_id, txn_type, amount, city, device_id)
    VALUES (p_from, 'transfer_out', p_amount, p_city, p_device)
    RETURNING txn_id INTO v_out;
    INSERT INTO transactions (account_id, txn_type, amount, city, device_id)
    VALUES (p_to, 'transfer_in', p_amount, NULL, NULL);

    INSERT INTO audit_log (user_id, action)
    VALUES (COALESCE(fn_app_user(), p_user), format('transfer %s from account %s to account %s (txn %s)',
                           p_amount, p_from, p_to, v_out));
    RETURN v_out;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

-- ---------------------------------------------------------------------------------------------
-- 2. fn_evaluate_rules: run all four rules for ONE transaction and write the alerts.
--    Only EARLIER transactions (by time, then id) are considered, so the same function gives the
--    same answer live (trigger) and in a backfill over history. Returns the number of NEW alerts.
--    Thresholds and the on/off switch come from the fraud_rules table (admin-editable).
--    An alert's created_at is the transaction's own time, so backfilled history shows a real timeline.
-- ---------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_evaluate_rules(p_txn_id BIGINT) RETURNS INT AS $$
DECLARE
    t        transactions%ROWTYPE;
    r        RECORD;
    v_count  INT;
    v_avg    NUMERIC;
    v_new    INT := 0;
    v_rows   INT;
    v_alert  INT;
    v_city_new BOOLEAN;
    v_dev_new  BOOLEAN;
BEGIN
    SELECT * INTO t FROM transactions WHERE txn_id = p_txn_id;
    IF NOT FOUND THEN RETURN 0; END IF;

    -- R1 RAPID_TRANSFERS: more than <threshold> transfers out of this account within 10 minutes
    SELECT rule_id, threshold INTO r FROM fraud_rules WHERE rule_name = 'RAPID_TRANSFERS' AND is_active;
    IF FOUND AND t.txn_type = 'transfer_out' THEN
        SELECT COUNT(*) INTO v_count FROM transactions x
        WHERE x.account_id = t.account_id AND x.txn_type = 'transfer_out'
          AND x.txn_time BETWEEN t.txn_time - INTERVAL '10 minutes' AND t.txn_time
          AND (x.txn_time, x.txn_id) <= (t.txn_time, t.txn_id);
        IF v_count > r.threshold THEN
            INSERT INTO fraud_alerts (txn_id, rule_id, severity, created_at)
            VALUES (t.txn_id, r.rule_id, 'high', t.txn_time)
            ON CONFLICT DO NOTHING RETURNING alert_id INTO v_alert;
            IF v_alert IS NOT NULL THEN
                PERFORM pg_notify('finguard_alerts', v_alert::text);   -- tells listeners (the MongoDB sync worker)
                v_new := v_new + 1;
            END IF;
        END IF;
    END IF;

    -- R2 UNUSUAL_AMOUNT: amount > <threshold> x average of EARLIER transactions (needs >= 5 earlier)
    SELECT rule_id, threshold INTO r FROM fraud_rules WHERE rule_name = 'UNUSUAL_AMOUNT' AND is_active;
    IF FOUND THEN
        SELECT COUNT(*), AVG(x.amount) INTO v_count, v_avg FROM transactions x
        WHERE x.account_id = t.account_id AND x.txn_time <= t.txn_time
          AND (x.txn_time, x.txn_id) < (t.txn_time, t.txn_id);
        IF v_count >= 5 AND t.amount > r.threshold * v_avg THEN
            INSERT INTO fraud_alerts (txn_id, rule_id, severity, created_at)
            VALUES (t.txn_id, r.rule_id, 'high', t.txn_time)
            ON CONFLICT DO NOTHING RETURNING alert_id INTO v_alert;
            IF v_alert IS NOT NULL THEN
                PERFORM pg_notify('finguard_alerts', v_alert::text);   -- tells listeners (the MongoDB sync worker)
                v_new := v_new + 1;
            END IF;
        END IF;
    END IF;

    -- R3 NEW_CITY_OR_DEVICE: city or device not used by this account in the previous <threshold> days
    --    (needs >= 5 earlier transactions made BY the account; transfer_in rows carry no city/device)
    SELECT rule_id, threshold INTO r FROM fraud_rules WHERE rule_name = 'NEW_CITY_OR_DEVICE' AND is_active;
    IF FOUND AND t.txn_type <> 'transfer_in' THEN
        SELECT COUNT(*) INTO v_count FROM transactions x
        WHERE x.account_id = t.account_id AND x.txn_type <> 'transfer_in' AND x.txn_time < t.txn_time;
        IF v_count >= 5 THEN
            v_city_new := t.city IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM transactions x WHERE x.account_id = t.account_id AND x.txn_time < t.txn_time
                  AND x.txn_time >= t.txn_time - make_interval(days => r.threshold::int) AND x.city = t.city);
            v_dev_new := t.device_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM transactions x WHERE x.account_id = t.account_id AND x.txn_time < t.txn_time
                  AND x.txn_time >= t.txn_time - make_interval(days => r.threshold::int) AND x.device_id = t.device_id);
            IF v_city_new OR v_dev_new THEN
                INSERT INTO fraud_alerts (txn_id, rule_id, severity, created_at)
                VALUES (t.txn_id, r.rule_id, 'medium', t.txn_time)
                ON CONFLICT DO NOTHING RETURNING alert_id INTO v_alert;
                IF v_alert IS NOT NULL THEN
                    PERFORM pg_notify('finguard_alerts', v_alert::text);   -- tells listeners (the MongoDB sync worker)
                    v_new := v_new + 1;
                END IF;
            END IF;
        END IF;
    END IF;

    -- R4 DEPOSIT_THEN_DRAIN: withdrawal/transfer_out of >= <threshold>% of a deposit of 10,000 or more,
    --    made within 30 minutes after that deposit
    SELECT rule_id, threshold INTO r FROM fraud_rules WHERE rule_name = 'DEPOSIT_THEN_DRAIN' AND is_active;
    IF FOUND AND t.txn_type IN ('withdrawal', 'transfer_out') THEN
        IF EXISTS (SELECT 1 FROM transactions d
                   WHERE d.account_id = t.account_id AND d.txn_type = 'deposit' AND d.amount >= 10000
                     AND d.txn_time < t.txn_time AND t.txn_time <= d.txn_time + INTERVAL '30 minutes'
                     AND t.amount >= (r.threshold / 100.0) * d.amount) THEN
            INSERT INTO fraud_alerts (txn_id, rule_id, severity, created_at)
            VALUES (t.txn_id, r.rule_id, 'high', t.txn_time)
            ON CONFLICT DO NOTHING RETURNING alert_id INTO v_alert;
            IF v_alert IS NOT NULL THEN
                PERFORM pg_notify('finguard_alerts', v_alert::text);   -- tells listeners (the MongoDB sync worker)
                v_new := v_new + 1;
            END IF;
        END IF;
    END IF;

    RETURN v_new;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

-- Trigger: every new transaction is checked automatically, inside the same database transaction.
CREATE OR REPLACE FUNCTION fn_trg_check_rules() RETURNS TRIGGER AS $$
BEGIN
    PERFORM fn_evaluate_rules(NEW.txn_id);
    PERFORM pg_notify('finguard_txns', NEW.txn_id::text);          -- tells the worker to score it with the ML models
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

DROP TRIGGER IF EXISTS trg_check_rules ON transactions;
CREATE TRIGGER trg_check_rules AFTER INSERT ON transactions
FOR EACH ROW EXECUTE FUNCTION fn_trg_check_rules();

-- ---------------------------------------------------------------------------------------------
-- 3. Audit triggers: alert reviews and rule changes are logged automatically.
--    The backend tells the database who is acting with:  SELECT set_config('app.user_id', '5', true);
-- ---------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_audit_alert() RETURNS TRIGGER AS $$
DECLARE
    v_user INT := NULLIF(current_setting('app.user_id', true), '')::INT;
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        INSERT INTO audit_log (user_id, action)
        VALUES (v_user, format('alert %s status %s -> %s', OLD.alert_id, OLD.status, NEW.status));
        PERFORM pg_notify('finguard_alerts', OLD.alert_id::text);   -- the MongoDB worker mirrors the new status at once
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

CREATE OR REPLACE FUNCTION fn_audit_rule() RETURNS TRIGGER AS $$
DECLARE
    v_user INT := NULLIF(current_setting('app.user_id', true), '')::INT;
BEGIN
    IF NEW.threshold IS DISTINCT FROM OLD.threshold OR NEW.is_active IS DISTINCT FROM OLD.is_active THEN
        INSERT INTO audit_log (user_id, action)
        VALUES (v_user, format('rule %s threshold %s -> %s, active %s -> %s',
                               OLD.rule_name, OLD.threshold, NEW.threshold, OLD.is_active, NEW.is_active));
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

DROP TRIGGER IF EXISTS trg_audit_alerts ON fraud_alerts;
CREATE TRIGGER trg_audit_alerts AFTER UPDATE ON fraud_alerts
FOR EACH ROW EXECUTE FUNCTION fn_audit_alert();

DROP TRIGGER IF EXISTS trg_audit_rules ON fraud_rules;
CREATE TRIGGER trg_audit_rules AFTER UPDATE ON fraud_rules
FOR EACH ROW EXECUTE FUNCTION fn_audit_rule();

-- ---------------------------------------------------------------------------------------------
-- 4. User management. Each function does ONE thing with the owner's rights (SECURITY DEFINER), so no API role
--    needs INSERT or UPDATE on users or accounts. sql/security.sql grants 4a-4c to finguard_admin only.
--    Passwords arrive already hashed (bcrypt); plain passwords never reach the database.
-- ---------------------------------------------------------------------------------------------
-- 4a. Sign up a customer: login + first account + opening deposit + audit entry, all or nothing.
CREATE OR REPLACE FUNCTION fn_register_customer(p_name VARCHAR, p_email VARCHAR, p_hash VARCHAR, p_balance NUMERIC)
RETURNS TABLE (new_user_id INT, new_account_id INT) AS $$
BEGIN
    INSERT INTO users (full_name, email, password_hash, role)
    VALUES (p_name, lower(p_email), p_hash, 'customer') RETURNING user_id INTO new_user_id;
    INSERT INTO accounts (user_id, balance) VALUES (new_user_id, p_balance) RETURNING account_id INTO new_account_id;
    IF p_balance > 0 THEN
        INSERT INTO transactions (account_id, txn_type, amount) VALUES (new_account_id, 'deposit', p_balance);
    END IF;
    INSERT INTO audit_log (user_id, action)
    VALUES (fn_app_user(), left(format('registered customer %s (%s) with account %s', new_user_id, lower(p_email), new_account_id), 200));
    RETURN NEXT;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

-- 4b. A new temporary password for a customer (never for staff). FALSE = no such customer.
CREATE OR REPLACE FUNCTION fn_reset_customer_password(p_user INT, p_hash VARCHAR) RETURNS BOOLEAN AS $$
BEGIN
    UPDATE users SET password_hash = p_hash WHERE user_id = p_user AND role = 'customer';
    IF NOT FOUND THEN RETURN FALSE; END IF;
    INSERT INTO audit_log (user_id, action) VALUES (fn_app_user(), format('reset password of customer %s', p_user));
    RETURN TRUE;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

-- 4c. Freeze or reactivate an account. FALSE = no such account, or it is closed.
CREATE OR REPLACE FUNCTION fn_set_account_status(p_account INT, p_status VARCHAR) RETURNS BOOLEAN AS $$
DECLARE
    v_old VARCHAR;
BEGIN
    IF p_status NOT IN ('active', 'frozen') THEN RAISE EXCEPTION 'Invalid status %', p_status; END IF;
    SELECT status INTO v_old FROM accounts WHERE account_id = p_account AND status <> 'closed' FOR UPDATE;
    IF NOT FOUND THEN RETURN FALSE; END IF;
    IF v_old <> p_status THEN
        UPDATE accounts SET status = p_status WHERE account_id = p_account;
        INSERT INTO audit_log (user_id, action)
        VALUES (fn_app_user(), format('account %s status %s -> %s', p_account, v_old, p_status));
    END IF;
    RETURN TRUE;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

-- 4d. Everyone may change their OWN password: the user comes from the session, never from a parameter.
CREATE OR REPLACE FUNCTION fn_change_own_password(p_hash VARCHAR) RETURNS VOID AS $$
BEGIN
    UPDATE users SET password_hash = p_hash WHERE user_id = fn_app_user();
    IF NOT FOUND THEN RAISE EXCEPTION 'No user is signed in' USING ERRCODE = '42501'; END IF;
    INSERT INTO audit_log (user_id, action) VALUES (fn_app_user(), 'changed own password');
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

-- 5. Dashboard card "Resolved today". The time of a review is only in the audit log, which analysts may not
--    read, so this function gives them the count and nothing else.
CREATE OR REPLACE FUNCTION fn_resolved_today() RETURNS BIGINT AS $$
    SELECT COUNT(*) FROM audit_log
    WHERE log_time >= CURRENT_DATE AND action ~ '^alert \d+ status \w+ -> (confirmed|dismissed)$'
$$ LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp;
