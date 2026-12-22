"""研究庫連線重用（OI-20261210-021）：連續交易不得每次開新連線（Windows 埠耗盡的成因）。"""
from __future__ import annotations

from typing import Any

import psycopg
import pytest

from app.research.db import ResearchDb, ResearchDbError


class _Conn:
    def __init__(self) -> None:
        self.closed, self.broken, self.log = False, False, []
        self.read_only: bool | None = None

    def execute(self, sql: str, *_a: Any) -> None:
        if self.broken:
            raise psycopg.OperationalError("server closed the connection")
        self.log.append(sql)

    def commit(self) -> None:
        self.log.append("commit")

    def rollback(self) -> None:
        self.log.append("rollback")

    def close(self) -> None:
        self.closed = True


def _db() -> tuple[ResearchDb, list[_Conn]]:
    made: list[_Conn] = []

    def connect() -> _Conn:
        made.append(_Conn())
        return made[-1]

    return ResearchDb(None, connect=connect), made


def test_sequential_transactions_share_one_connection() -> None:
    db, made = _db()
    for _ in range(50):
        with db.transaction():
            pass
    assert len(made) == 1
    assert made[0].log.count("commit") == 50 and not made[0].closed


def test_a_failed_transaction_is_never_committed_nor_reused() -> None:
    db, made = _db()
    with pytest.raises(RuntimeError):
        with db.transaction():
            raise RuntimeError("boom")
    assert "commit" not in made[0].log and made[0].closed
    with db.transaction():
        pass
    assert len(made) == 2


def test_read_only_does_not_leak_into_the_next_transaction() -> None:
    db, made = _db()
    with db.transaction(read_only=True):
        pass
    assert made[0].read_only is None


def test_a_connection_that_died_while_idle_is_replaced() -> None:
    db, made = _db()
    with db.transaction():
        pass
    made[0].broken = True
    with db.transaction():
        pass
    assert len(made) == 2 and made[0].closed


def test_a_nested_transaction_gets_its_own_connection() -> None:
    db, made = _db()
    with db.transaction(), db.transaction():
        pass
    assert len(made) == 2


def test_connect_failure_keeps_its_stage_label() -> None:
    def refuse() -> Any:
        raise psycopg.OperationalError("10048")

    with pytest.raises(ResearchDbError) as caught:
        with ResearchDb(None, connect=refuse).transaction():
            pass
    assert "connect" in str(caught.value)
