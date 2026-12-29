from datetime import date
from typing import Literal, Optional

import psycopg2.errors
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import DBAPIError

from app.db import row, rows
from app.deps import get_current_user, get_db, require_roles
from app.schemas import TransferIn

router = APIRouter(tags=["Accounts and transactions"])


@router.get("/accounts")
def list_accounts(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                  user=Depends(get_current_user), db=Depends(get_db)):
    """Customers see their own accounts; analysts and admins see all."""
    where = "WHERE user_id = :user_id" if user["role"] == "customer" else ""
    params = {"user_id": user["user_id"]} if where else {}
    return rows(db, f"SELECT account_id, user_id, balance, currency, status FROM accounts {where} "
                    "ORDER BY account_id LIMIT :limit OFFSET :offset", **params, limit=limit, offset=offset)


@router.post("/transfer")
def transfer(body: TransferIn, user=Depends(require_roles("customer")), db=Depends(get_db)):
    """Customer moves money out of one of their OWN accounts. Runs fn_transfer: atomic, row-locked,
    and every new transaction is checked by the fraud trigger. (Customers are not told about alerts.)"""
    if row(db, "SELECT 1 AS own FROM accounts WHERE account_id = :account AND user_id = :user_id",
           account=body.from_account, user_id=user["user_id"]) is None:
        raise HTTPException(403, "You can only transfer from your own accounts")
    try:
        txn_id = row(db, "SELECT fn_transfer(:source, :target, :amount, :city, :device, :user_id) AS txn_id",
                     source=body.from_account, target=body.to_account, amount=body.amount, city=body.city,
                     device=body.device_id, user_id=user["user_id"])["txn_id"]
        balance = row(db, "SELECT balance FROM accounts WHERE account_id = :account", account=body.from_account)["balance"]
        db.commit()
    except DBAPIError as e:                               # the connection is rolled back when the request ends
        if isinstance(e.orig, psycopg2.errors.InsufficientPrivilege):    # refused by the DATABASE (not your account)
            raise HTTPException(403, e.orig.diag.message_primary)
        if isinstance(e.orig, psycopg2.errors.RaiseException):           # business rule: insufficient funds, frozen ...
            raise HTTPException(400, e.orig.diag.message_primary)
        raise HTTPException(400, "Transfer could not be completed")
    return {"txn_id": txn_id, "from_account": body.from_account, "to_account": body.to_account,
            "amount": body.amount, "new_balance": balance}


@router.get("/transactions")
def list_transactions(
    account_id: Optional[int] = None,
    txn_type: Optional[Literal["deposit", "withdrawal", "transfer_out", "transfer_in"]] = None,
    min_amount: Optional[float] = Query(None, ge=0),
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user), db=Depends(get_db),
):
    """Customers: only their own accounts' transactions. Staff: everything, plus an 'alerts' count."""
    where, params = [], {}
    if user["role"] == "customer":
        where.append("t.account_id IN (SELECT account_id FROM accounts WHERE user_id = :user_id)")
        params["user_id"] = user["user_id"]
    if account_id is not None:
        where.append("t.account_id = :account_id"); params["account_id"] = account_id
    if txn_type:
        where.append("t.txn_type = :txn_type"); params["txn_type"] = txn_type
    if min_amount is not None:
        where.append("t.amount >= :min_amount"); params["min_amount"] = min_amount
    if date_from:
        where.append("t.txn_time >= :date_from"); params["date_from"] = date_from
    if date_to:
        where.append("t.txn_time < CAST(:date_to AS date) + 1"); params["date_to"] = date_to
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    extra = "" if user["role"] == "customer" else \
        ", (SELECT COUNT(*) FROM fraud_alerts a WHERE a.txn_id = t.txn_id) AS alerts"
    total = row(db, "SELECT COUNT(*) AS n FROM transactions t" + clause, **params)["n"]
    items = rows(db, "SELECT t.txn_id, t.account_id, t.txn_type, t.amount, t.city, t.device_id, t.txn_time"
                     + extra + " FROM transactions t" + clause +
                     " ORDER BY t.txn_time DESC, t.txn_id DESC LIMIT :limit OFFSET :offset",
                 **params, limit=limit, offset=offset)
    return {"total": total, "limit": limit, "offset": offset, "items": items}
