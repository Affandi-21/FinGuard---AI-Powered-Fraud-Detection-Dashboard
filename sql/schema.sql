-- FinGuard schema (PostgreSQL 16)
-- Run: psql -h localhost -U finguard -d finguard -f sql/schema.sql

DROP VIEW IF EXISTS open_alerts_summary, daily_alert_counts;
DROP TABLE IF EXISTS audit_log, fraud_alerts, transactions, accounts, fraud_rules, users CASCADE;

CREATE TABLE users (
  user_id       SERIAL PRIMARY KEY,
  full_name     VARCHAR(100) NOT NULL,
  email         VARCHAR(120) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role          VARCHAR(10)  NOT NULL CHECK (role IN ('admin','analyst','customer')),
  created_at    TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE TABLE accounts (
  account_id SERIAL PRIMARY KEY,
  user_id    INT NOT NULL REFERENCES users(user_id),
  balance    NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (balance >= 0),
  currency   CHAR(3)       NOT NULL DEFAULT 'INR',
  status     VARCHAR(10)   NOT NULL DEFAULT 'active' CHECK (status IN ('active','frozen','closed'))
);

CREATE TABLE transactions (
  txn_id     BIGSERIAL PRIMARY KEY,
  account_id INT NOT NULL REFERENCES accounts(account_id),
  txn_type   VARCHAR(15) NOT NULL
             CHECK (txn_type IN ('deposit','withdrawal','transfer_out','transfer_in')),
  amount     NUMERIC(14,2) NOT NULL CHECK (amount > 0),
  city       VARCHAR(50),
  device_id  VARCHAR(30),
  txn_time   TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE fraud_rules (
  rule_id   SERIAL PRIMARY KEY,
  rule_name VARCHAR(40) NOT NULL UNIQUE,
  threshold NUMERIC NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE fraud_alerts (
  alert_id      SERIAL PRIMARY KEY,
  txn_id        BIGINT NOT NULL REFERENCES transactions(txn_id),
  rule_id       INT REFERENCES fraud_rules(rule_id),   -- NULL = alert raised by the ML model
  anomaly_score NUMERIC(6,4),
  severity      VARCHAR(10) NOT NULL CHECK (severity IN ('low','medium','high')),
  status        VARCHAR(10) NOT NULL DEFAULT 'open'
                CHECK (status IN ('open','reviewing','confirmed','dismissed')),
  created_at    TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE audit_log (
  log_id   BIGSERIAL PRIMARY KEY,
  user_id  INT REFERENCES users(user_id),
  action   VARCHAR(200) NOT NULL,
  log_time TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX idx_txn_account_time ON transactions (account_id, txn_time);
CREATE INDEX idx_txn_time         ON transactions (txn_time);
CREATE INDEX idx_alert_status     ON fraud_alerts (status, created_at);
CREATE INDEX idx_alert_txn        ON fraud_alerts (txn_id);
CREATE INDEX idx_account_user     ON accounts (user_id);

-- Rule definitions (thresholds editable by admin)
INSERT INTO fraud_rules (rule_id, rule_name, threshold) VALUES
  (1, 'RAPID_TRANSFERS',    5),    -- more than 5 transfers out in 10 minutes
  (2, 'UNUSUAL_AMOUNT',     3),    -- amount > 3x account average
  (3, 'NEW_CITY_OR_DEVICE', 30),   -- not seen in the last 30 days
  (4, 'DEPOSIT_THEN_DRAIN', 80);   -- >= 80% of a deposit drained within 30 minutes
SELECT setval('fraud_rules_rule_id_seq', 4);

-- Views for the dashboard
CREATE VIEW open_alerts_summary AS
SELECT a.alert_id, a.severity, a.status, a.created_at,
       r.rule_name, t.txn_id, t.account_id, t.amount, t.city
FROM fraud_alerts a
JOIN transactions t ON t.txn_id = a.txn_id
LEFT JOIN fraud_rules r ON r.rule_id = a.rule_id
WHERE a.status IN ('open','reviewing');

CREATE VIEW daily_alert_counts AS
SELECT DATE(created_at) AS day, COUNT(*) AS alerts
FROM fraud_alerts
GROUP BY DATE(created_at)
ORDER BY day;
