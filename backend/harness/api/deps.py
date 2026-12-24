"""Shared helpers for the routes."""
from __future__ import annotations

from typing import Iterator

from fastapi import HTTPException

from harness import db


def get_conn() -> Iterator:
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def errors(status: int, items: list[dict]) -> HTTPException:
    return HTTPException(status_code=status, detail={"errors": items})


def one(conn, sql: str, args: tuple, what: str) -> dict:
    r = conn.execute(sql, args).fetchone()
    if r is None:
        raise HTTPException(status_code=404, detail=f"{what} not found")
    return dict(r)
