import sqlite3
from typing import Any

import psycopg

from fixture.money import cents


class Store:
    def __init__(self, url: str) -> None:
        self.connection: Any = psycopg.connect(url) if url else sqlite3.connect(":memory:")
        self.insert = f"INSERT INTO amounts VALUES ({'%s' if url else '?'})"
        self.connection.execute("CREATE TEMPORARY TABLE amounts (cents INTEGER NOT NULL)")

    def add(self, amount: str) -> None:
        self.connection.execute(self.insert, (cents(amount),))

    def total(self) -> int:
        return int(self.connection.execute("SELECT COALESCE(SUM(cents), 0) FROM amounts").fetchone()[0])

    def close(self) -> None:
        self.connection.close()
