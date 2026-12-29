"""
Creates the .env settings file with random secrets. Run once:

    python setup_env.py             PostgreSQL and MongoDB installed on this computer
    python setup_env.py --docker    PostgreSQL and MongoDB from docker-compose.yml

An existing .env is never overwritten (delete or rename it first to start again).
"""
import secrets
import sys
from pathlib import Path

ENV = Path(__file__).parent / ".env"


def main():
    if ENV.exists():
        sys.exit(".env already exists - nothing changed.")
    docker = "--docker" in sys.argv[1:]
    owner, api = secrets.token_hex(16), secrets.token_hex(16)
    lines = [
        "# Created by setup_env.py. Keep this file private: it is listed in .gitignore.",
        f"PG_URL=postgresql+psycopg2://finguard:{owner}@localhost:5432/finguard",
        "# The API connects with this low-privilege role (created by setup_db.py)",
        f"API_PG_URL=postgresql+psycopg2://finguard_api:{api}@localhost:5432/finguard",
        f"JWT_SECRET={secrets.token_urlsafe(48)}",
        "MONGO_DB=finguard",
    ]
    if docker:
        superuser, mongo = secrets.token_hex(16), secrets.token_hex(16)
        lines += ["# Used by docker-compose.yml", f"PG_SUPERUSER_PASSWORD={superuser}", "MONGO_ROOT_USER=finguard",
                  f"MONGO_ROOT_PASSWORD={mongo}", f"MONGO_URL=mongodb://finguard:{mongo}@localhost:27017/?authSource=admin"]
    else:
        lines += ["# Local MongoDB, or the address of your own Atlas cluster (docs/MONGODB_SETUP.md)",
                  "MONGO_URL=mongodb://localhost:27017"]
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ENV.chmod(0o600)
    print("Created .env. Next:", "docker compose up -d, then python setup_db.py" if docker else "python setup_db.py")


if __name__ == "__main__":
    main()
