"""
Database setup for the OmniTrackr API.

Supports both SQLite (local development) and PostgreSQL (production).
Database URL is configured via DATABASE_URL environment variable.
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    if ENVIRONMENT == "production":
        raise ValueError("DATABASE_URL must be set in production environment")
    DATABASE_URL = "sqlite:///./movies.db"
    import warnings
    warnings.warn("Using SQLite database - not for production!")

# Fix for Render/Heroku PostgreSQL URL format (postgres:// -> postgresql://)
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}



def _pool_number(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    return int(value) if value.isdigit() else default


def _pool_options(url: str) -> dict:
    """Connection pool sizes for PostgreSQL (SQLite keeps SQLAlchemy's own pool).

    SQLAlchemy keeps ``pool_size`` connections open and closes every extra one as soon
    as it is handed back. Requests may hold up to 12 sessions at once (dependencies.py
    leaves 3 of the 15 for background jobs), and one signed-in home visit answers its
    cards six at a time, so with only 5 kept open most visits opened and closed fresh
    connections (TLS and sign-in each time). Keeping 12 open with 3 extra allows the
    same 15 connections in all as before (5 + 10), so the database never sees more than
    it did, and the request limit of 12 stays the same. DB_POOL_SIZE and DB_MAX_OVERFLOW
    override the two numbers.
    """
    if url.startswith("sqlite"):
        return {}
    return {
        "pool_size": _pool_number("DB_POOL_SIZE", 12),
        "max_overflow": _pool_number("DB_MAX_OVERFLOW", 3),
    }


engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True, **_pool_options(DATABASE_URL))
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
