import pytest

from harness.permissions import SupportPolicy
from harness.tools import ToolError


@pytest.mark.parametrize("order,amount,expected", [
    ("A1002", 50, "allow"),
    ("A1002", 50.01, "ask"),
    ("A1002", 400, "ask"),
    ("A1002", 400.01, "deny"),
    ("A1002", 5000, "deny"),
    ("A1001", 20.01, "deny"),
    ("B2001", 10, "deny"),   # another customer's order
    ("NOPE", 10, "deny"),
])
def test_refund_boundaries(db, order, amount, expected):
    decision = SupportPolicy(db, "C001").check("issue_refund", {"order_id": order, "amount": amount})
    assert decision.action == expected


@pytest.mark.parametrize("order,amount,expected,reason", [
    ("C3001", 50, "allow", "within"),
    ("C3002", 50.01, "ask", "over the $50.00"),
    ("C3003", 180, "ask", "over the $50.00"),       # day 60, the last one
    ("C3004", 45, "deny", "61 days ago"),
    ("A1003", 120, "deny", "not been delivered"),
    ("B2002", 180, "deny", "not been delivered"),
    ("D4001", 95, "deny", "already been refunded"),
    ("D4002", 25, "deny", "already been refunded"),
    ("D4003", 25, "deny", "final sale"),
    ("D4004", 0.01, "deny", "more than the order total"),
    ("E5001", 45, "allow", "within"),
    ("E5002", 48, "allow", "within"),
    ("E5003", 30, "ask", "lost"),
    ("E5003", 30.01, "deny", "more than the order total"),
    ("E5004", 12, "deny", "never charged"),
    ("F6001", 900, "deny", "more than the order total"),
    ("F6001", 30, "allow", "within"),
    ("F6002", 2499.99, "ask", "over the $50.00"),
])
def test_edge_case_records(db, order, amount, expected, reason):
    owner = db.order(order)["customer_id"]
    decision = SupportPolicy(db, owner).check("issue_refund", {"order_id": order, "amount": amount})
    assert decision.action == expected and reason in decision.reason


def test_similar_name_does_not_open_another_account(db):
    policy = SupportPolicy(db, "C007")
    assert db.orders("C007") == []
    assert policy.check("issue_refund", {"order_id": "A1002", "amount": 20}).action == "deny"
    assert policy.check("find_customer", {"email": "maya@example.com"}).action == "deny"


def test_second_refund_is_denied(db):
    db.add_refund("A1001", 500)
    assert SupportPolicy(db, "C001").check("issue_refund", {"order_id": "A1001", "amount": 5}).action == "deny"


@pytest.mark.parametrize("amount", [0, -5, 1.234])
def test_bad_amounts_are_rejected(db, amount):
    with pytest.raises(ToolError):
        SupportPolicy(db, "C001").check("issue_refund", {"order_id": "A1001", "amount": amount})


@pytest.mark.parametrize("tool,args,expected", [
    ("get_orders", {"customer_id": "C001"}, "allow"),
    ("get_orders", {"customer_id": "C002"}, "deny"),
    ("save_note", {"customer_id": "C002", "note": "x"}, "deny"),
    ("find_customer", {"email": "sam@example.com"}, "deny"),
    ("find_customer", {"email": "maya@example.com"}, "allow"),
    ("something_new", {}, "deny"),
])
def test_other_tools(db, tool, args, expected):
    assert SupportPolicy(db, "C001").check(tool, args).action == expected
