"""Database connection for the running app.

The app reads DATABASE_URL. Tests use a separate shop_test database so a
pytest run does not delete the data you are looking at in the browser or psql.
"""

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def database_url() -> str:
    """Return the Postgres URL the Flask app should open."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


def create_db_engine(url: str) -> Engine:
    """Open a connection pool. pool_pre_ping drops connections Postgres already closed."""
    return create_engine(url, pool_pre_ping=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Build sessions that keep loaded rows after commit.

    The payment flow commits a pending row, calls the provider, then updates
    that same row. expire_on_commit=False means the row is still in memory
    for the second step.
    """
    return sessionmaker(bind=engine, expire_on_commit=False)
