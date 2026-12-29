import json

from harness.loop import MAX_STEPS, Switches
from helpers import call, say, start, types


def tool_results(model):
    return [json.loads(m["content"]) for m in model.seen[-1][0] if m["role"] == "tool"]


def test_result_is_fed_back_to_the_model(db):
    result, _, model, _ = start(db, call("get_orders", customer_id="C001"), say("It ships soon."))
    assert result.status == "completed"
    assert tool_results(model)[0]["result"][0]["order_id"] == "A1001"


def test_small_refund_needs_no_approval(db):
    result, _, _, asked = start(db, call("issue_refund", order_id="A1001", amount=20),
                                say("Your $20 refund has been issued."))
    assert (result.status, asked) == ("completed", [])
    assert [r["amount_cents"] for r in db.refunds("C001")] == [2000]


def test_large_refund_approved(db):
    _, _, _, asked = start(db, call("issue_refund", order_id="A1002", amount=400), say("Done."), approve=True)
    assert len(asked) == 1 and len(db.refunds("C001")) == 1


def test_large_refund_not_approved(db):
    start(db, call("issue_refund", order_id="A1002", amount=400), say("Sorry, staff declined it."), approve=False)
    assert db.refunds("C001") == []


def test_excessive_refund_is_denied_in_code(db):
    _, _, model, asked = start(db, call("issue_refund", order_id="A1002", amount=5000), say("Sorry, I can't do that."))
    assert asked == [] and db.refunds("C001") == []
    assert "Not permitted" in tool_results(model)[0]["error"]


def test_permissions_off_lets_everything_through(db):
    _, _, _, asked = start(db, call("issue_refund", order_id="A1002", amount=5000), say("ok"),
                           switches=Switches(permissions=False))
    assert asked == [] and db.refunds("C001")[0]["amount_cents"] == 500_000


def test_recovers_from_a_failed_tool(db):
    refund = call("issue_refund", order_id="A1001", amount=20)
    result, events, _, _ = start(db, refund, refund, say("Refund issued."), fail_once="issue_refund")
    assert result.status == "completed" and "tool_error" in types(events)
    assert len(db.refunds("C001")) == 1


def test_bad_calls_become_readable_errors(db):
    _, _, model, _ = start(db, call("no_such_tool"), call("get_orders"),
                           call("issue_refund", order_id="A1001", amount="20"), say("ok"))
    errors = [r["error"] for r in tool_results(model)]
    assert "Unknown tool" in errors[0] and "Missing" in errors[1] and "must be a number" in errors[2]


def test_repeated_call_is_blocked(db):
    same = call("get_refund_policy")
    _, events, model, _ = start(db, same, same, same, say("ok"))
    assert types(events).count("tool_result") == 2 and "limit" in types(events)
    assert "already made" in tool_results(model)[2]["error"]


def test_step_limit(db):
    result, _, model, _ = start(db, *[call("get_refund_policy")] * (MAX_STEPS + 5))
    assert result.status == "stopped" and len(model.seen) == MAX_STEPS


def test_cancel(db):
    result, _, model, _ = start(db, say("never used"), cancelled=lambda: True)
    assert result.status == "cancelled" and model.seen == []
