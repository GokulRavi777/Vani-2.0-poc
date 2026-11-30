"""
Database configuration for the Standalone Coding Platform Service.
Uses CODING_DATABASE_URL (or falls back to DATABASE_URL / local SQLite).
"""

import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql://", 1)
    return url


def build_engine(database_url: str):
    normalized = normalize_database_url(database_url)
    if normalized.startswith("sqlite"):
        return create_engine(
            normalized,
            connect_args={"check_same_thread": False},
        )
    return create_engine(
        normalized,
        pool_pre_ping=True,
        pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
        max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "10")),
    )


CODING_DATABASE_URL = normalize_database_url(
    os.getenv("CODING_DATABASE_URL")
    or os.getenv("DATABASE_URL")
    or "sqlite:///./coding_platform.db"
)

engine = build_engine(CODING_DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
