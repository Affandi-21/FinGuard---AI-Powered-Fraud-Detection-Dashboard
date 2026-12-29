from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from app.db import row, rows
from app.deps import get_db, require_roles
from app.schemas import AlertStatusIn

router = APIRouter(prefix="/alerts", tags=["Alerts (analyst / admin)"])
staff = require_roles("analyst", "admin")

ALERT_SELECT = """
SELECT a.alert_id, a.severity, a.status, a.created_at, a.anomaly_score,
       COALESCE(r.rule_name, 'ML_MODEL') AS rule_name,
       t.txn_id, t.account_id, t.txn_type, t.amount, t.city, t.device_id, t.txn_time,
       u.user_id AS customer_id, u.full_name AS customer
FROM fraud_alerts a
LEFT JOIN fraud_rules r ON r.rule_id = a.rule_id
JOIN transactions t ON t.txn_id = a.txn_id
JOIN accounts ac    ON ac.account_id = t.account_id
JOIN users u        ON u.user_id = ac.user_id
"""

# A reviewed alert is final; only open/reviewing alerts can move forward.
ALLOWED = {"open": {"reviewing", "confirmed", "dismissed"}, "reviewing": {"confirmed", "dismissed"}}


@router.get("")
def list_alerts(
    status: Optional[Literal["open", "reviewing", "confirmed", "dismissed"]] = None,
    severity: Optional[Literal["low", "medium", "high"]] = None,
    rule: Optional[str] = Query(None, description="e.g. RAPID_TRANSFERS"),
    account_id: Optional[int] = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(staff), db=Depends(get_db),
):
    where, params = [], {}
    if status:
        where.append("a.status = :status"); params["status"] = status
    if severity:
        where.append("a.severity = :severity"); params["severity"] = severity
    if rule:
        where.append("COALESCE(r.rule_name, 'ML_MODEL') = :rule"); params["rule"] = rule
    if account_id is not None:
        where.append("t.account_id = :account_id"); params["account_id"] = account_id
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = row(db, "SELECT COUNT(*) AS n FROM (" + ALERT_SELECT + clause + ") x", **params)["n"]
    items = rows(db, ALERT_SELECT + clause + " ORDER BY a.created_at DESC, a.alert_id DESC LIMIT :limit OFFSET :offset",
                 **params, limit=limit, offset=offset)
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/{alert_id}")
def alert_detail(alert_id: int, user=Depends(staff), db=Depends(get_db)):
    """The alert plus the account's 10 most recent transactions up to the flagged one (for investigation)."""
    alert = row(db, ALERT_SELECT + " WHERE a.alert_id = :id", id=alert_id)
    if alert is None:
        raise HTTPException(404, "Alert not found")
    alert["recent_transactions"] = rows(
        db, "SELECT txn_id, txn_type, amount, city, device_id, txn_time FROM transactions "
            "WHERE account_id = :account AND (txn_time, txn_id) <= (:time, :txn) "
            "ORDER BY txn_time DESC, txn_id DESC LIMIT 10",
        account=alert["account_id"], time=alert["txn_time"], txn=alert["txn_id"])
    return alert


@router.patch("/{alert_id}")
def update_alert(alert_id: int, body: AlertStatusIn, user=Depends(staff), db=Depends(get_db)):
    """Review workflow: open -> reviewing -> confirmed / dismissed. The audit trigger records who did it."""
    current = row(db, "SELECT status FROM fraud_alerts WHERE alert_id = :id FOR UPDATE", id=alert_id)
    if current is None:
        raise HTTPException(404, "Alert not found")
    if body.status not in ALLOWED.get(current["status"], set()):
        raise HTTPException(409, f"Cannot change an alert from '{current['status']}' to '{body.status}'")
    db.execute(text("UPDATE fraud_alerts SET status = :status WHERE alert_id = :id"), {"status": body.status, "id": alert_id})
    db.commit()
    return {"alert_id": alert_id, "status": body.status, "reviewed_by": user["user_id"]}
