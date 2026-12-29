"""Detection logs stored in MongoDB (detection logs, model scores, simulated e-mails). Analysts and admins only."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pymongo import DESCENDING
from pymongo.errors import PyMongoError

from app import mongo
from app.deps import require_roles

MongoId = Annotated[int, Path(ge=0, le=2**63 - 1)]          # the largest number MongoDB can store

router = APIRouter(prefix="/logs", tags=["Detection logs (MongoDB)"])
staff = require_roles("analyst", "admin")


def unavailable(e):
    return HTTPException(503, "MongoDB is not available. The rest of FinGuard keeps working; start MongoDB "
                              "and it catches up by itself.")


@router.get("/alerts/{alert_id}")
def alert_log(alert_id: MongoId, user=Depends(staff)):
    """The detection log of one alert: features, every rule that fired for the transaction, status history."""
    try:
        doc = mongo.get_alert_log(alert_id)
    except PyMongoError as e:
        raise unavailable(e)
    if doc is None:
        raise HTTPException(404, "This alert has not been logged to MongoDB yet (the worker may not be running)")
    return doc


@router.get("/summary")
def summary(user=Depends(staff)):
    """MongoDB aggregation: what the alerts of each rule look like (amounts, ratios, new city/device ...)."""
    try:
        return {"by_rule": mongo.summary_by_rule(), "documents": mongo.get_db().alert_logs.count_documents({})}
    except PyMongoError as e:
        raise unavailable(e)


@router.get("/scores/{txn_id}")
def model_scores(txn_id: MongoId, user=Depends(staff)):
    """What each ML model thought of one transaction."""
    try:
        doc = mongo.get_db().model_scores.find_one({"_id": txn_id})
    except PyMongoError as e:
        raise unavailable(e)
    if doc is None:
        raise HTTPException(404, "This transaction has not been scored")
    return doc


@router.get("/emails")
def simulated_emails(limit: int = Query(25, ge=1, le=200), offset: int = Query(0, ge=0), user=Depends(staff)):
    """The outbox of simulated alert e-mails, newest first. Nothing is really sent."""
    try:
        outbox = mongo.get_db().email_outbox
        items = list(outbox.find().sort([("sent_at", DESCENDING), ("_id", DESCENDING)]).skip(offset).limit(limit))
        return {"total": outbox.count_documents({}), "items": items}
    except PyMongoError as e:
        raise unavailable(e)
