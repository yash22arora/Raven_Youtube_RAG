"""Shared fixtures.

Integration tests run against a REAL Postgres + pgvector (the `raven_test` database from
docker-compose), not SQLite or mocks: generated tsvector columns, HNSW indexes and vector
operators only exist in Postgres, and those are exactly the things worth testing.

Each test gets a session inside a transaction that is rolled back afterwards, so tests
never see each other's rows and the database stays empty between runs.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from raven.config import get_settings

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    url = get_settings().test_database_url
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.fail(f"Test database not reachable at {url}. Run `make up` first.\n{exc}")

    cfg = _alembic_config(url)
    # Down then up on every run: a fresh schema each time, and the downgrade path stays tested.
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(migrated_engine: Engine) -> Iterator[Session]:
    connection = migrated_engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES
