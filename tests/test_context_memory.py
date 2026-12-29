from harness import context
from harness.loop import Switches
from helpers import call, say, start, types


def history():
    return [{"role": "system", "content": "s"}] + [{"role": "tool", "content": str(i) * 800} for i in range(5)]


def test_trims_oldest_first_and_keeps_recent():
    original = history()
    trimmed, dropped = context.trim(original, budget=600)
    assert dropped == 3
    assert [m["content"] == context.TRIMMED for m in trimmed[1:]] == [True, True, True, False, False]
    assert original == history()


def test_no_trimming_within_budget():
    assert context.trim(history(), budget=10_000) == (history(), 0)


def test_context_switch(db):
    script = [call("get_orders", customer_id="C001"), call("get_refund_policy"),
              call("find_customer", email="maya@example.com"), say("ok")]
    _, events, _, _ = start(db, *script, context_budget=100)
    assert "context" in types(events)
    _, events, _, _ = start(db, *script, context_budget=100, switches=Switches(context=False))
    assert "context" not in types(events)


def test_note_is_recalled_in_the_next_run(db):
    start(db, call("save_note", customer_id="C001", note="Prefers email."), say("Noted."))
    _, _, model, _ = start(db, say("Hi"))
    assert "Prefers email." in model.seen[0][0][0]["content"]


def test_memory_off(db):
    db.add_note("C001", "Prefers email.")
    _, _, model, _ = start(db, say("Hi"), switches=Switches(memory=False))
    messages, tools = model.seen[0]
    assert "Prefers email." not in messages[0]["content"]
    assert "save_note" not in [t["function"]["name"] for t in tools]
