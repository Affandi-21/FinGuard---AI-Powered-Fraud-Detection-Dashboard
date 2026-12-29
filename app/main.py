"""
FinGuard API and web app.  Start everything with  python run.py  (or only the API with
python -m uvicorn app.main:app).  App: http://127.0.0.1:8000   API docs: http://127.0.0.1:8000/docs
"""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import mongo
from app.config import ROOT, check_jwt_secret
from app.db import MAX_CONNECTIONS, engine
from app.routers import alerts, audit, auth, customers, logs, models, rules, stats, transactions

DIST = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_jwt_secret()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as e:
        raise RuntimeError("The API cannot connect as 'finguard_api'. Is PostgreSQL running, and have you run "
                           f"python setup_db.py ?  Check API_PG_URL in .env.\n{e.orig}") from None
    app.state.db_slots = asyncio.Semaphore(MAX_CONNECTIONS)
    yield
    engine.dispose()


app = FastAPI(title="FinGuard API", version="1.0",
              description="Fraud detection backend. 1) POST /login  2) copy access_token  "
                          "3) click Authorize and paste it.", lifespan=lifespan)

for module in (auth, transactions, alerts, stats, rules, customers, models, audit, logs):
    app.include_router(module.router)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/health", tags=["Health"])
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected",
            "mongodb": "connected" if mongo.is_available() else "unavailable"}


# The built React app. Its pages use #/... addresses, so they never clash with the API paths above.
app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="assets")


@app.get("/", include_in_schema=False)
def web_app():
    if not (DIST / "index.html").exists():
        return PlainTextResponse("The web app is not built yet:  cd frontend && npm install && npm run build", 503)
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
