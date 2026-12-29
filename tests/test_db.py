import sqlite3

from support.db import SupportDB


def test_older_database_gains_records_and_keeps_its_history(tmp_path):
    path = tmp_path / "support.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE customers (id TEXT PRIMARY KEY, name TEXT, email TEXT UNIQUE);
        CREATE TABLE orders (id TEXT PRIMARY KEY, customer_id TEXT REFERENCES customers(id), item TEXT,
            total_cents INTEGER, status TEXT, detail TEXT);
        CREATE TABLE refunds (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT REFERENCES orders(id), amount_cents INTEGER);
        CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id TEXT REFERENCES customers(id), text TEXT);
        INSERT INTO customers VALUES ('C001', 'Maya Chen', 'maya@example.com');
        INSERT INTO orders VALUES ('A1001', 'C001', 'Merino hiking socks', 2000, 'delivered', 'Delivered 6 days ago.');
        INSERT INTO refunds (order_id, amount_cents) VALUES ('A1001', 2000);
        INSERT INTO notes (customer_id, text) VALUES ('C001', 'Prefers email.');
    """)
    old.close()
    for _ in range(2):  # opening it again must not add anything twice
        db = SupportDB(path)
        assert len(db.customers()) == 7
        assert db.order("A1001")["delivered_days_ago"] == 6
        assert [r["order_id"] for r in db.refunds("C001")] == ["A1001"]
        assert [n["text"] for n in db.notes("C001")] == ["Prefers email."]
        assert len(db.refunds("C004")) == 2
        db._conn.close()


def test_reset_restores_the_starting_records(db):
    db.add_refund("A1001", 2000)
    db.add_note("C001", "x")
    db.reset()
    assert db.refunds("C001") == [] and db.notes("C001") == []
    assert [r["amount_cents"] for r in db.refunds("C004")] == [9500, 1500]


def test_seed_records_are_consistent(db):
    orders = [o for c in db.customers() for o in db.orders(c["id"])]
    assert len(orders) == 40
    for o in orders:
        assert (o["status"] == "delivered") == (o["delivered_days_ago"] is not None)
        if o["status"] == "delivered":
            assert o["detail"].startswith(f"Delivered {o['delivered_days_ago']} day")
        refund = db.refund_for_order(o["id"])
        assert refund is None or refund["amount_cents"] <= o["total_cents"]
