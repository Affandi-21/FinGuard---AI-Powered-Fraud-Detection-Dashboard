# FinGuard - Fraud Detection Dashboard

FinGuard records bank transactions, checks each one against four fraud rules and an Isolation Forest model, and lets
analysts review the alerts in a web app.

    React web app  ->  FastAPI (SQLAlchemy)  ->  PostgreSQL 16   users, accounts, transactions, rules, alerts, audit log
                                             ->  MongoDB 7       detection logs, model scores, model runs, simulated emails
    background worker: ML scoring, MongoDB sync, simulated emails

## 1. Set up (once)

You need Python 3.11 or newer. The web app is already built, so Node.js is only needed to change it.

    python -m venv venv
    venv\Scripts\activate                     (Mac/Linux: source venv/bin/activate)
    python -m pip install -r requirements.txt
    python -m pip install -r requirements-ml.txt      (optional: to train the models yourself)

**With Docker** (starts PostgreSQL and MongoDB for you):

    python setup_env.py --docker
    docker compose up -d --wait
    python setup_db.py

**Without Docker** (PostgreSQL 16 installed; MongoDB installed or on Atlas, see `docs/MONGODB_SETUP.md`):

    python setup_env.py
    python setup_db.py                        (asks for the password of the `postgres` user)

`setup_env.py` writes random passwords to `.env`. Keep that file private.

> Do you have a `.env` from the earlier version? Rename it and run `setup_env.py` again. The API refuses to start with the
> old sample JWT secret, and the old MongoDB password must be changed.

## 2. Load the sample data and train the models

    python app/seed.py                        about 100,000 transactions with 100 labelled fraud cases
    python app/backfill.py                    runs the four rules over them
    python app/ml/train.py                    trains and tests Isolation Forest, Random Forest and XGBoost

If scikit-learn or XGBoost is missing or blocked by Windows, `train.py` uses the trained models delivered in `models/` and tests
them on your data. All three models work either way (`docs/WINDOWS_BLOCKED_LIBRARIES.md`).

Run the same three commands to reset everything to clean demo data. `seed.py` first EMPTIES users, accounts, transactions,
alerts and the audit log. Stop `run.py` before a reset. Then also run `python app/mongo_sync.py --rebuild`.

Optional benchmark on real card data: install `requirements-ml.txt`, put `creditcard.csv` from
[Kaggle](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud) in the `data` folder and run `python app/ml/kaggle_benchmark.py`.
The results of the last run are included in `models/`.

## 3. Start

    python run.py

Open **http://127.0.0.1:8000**. API documentation: http://127.0.0.1:8000/docs

| Role | Email | Password | Can do |
|---|---|---|---|
| Admin | admin@finguard.com | Admin@123 | Sign up customers, freeze accounts, reset passwords, edit rules, audit log, everything an analyst sees |
| Analyst | priya@finguard.com | Analyst@123 | Dashboard, review alerts, transactions, model results, email alerts |
| Customer | customer@finguard.com | Customer@123 | Own accounts and transactions, transfers |

**New customers:** only the Admin can sign them up (Customers, then *Sign up a customer*). The Admin enters name, email,
temporary password and opening balance. The customer logs in with that password and can change it. There is no public sign-up.

## 4. Test

    python -m pytest tests                    (stop run.py first)
    python tests/check_detection.py           alerts compared with the labelled fraud cases
    python tests/index_benchmark.py           queries with and without indexes

The tests delete what they create. `tests/test_ui.py` drives the web app in Chrome and is skipped unless you also run
`python -m pip install playwright`. Results: `docs/TEST_RESULTS.md`.

## 5. Change the web app

    cd frontend
    npm install
    npm run dev                               http://localhost:5173, with python run.py running in another terminal
    npm run build                             updates the version that run.py serves

## Project structure

| Path | Contents |
|---|---|
| `app/` | API (`main.py`, `routers/`), worker, MongoDB sync, simulated emails, sample data |
| `app/ml/` | Features, training, live scoring in pure Python (`trees.py`), Kaggle benchmark |
| `models/` | Trained models and their test results |
| `frontend/` | React app (`src/`) and its built version (`dist/`) |
| `sql/` | Tables, views, functions, triggers, roles and row-level security |
| `tests/` | Automated tests and checks |
| `docs/` | ER diagram, data flow diagrams, test results, MongoDB setup |
| `DEMO_GUIDE.md` | Presentation script and viva answers |

## Problems

| Message | Fix |
|---|---|
| JWT_SECRET ... is missing, too short or still the sample value | `python setup_env.py` (rename an old `.env` first) |
| The API cannot connect as 'finguard_api' | Start PostgreSQL. If it runs, `python setup_db.py` (this wipes the data) |
| password authentication failed for user "postgres" | Wrong `postgres` password. With Docker and an older volume: `docker compose down -v` deletes the database, then start again |
| Port 8000 is in use | `python run.py --port 8001` |
| MongoDB is not available | Transfers, rules and alerts keep working. Start MongoDB; the worker catches up by itself |
| An Application Control policy has blocked this file | See `docs/WINDOWS_BLOCKED_LIBRARIES.md`. For `pip` itself use `python -m pip ...` |

An existing database keeps its data with `python setup_security.py` instead of `setup_db.py`: it only updates functions, triggers and rights.

This is an academic prototype with synthetic data. If you put it online, serve it over HTTPS and change the demo passwords.
