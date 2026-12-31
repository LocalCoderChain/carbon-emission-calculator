"""
database/engine.py — shared SQLAlchemy engines (connection pooling)
===================================================================
Every manager in db.py used to open a brand-new connection for each call and
close it straight away. On SQLite that is cheap (~0.4 ms), but on a server
database such as PostgreSQL or MySQL every new connection costs a TCP
handshake, authentication and a backend process.

This module keeps ONE SQLAlchemy engine per database and hands out pooled
connections from it. `raw_connection()` returns a connection with the same
interface the code already uses (execute / cursor / commit / rollback /
close), except `close()` returns it to the pool instead of really closing it.
The SQL statements in db.py are therefore unchanged.

SQLAlchemy is imported inside the functions (not at module top) so importing
this module stays cheap.
"""

from __future__ import annotations
import os
import threading

_engines: dict[str, object] = {}
_lock = threading.Lock()


def _get_or_create(key: str, build):
    engine = _engines.get(key)
    if engine is None:
        with _lock:
            engine = _engines.get(key)          # re-check once we hold the lock
            if engine is None:
                engine = build()
                _engines[key] = engine
    return engine


def get_sqlite_engine(db_path: str):
    """One pooled engine per SQLite file (path is normalised, so a relative and an
    absolute path to the same file share one engine)."""
    path = os.path.abspath(db_path)

    def build():
        from sqlalchemy import create_engine
        from sqlalchemy.engine import URL
        return create_engine(
            URL.create("sqlite", database=path),
            pool_pre_ping=True,
        )
    return _get_or_create(f"sqlite:{path}", build)


def get_mysql_engine(config: dict):
    """One pooled engine per MySQL server/database. Used only when
    use_mysql=True and the driver is installed."""
    host = config.get("host", "localhost")
    port = config.get("port", 3306)
    name = config.get("database", "carbon_db")
    user = config.get("user", "root")

    def build():
        from sqlalchemy import create_engine
        from sqlalchemy.engine import URL
        return create_engine(
            URL.create(
                "mysql+mysqlconnector",
                username=user,
                password=config.get("password", ""),
                host=host,
                port=port,
                database=name,
            ),
            pool_pre_ping=True,     # drop connections the server has closed
            pool_recycle=1800,      # refresh before MySQL's idle timeout
        )
    return _get_or_create(f"mysql:{user}@{host}:{port}/{name}", build)


def dispose_all() -> None:
    """Close every pooled connection (used by tests, and handy on shutdown)."""
    with _lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
