"""SQLAlchemy 2.x engines and session factories for isolated Core and Lab databases."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ultron_common.config import UltronSettings, get_settings


class CoreBase(DeclarativeBase):
    """Declarative base for ULTRON Core tables (execution, risk, accounts, market, auth)."""


class LabBase(DeclarativeBase):
    """Declarative base for ULTRON Lab tables (backtests, experiments, registry, shadow)."""


def _ensure_sqlite_parent(url: str) -> None:
    if url.startswith("sqlite:///"):
        raw_path = url[len("sqlite:///") :]
        if raw_path != ":memory:" and not raw_path.startswith("file:"):
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def create_ultron_engine(url: str, *, echo: bool = False) -> Engine:
    """Create a SQLAlchemy 2.x engine configured for SQLite WAL or PostgreSQL."""
    _ensure_sqlite_parent(url)
    is_sqlite = url.startswith("sqlite")
    connect_args: dict[str, Any] = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(
        url,
        echo=echo,
        future=True,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn: Any, _conn_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA busy_timeout=15000;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.close()

    return engine


class StorageEngines:
    """Holds separate Core and Lab SQLAlchemy engines and sessionmakers."""

    def __init__(self, core_url: str, lab_url: str, *, echo: bool = False) -> None:
        self.core_url = core_url
        self.lab_url = lab_url
        self.core_engine = create_ultron_engine(core_url, echo=echo)
        self.lab_engine = create_ultron_engine(lab_url, echo=echo)
        self.CoreSessionLocal = sessionmaker(
            bind=self.core_engine, autoflush=False, expire_on_commit=False
        )
        self.LabSessionLocal = sessionmaker(
            bind=self.lab_engine, autoflush=False, expire_on_commit=False
        )

    @contextmanager
    def core_session(self) -> Iterator[Session]:
        session = self.CoreSessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def lab_session(self) -> Iterator[Session]:
        session = self.LabSessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def create_all_tables(self) -> None:
        """Create Core and Lab schemas directly (useful in isolated unit tests)."""
        CoreBase.metadata.create_all(bind=self.core_engine)
        LabBase.metadata.create_all(bind=self.lab_engine)

    def dispose(self) -> None:
        self.core_engine.dispose()
        self.lab_engine.dispose()


def build_storage_engines(settings: UltronSettings | None = None) -> StorageEngines:
    cfg = settings or get_settings()
    return StorageEngines(core_url=cfg.core_database_url, lab_url=cfg.lab_database_url)
