from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from app.config import ACCESS_TOKEN_MINUTES
from app.db import row
from app.deps import get_current_user, get_current_user_with_hash, get_db
from app.schemas import LoginIn, PasswordChangeIn
from app.security import DUMMY_HASH, create_token, hash_password, verify_password

router = APIRouter(tags=["Authentication"])


@router.post("/login")
def login(body: LoginIn, db=Depends(get_db)):
    """Check e-mail + password and return a JWT. Every login and failed login is written to audit_log."""
    user = row(db, "SELECT user_id, full_name, password_hash, role FROM users WHERE lower(email) = :email", email=body.email)
    ok = verify_password(body.password, user["password_hash"] if user else DUMMY_HASH)
    if not user or not ok:
        db.execute(text("INSERT INTO audit_log (user_id, action) VALUES (NULL, :action)"),
                   {"action": f"failed login for {body.email[:80]}"})
        db.commit()
        raise HTTPException(401, "Invalid email or password")
    db.execute(text("INSERT INTO audit_log (user_id, action) VALUES (:id, 'login')"), {"id": user["user_id"]})
    db.commit()
    return {"access_token": create_token(user["user_id"], user["role"]), "token_type": "bearer",
            "expires_in_minutes": ACCESS_TOKEN_MINUTES, "user_id": user["user_id"],
            "full_name": user["full_name"], "role": user["role"]}


@router.get("/me")
def me(user=Depends(get_current_user)):
    return user


@router.post("/me/password", status_code=204)
def change_password(body: PasswordChangeIn, user=Depends(get_current_user_with_hash), db=Depends(get_db)):
    """Any user changes their own password after confirming the current one."""
    if not verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(400, "The current password is not correct")
    if body.new_password == body.current_password:
        raise HTTPException(400, "The new password must be different from the current one")
    db.execute(text("SELECT fn_change_own_password(:hash)"), {"hash": hash_password(body.new_password)})
    db.commit()
