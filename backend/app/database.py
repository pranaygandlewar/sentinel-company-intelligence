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
            if "error_code" not in inv_columns:
                conn.execute(text("ALTER TABLE investigations ADD COLUMN error_code VARCHAR(64)"))
            if "additional_urls_json" not in inv_columns:
                conn.execute(
                    text("ALTER TABLE investigations ADD COLUMN additional_urls_json TEXT NOT NULL DEFAULT '[]'")
                )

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

            rs_columns = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(research_sources)")).fetchall()
            }
            if "is_truncated" not in rs_columns:
                conn.execute(
                    text("ALTER TABLE research_sources ADD COLUMN is_truncated BOOLEAN NOT NULL DEFAULT 0")
                )
            if "bytes_retrieved" not in rs_columns:
                conn.execute(
                    text("ALTER TABLE research_sources ADD COLUMN bytes_retrieved INTEGER")
                )

            evt_columns = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(investigation_events)")).fetchall()
            }
            if "details_json" not in evt_columns:
                conn.execute(
                    text("ALTER TABLE investigation_events ADD COLUMN details_json TEXT NOT NULL DEFAULT '{}'")
                )


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
