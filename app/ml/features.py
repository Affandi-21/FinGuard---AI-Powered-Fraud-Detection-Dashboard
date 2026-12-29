"""The features the ML models see. Training, the held-out test and live scoring all use this one query, so a
model can never be trained on something different from what it scores later."""
FEATURES = ["amount", "hour_of_day", "txns_last_hour", "amount_to_avg_ratio", "new_city",      # named in the proposal
            "new_device", "transfers_last_10min", "share_of_recent_deposit"]

# Only EARLIER transactions of the account count, exactly like the fraud rules. With fewer than 5 of them there is
# no history to compare with, so the ratio is 1 and nothing is "new".
QUERY = """
SELECT t.txn_id, t.account_id, t.amount::float8 AS amount,
       EXTRACT(HOUR FROM t.txn_time)::int AS hour_of_day,
       h.last_hour + 1 AS txns_last_hour,
       CASE WHEN h.earlier >= 5 THEN (t.amount / h.avg_amount)::float8 ELSE 1 END AS amount_to_avg_ratio,
       (h.earlier_own >= 5 AND t.txn_type <> 'transfer_in' AND t.city IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM transactions x WHERE x.account_id = t.account_id AND x.txn_time < t.txn_time
               AND x.txn_time >= t.txn_time - INTERVAL '30 days' AND x.city = t.city))::int AS new_city,
       (h.earlier_own >= 5 AND t.txn_type <> 'transfer_in' AND t.device_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM transactions x WHERE x.account_id = t.account_id AND x.txn_time < t.txn_time
               AND x.txn_time >= t.txn_time - INTERVAL '30 days' AND x.device_id = t.device_id))::int AS new_device,
       h.transfers_10min + (t.txn_type = 'transfer_out')::int AS transfers_last_10min,
       CASE WHEN t.txn_type IN ('withdrawal', 'transfer_out') AND h.recent_deposit > 0
            THEN LEAST((t.amount / h.recent_deposit)::float8, 5) ELSE 0 END AS share_of_recent_deposit
FROM transactions t
CROSS JOIN LATERAL (
    SELECT COUNT(*) AS earlier, AVG(x.amount) AS avg_amount,
           COUNT(*) FILTER (WHERE x.txn_type <> 'transfer_in') AS earlier_own,
           COUNT(*) FILTER (WHERE x.txn_time >= t.txn_time - INTERVAL '1 hour') AS last_hour,
           COUNT(*) FILTER (WHERE x.txn_type = 'transfer_out' AND x.txn_time >= t.txn_time - INTERVAL '10 minutes') AS transfers_10min,
           MAX(x.amount) FILTER (WHERE x.txn_type = 'deposit' AND x.txn_time >= t.txn_time - INTERVAL '30 minutes') AS recent_deposit
    FROM transactions x
    WHERE x.account_id = t.account_id AND x.txn_time <= t.txn_time
      AND (x.txn_time, x.txn_id) < (t.txn_time, t.txn_id)) h
"""


def load_features(pg, txn_ids=None):
    """Features of the given transactions (or of all of them) as a list of dicts, oldest first."""
    cur = pg.cursor()
    if txn_ids is None:
        cur.execute(QUERY + " ORDER BY t.txn_id")
    else:
        cur.execute(QUERY + " WHERE t.txn_id = ANY(%s) ORDER BY t.txn_id", (list(txn_ids),))
    names = [c.name for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def as_matrix(rows, columns=FEATURES):
    return [[float(r[c]) for c in columns] for r in rows]
