"""Transactional PostgreSQL access used by the shared service layer."""
from contextlib import contextmanager
import time

import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool

from app.config import DB_POOL_MAX, database_url

_pool: ThreadedConnectionPool | None = None
_last_used: dict[int, float] = {}
# Only pay a SELECT 1 liveness round-trip when a pooled socket has sat idle longer than this
# (e.g., after a serverless freeze or Neon idle timeout). Warm connections skip the extra RTT.
_PING_IDLE_SECONDS = 30.0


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
    _last_used.clear()


def _acquire_conn(pool: ThreadedConnectionPool, isolation: str | None = None, *, autocommit: bool = False):
    """Borrow a live connection from the pool, discarding stale sockets left behind after serverless idle."""
    attempts = max(DB_POOL_MAX + 1, 3)
    now = time.monotonic()
    for attempt in range(attempts):
        conn = pool.getconn()
        cid = id(conn)
        if conn.closed:
            _last_used.pop(cid, None)
            pool.putconn(conn, close=True)
            continue
        try:
            last = _last_used.get(cid)
            needs_ping = last is not None and (now - last) >= _PING_IDLE_SECONDS
            if needs_ping:
                conn.autocommit = True
                with conn.cursor() as ping_cur:
                    ping_cur.execute("SELECT 1")
            conn.autocommit = autocommit
            if isolation and not autocommit:
                conn.set_session(isolation_level=isolation)
            _last_used[cid] = now
            return conn
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            _last_used.pop(cid, None)
            pool.putconn(conn, close=True)
            if attempt == attempts - 1:
                raise
    return pool.getconn()


@contextmanager
def tx(isolation: str | None = None):
    """Yield a dict cursor inside ONE transaction. Commits on success, rolls back on any exception."""
    pool = _get_pool()
    conn = _acquire_conn(pool, isolation, autocommit=False)
    cid = id(conn)
    broken = False
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        try:
            yield cur
            conn.commit()
            _last_used[cid] = time.monotonic()
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            broken = True
            _last_used.pop(cid, None)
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
        if broken or conn.closed:
            _last_used.pop(cid, None)
        pool.putconn(conn, close=broken or bool(conn.closed))


def query(sql: str, params=None) -> list[dict]:
    """Single-statement read-only query in autocommit mode (1 network RTT instead of 4),
    with transparent single retry if a pooled socket closed while idle."""
    pool = _get_pool()
    for attempt in range(2):
        conn = _acquire_conn(pool, autocommit=True)
        cid = id(conn)
        broken = False
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(sql, params or ())
                rows = [dict(r) for r in cur.fetchall()]
            _last_used[cid] = time.monotonic()
            return rows
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            broken = True
            _last_used.pop(cid, None)
            if attempt == 1:
                raise
        finally:
            if broken or conn.closed:
                _last_used.pop(cid, None)
            pool.putconn(conn, close=broken or bool(conn.closed))
    return []


def query_one(sql: str, params=None) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def ping() -> bool:
    try:
        return query_one("SELECT 1 AS ok")["ok"] == 1
    except Exception:
        return False
