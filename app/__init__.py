"""Flask application factory.

`flask --app app run` calls create_app() with no arguments, so the process
reads DATABASE_URL. Tests pass an engine that already points at shop_test.
"""

from flask import Flask
from sqlalchemy.engine import Engine

from app.db import create_db_engine, create_session_factory, database_url
from app.provider import charge_card
from app.routes import register_routes


def create_app(
    database_url_override: str | None = None,
    charge=None,
    engine: Engine | None = None,
) -> Flask:
    """Build the app. Pass charge to replace the mock provider in a test."""
    if engine is None:
        engine = create_db_engine(database_url_override or database_url())
    # The real app charges through charge_card. A test can pass a function
    # that declines or raises instead.
    if charge is None:
        charge = charge_card

    app = Flask(__name__)
    register_routes(app, create_session_factory(engine), charge)
    return app


__all__ = ["create_app"]
