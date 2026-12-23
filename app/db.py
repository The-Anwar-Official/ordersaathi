import os

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import NullPool

Base = declarative_base()


def normalize_database_url(url):
    """Accept provider URLs as-is (Neon/Supabase give postgresql://...)."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def default_database_url():
    # On Vercel the filesystem is read-only except /tmp, and /tmp is
    # EPHEMERAL: this SQLite fallback is only so the app boots for a
    # first look. Data in it resets on cold starts/redeploys.
    # Production MUST set DATABASE_URL to a free Postgres (Neon/Supabase).
    if os.environ.get("VERCEL"):
        return "sqlite:////tmp/ordersaathi.db"
    return "sqlite:///./ordersaathi.db"


DATABASE_URL = normalize_database_url(
    os.environ.get("DATABASE_URL", "").strip() or default_database_url())
if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(
        DATABASE_URL, connect_args={"check_same_thread": False},
        pool_pre_ping=True)
else:
    # Serverless-friendly: no long-lived pool held by frozen functions.
    engine = create_engine(
        DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def init_db():
    # Import models so their tables are registered on Base.metadata.
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
