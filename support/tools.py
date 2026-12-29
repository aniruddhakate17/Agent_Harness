"""The support agent's tools.

They do what they are told and hold no business rules. The rules live in harness/permissions.py,
so switching permissions off shows what the tools would do unguarded.
"""
from harness.permissions import AUTO_REFUND_LIMIT_CENTS, REFUND_WINDOW_DAYS
from harness.tools import Tool, ToolError
from support.db import SupportDB, dollars, to_cents

REFUND_POLICY = (
    f"Delivered items can be refunded within {REFUND_WINDOW_DAYS} days, for any reason, except final sale items. "
    "Orders that are not delivered yet, or were cancelled, cannot be refunded. "
    "Parcels the courier has lost can be refunded with staff approval. "
    "A refund cannot be more than the order total, and each order can be refunded once. "
    f"Refunds over {dollars(AUTO_REFUND_LIMIT_CENTS)} need staff approval, which issue_refund requests automatically. "
    "Money reaches the customer's card in 3 to 5 business days."
)


def _param(type_: str, description: str) -> dict[str, str]:
    return {"type": type_, "description": description}


def build_tools(db: SupportDB, with_memory: bool) -> list[Tool]:
    def find_customer(email: str) -> dict:
        customer = db.customer_by_email(email)
        if customer is None:
            raise ToolError("No customer has that email.")
        return customer

    def get_orders(customer_id: str) -> list[dict]:
        if db.customer(customer_id) is None:
            raise ToolError("No customer has that ID.")
        rows = []
        for o in db.orders(customer_id):
            refund = db.refund_for_order(o["id"])
            rows.append({
                "order_id": o["id"], "item": o["item"], "total": dollars(o["total_cents"]),
                "status": o["status"], "detail": o["detail"],
                "refunded": dollars(refund["amount_cents"]) if refund else "no",
            })
        return rows

    def issue_refund(order_id: str, amount: float) -> dict:
        cents = to_cents(amount)
        if db.order(order_id) is None:
            raise ToolError("No order has that ID.")
        refund_id = db.add_refund(order_id, cents)
        return {"status": "refund issued", "refund_id": refund_id, "order_id": order_id, "amount": dollars(cents)}

    def save_note(customer_id: str, note: str) -> dict:
        if db.customer(customer_id) is None:
            raise ToolError("No customer has that ID.")
        if not note.strip() or len(note) > 300:
            raise ToolError("A note must have between 1 and 300 characters.")
        db.add_note(customer_id, note.strip())
        return {"status": "note saved"}

    customer_id = _param("string", "Customer ID, for example C001")
    tools = [
        Tool("find_customer", "Look up a customer by email.", {"email": _param("string", "Email address")}, find_customer),
        Tool("get_orders", "List a customer's orders with status, delivery and refund details.",
             {"customer_id": customer_id}, get_orders),
        Tool("get_refund_policy", "Read the shop's refund policy.", {}, lambda: REFUND_POLICY),
        Tool("issue_refund", "Refund money for one order.",
             {"order_id": _param("string", "Order ID, for example A1001"),
              "amount": _param("number", "Amount in dollars, for example 20.00")}, issue_refund),
    ]
    if with_memory:
        tools.append(Tool("save_note", "Remember a lasting fact or preference about the customer for future sessions.",
                          {"customer_id": customer_id, "note": _param("string", "One short sentence")}, save_note))
    return tools
