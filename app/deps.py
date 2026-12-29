"""FastAPI dependencies: database connection, current user, role checks."""
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from app.db import engine, row
from app.security import decode_token

bearer = HTTPBearer(auto_error=False)

# The application role of a user -> the PostgreSQL role whose rights apply to that request.
DB_ROLE = {"customer": "finguard_customer", "analyst": "finguard_analyst", "admin": "finguard_admin"}


async def db_slot(request: Request):
    """Lets at most MAX_CONNECTIONS requests use the database at once. Waiting here costs no thread, so a
    burst of requests queues up instead of failing."""
    async with request.app.state.db_slots:
        yield


def get_db(_=Depends(db_slot)):
    """One pooled connection per request. Endpoints call db.commit() themselves;
    anything not committed is rolled back, so an error never leaves half-saved data."""
    with engine.connect() as conn:
        yield conn


def _identify(creds, db):
    if creds is None:
        raise HTTPException(401, "Not authenticated: send  Authorization: Bearer <token>")
    user_id = decode_token(creds.credentials)
    if user_id is None:
        raise HTTPException(401, "Invalid or expired token")
    # the role is read from the database, never trusted from the token
    user = row(db, "SELECT user_id, full_name, email, role, password_hash FROM users WHERE user_id = :id", id=user_id)
    if user is None:
        raise HTTPException(401, "User no longer exists")
    # From here on, EVERY statement of this request runs with the database rights of the user's role
    # (GRANTs + row-level security). SET LOCAL ends automatically when the transaction ends, so a pooled
    # connection can never keep a role by accident. The role name comes from the fixed dictionary above.
    db.execute(text("SET LOCAL ROLE " + DB_ROLE[user["role"]]))
    db.execute(text("SELECT set_config('app.user_id', :id, true)"), {"id": str(user_id)})
    return user


def get_current_user_with_hash(creds: HTTPAuthorizationCredentials = Depends(bearer), db=Depends(get_db)):
    """Only for the change-password endpoint, which has to check the current password."""
    return _identify(creds, db)


def get_current_user(creds: HTTPAuthorizationCredentials = Depends(bearer), db=Depends(get_db)):
    user = _identify(creds, db)
    del user["password_hash"]
    return user


def require_roles(*roles):
    def checker(user=Depends(get_current_user)):
        if user["role"] not in roles:
            raise HTTPException(403, f"This action requires one of the roles: {', '.join(roles)}")
        return user
    return checker
