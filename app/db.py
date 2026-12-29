"""PostgreSQL connections.
  engine      - SQLAlchemy engine used by the API (connections are pooled and tested before use)
  rows / row  - run a parameterised statement and return dictionaries
  get_conn()  - a plain psycopg2 connection as the table owner (scripts: seed, backfill, worker, tests)"""
from datetime import datetime

import psycopg2
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import API_PG_URL, PG_URL

# The API admits at most this many requests to the database at once; the others wait for their turn.
MAX_CONNECTIONS = 20

def _session_options():
    """Every connection uses this computer's time zone. A PostgreSQL in Docker runs on UTC, and then NOW() would
    not agree with the times written by Python."""
    minutes = int(datetime.now().astimezone().utcoffset().total_seconds() // 60)
    hhmm = "{:02d}:{:02d}".format(*divmod(abs(minutes), 60))
    ahead = minutes >= 0
    return f"-c timezone=<{'+' if ahead else '-'}{hhmm.replace(':', '')}>{'-' if ahead else '+'}{hhmm}"   # POSIX: sign reversed


OPTIONS = _session_options()

# pool_pre_ping: a connection that died (for example after a PostgreSQL restart) is replaced before use.
engine = create_engine(API_PG_URL, pool_size=5, max_overflow=MAX_CONNECTIONS - 5, pool_pre_ping=True, pool_timeout=30,
                       connect_args={"options": OPTIONS})


def rows(db, sql, **params):
    return [dict(r) for r in db.execute(text(sql), params).mappings()]


def row(db, sql, **params):
    r = db.execute(text(sql), params).mappings().first()
    return dict(r) if r is not None else None


def _connect(url):
    u = make_url(url)
    return psycopg2.connect(host=u.host, port=u.port or 5432, user=u.username, password=u.password, dbname=u.database,
                            options=OPTIONS)


def get_conn():
    """A new psycopg2 connection as the table owner."""
    return _connect(PG_URL)


def get_api_conn():
    """A single connection as the API login role (used by the security tests)."""
    return _connect(API_PG_URL)
