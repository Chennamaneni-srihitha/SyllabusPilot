from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def _build_engine(database_url: str):
    """Create a SQLAlchemy engine and attach per-connection SQLite PRAGMAs."""
    is_sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}

    db_engine = create_engine(database_url, connect_args=connect_args)

    if is_sqlite:
        @event.listens_for(db_engine, "connect")
        def _set_sqlite_connection_pragmas(dbapi_connection, _connection_record):
            # Foreign-key enforcement in SQLite is connection-scoped and defaults to OFF,
            # so it must be enabled every time a new connection is opened.
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON;")
            cursor.close()

    return db_engine


engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db(target_engine=engine) -> None:
    """Initialize database-level settings and create tables.

    WAL (Write-Ahead Logging) is a persistent database-level SQLite setting
    stored in the database file header, so it only needs to be applied once at
    startup rather than on every connection.
    """
    # Import ORM models so Base.metadata registers all tables before create_all().
    import app.models  # noqa: F401

    if target_engine.url.get_backend_name() == "sqlite":
        with target_engine.begin() as conn:
            conn.execute(text("PRAGMA journal_mode = WAL;"))

    Base.metadata.create_all(bind=target_engine)


def get_db():
    """Yield a database session per request and always close it afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
