import json
import time

import pytest
from fastapi.testclient import TestClient

from helpers import ScriptedModel, call, say
from web.app import claim_port, create_app


def client(db, *replies):
    return TestClient(create_app(db, ScriptedModel(*replies)))


def begin(c, **body):
    response = c.post("/api/runs", json={"request": "hi", "customer_id": "C001", **body})
    assert response.status_code == 200
    return response.json()["id"]


def events(c, run_id):
    text = c.get(f"/api/runs/{run_id}/events").text
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def answer(c, run_id, approved):
    for _ in range(200):
        if c.post(f"/api/runs/{run_id}/approval", json={"approved": approved}).status_code == 200:
            return
        time.sleep(0.01)
    pytest.fail("the run never asked for approval")


@pytest.mark.parametrize("approved,refunds", [(True, 1), (False, 0)])
def test_approval_round_trip(db, approved, refunds):
    c = client(db, call("issue_refund", order_id="A1002", amount=400), say("Thanks for waiting."))
    run_id = begin(c)
    answer(c, run_id, approved)
    done = events(c, run_id)[-1]
    assert done["type"] == "done" and done["data"]["status"] == "completed"
    assert done["data"]["before"]["refunds"] == [] and len(done["data"]["after"]["refunds"]) == refunds


def test_busy_and_cancel(db):
    c = client(db, call("issue_refund", order_id="A1002", amount=400), say("unused"))
    run_id = begin(c)
    assert c.post("/api/runs", json={"request": "hi", "customer_id": "C001"}).status_code == 409
    assert c.post("/api/reset").status_code == 409
    c.post(f"/api/runs/{run_id}/cancel")
    assert events(c, run_id)[-1]["data"]["status"] == "cancelled"
    assert db.refunds("C001") == []
    assert c.post("/api/reset").status_code == 200


def test_bare_mode_gets_no_tools(db):
    model = ScriptedModel(say("Your refund is done!"))
    c = TestClient(create_app(db, model))
    done = events(c, begin(c, mode="bare"))[-1]
    assert model.seen[0][1] == [] and done["data"]["refunds"] == []


def test_crash_still_ends_the_run(db):
    c = client(db)  # no scripted replies, so the model call raises
    assert events(c, begin(c))[-1]["data"]["status"] == "error"


def test_page_and_state(db):
    c = client(db)
    assert c.get("/api/state").json()["customers"][0]["id"] == "C001"
    assert c.get("/").status_code == 200


def test_second_copy_cannot_take_the_port():
    first = claim_port(0)
    first.listen()
    assert claim_port(first.getsockname()[1]) is None
    first.close()
