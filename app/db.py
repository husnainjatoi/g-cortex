"""Transactional PostgreSQL access used by the shared service layer."""
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool

from app.config import DB_POOL_MAX, database_url

_pool: ThreadedConnectionPool | None = None


def _get_pool() -> ThreadedConnectionPool:
    global _pool
    if _pool is None:
        _pool = ThreadedConnectionPool(1, DB_POOL_MAX, database_url(), connect_timeout=10)
    return _pool


def reset_pool() -> None:
    """Drop the pool (used by tests that point DATABASE_URL elsewhere)."""
    global _pool
    if _pool is not None:
        _pool.closeall()
        _pool = None


def _acquire_conn(pool: ThreadedConnectionPool, isolation: str | None = None):
    """Borrow a live connection from the pool, discarding stale sockets left behind after serverless idle."""
    attempts = max(DB_POOL_MAX + 1, 3)
    for attempt in range(attempts):
        conn = pool.getconn()
        if conn.closed:
            pool.putconn(conn, close=True)
            continue
        try:
            conn.autocommit = False
            with conn.cursor() as ping_cur:
                ping_cur.execute("SELECT 1")
            conn.rollback()
            if isolation:
                conn.set_session(isolation_level=isolation)
            return conn
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            pool.putconn(conn, close=True)
            if attempt == attempts - 1:
                raise
    return pool.getconn()


@contextmanager
def tx(isolation: str | None = None):
    """Yield a dict cursor inside ONE transaction. Commits on success, rolls back on any exception."""
    pool = _get_pool()
    conn = _acquire_conn(pool, isolation)
    broken = False
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        try:
            yield cur
            conn.commit()
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            broken = True
            if not conn.closed:
                try:
                    conn.rollback()
                except Exception:
                    pass
            raise
        except BaseException:
            if not conn.closed:
                conn.rollback()
            raise
        finally:
            if not cur.closed:
                cur.close()
            if isolation and not broken and not conn.closed:
                conn.set_session(isolation_level=None)
    finally:
        pool.putconn(conn, close=broken or bool(conn.closed))


def query(sql: str, params=None) -> list[dict]:
    with tx() as cur:
        cur.execute(sql, params or ())
        return [dict(r) for r in cur.fetchall()]


def query_one(sql: str, params=None) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def ping() -> bool:
    try:
        return query_one("SELECT 1 AS ok")["ok"] == 1
    except Exception:
        return False
