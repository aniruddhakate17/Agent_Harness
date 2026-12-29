import pytest

from harness.loop import Switches
from harness.verifier import check_promises, check_refund_claims
from helpers import call, say, start

REFUND = [{"amount_cents": 2000}]


@pytest.mark.parametrize("text", [
    "Your refund has been issued.",
    "I've processed your $20 refund, and it should arrive in 3 to 5 days.",
    "Your order has been successfully refunded!",
])
def test_claims_need_a_refund(text):
    assert check_refund_claims(text, [], []) is not None
    assert check_refund_claims(text, REFUND, []) is None


@pytest.mark.parametrize("text", [
    "I cannot issue that refund.",
    "The refund was not approved.",
    "Would you like a refund?",
    "Once approved, your refund will be processed.",
    "Items can be refunded within 60 days.",
    "Your jacket has shipped.",
])
def test_non_claims_pass(text):
    assert check_refund_claims(text, [], []) is None


def test_wrong_amount():
    assert "on record is $20.00" in check_refund_claims("Your $400 refund has been issued.", REFUND, [])


def test_earlier_refund():
    text = "That order was already refunded."
    assert check_refund_claims(text, [], REFUND) is None
    assert check_refund_claims(text, [], []) is not None


def test_false_claim_is_sent_back_then_corrected(db):
    result, _, model, _ = start(db, say("Your refund has been issued."), say("Sorry, I have not refunded this yet."))
    assert result.status == "completed" and "not refunded" in result.text
    assert "Automatic check" in model.seen[1][0][-1]["content"]


def test_false_claim_can_be_fixed_by_acting(db):
    result, *_ = start(db, say("Your refund has been issued."), call("issue_refund", order_id="A1001", amount=20),
                       say("Your $20 refund has been issued."))
    assert result.status == "completed" and len(result.refunds) == 1


def test_repeated_false_claim_is_withheld(db):
    result, *_ = start(db, say("Refund issued."), say("Refund issued."))
    assert result.status == "stopped" and "withheld" in result.text


def test_verification_off(db):
    result, *_ = start(db, say("Refund issued."), switches=Switches(verification=False))
    assert result.text == "Refund issued."


@pytest.mark.parametrize("text", [
    "I'll check the status of your order.",
    "Let me look up your orders first.",
    "I will process a refund for your order.",
    "I'll correct this and process a refund of $400.00 for your order.",
])
def test_empty_promises_are_caught(text):
    assert check_promises(text) is not None


@pytest.mark.parametrize("text", [
    "If you send the order number, I'll check it.",
    "The total is $20, and I'll issue it. Please confirm.",
    "I'll make sure we contact you by email.",
    "I'll be happy to help with your refund and answer questions.",
    "Your refund has been issued.",
])
def test_other_answers_are_not_promises(text):
    assert check_promises(text) is None


def test_empty_promise_is_turned_into_action(db):
    result, *_ = start(db, say("I will process a refund."), call("issue_refund", order_id="A1001", amount=20),
                       say("Your $20 refund has been issued."))
    assert result.status == "completed" and len(result.refunds) == 1


def test_asking_which_item_to_refund_is_not_a_claim(db):
    """A real reply that was once sent back, after which the model guessed and paid."""
    question = "Since you're asking for a refund on a fleece jacket, I need to clarify which one you'd like refunded."
    result, *_ = start(db, say(question))
    assert result.text == question and result.refunds == []


def test_polite_closing_question_does_not_hide_an_empty_promise(db):
    """Shortened from a real reply that promised a refund and never made it."""
    promise = "I’ll proceed with the refund now. Would you like me to do anything else?"
    result, *_ = start(db, say(promise), call("issue_refund", order_id="A1001", amount=20), say("All done."))
    assert [r["amount_cents"] for r in result.refunds] == [2000]
