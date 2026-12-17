"""Postgres fixtures for the payment tests.

The suite talks to shop_test, not the database used by flask run. At the
start it drops and recreates the schema from the SQL files, so the tests
exercise the real migration. Each test then wipes the rows it created.
"""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from app import create_app
from app.db import create_db_engine, create_session_factory

DEFAULT_URL = "postgresql+psycopg://shop:shop@localhost:5432/shop_test"
SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"


def _psycopg_conninfo(url: str) -> str:
    parsed = make_url(url)
    return (
        f"host={parsed.host or 'localhost'} "
        f"port={parsed.port or 5432} "
        f"user={parsed.username} "
        f"password={parsed.password} "
        f"dbname={parsed.database}"
    )


def _ensure_database(url: str) -> None:
    parsed = make_url(url)
    admin = parsed.set(database="shop")
    admin_conninfo = _psycopg_conninfo(admin.render_as_string(hide_password=False))
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (parsed.database,),
        ).fetchone()
        if exists is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(parsed.database)))


def _apply_schema(url: str) -> None:
    with psycopg.connect(_psycopg_conninfo(url)) as conn:
        cursor = psycopg.ClientCursor(conn)
        cursor.execute(
            "DROP TABLE IF EXISTS payments, cart_items, user_payment_methods, "
            "carts, products, users CASCADE"
        )
        cursor.execute((SCHEMA_DIR / "001_base.sql").read_text())
        cursor.execute((SCHEMA_DIR / "002_payments.sql").read_text())
        conn.commit()


def test_database_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", DEFAULT_URL)


@pytest.fixture(scope="session")
def engine() -> Engine:
    url = test_database_url()
    _ensure_database(url)
    _apply_schema(url)
    db_engine = create_db_engine(url)
    yield db_engine
    db_engine.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Session:
    session = create_session_factory(engine)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE TABLE payments, cart_items, user_payment_methods, "
                    "carts, products, users"
                )
            )


@pytest.fixture
def client(engine: Engine):
    app = create_app(engine=engine)
    return app.test_client()
