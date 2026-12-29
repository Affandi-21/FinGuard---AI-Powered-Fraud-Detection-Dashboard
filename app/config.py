"""Settings read from the .env file (create it with:  python setup_env.py)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

PG_URL = os.getenv("PG_URL", "postgresql+psycopg2://finguard:finguard_pw@localhost:5432/finguard")
# The API does NOT connect as the table owner. It uses the low-privilege login role 'finguard_api' and
# switches to finguard_customer / finguard_analyst / finguard_admin per request (see sql/security.sql).
API_PG_URL = os.getenv("API_PG_URL", "postgresql+psycopg2://finguard_api:finguard_api_pw@localhost:5432/finguard")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "finguard")

JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "60"))


def check_jwt_secret():
    """Anyone who knows the secret can sign an admin token, so the API refuses to start with a weak one."""
    if len(JWT_SECRET) < 32 or JWT_SECRET.startswith("change-me"):
        raise RuntimeError("JWT_SECRET in .env is missing, too short or still the sample value. "
                           "Run  python setup_env.py  to create one, then start the API again.")
