"""Web API. Runs happen on a background thread and stream their trace to the browser."""
import json
import os
import re
import socket
import threading
import time
import uuid
from pathlib import Path
from typing import Literal

import psutil
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from harness.events import HARNESS, event
from harness.jobs import JobRunner, JobStore
from harness.loop import AgentRun, RunResult, Switches, run_bare
from harness.metrics import MeteredModel, MetricsStore
from harness.model import ModelClient, OllamaClient
from support.db import SupportDB
from support.requests import BATCH_SIZE, REFUND_REQUESTS

ROOT = Path(__file__).parent
APPROVAL_TIMEOUT_SECONDS = 300


class SwitchesIn(BaseModel):
    permissions: bool = True
    memory: bool = True
    context: bool = True
    verification: bool = True


class RunIn(BaseModel):
    request: str = Field(min_length=1, max_length=2000)
    customer_id: str
    mode: Literal["bare", "harness"] = "harness"
    switches: SwitchesIn = SwitchesIn()
    fail_refund_once: bool = False


class ApprovalIn(BaseModel):
    approved: bool


class Run:
    """One run's events, plus the hand-off point for a person's approval."""

    def __init__(self):
        self.id = uuid.uuid4().hex
        self.events: list[dict] = []
        self.changed = threading.Condition()
        self.finished = self.cancelled = self.waiting = False
        self.answer: bool | None = None

    def emit(self, item: dict) -> None:
        with self.changed:
            self.events.append(item)
            self.changed.notify_all()

    def finish(self, item: dict) -> None:
        with self.changed:
            self.events.append(item)
            self.finished = True
            self.changed.notify_all()

    def ask_human(self, tool: str, args: dict, reason: str) -> bool:
        with self.changed:
            self.answer, self.waiting = None, True
            self.changed.wait_for(lambda: self.answer is not None or self.cancelled, APPROVAL_TIMEOUT_SECONDS)
            self.waiting = False
            return self.answer is True and not self.cancelled

    def decide(self, approved: bool) -> bool:
        with self.changed:
            if not self.waiting or self.answer is not None:
                return False
            self.answer = approved
            self.changed.notify_all()
            return True

    def cancel(self) -> None:
        with self.changed:
            self.cancelled = True
            self.changed.notify_all()

    def stream(self):
        sent = 0
        while True:
            with self.changed:
                self.changed.wait_for(lambda: len(self.events) > sent or self.finished, 15)
                batch, done = self.events[sent:], self.finished
            if not batch and not done:
                yield ": keep-alive\n\n"
            for item in batch:
                yield f"data: {json.dumps(item)}\n\n"
            sent += len(batch)
            if done:
                return


def performance_data(model: MeteredModel, metrics: MetricsStore, hours: float) -> dict:
    """Model calls in the last `hours` hours; 0 means all of them."""
    since = time.time() - hours * 3600 if hours else 0
    memory = psutil.virtual_memory()
    return {
        "current_model": model.name,
        "status": model.status(),
        "busy_seconds": model.busy_seconds(),
        "computer": {"cpu_percent": psutil.cpu_percent(interval=0.2), "memory_used": memory.total - memory.available,
                     "memory_total": memory.total},
        "calls": metrics.calls(since),
    }


def _always_revalidate(app: FastAPI) -> None:
    @app.middleware("http")
    async def always_revalidate(request, call_next):
        """Make browsers check for new page files, so an update never mixes old and new ones."""
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_performance_app(model: MeteredModel, metrics: MetricsStore) -> FastAPI:
    """A read-only site with the performance page and nothing else, safe to open to other computers."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    page = (ROOT / "static" / "performance.html").read_text(encoding="utf-8")
    page = re.sub(r'<a href="/[^>]*>[^<]*</a>', "", page)  # no links to pages that are not shared

    @app.get("/", response_class=HTMLResponse)
    @app.get("/performance", response_class=HTMLResponse)
    def performance_page():
        return page

    @app.get("/api/performance")
    def performance(hours: float = Query(24, ge=0)):
        data = performance_data(model, metrics, hours)
        for row in data["calls"]:  # error text can contain details of this computer
            row["error"] = row["error"] and "model error"
        return data

    @app.get("/static/{name}")
    def static_file(name: Literal["style.css", "theme.js", "common.js", "performance.js"]):
        return FileResponse(ROOT / "static" / name)

    _always_revalidate(app)
    return app


def create_app(db: SupportDB, model: ModelClient, metrics: MetricsStore | None = None,
               jobs: JobStore | None = None) -> FastAPI:
    metrics = metrics or MetricsStore()
    if not isinstance(model, MeteredModel):
        model = MeteredModel(model, metrics)
    app = FastAPI(title="Agent Harness POC")
    runs: dict[str, Run] = {}
    busy = threading.Lock()  # one run at a time: local inference uses the whole CPU
    job_store = jobs or JobStore()
    job_runner = JobRunner(job_store, db, model, busy)

    def snapshot(customer_id: str) -> dict:
        return {"orders": db.orders(customer_id), "refunds": db.refunds(customer_id), "notes": db.notes(customer_id)}

    def get_run(run_id: str) -> Run:
        if run_id not in runs:
            raise HTTPException(404, "No such run.")
        return runs[run_id]

    def work(run: Run, body: RunIn, customer: dict) -> None:
        before = snapshot(customer["id"])
        try:
            if body.mode == "bare":
                result = run_bare(body.request, customer, model, run.emit)
            else:
                result = AgentRun(
                    db, customer, model, run.emit, run.ask_human, Switches(**body.switches.model_dump()),
                    "issue_refund" if body.fail_refund_once else None, lambda: run.cancelled,
                ).run(body.request)
        except Exception as exc:  # the browser must always learn that the run ended
            result = RunResult("error", f"Unexpected error: {exc}")
        finally:
            busy.release()
        run.finish(event(HARNESS, "done", f"Run {result.status}", status=result.status, text=result.text,
                         refunds=result.refunds, before=before, after=snapshot(customer["id"])))

    @app.get("/api/state")
    def state():
        return {"model": model.name, "customers": [{**c, **snapshot(c["id"])} for c in db.customers()]}

    @app.post("/api/reset")
    def reset():
        if not busy.acquire(blocking=False):
            raise HTTPException(409, "Wait for the current run to finish.")
        try:
            db.reset()
        finally:
            busy.release()
        return {"ok": True}

    @app.post("/api/runs")
    def start(body: RunIn):
        customer = db.customer(body.customer_id)
        if customer is None:
            raise HTTPException(404, "No such customer.")
        if not busy.acquire(blocking=False):
            raise HTTPException(409, "The long job is using the model. Pause it first." if job_runner.working
                                else "A run is already in progress.")
        run = Run()
        while len(runs) >= 50:
            runs.pop(next(iter(runs)))
        runs[run.id] = run
        threading.Thread(target=work, args=(run, body, customer), daemon=True).start()
        return {"id": run.id}

    @app.get("/api/runs/{run_id}/events")
    def events(run_id: str):
        return StreamingResponse(get_run(run_id).stream(), media_type="text/event-stream")

    @app.post("/api/runs/{run_id}/approval")
    def approval(run_id: str, body: ApprovalIn):
        if not get_run(run_id).decide(body.approved):
            raise HTTPException(409, "This run is not waiting for approval.")
        return {"ok": True}

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str):
        get_run(run_id).cancel()
        return {"ok": True}

    @app.get("/api/job")
    def job_state():
        return {"job": job_store.job(), "tasks": job_store.tasks(), "working": job_runner.working,
                "total": len(REFUND_REQUESTS), "next_size": len(job_runner.remaining(REFUND_REQUESTS)[:BATCH_SIZE]),
                "blocked": job_runner.check_finished()}

    @app.post("/api/job/start")
    def job_start():
        if not job_runner.start(REFUND_REQUESTS[:BATCH_SIZE]):
            raise HTTPException(409, "There is already a job. Clear it first.")
        return {"ok": True}

    @app.post("/api/job/next")
    def job_next():
        problem = job_runner.next_batch(REFUND_REQUESTS, BATCH_SIZE)
        if problem:
            raise HTTPException(409, problem)
        return {"ok": True}

    @app.post("/api/job/pause")
    def job_pause():
        job_runner.pause()
        return {"ok": True}

    @app.post("/api/job/resume")
    def job_resume():
        job_runner.resume()
        return {"ok": True}

    @app.post("/api/job/tasks/{task_id}/decision")
    def job_decision(task_id: int, body: ApprovalIn):
        if not job_runner.decide(task_id, body.approved):
            raise HTTPException(409, "This request is not waiting for approval.")
        return {"ok": True}

    @app.post("/api/job/reset")
    def job_reset():
        if not busy.acquire(blocking=False):
            raise HTTPException(409, "The model is working. Pause the job and wait for the current request to finish.")
        try:
            job_store.clear()
            db.reset()
        finally:
            busy.release()
        return {"ok": True}

    @app.get("/job")
    def job_page():
        return FileResponse(ROOT / "static" / "job.html")

    @app.get("/api/performance")
    def performance(hours: float = Query(24, ge=0)):
        return performance_data(model, metrics, hours)

    @app.get("/performance")
    def performance_page():
        return FileResponse(ROOT / "static" / "performance.html")

    @app.get("/")
    def index():
        return FileResponse(ROOT / "static" / "index.html")

    _always_revalidate(app)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    return app


def share_performance(app: FastAPI, host: str, port: int) -> bool:
    """Serve the performance page to other computers in the background. False when it could not start."""
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while thread.is_alive() and not server.started:
        time.sleep(0.05)
    return server.started


def claim_port(port: int) -> socket.socket | None:
    """Take the port first, so a second copy of the app stops before it touches the saved job."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", port))  # localhost only: the app has no login
    except OSError:
        listener.close()
        return None
    return listener


def main() -> None:
    import uvicorn
    port = int(os.environ.get("HARNESS_PORT", "8000"))
    listener = claim_port(port)
    if listener is None:
        raise SystemExit(f"Port {port} is in use. The app may already be running: http://127.0.0.1:{port}")
    db = SupportDB(ROOT.parent / "data" / "support.db")
    metrics = MetricsStore(ROOT.parent / "data" / "metrics.db")
    model = MeteredModel(OllamaClient(), metrics)
    if os.environ.get("HARNESS_SHARE_PERFORMANCE") == "1":
        share_port = int(os.environ.get("HARNESS_SHARE_PORT", "8001"))
        if share_performance(create_performance_app(model, metrics), "0.0.0.0", share_port):
            print(f"Performance page for other computers: http://{socket.gethostbyname(socket.gethostname())}:{share_port}")
        else:
            print(f"The performance page could not be shared. Is port {share_port} already in use?")
    jobs = JobStore(ROOT.parent / "data" / "jobs.db")
    print(f"Open http://127.0.0.1:{port}  (Ctrl+C stops the app)")
    uvicorn.Server(uvicorn.Config(create_app(db, model, metrics, jobs))).run(sockets=[listener])


if __name__ == "__main__":
    main()
