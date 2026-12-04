"""Database access helpers.

The web app connects as `coc_app_user`, which can only EXECUTE procedures and
SELECT views, so every function here is either `call()` (a procedure) or
`query()` (a SELECT over a v_* view).
"""
import threading
from contextlib import contextmanager

import mysql.connector
from mysql.connector import pooling
from pymongo import MongoClient

from . import config


class DbError(Exception):
    """A database error with a user-readable message (from SIGNAL ... MESSAGE_TEXT)."""

    def __init__(self, msg, errno=None, sqlstate=None):
        super().__init__(msg)
        self.msg = msg
        self.errno = errno
        self.sqlstate = sqlstate

    @property
    def is_rule(self):
        # 45000 = our own SIGNALs; 1062/1452/3819 = UNIQUE / FK / CHECK constraint violations
        return self.sqlstate == "45000" or self.errno in (1062, 1452, 3819, 1644)


_pools = {}
_lock = threading.Lock()


def _pool(who):
    with _lock:
        if who not in _pools:
            user, pwd = config.MYSQL_USERS[who]
            _pools[who] = pooling.MySQLConnectionPool(
                pool_name=f"coc_{who}_{config.MYSQL_DB}", pool_size=16, pool_reset_session=True,
                host=config.MYSQL_HOST, port=config.MYSQL_PORT, user=user, password=pwd,
                database=config.MYSQL_DB, autocommit=True, time_zone="+05:30")
        return _pools[who]


def connect(who="app", autocommit=True, pooled=False):
    """A fresh connection (not pooled unless asked) — used by demos/tests needing their own session."""
    if pooled:
        return _pool(who).get_connection()
    user, pwd = config.MYSQL_USERS[who]
    return mysql.connector.connect(host=config.MYSQL_HOST, port=config.MYSQL_PORT, user=user, password=pwd,
                                   database=config.MYSQL_DB, autocommit=autocommit, time_zone="+05:30")


@contextmanager
def conn(who="app"):
    cn = _pool(who).get_connection()
    try:
        yield cn
    finally:
        cn.close()


def _wrap(exc):
    return DbError(getattr(exc, "msg", str(exc)), getattr(exc, "errno", None), getattr(exc, "sqlstate", None))


def call(proc, args=(), who="app", cn=None):
    """CALL a stored procedure; returns a list of result sets (each a list of dicts)."""
    own = cn is None
    cn = cn or _pool(who).get_connection()
    try:
        cur = cn.cursor(dictionary=True)
        try:
            cur.callproc(proc, list(args))
            return [rs.fetchall() for rs in cur.stored_results()]
        except mysql.connector.Error as exc:
            raise _wrap(exc) from None
        finally:
            cur.close()
    finally:
        if own:
            cn.close()


def call_one(proc, args=(), who="app", cn=None):
    """CALL a procedure that SELECTs a single generated id/row; returns that row (or None)."""
    sets = call(proc, args, who, cn)
    return sets[0][0] if sets and sets[0] else None


def query(sql, params=(), who="app", cn=None):
    own = cn is None
    cn = cn or _pool(who).get_connection()
    try:
        cur = cn.cursor(dictionary=True)
        try:
            cur.execute(sql, params)
            return cur.fetchall()
        except mysql.connector.Error as exc:
            raise _wrap(exc) from None
        finally:
            cur.close()
    finally:
        if own:
            cn.close()


def query_one(sql, params=(), who="app", cn=None):
    rows = query(sql, params, who, cn)
    return rows[0] if rows else None


_mongo = {}


def mongo(who="app"):
    """Database handle for the given Mongo account (app / ledger / auditor / root)."""
    with _lock:
        if who not in _mongo:
            _mongo[who] = MongoClient(config.mongo_uri(who), serverSelectionTimeoutMS=8000,
                                      retryWrites=True, tz_aware=True)
        return _mongo[who][config.MONGO_DB]


def reset_clients():
    """Drop cached pools/clients (tests switch databases between sessions)."""
    with _lock:
        _pools.clear()
        for c in _mongo.values():
            c.close()
        _mongo.clear()
