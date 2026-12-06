"""SQLAlchemy database engine, session factory, and base class."""

from collections.abc import Generator
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


settings = get_settings()

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    future=True,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    class_=Session,
)


def init_db() -> None:
    """Create database tables if they do not exist and apply additive column checks."""
    import app.models  # noqa: F401 - ensure models are registered before create_all

    Base.metadata.create_all(bind=engine)

    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            inv_columns = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(investigations)")).fetchall()
            }
            if "error_message" not in inv_columns:
                conn.execute(text("ALTER TABLE investigations ADD COLUMN error_message TEXT"))

            ev_columns = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(evidence_records)")).fetchall()
            }
            if "category" not in ev_columns:
                conn.execute(
                    text("ALTER TABLE evidence_records ADD COLUMN category VARCHAR(64) NOT NULL DEFAULT 'general'")
                )
            if "supporting_evidence_json" not in ev_columns:
                conn.execute(
                    text("ALTER TABLE evidence_records ADD COLUMN supporting_evidence_json TEXT NOT NULL DEFAULT '[]'")
                )
            if "contradicting_evidence_json" not in ev_columns:
                conn.execute(
                    text("ALTER TABLE evidence_records ADD COLUMN contradicting_evidence_json TEXT NOT NULL DEFAULT '[]'")
                )
            if "verified_at" not in ev_columns:
                conn.execute(
                    text("ALTER TABLE evidence_records ADD COLUMN verified_at DATETIME")
                )


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
