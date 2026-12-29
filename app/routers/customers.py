"""Customer management. Only an admin can register customers: there is no public sign-up, the API checks the
role, and the database grants the functions below to finguard_admin alone."""
from typing import Annotated, Optional

import psycopg2.errors
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.exc import DBAPIError

from app.db import row, rows
from app.deps import get_db, require_roles
from app.schemas import AccountStatusIn, CustomerIn, PasswordResetIn
from app.security import hash_password

router = APIRouter(tags=["Customers (admin)"])
admin = require_roles("admin")
Id = Annotated[int, Path(ge=1, le=2_147_483_647)]


def like(value):
    """Search text -> ILIKE pattern in which % and _ are ordinary characters."""
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.post("/customers", status_code=201)
def register_customer(body: CustomerIn, user=Depends(admin), db=Depends(get_db)):
    """Sign up a new customer: creates the login and the first account, records the opening deposit, writes the audit log."""
    try:
        new = row(db, "SELECT * FROM fn_register_customer(:name, :email, :hash, :balance)", name=body.full_name,
                  email=body.email, hash=hash_password(body.password), balance=body.opening_balance)
        db.commit()
    except DBAPIError as e:
        if isinstance(e.orig, psycopg2.errors.UniqueViolation):
            raise HTTPException(409, "A user with this e-mail already exists")
        raise
    return {"user_id": new["new_user_id"], "account_id": new["new_account_id"], "full_name": body.full_name,
            "email": body.email, "opening_balance": body.opening_balance}


@router.get("/customers")
def list_customers(search: Optional[str] = Query(None, max_length=100, pattern=r"^[^\x00]*$"),
                   limit: int = Query(25, ge=1, le=200), offset: int = Query(0, ge=0),
                   user=Depends(admin), db=Depends(get_db)):
    clause, params = "u.role = 'customer'", {}
    if search and search.strip():
        clause += " AND (u.full_name ILIKE :q OR u.email ILIKE :q)"
        params["q"] = like(search.strip())
    total = row(db, f"SELECT COUNT(*) AS n FROM users u WHERE {clause}", **params)["n"]
    items = rows(db, f"""
        SELECT u.user_id, u.full_name, u.email, u.created_at,
               COALESCE((SELECT json_agg(json_build_object('account_id', a.account_id, 'balance', a.balance::text,
                                                           'currency', a.currency, 'status', a.status) ORDER BY a.account_id)
                         FROM accounts a WHERE a.user_id = u.user_id), '[]'::json) AS accounts
        FROM users u WHERE {clause} ORDER BY u.user_id DESC LIMIT :limit OFFSET :offset""",
                 **params, limit=limit, offset=offset)
    return {"total": total, "items": items}


@router.post("/customers/{user_id}/password", status_code=204)
def reset_password(user_id: Id, body: PasswordResetIn, user=Depends(admin), db=Depends(get_db)):
    """The admin sets a new temporary password for a customer who is locked out."""
    if not row(db, "SELECT fn_reset_customer_password(:id, :hash) AS done", id=user_id, hash=hash_password(body.password))["done"]:
        raise HTTPException(404, "Customer not found")
    db.commit()


@router.patch("/accounts/{account_id}")
def set_account_status(account_id: Id, body: AccountStatusIn, user=Depends(admin), db=Depends(get_db)):
    """Freeze or reactivate an account. A frozen account can neither send nor receive money."""
    if not row(db, "SELECT fn_set_account_status(:id, :status) AS done", id=account_id, status=body.status)["done"]:
        raise HTTPException(404, "Account not found, or it is closed")
    db.commit()
    return {"account_id": account_id, "status": body.status}
