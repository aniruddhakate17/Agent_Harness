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
