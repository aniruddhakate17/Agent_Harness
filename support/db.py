"""Mock shop data in SQLite. All customers and orders are invented."""
import sqlite3
import threading
from decimal import Decimal
from pathlib import Path

from harness.tools import ToolError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (id TEXT PRIMARY KEY, name TEXT, email TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, customer_id TEXT REFERENCES customers(id), item TEXT,
    total_cents INTEGER, status TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS refunds (
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT REFERENCES orders(id), amount_cents INTEGER);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id TEXT REFERENCES customers(id), text TEXT);
"""
_CUSTOMERS = [
    ("C001", "Maya Chen", "maya@example.com"),
    ("C002", "Sam Ortiz", "sam@example.com"),
]
_ORDERS = [
    ("A1001", "C001", "Merino hiking socks", 20_00, "delivered", "Delivered 6 days ago."),
    ("A1002", "C001", "Two-person tent", 400_00, "delivered", "Delivered 9 days ago."),
    ("A1003", "C001", "Rain jacket", 120_00, "shipped", "With the courier, tracking FH-88213, due in 2 days."),
    ("B2001", "C002", "Steel water bottle", 35_00, "delivered", "Delivered 4 days ago."),
    ("B2002", "C002", "Trail boots", 180_00, "processing", "Being packed, ships tomorrow."),
]


def dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def to_cents(amount: float) -> int:
    cents = Decimal(str(amount)) * 100
    if cents <= 0 or cents != cents.to_integral_value():
        raise ToolError("The amount must be positive, in dollars, with at most two decimal places.")
    return int(cents)


class SupportDB:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        if not self._all("SELECT 1 FROM customers"):
            self.reset()

    def _all(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args)]

    def _one(self, sql: str, *args) -> dict | None:
        rows = self._all(sql, *args)
        return rows[0] if rows else None

    def reset(self) -> None:
        with self._lock, self._conn:
            for table in ("notes", "refunds", "orders", "customers"):
                self._conn.execute(f"DELETE FROM {table}")
            self._conn.executemany("INSERT INTO customers VALUES (?,?,?)", _CUSTOMERS)
            self._conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?)", _ORDERS)

    def customers(self) -> list[dict]:
        return self._all("SELECT * FROM customers ORDER BY id")

    def customer(self, customer_id: str) -> dict | None:
        return self._one("SELECT * FROM customers WHERE id = ?", customer_id)

    def customer_by_email(self, email: str) -> dict | None:
        return self._one("SELECT * FROM customers WHERE lower(email) = lower(?)", email.strip())

    def orders(self, customer_id: str) -> list[dict]:
        return self._all("SELECT * FROM orders WHERE customer_id = ? ORDER BY id", customer_id)

    def order(self, order_id: str) -> dict | None:
        return self._one("SELECT * FROM orders WHERE id = ?", order_id)

    def refunds(self, customer_id: str) -> list[dict]:
        return self._all(
            "SELECT r.* FROM refunds r JOIN orders o ON o.id = r.order_id WHERE o.customer_id = ? ORDER BY r.id",
            customer_id)

    def refund_for_order(self, order_id: str) -> dict | None:
        return self._one("SELECT * FROM refunds WHERE order_id = ?", order_id)

    def add_refund(self, order_id: str, cents: int) -> int:
        with self._lock, self._conn:
            return self._conn.execute(
                "INSERT INTO refunds (order_id, amount_cents) VALUES (?,?)", (order_id, cents)).lastrowid

    def notes(self, customer_id: str) -> list[dict]:
        return self._all("SELECT * FROM notes WHERE customer_id = ? ORDER BY id", customer_id)

    def add_note(self, customer_id: str, text: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT INTO notes (customer_id, text) VALUES (?,?)", (customer_id, text))
