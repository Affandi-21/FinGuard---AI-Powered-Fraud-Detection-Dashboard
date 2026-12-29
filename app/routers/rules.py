from fastapi import APIRouter, Depends, HTTPException

from app.db import row, rows
from app.deps import get_db, require_roles
from app.schemas import RuleUpdateIn

router = APIRouter(prefix="/rules", tags=["Fraud rules"])

# Sensible range of each threshold: (lowest, highest, whole numbers only). The database enforces the same
# ranges with a CHECK constraint (sql/functions.sql).
RANGES = {"RAPID_TRANSFERS": (1, 100, True), "UNUSUAL_AMOUNT": (1.1, 100, False),
          "NEW_CITY_OR_DEVICE": (1, 365, True), "DEPOSIT_THEN_DRAIN": (1, 100, False)}


def with_range(rule):
    low, high, whole = RANGES[rule["rule_name"]]
    return {**rule, "min": low, "max": high, "whole": whole}


@router.get("")
def list_rules(user=Depends(require_roles("analyst", "admin")), db=Depends(get_db)):
    return [with_range(r) for r in
            rows(db, "SELECT rule_id, rule_name, threshold, is_active FROM fraud_rules ORDER BY rule_id")]


@router.put("/{rule_id}")
def update_rule(rule_id: int, body: RuleUpdateIn, user=Depends(require_roles("admin")), db=Depends(get_db)):
    """Admin changes a threshold or switches a rule on/off. New transactions use it immediately;
    the audit trigger records the change and who made it."""
    if body.threshold is None and body.is_active is None:
        raise HTTPException(422, "Send threshold and/or is_active")
    rule = row(db, "SELECT rule_name FROM fraud_rules WHERE rule_id = :id", id=rule_id)
    if rule is None:
        raise HTTPException(404, "Rule not found")
    if body.threshold is not None:
        low, high, whole = RANGES[rule["rule_name"]]
        if not low <= float(body.threshold) <= high or (whole and body.threshold % 1):
            raise HTTPException(422, f"The threshold of this rule must be a {'whole ' if whole else ''}number from {low} to {high}")
    updated = row(db, "UPDATE fraud_rules SET threshold = COALESCE(:threshold, threshold), "
                      "is_active = COALESCE(:active, is_active) WHERE rule_id = :id "
                      "RETURNING rule_id, rule_name, threshold, is_active",
                  threshold=body.threshold, active=body.is_active, id=rule_id)
    db.commit()
    return with_range(updated)
