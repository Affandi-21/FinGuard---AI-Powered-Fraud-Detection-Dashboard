from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.db import row, rows
from app.deps import get_db, require_roles
from app.routers.customers import like

router = APIRouter(tags=["Audit"])


@router.get("/audit")
def audit_log(user_id: Optional[int] = None, contains: Optional[str] = Query(None, max_length=50, pattern=r"^[^\x00]*$"),
              limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
              user=Depends(require_roles("admin")), db=Depends(get_db)):
    where, params = [], {}
    if user_id is not None:
        where.append("l.user_id = :user_id"); params["user_id"] = user_id
    if contains:
        where.append("l.action ILIKE :contains"); params["contains"] = like(contains)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = row(db, "SELECT COUNT(*) AS n FROM audit_log l" + clause, **params)["n"]
    items = rows(db, "SELECT l.log_id, l.user_id, u.full_name, l.action, l.log_time FROM audit_log l "
                     "LEFT JOIN users u ON u.user_id = l.user_id" + clause +
                     " ORDER BY l.log_id DESC LIMIT :limit OFFSET :offset", **params, limit=limit, offset=offset)
    return {"total": total, "items": items}
