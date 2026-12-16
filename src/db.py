# -*- coding: utf-8 -*-
"""数据库访问层：连接管理与事务封装。"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterable

import pymysql

from .config import DB_CONFIG


def get_connection() -> pymysql.connections.Connection:
    """建立连接，手动提交事务。"""
    return pymysql.connect(autocommit=False, **DB_CONFIG)


@contextmanager
def transaction():
    """事务上下文：正常退出提交，异常回滚。

    订单主表 + 明细 + 库存流水必须同一事务写入，
    任何一步失败整体回滚，避免出现"有订单无明细"的脏数据。
    """
    conn = get_connection()
    try:
        conn.begin()
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_all(conn, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    """查询并返回字典列表。"""
    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(sql, tuple(params))
        return list(cur.fetchall())


def query_one(conn, sql: str, params: Iterable[Any] = ()) -> dict | None:
    rows = query_all(conn, sql, params)
    return rows[0] if rows else None


def execute(conn, sql: str, params: Iterable[Any] = ()) -> int:
    with conn.cursor() as cur:
        return cur.execute(sql, tuple(params))
