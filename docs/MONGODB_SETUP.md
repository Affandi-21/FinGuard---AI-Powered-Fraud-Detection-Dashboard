# MongoDB setup for FinGuard

FinGuard works without MongoDB. Transfers, rules, alerts and the dashboard all run on PostgreSQL.
MongoDB adds the detection logs, the model scores and the simulated emails. With Docker there is nothing to do here:
`docker compose up -d` starts MongoDB with a password. Otherwise choose ONE of the two options.

## Option A - MongoDB Atlas (free, nothing to install on your PC) - recommended if installs are blocked
1. Sign up at https://www.mongodb.com/cloud/atlas/register and create a **free (M0) cluster**.
2. **Database Access** -> Add New Database User -> user `finguard`, choose a password (letters and digits only avoids escaping problems), role "Read and write to any database".
3. **Network Access** -> Add IP Address -> **Allow access from anywhere** (0.0.0.0/0) for a course project.
4. **Database** -> Connect -> Drivers -> copy the connection string. It looks like
   `mongodb+srv://finguard:<password>@cluster0.abcde.mongodb.net/?retryWrites=true&w=majority`
5. Put it in your `.env` file (replace `<password>` with your real password, no angle brackets):
   `MONGO_URL=mongodb+srv://finguard:YourPassword@cluster0.abcde.mongodb.net/?retryWrites=true&w=majority`
6. Make sure the libraries are installed: `python -m pip install -r requirements.txt` (this includes `dnspython`, needed for `mongodb+srv://`).

## Option B - MongoDB Community Server on your PC
1. Download the **MongoDB Community Server** installer (MSI) from https://www.mongodb.com/try/download/community
2. Choose "Complete", tick **Install MongoDB as a Service** (default port 27017). MongoDB Compass (the viewer) is optional but handy.
3. `.env` keeps the default: `MONGO_URL=mongodb://localhost:27017`

## Check it works
    python app/mongo_sync.py --check
Expected: `MongoDB x.y.z reachable ... indexes created, write test OK`

## Fill it and keep it up to date
`python run.py` starts the background worker, which keeps MongoDB up to date by itself. For one-off jobs:

    python app/mongo_sync.py --once       log every alert that is missing, then exit
    python app/mongo_sync.py --rebuild    delete the collection and rebuild it from PostgreSQL (safe, PostgreSQL is the source of truth)

After `python app/seed.py`, `python app/backfill.py` and `python app/ml/train.py` run `python app/mongo_sync.py --rebuild` once.

## Collections
| Collection | One document per |
|---|---|
| `alert_logs` | alert: features, rules that fired, status history |
| `model_scores` | scored transaction: features and the score of each model |
| `model_runs` | training or benchmark run: precision, recall, F1 |
| `email_outbox` | simulated alert email |

In the web app they appear on the Overview, on each alert, and under ML models and Email alerts.

## Troubleshooting
| Problem | Fix |
|---|---|
| `MongoDB is NOT reachable` (local) | Start the service: Windows Services -> "MongoDB Server" -> Start |
| `ServerSelectionTimeoutError` (Atlas) | Network Access must allow your IP (or 0.0.0.0/0); check the password in `MONGO_URL` |
| `Command ... requires authentication` | MongoDB has a password: MONGO_URL needs the user and password |
| `authentication failed` | Wrong password, or special characters in it - use letters and digits, or URL-encode them |
| `dnspython` / `SRV` error | `python -m pip install dnspython` |
| mongod.exe blocked by Device Guard | Use Option A (Atlas) |
| The web app says MongoDB is not available | Everything else still works; start MongoDB and the worker catches up |
