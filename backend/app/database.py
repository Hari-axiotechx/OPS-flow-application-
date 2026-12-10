import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import NullPool

from .config import settings

# AWS Lambda: no connection pool (every Lambda copy would otherwise hold up to 30
# connections to PostgreSQL). One short-lived connection per request instead.
# Every Postgres session runs in Indian time, so timestamps are never read back as UTC.
# (Only for Postgres - the SQLite test database does not understand this option.)
def _build_connect_args():
    """Postgres session options. NOTE: connect_args["options"] REPLACES any
    options=... in the URL, so search_path must be included here too."""
    if not settings.DATABASE_URL.startswith("postgresql"):
        return {}
    schema = os.environ.get("DB_SCHEMA", "opsflow")
    return {"options": f"-c timezone=Asia/Kolkata -c search_path={schema}"}


_connect_args = _build_connect_args()
engine = create_engine(settings.DATABASE_URL, poolclass=NullPool, pool_pre_ping=True,
                       connect_args=_connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
