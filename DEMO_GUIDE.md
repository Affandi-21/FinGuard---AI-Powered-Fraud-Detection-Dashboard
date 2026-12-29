# FinGuard - Demo & Viva Guide

## 0. What is finished

| Proposal item | Status |
|---|---|
| **Must have**: normalized schema with constraints, transfers with commit/rollback, 4 fraud rules, alerts page, login with roles | Done |
| **Should have**: dashboard charts, alert review workflow, audit log, index comparison, MongoDB alert logging | Done |
| **Could have**: Isolation Forest scoring, CSV export, email alert simulation | Done |
| **Beyond the proposal**: React instead of Streamlit, Admin-only customer sign-up, Random Forest and XGBoost for comparison | Done |

Say openly: the proposal names Streamlit as the frontend. The project now uses React.

---

## 1. Before you present

Stop `run.py`, then reset to clean demo data (about 1 minute):
```
python app/seed.py
python app/backfill.py
python app/ml/train.py
python app/mongo_sync.py --rebuild
python tests/check_detection.py
```
The last command must say: `The alerts table matches the ground truth exactly.`

Start FinGuard and keep a second terminal free:
```
python run.py
```
Open **http://127.0.0.1:8000** in three browser tabs. Each tab has its own login:
- Tab A: customer@finguard.com / Customer@123
- Tab B: priya@finguard.com / Analyst@123
- Tab C: admin@finguard.com / Admin@123

---

## 2. The 10-minute demo script

**1. The idea (30 s).** "Banks process millions of transactions and fraud hides inside them. FinGuard checks every transaction the moment it arrives and gives analysts a dashboard to review alerts." Show the architecture: React, FastAPI, PostgreSQL, MongoDB.

**2. The database (1.5 min), pgAdmin.** Show the 6 tables and `docs/er_diagram.png`. Run:
```sql
INSERT INTO accounts(user_id, balance) VALUES (1, -5);
```
It is refused: *"The database enforces the rule itself, not just my Python code."*

**3. Admin signs up a customer (1 min), tab C.** Customers, *Sign up a customer*. Enter a name, an email and an opening balance. Log in as that customer in a new tab. Say: "Only the Admin can do this. The API checks the role, and the database gives this function to the admin role alone."

**4. Analyst dashboard (1.5 min), tab B.** Overview: the four cards, alerts over time, alerts by rule. Then Alerts: filter High and Rapid transfers, open one, and explain the detection log and the account history.

**5. Live fraud (2.5 min), tab A, then B.** Customer: *Make a transfer*, enter account number 50, open **Demo tools** and click **Unusually large amount**, then **New city and device**, then **7 rapid transfers** (in this order, because many small transfers lower the average).
Say: "The customer is told nothing. Each insert fired a PostgreSQL trigger."
Analyst: the alerts appear within 5 seconds without a reload. Open one, **Start review**, **Confirm fraud**. A closed alert cannot be changed. *Email alerts* shows the simulated messages.

**6. The models (1 min), tab B.** *ML models*: "On real Kaggle data all three catch about three quarters of the fraud. Isolation Forest needs no labels but raises many false alarms. Random Forest and XGBoost learn from labelled fraud and raise almost none."

**7. Security and audit (1 min), tab C.** *Audit log* shows the sign-up, the transfers and the review. In /docs, log in as the customer and call `GET /alerts`: **403 Forbidden**.

**8. Performance (30 s).** `python tests/index_benchmark.py`: the indexes make the transaction queries more than 90% faster on 100,000 rows.

**Clicking twice:** more rapid transfers within 10 minutes raise more alerts. That is correct behaviour.

---

## 3. Likely viva questions - short answers

**Why PostgreSQL?** Financial data is structured and relational, needs ACID transactions, constraints, joins, window functions, triggers and row-level security.

**What is normalization and which form is your schema?** Removing redundancy so each fact is stored once. It is in 3NF: customers/accounts/transactions/rules/alerts are separate tables linked by foreign keys.

**How do you stop two transfers corrupting a balance?** `fn_transfer` runs in one transaction, locks both account rows with `SELECT ... FOR UPDATE` in a fixed id order (no deadlocks), and the `CHECK (balance >= 0)` constraint aborts and rolls back everything if funds are short. Tested with 100 concurrent transfers.

**Explain ACID with your project.** Atomic: both transfer legs or neither. Consistent: constraints (balance >= 0, valid types). Isolated: row locks / MVCC. Durable: committed data survives via the write-ahead log.

**What is a trigger and where do you use it?** Code that runs automatically on a table event. `trg_check_rules` runs after every insert on `transactions` and creates alerts; audit triggers log alert reviews and rule changes.

**Why a window function for rule R1?** `COUNT(*) OVER (PARTITION BY account_id ORDER BY txn_time RANGE BETWEEN INTERVAL '10 minutes' PRECEDING AND CURRENT ROW)` counts each account's transfers in a sliding 10-minute window in one pass.

**What do your indexes do?** `idx_txn_account_time (account_id, txn_time)` lets the database jump to one account's recent rows instead of scanning 100,000. Benchmark: 94-98 % faster.

**How is access controlled?** Three layers: (1) the API checks the JWT and role; (2) the API connects as a low-privilege login role and switches to `finguard_customer` / `finguard_analyst` / `finguard_admin` with `SET LOCAL ROLE`, so GRANT/REVOKE limits each role (analysts cannot read password hashes or edit rules); (3) row-level security makes a customer's queries return only their own rows even with no WHERE clause.

**How do you prevent SQL injection?** The API sends every value as a bound parameter through SQLAlchemy (`:email`, `:amount`); user input is never pasted into SQL text.

**How are passwords stored?** bcrypt hashes with a random salt, never plain text. Login is also audited.

**How is sign-up limited to the Admin?** Twice. `POST /customers` answers 403 to every other role, and `fn_register_customer` may only be executed by the database role `finguard_admin`. It creates the user, the account, the opening deposit and the audit entry in one transaction.

**How does the Isolation Forest work?** It splits the data at random. Unusual transactions are separated from the rest after few splits, so they get a high score. It needs no fraud labels. The 2% most unusual transactions are flagged (contamination 0.02).

**Which features do the models use?** Amount, hour, transactions in the last hour, amount compared with the account's average, new city (all named in the proposal), plus new device, transfers in 10 minutes and the share of a recent deposit.

**Why are Random Forest and XGBoost so good on your own data?** Its fraud cases were generated to match the four rules, so they are easy to learn. The Kaggle data is the fairer test.

**Why is the Isolation Forest's precision so low?** It always flags about 2% of transactions, but far fewer are fraud (0.17% in the Kaggle data). That is why its alerts have only low or medium severity, and the rules remain the main detector. It also misses the new-city cases, which rule R3 catches.

**How are the models run?** `train.py` trains them with scikit-learn and XGBoost and saves every decision tree as text (JSON). The app walks through these trees in plain Python, so it does not need the ML libraries, which Windows can block. A test checks that the scores equal those of the libraries.

**What is a JWT?** A signed token the server issues at login. It carries the user id and expiry; the server verifies the signature on each request and reads the role from the database.

**How did you test that fraud detection is accurate?** The seed script injects 100 labelled fraud cases (25 per rule) into a data set of 100,000 normal transactions. All 100 are detected with zero false alerts.

**Why both PostgreSQL and MongoDB?** Money, accounts and alerts need ACID transactions, constraints and joins (PostgreSQL). Detection logs vary in shape, grow fast and are read as whole documents (MongoDB). If MongoDB is down, transfers and detection are unaffected.

**How does the MongoDB copy stay in sync?** A trigger-side `pg_notify` announces each new alert and each status change; a worker LISTENs, copies the alert with its features (idempotent: the alert id is the document id) and also re-checks every 30 s as a safety net, so nothing is lost if it was offline.

**What are the limitations?** Simulated data; fixed rule thresholds would need tuning on real data; synthetic fraud is easier to detect than real fraud. Also: if an attacker could run arbitrary SQL through the API, the role switch could be reversed; parameterised queries prevent that.

---

## 4. If something goes wrong on the day

| Problem | Fix |
|---|---|
| "FinGuard cannot be reached" | `python run.py` is not running |
| Login says invalid password | Data was wiped: run the reset commands of section 1 |
| No alerts in the dashboard | `python app/backfill.py`, then `python app/ml/train.py` |
| No email or model scores | MongoDB is not running. Transfers, rules and alerts still work |
| Everything is broken | `python setup_db.py`, then the reset commands of section 1 (wipes all data) |

More fixes are in the README. **Take screenshots the evening before** of every page and test result as a backup.
