import time

import pytest
from fastapi.testclient import TestClient

from harness.metrics import MeteredModel, MetricsStore
from harness.model import ModelError, ModelReply
from helpers import ScriptedModel
from web.app import create_app, create_performance_app


def test_records_a_successful_call():
    store = MetricsStore()
    MeteredModel(ScriptedModel(ModelReply("hi", stats={"output_seconds": 2.0, "output_tokens": 10})), store).chat([], [])
    row = store.calls()[0]
    assert (row["ok"], row["model"], row["output_tokens"], row["output_seconds"]) == (1, "scripted", 10, 2.0)


def test_records_and_reraises_a_failure():
    class Broken(ScriptedModel):
        def chat(self, messages, tools):
            raise ModelError("timed out")

    store = MetricsStore()
    with pytest.raises(ModelError):
        MeteredModel(Broken(), store).chat([], [])
    assert store.calls()[0]["ok"] == 0 and store.calls()[0]["error"] == "timed out"


def test_busy_only_during_a_call():
    class Watching(ScriptedModel):
        def chat(self, messages, tools):
            self.during = metered.busy_seconds()
            return super().chat(messages, tools)

    inner = Watching(ModelReply("hi"))
    metered = MeteredModel(inner, MetricsStore())
    metered.chat([], [])
    assert inner.during is not None and metered.busy_seconds() is None


def test_period_and_order(db):
    store = MetricsStore()
    for age_hours in (48, 2, 1):
        store.add(time=time.time() - age_hours * 3600, model="m", ok=1, seconds=age_hours)
    c = TestClient(create_app(db, ScriptedModel(), store))
    seconds = lambda hours: [r["seconds"] for r in c.get(f"/api/performance?hours={hours}").json()["calls"]]
    assert seconds(24) == [2, 1] and seconds(0) == [48, 2, 1]
    data = c.get("/api/performance").json()
    assert data["busy_seconds"] is None and data["computer"]["memory_total"] > 0
    c.post("/api/reset")
    assert len(store.calls()) == 3
    assert c.get("/performance").status_code == 200


def test_shared_site_has_only_the_performance_page():
    store = MetricsStore()
    store.add(time=time.time(), model="m", ok=0, error="C:/private/path", seconds=1)
    c = TestClient(create_performance_app(MeteredModel(ScriptedModel(), store), store))
    assert "Model performance" in c.get("/").text and 'href="/"' not in c.get("/performance").text
    data = c.get("/api/performance")
    assert data.json()["calls"][0]["error"] == "model error" and "private" not in data.text
    for name in ("style.css", "theme.js", "common.js", "performance.js"):
        assert c.get(f"/static/{name}").status_code == 200
    for path in ("/api/state", "/api/runs/x/events", "/docs", "/openapi.json", "/static/app.js", "/static/..%2F..%2Fapp.py"):
        assert c.get(path).status_code in (404, 422), path
    for path in ("/api/reset", "/api/runs", "/api/performance"):
        assert c.post(path, json={}).status_code in (404, 405), path
