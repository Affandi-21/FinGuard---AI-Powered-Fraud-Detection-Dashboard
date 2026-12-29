"""
FinGuard seed data generator.

Creates synthetic users, accounts and ~100,000 transactions, then injects labelled fraud
cases for each of the four rules. The injected cases are saved to data/injected_cases.csv so
the rules can be tested against known ground truth later.

Run from the project folder:   python app/seed.py
Options:                       --txns 100000   --seed 42

WARNING: this EMPTIES users, accounts, transactions, fraud_alerts and audit_log first.
Afterwards run  python app/backfill.py  to (re)create the alerts and  python app/ml/train.py  to train the models.
The fraud_rules table is left untouched.

Design choices (so that "normal" data never trips a rule by accident):
  * Each account has ONE home city, ONE device and a typical amount ("base").
  * Normal amounts are base x 0.5..1.5, so they never exceed 3x the account average (R2),
    and never reach INR 10,000, so no normal deposit can start an R4 pattern.
  * Normal transfers only go between accounts with similar typical amounts (keeps R2 clean).
  * Normal transfers are spread over time, so no account does more than 5 in 10 minutes (R1).
  * transfer_in rows have NULL city/device: the receiving account did not originate them.
"""
import argparse
import csv
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402,F401  (first: explains a library that Windows blocks)
import bcrypt  # noqa: E402
from faker import Faker
from psycopg2.extras import execute_values

from app.db import get_conn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CITIES = ["Mumbai", "Delhi", "Bengaluru", "Hyderabad", "Chennai", "Kolkata", "Pune",
          "Ahmedabad", "Jaipur", "Lucknow", "Chandigarh", "Kochi"]
FOREIGN_CITIES = ["Dubai", "Singapore", "London", "Lagos", "Bangkok", "Moscow"]
HISTORY_DAYS = 60
N_CUSTOMERS = 200
CASES_PER_RULE = 25
HOUR_WEIGHTS = [1, 1, 2, 3, 4, 5, 6, 6, 5, 5, 5, 4, 3, 2, 1, 1, 1]  # hours 7..23

DEMO_USERS = {
    "admin": ("admin@finguard.com", "Admin@123"),
    "analyst": ("priya@finguard.com", "Analyst@123"),
    "customer": ("customer@finguard.com", "Customer@123"),
}


def hash_pw(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def rand_time(rng, now, max_days_ago, min_days_ago):
    """A random daytime moment between max_days_ago and min_days_ago days before now."""
    day = (now - timedelta(days=rng.randint(min_days_ago, max_days_ago))).replace(
        hour=0, minute=0, second=0, microsecond=0)
    hour = rng.choices(range(7, 24), weights=HOUR_WEIGHTS)[0]
    return day + timedelta(hours=hour, minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))


def pick_base(rng):
    """Typical transaction size of an account (INR). 30% of accounts are 'high spenders'."""
    if rng.random() < 0.30:
        return rng.randint(4200, 6000)
    return max(300, min(4000, int(rng.lognormvariate(7.2, 0.6))))


def build_users_and_accounts(rng, fake):
    pw_hash = {role: hash_pw(pw) for role, (_, pw) in DEMO_USERS.items()}
    users, accounts = [], []

    def add_user(name, email, role):
        users.append((len(users) + 1, name, email, pw_hash[role], role))
        return len(users)

    add_user("System Admin", DEMO_USERS["admin"][0], "admin")
    add_user("Priya Sharma", DEMO_USERS["analyst"][0], "analyst")
    add_user("Ahmed Khan", "ahmed@finguard.com", "analyst")

    for i in range(N_CUSTOMERS):
        email = DEMO_USERS["customer"][0] if i == 0 else f"{fake.user_name()}{i}@example.com"
        uid = add_user(fake.name(), email, "customer")
        for _ in range(1 if rng.random() < 0.4 else 2):
            accounts.append({
                "id": len(accounts) + 1, "user_id": uid, "base": pick_base(rng),
                "city": rng.choice(CITIES), "device": f"D-{rng.randint(1000, 9999)}",
                "balance": round(rng.uniform(20000, 500000), 2)})
    return users, accounts


def row(acc, txn_type, amount, when, city="home", device="home", case=None, rule=None, expect=False):
    return {"account_id": acc["id"], "txn_type": txn_type, "amount": round(amount, 2),
            "city": acc["city"] if city == "home" else city,
            "device": acc["device"] if device == "home" else device,
            "time": when, "case": case, "rule": rule, "expect": expect}


def transfer(sender, receiver, amount, when, **tag):
    """A transfer is two rows: transfer_out for the sender, transfer_in for the receiver."""
    out = row(sender, "transfer_out", amount, when, **tag)
    inn = row(receiver, "transfer_in", amount, when, city=None, device=None,
              case=tag.get("case"), rule=tag.get("rule"), expect=False)
    return [out, inn]


def pick_receiver(rng, accounts, sender):
    """A different account whose typical amount is within 2x of the sender's.
    Then a transfer amount can lie in BOTH accounts' 0.5x..1.5x ranges, so incoming transfers
    never drag a receiver's average far from its own typical amount (keeps R2 clean)."""
    while True:
        r = rng.choice(accounts)
        if r["id"] != sender["id"] and 0.5 <= r["base"] / sender["base"] <= 2:
            return r


def transfer_amount(rng, a, b):
    return rng.uniform(max(a["base"], b["base"]) * 0.5, min(a["base"], b["base"]) * 1.5)


def normal_transactions(rng, accounts, now, target, blocked):
    """blocked: {account_id: [(start, end), ...]} - no normal transfer_out is created in these windows,
    so an injected R1 burst is not mixed with coincidental normal transfers."""
    rows = []
    while len(rows) < target:
        a = rng.choice(accounts)
        when = rand_time(rng, now, HISTORY_DAYS, 0)
        if when > now:                      # later today has not happened yet
            continue
        kind = rng.choices(["deposit", "withdrawal", "transfer"], [0.22, 0.33, 0.45])[0]
        if kind == "transfer":
            if any(lo <= when <= hi for lo, hi in blocked.get(a["id"], [])):
                continue
            r = pick_receiver(rng, accounts, a)
            rows += transfer(a, r, transfer_amount(rng, a, r), when)
        else:
            rows.append(row(a, kind, a["base"] * rng.uniform(0.5, 1.5), when))
    return rows


def injected_cases(rng, accounts, now):
    """Returns the fraud rows. Every case uses its own account so cases cannot interfere."""
    high = [a for a in accounts if a["base"] >= 4200]
    rng.shuffle(high)
    r4_accounts = high[:CASES_PER_RULE]
    used = {a["id"] for a in r4_accounts}
    rest = [a for a in accounts if a["id"] not in used]
    rng.shuffle(rest)
    need = CASES_PER_RULE * 3
    if len(r4_accounts) < CASES_PER_RULE or len(rest) < need:
        sys.exit("Not enough accounts for the injected cases - increase N_CUSTOMERS.")
    r1_acc, r2_acc, r3_acc = (rest[i * CASES_PER_RULE:(i + 1) * CASES_PER_RULE] for i in range(3))
    rows = []

    # R1 - rapid transfers: 7 transfers out within ~7 minutes (6th and 7th must be flagged)
    for k, s in enumerate(r1_acc, 1):
        case, t0 = f"R1-{k:02d}", rand_time(rng, now, 50, 15)
        for j in range(7):
            r = pick_receiver(rng, accounts, s)
            amt = transfer_amount(rng, s, r)
            when = t0 + timedelta(seconds=j * 60 + rng.randint(0, 20))
            rows += transfer(s, r, amt, when, case=case, rule="R1", expect=(j >= 5))

    # R2 - unusual amount: one withdrawal of 5-8x the account's typical amount
    for k, a in enumerate(r2_acc, 1):
        rows.append(row(a, "withdrawal", a["base"] * rng.uniform(5, 8), rand_time(rng, now, 25, 3),
                        case=f"R2-{k:02d}", rule="R2", expect=True))

    # R3 - new city and/or new device (normal amount, so no other rule fires)
    for k, a in enumerate(r3_acc, 1):
        variant = k % 3
        city = rng.choice(FOREIGN_CITIES) if variant in (0, 2) else "home"
        device = f"D-NEW-{rng.randint(10000, 99999)}" if variant in (1, 2) else "home"
        rows.append(row(a, "withdrawal", a["base"] * rng.uniform(0.8, 1.2), rand_time(rng, now, 30, 3),
                        city=city, device=device, case=f"R3-{k:02d}", rule="R3", expect=True))

    # R4 - deposit then drain: deposit >= 10,000, then >= 80% withdrawn within 5-25 minutes
    for k, a in enumerate(r4_accounts, 1):
        case, t0 = f"R4-{k:02d}", rand_time(rng, now, 40, 3)
        dep = rng.uniform(10000, 11500)
        rows.append(row(a, "deposit", dep, t0, case=case, rule="R4", expect=False))
        rows.append(row(a, "withdrawal", dep * rng.uniform(0.85, 1.0),
                        t0 + timedelta(minutes=rng.randint(5, 25), seconds=rng.randint(0, 59)),
                        case=case, rule="R4", expect=True))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--txns", type=int, default=100000, help="approximate number of normal transaction rows")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rng, fake = random.Random(args.seed), Faker("en_IN")
    Faker.seed(args.seed)
    now = datetime.now().replace(microsecond=0)

    print("Generating users and accounts ...")
    users, accounts = build_users_and_accounts(rng, fake)
    fraud = injected_cases(rng, accounts, now)
    blocked = {}
    for r in fraud:
        if r["rule"] == "R1" and r["txn_type"] == "transfer_out":
            blocked.setdefault(r["account_id"], []).append(
                (r["time"] - timedelta(minutes=15), r["time"] + timedelta(minutes=15)))
    print(f"Generating ~{args.txns:,} normal transactions ...")
    rows = normal_transactions(rng, accounts, now, args.txns, blocked)
    rows += fraud
    rows.sort(key=lambda r: r["time"])          # chronological: txn_id order = time order
    for i, r in enumerate(rows, 1):
        r["txn_id"] = i

    print("Writing to PostgreSQL ...")
    conn = get_conn()
    with conn, conn.cursor() as cur:
        cur.execute("TRUNCATE audit_log, fraud_alerts, transactions, accounts, users RESTART IDENTITY CASCADE")
        # Bulk load: switch the fraud trigger off (if it exists). Alerts are created afterwards by
        # python app/backfill.py, which is much faster than firing the trigger 100,000 times.
        cur.execute("ALTER TABLE transactions DISABLE TRIGGER USER")
        execute_values(cur, "INSERT INTO users (user_id, full_name, email, password_hash, role) VALUES %s", users)
        execute_values(cur, "INSERT INTO accounts (account_id, user_id, balance) VALUES %s",
                       [(a["id"], a["user_id"], a["balance"]) for a in accounts])
        execute_values(
            cur, "INSERT INTO transactions (txn_id, account_id, txn_type, amount, city, device_id, txn_time) VALUES %s",
            [(r["txn_id"], r["account_id"], r["txn_type"], r["amount"], r["city"], r["device"], r["time"])
             for r in rows], page_size=5000)
        cur.execute("ALTER TABLE transactions ENABLE TRIGGER USER")
        for table, col in (("users", "user_id"), ("accounts", "account_id"), ("transactions", "txn_id")):
            cur.execute(f"SELECT setval(pg_get_serial_sequence('{table}', '{col}'), (SELECT MAX({col}) FROM {table}))")
    conn.close()

    out = ROOT / "data" / "injected_cases.csv"
    out.parent.mkdir(exist_ok=True)
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "rule", "txn_id", "expect_alert"])
        for r in rows:
            if r["case"]:
                w.writerow([r["case"], r["rule"], r["txn_id"], int(r["expect"])])

    by_type = {}
    for r in rows:
        by_type[r["txn_type"]] = by_type.get(r["txn_type"], 0) + 1
    print(f"\nDone. users={len(users)} accounts={len(accounts)} transactions={len(rows):,}")
    print("  by type:", ", ".join(f"{k}={v:,}" for k, v in sorted(by_type.items())))
    print(f"  injected fraud cases: {CASES_PER_RULE} per rule x 4 rules -> {out.relative_to(ROOT)}")
    print("\nDemo logins:")
    for role, (email, pw) in DEMO_USERS.items():
        print(f"  {role:<9} {email:<24} {pw}")


if __name__ == "__main__":
    main()
