"""Settings for all tests: a random JWT secret if .env has none, so the API can start."""
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config  # noqa: E402

if len(config.JWT_SECRET) < 32 or config.JWT_SECRET.startswith("change-me"):
    os.environ["JWT_SECRET"] = config.JWT_SECRET = secrets.token_urlsafe(48)
