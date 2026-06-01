"""SQLite database setup with SQLAlchemy.

Uses Alembic for schema migrations. In development mode, init_db()
automatically runs pending migrations so the developer never hits
"no such column" errors after a model change.
"""

import logging
import os
from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)

# Ensure data directory exists
os.makedirs(os.path.dirname(os.path.abspath(settings.DB_PATH)), exist_ok=True)

engine = create_engine(
    f"sqlite:///{settings.DB_PATH}",
    connect_args={"check_same_thread": False},  # Required for SQLite
    pool_pre_ping=True,
)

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

        # Check if alembic_version table exists
        with engine.connect() as conn:
            result = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ))
            has_version_table = result.fetchone() is not None

        if has_version_table:
            # Existing DB: run pending migrations
            logger.info("Running pending database migrations...")
            command.upgrade(alembic_cfg, "head")
            logger.info("Database migrations applied")
        else:
            # Fresh DB: use create_all then stamp with current version
            logger.info("Creating database tables...")
            Base.metadata.create_all(bind=engine)
            command.stamp(alembic_cfg, "head")
            logger.info("Database tables created and stamped")

    except Exception as exc:
        logger.warning("Alembic migration failed (%s), falling back to create_all", exc)
        Base.metadata.create_all(bind=engine)
