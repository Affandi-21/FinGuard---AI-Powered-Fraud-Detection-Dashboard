from fastapi import APIRouter, Depends, Query

from app.db import row, rows
from app.deps import get_db, require_roles

router = APIRouter(tags=["Dashboard"])


@router.get("/stats")
def stats(days: int = Query(30, ge=1, le=365), user=Depends(require_roles("analyst", "admin")),
          db=Depends(get_db)):
    """Everything the dashboard needs in one call: KPI cards and chart data.
    Open alerts and the timeline come from the views open_alerts_summary and daily_alert_counts."""
    cards = row(db, """
        SELECT (SELECT COUNT(*) FROM transactions)                                       AS total_transactions,
               (SELECT COUNT(*) FROM transactions WHERE txn_time >= CURRENT_DATE AND txn_time < CURRENT_DATE + 1) AS transactions_today,
               (SELECT COUNT(*) FROM open_alerts_summary)                                AS open_alerts,
               (SELECT COUNT(*) FROM open_alerts_summary WHERE severity = 'high')        AS high_open_alerts,
               fn_resolved_today()                                                       AS resolved_today,
               (SELECT COUNT(*) FROM fraud_alerts WHERE status IN ('confirmed','dismissed')) AS resolved_alerts,
               (SELECT COUNT(*) FROM fraud_alerts WHERE status = 'confirmed')            AS confirmed_fraud""")
    by_rule = rows(db, "SELECT COALESCE(r.rule_name,'ML_MODEL') AS rule, COUNT(*) AS alerts FROM fraud_alerts a "
                       "LEFT JOIN fraud_rules r ON r.rule_id = a.rule_id GROUP BY 1 ORDER BY 2 DESC")
    by_severity = rows(db, "SELECT severity, COUNT(*) AS alerts FROM fraud_alerts GROUP BY 1 ORDER BY 2 DESC")
    by_status = rows(db, "SELECT status, COUNT(*) AS alerts FROM fraud_alerts GROUP BY 1 ORDER BY 2 DESC")
    # generate_series adds the days without alerts, so the line chart does not skip them
    per_day = rows(db, "SELECT d::date AS day, COALESCE(c.alerts, 0) AS alerts "
                       "FROM generate_series(CURRENT_DATE - (:days - 1), CURRENT_DATE, INTERVAL '1 day') d "
                       "LEFT JOIN daily_alert_counts c ON c.day = d::date ORDER BY 1", days=days)
    return {"cards": cards, "alerts_by_rule": by_rule, "alerts_by_severity": by_severity,
            "alerts_by_status": by_status, "alerts_per_day": per_day, "days": days}
