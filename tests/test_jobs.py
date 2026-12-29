import threading
import time

import pytest
from fastapi.testclient import TestClient

from harness.jobs import JobRunner, JobStore
from harness.model import ModelError
from helpers import ScriptedModel, call, say
from support.requests import REFUND_REQUESTS
from web.app import create_app

SOCKS, TENT = ("A1001", "Refund my socks."), ("A1002", "Refund my tent.")
PAY_SOCKS = call("issue_refund", order_id="A1001", amount=20)
PAY_TENT = call("issue_refund", order_id="A1002", amount=400)


def until(check):
    for _ in range(400):
        if check():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def runner(db, store, *replies):
    return JobRunner(store, db, ScriptedModel(*replies), threading.Lock())


def task(store, number=1):
    return store.tasks()[number - 1]


def test_approval_waits_while_the_job_carries_on(db):
    store = JobStore()
    r = runner(db, store, PAY_TENT, PAY_SOCKS, say("All done."))
    assert r.start([TENT, SOCKS]) and not r.start([SOCKS])
    until(lambda: task(store, 2)["status"] == "done")
    assert task(store)["status"] == "waiting" and db.refund_for_order("A1002") is None
    assert task(store, 2)["outcome"] == "refunded"
    assert r.decide(1, True) and not r.decide(1, True)
    until(lambda: task(store)["status"] == "done")
    assert [x["amount_cents"] for x in db.refunds("C001")] == [2000, 40000]


def test_declined_and_denied_pay_nothing(db):
    store = JobStore()
    r = runner(db, store, PAY_TENT, call("issue_refund", order_id="A1001", amount=900), say("Sorry, I can't."))
    r.start([TENT, SOCKS])
    until(lambda: task(store, 2)["status"] == "done")
    r.decide(1, False)
    assert task(store)["outcome"] == "declined" and task(store, 2)["outcome"] == "refused"
    assert db.refunds("C001") == []


def saved_job(path, **first):
    """A job file as a stopped app would leave it."""
    store = JobStore(path)
    store.create([("A1001", "C001", "Refund my socks."), ("A1002", "C001", "Refund my tent.")])
    store.update(1, **first)
    store._conn.close()
    return JobStore(path)


def test_restart_keeps_results_and_repeats_only_the_interrupted_request(db, tmp_path):
    store = saved_job(tmp_path / "j.db", status="done", outcome="refunded", summary="kept")
    store.update(2, status="running", attempts=1)
    runner(db, store, PAY_TENT)
    until(lambda: task(store, 2)["status"] == "waiting")
    assert task(store)["summary"] == "kept" and store.job()["restarts"] == 1
    assert "A1002" in store.job()["message"]


def test_restart_never_pays_twice(db, tmp_path):
    """The app stopped after the refund was made but before the result was saved."""
    store = saved_job(tmp_path / "j.db", status="running", attempts=1)
    db.add_refund("A1001", 2000)
    runner(db, store, PAY_TENT)  # no reply is scripted for the socks: the model must not be asked
    until(lambda: task(store, 2)["status"] == "waiting")
    assert task(store)["outcome"] == "refunded" and len(db.refunds("C001")) == 1


@pytest.mark.parametrize("already_paid", [False, True])
def test_restart_after_approval_pays_once(db, tmp_path, already_paid):
    store = saved_job(tmp_path / "j.db", status="approved", amount=20)
    store.set_job("paused")
    if already_paid:
        db.add_refund("A1001", 2000)
    runner(db, store)
    until(lambda: task(store)["status"] == "done")
    assert len(db.refunds("C001")) == 1 and task(store, 2)["status"] == "pending"


def test_earlier_refund_is_not_mistaken_for_this_jobs(db):
    db.add_refund("A1001", 2000)
    store = JobStore()
    runner(db, store, PAY_SOCKS, say("It was refunded before.")).start([SOCKS])
    until(lambda: task(store)["status"] == "done")
    assert task(store)["outcome"] == "refused" and len(db.refunds("C001")) == 1


def test_model_outage_pauses_and_resume_continues(db):
    class Flaky(ScriptedModel):
        down = True

        def chat(self, messages, tools):
            if self.down:
                raise ModelError("offline")
            return super().chat(messages, tools)

    store, model = JobStore(), Flaky(PAY_SOCKS, say("All done."))
    r = JobRunner(store, db, model, threading.Lock())
    r.start([SOCKS])
    until(lambda: store.job()["status"] == "paused")
    assert task(store)["status"] == "pending"
    model.down = False
    r.resume()
    until(lambda: task(store)["outcome"] == "refunded")


def test_api_and_request_list(db):
    assert len({o for o, _ in REFUND_REQUESTS}) == len(REFUND_REQUESTS) == 40 and all(db.order(o) and o in text for o, text in REFUND_REQUESTS)
    store = JobStore()
    c = TestClient(create_app(db, ScriptedModel(*[say("I have checked your order.")] * 10), jobs=store))
    assert c.get("/job").status_code == 200 and c.get("/api/job").json()["job"] is None
    assert c.post("/api/job/start").status_code == 200 and c.post("/api/job/start").status_code == 409
    until(lambda: all(t["status"] == "done" for t in store.tasks()))
    assert c.post("/api/job/tasks/1/decision", json={"approved": True}).status_code == 409
    until(lambda: c.post("/api/job/reset").status_code == 200)
    assert c.get("/api/job").json()["tasks"] == []


def test_next_batch_unlocks_only_after_the_check(db):
    store, requests = JobStore(), [TENT, SOCKS]
    r = runner(db, store, PAY_TENT, PAY_SOCKS, say("All done."))
    assert r.next_batch(requests, 1) == "There is no job yet."
    r.start(requests[:1])
    until(lambda: task(store)["status"] == "waiting")
    assert "decision" in r.next_batch(requests, 1) and len(store.tasks()) == 1
    r.decide(1, True)
    until(lambda: task(store)["status"] == "done")
    assert r.next_batch(requests, 1) is None
    assert [(t["order_id"], t["batch"]) for t in store.tasks()] == [("A1002", 1), ("A1001", 2)]
    until(lambda: task(store, 2)["status"] == "done")
    assert r.next_batch(requests, 1) == "Every request has been handled."


def test_check_compares_results_with_the_shop_records(db):
    store = JobStore()
    r = runner(db, store, PAY_SOCKS, say("All done."))
    r.start([SOCKS])
    until(lambda: task(store)["status"] == "done")
    assert r.check_finished() is None
    db.reset()
    assert "do not show that refund" in r.next_batch([SOCKS, TENT], 1)


def test_refund_on_another_order_needs_attention(db):
    store = JobStore()
    runner(db, store, PAY_SOCKS, say("All done.")).start([TENT])
    until(lambda: task(store)["status"] == "done")
    assert task(store)["outcome"] == "attention" and "A1001" in task(store)["summary"]


def test_job_saved_by_an_older_version_still_opens(tmp_path):
    store = saved_job(tmp_path / "j.db", status="done")
    store.write("ALTER TABLE tasks DROP COLUMN batch")
    store._conn.close()
    assert [t["batch"] for t in JobStore(tmp_path / "j.db").tasks()] == [1, 1]
