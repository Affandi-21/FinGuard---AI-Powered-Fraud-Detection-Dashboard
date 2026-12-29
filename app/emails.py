"""Simulated alert e-mails. For every new high-severity alert the worker writes the message an analyst would
receive to the MongoDB collection email_outbox. Nothing is ever sent."""
from datetime import datetime, timedelta

from pymongo import UpdateOne
from psycopg2.extras import RealDictCursor

RULE_TEXT = {"RAPID_TRANSFERS": "Rapid transfers", "UNUSUAL_AMOUNT": "Unusual amount",
             "NEW_CITY_OR_DEVICE": "New city or device", "DEPOSIT_THEN_DRAIN": "Deposit then drain"}


def build_email(alert, recipients, now):
    rule = RULE_TEXT.get(alert["rule_name"], alert["rule_name"])
    return {"_id": alert["alert_id"], "alert_id": alert["alert_id"], "sent_at": now, "simulated": True, "to": recipients,
            "subject": f"[FinGuard] High severity alert {alert['alert_id']}: {rule}",
            "body": (f"Rule: {rule}\nCustomer: {alert['customer']} (account {alert['account_id']})\n"
                     f"Transaction: {alert['txn_type']} of INR {alert['amount']:,.2f}\nCity: {alert['city'] or 'not given'}\n"
                     f"Device: {alert['device_id'] or 'not given'}\nTime: {alert['txn_time']:%Y-%m-%d %H:%M:%S}\n\n"
                     f"Please review alert {alert['alert_id']} in FinGuard.")}


def queue_emails(pg, db, max_age=timedelta(hours=1)):
    """One e-mail per new high-severity alert. Older alerts (for example after re-seeding) are skipped, so a rebuild
    does not flood the outbox. Safe to repeat: the alert id is the document id."""
    cur = pg.cursor(cursor_factory=RealDictCursor)
    cur.execute("""SELECT a.alert_id, r.rule_name, t.account_id, t.txn_type, t.amount, t.city, t.device_id, t.txn_time,
                          u.full_name AS customer
                   FROM fraud_alerts a JOIN fraud_rules r USING (rule_id) JOIN transactions t USING (txn_id)
                   JOIN accounts ac USING (account_id) JOIN users u ON u.user_id = ac.user_id
                   WHERE a.severity = 'high' AND a.created_at >= LOCALTIMESTAMP - %s""", (max_age,))
    alerts = cur.fetchall()
    if not alerts:
        return 0
    cur.execute("SELECT email FROM users WHERE role = 'analyst' ORDER BY user_id")
    recipients = [r["email"] for r in cur.fetchall()]
    now = datetime.now()
    return db.email_outbox.bulk_write(
        [UpdateOne({"_id": a["alert_id"]}, {"$setOnInsert": build_email(a, recipients, now)}, upsert=True) for a in alerts]).upserted_count
