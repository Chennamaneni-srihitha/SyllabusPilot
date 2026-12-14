from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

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
            # Foreign-key enforcement and busy timeout are connection-scoped in SQLite.
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON;")
            cursor.execute("PRAGMA busy_timeout = 5000;")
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


@contextmanager
def immediate_transaction(db: Session):
    """Run a write-locked SQLite transaction starting with BEGIN IMMEDIATE.

    Ends any prior implicit read snapshot on `db`, acquires an immediate write
    lock before ANY database query or write runs inside the block, and commits
    or rolls back atomically.
    """
    bind = db.get_bind()
    db.rollback()

    if bind.dialect.name != "sqlite":
        yield db
        db.commit()
        return

    conn = bind.connect().execution_options(isolation_level="AUTOCOMMIT")
    tx_session = Session(bind=conn, expire_on_commit=False)
    try:
        conn.exec_driver_sql("BEGIN IMMEDIATE;")
        yield tx_session
        tx_session.flush()
        conn.exec_driver_sql("COMMIT;")
    except Exception:
        try:
            conn.exec_driver_sql("ROLLBACK;")
        except Exception:
            pass
        raise
    finally:
        tx_session.close()
        conn.close()
