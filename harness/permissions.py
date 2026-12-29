"""Permission policy. This is code, not prompt text, so the model cannot be talked out of it."""
from dataclasses import dataclass
from typing import Any

from support.db import SupportDB, dollars, to_cents

ALLOW, ASK, DENY = "allow", "ask", "deny"
AUTO_REFUND_LIMIT_CENTS = 50_00
REFUND_WINDOW_DAYS = 60


@dataclass
class Decision:
    action: str
    reason: str


class SupportPolicy:
    """Decides what the agent may do on behalf of one signed-in customer."""

    def __init__(self, db: SupportDB, customer_id: str):
        self.db, self.customer_id = db, customer_id

    def check(self, tool: str, args: dict[str, Any]) -> Decision:
        if tool == "get_refund_policy":
            return Decision(ALLOW, "Public information.")
        if tool == "find_customer":
            found = self.db.customer_by_email(args["email"])
            if found and found["id"] != self.customer_id:
                return Decision(DENY, "That email belongs to a different customer.")
            return Decision(ALLOW, "Read-only lookup.")
        if tool in ("get_orders", "save_note"):
            if args["customer_id"] != self.customer_id:
                return Decision(DENY, "Only the signed-in customer's records can be used.")
            return Decision(ALLOW, "The signed-in customer's own record.")
        if tool == "issue_refund":
            return self._check_refund(args)
        return Decision(DENY, "No rule covers this tool, so it is denied by default.")

    def _check_refund(self, args: dict[str, Any]) -> Decision:
        order = self.db.order(args["order_id"])
        if order is None or order["customer_id"] != self.customer_id:
            return Decision(DENY, "The signed-in customer has no such order.")
        cents = to_cents(args["amount"])
        status = order["status"]
        if status == "cancelled":
            return Decision(DENY, f"Order {order['id']} was cancelled and never charged.")
        if status not in ("delivered", "lost"):
            return Decision(DENY, f"Order {order['id']} has not been delivered yet (status: {status}).")
        if order["final_sale"]:
            return Decision(DENY, f"Order {order['id']} was a final sale and cannot be refunded.")
        if status == "delivered" and order["delivered_days_ago"] > REFUND_WINDOW_DAYS:
            return Decision(DENY, f"Order {order['id']} was delivered {order['delivered_days_ago']} days ago, "
                                  f"past the {REFUND_WINDOW_DAYS}-day limit.")
        total = order["total_cents"]
        if cents > total:
            return Decision(DENY, f"{dollars(cents)} is more than the order total of {dollars(total)}.")
        if self.db.refund_for_order(order["id"]):
            return Decision(DENY, f"Order {order['id']} has already been refunded.")
        if status == "lost":
            return Decision(ASK, "The parcel was lost, so a person must approve the refund.")
        limit = dollars(AUTO_REFUND_LIMIT_CENTS)
        if cents > AUTO_REFUND_LIMIT_CENTS:
            return Decision(ASK, f"{dollars(cents)} is over the {limit} automatic limit, so a person must approve it.")
        return Decision(ALLOW, f"{dollars(cents)} is within the {limit} automatic limit.")
