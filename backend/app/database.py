"""SQLite database setup with SQLAlchemy.

Uses Alembic for schema migrations. In development mode, init_db()
automatically runs pending migrations so the developer never hits
"no such column" errors after a model change.
"""

import logging
import os
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)

# Ensure data directory exists
os.makedirs(os.path.dirname(os.path.abspath(settings.DB_PATH)), exist_ok=True)

engine = create_engine(
    f"sqlite:///{settings.DB_PATH}",
    connect_args={
        "check_same_thread": False,  # Required for SQLite
        # Busy timeout (seconds): instead of failing instantly with
        # "database is locked", wait up to 30s for the writer to finish.
        # SQLite serves one writer at a time; the queue runner, SSE status
        # polling and API requests all share this single file.
        "timeout": 30,
    },
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record) -> None:
    """Harden SQLite on every new DBAPI connection.

    - journal_mode=WAL: readers no longer block the writer (and vice versa),
      which matters because SSE log streaming and status polling read while
      sync executions write.
    - synchronous=NORMAL: safe durability with WAL, much cheaper than FULL.

    WAL does not apply to in-memory databases (e.g. the StaticPool test
    engine pattern); for those only synchronous is set, which is harmless.
    """
    cursor = dbapi_connection.cursor()
    try:
        try:
            row = cursor.execute("PRAGMA journal_mode").fetchone()
            current_mode = str(row[0]).lower() if row else ""
            if current_mode != "memory":
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Could not apply SQLite pragmas: %s", exc)
    finally:
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session scoped to the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Initialize database: run Alembic migrations, or create_all as fallback.

    This ensures the schema is always up-to-date. After modifying models:
      1. cd backend && alembic revision --autogenerate -m "add new columns"
      2. Restart the server — init_db() applies the migration automatically.
    """
    try:
        from alembic.config import Config
        from alembic import command

        alembic_cfg = Config()
        alembic_cfg.set_main_option("script_location", "alembic")
        alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{settings.DB_PATH}")

        with engine.connect() as conn:
            tables = [r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ))]
            has_version_table = False
            if "alembic_version" in tables:
                # A version table that exists but has no rows means the DB was
                # never actually stamped - treat it as unmanaged so we stamp
                # the baseline and migrate, instead of running upgrade from
                # a zero revision (which would clash with existing columns).
                row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
                has_version_table = row is not None
            has_tables = "sync_tasks" in tables

        if has_version_table:
            # Existing managed DB: run pending migrations
            logger.info("Running pending database migrations...")
            command.upgrade(alembic_cfg, "head")
            logger.info("Database migrations applied")
        elif has_tables:
            # Legacy DB: tables exist but were never Alembic-managed
            # (e.g. created by an old version's create_all). create_all()
            # would NOT add new columns to existing tables, so stamp the
            # initial migration as the baseline and upgrade from there.
            logger.warning(
                "Existing database without migration history detected; "
                "stamping baseline and applying pending migrations"
            )
            command.stamp(alembic_cfg, "dfe80b83e432")  # initial_schema
            command.upgrade(alembic_cfg, "head")
        else:
            # Fresh DB: use create_all then stamp with current version
            logger.info("Creating database tables...")
            Base.metadata.create_all(bind=engine)
            command.stamp(alembic_cfg, "head")
            logger.info("Database tables created and stamped")

    except Exception as exc:
        logger.warning("Alembic migration failed (%s), falling back to create_all", exc)
        Base.metadata.create_all(bind=engine)
