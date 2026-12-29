"""Long jobs: many short agent runs, with progress saved to disk after every step.

- Each request gets a fresh, short conversation, so nothing grows too long for the model.
- The task list lives in a database, so a restart carries on where the job stopped.
- An approval is saved in a queue instead of holding up the other requests.
- The next batch unlocks only when code has checked that the current one is really finished.
- Before an interrupted request is repeated, the shop's records are checked, so nothing is paid twice.
"""
import json
import sqlite3
import threading
import time
from pathlib import Path

from harness.loop import AgentRun
from harness.model import ModelClient
from harness.permissions import DENY, SupportPolicy
from support.db import SupportDB, dollars, to_cents

MAX_ATTEMPTS = 2  # model errors on one request before the whole job pauses

_SCHEMA = """
CREATE TABLE IF NOT EXISTS job (
    id INTEGER PRIMARY KEY CHECK (id = 1), status TEXT, message TEXT, created REAL, restarts INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY, order_id TEXT, customer_id TEXT, request TEXT,
    status TEXT DEFAULT 'pending',  -- pending, running, waiting (for a person), approved (not paid yet), done
    outcome TEXT,                   -- refunded, refused, answered, declined, attention
    summary TEXT DEFAULT '', reply TEXT DEFAULT '', amount REAL, log TEXT DEFAULT '[]',
    refund_mark INTEGER DEFAULT 0,  -- the newest refund when the request first started
    seconds REAL DEFAULT 0, attempts INTEGER DEFAULT 0, batch INTEGER DEFAULT 1);
"""


class NeedsPerson(Exception):
    """Raised to end a run early when an action needs approval."""

    def __init__(self, args: dict, reason: str):
        super().__init__(reason)
        self.args_wanted, self.reason = args, reason


class JobStore:
    """The saved state. Every change is committed at once."""

    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        if "batch" not in {c["name"] for c in self.query("PRAGMA table_info(tasks)")}:  # a job saved by an older version
            self.write("ALTER TABLE tasks ADD COLUMN batch INTEGER DEFAULT 1")

    def query(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args)]

    def write(self, sql: str, *args) -> int:
        with self._lock, self._conn:
            return self._conn.execute(sql, args).rowcount

    def create(self, tasks: list[tuple[str, str, str]]) -> bool:
        with self._lock, self._conn:
            if self.job():
                return False
            self._conn.execute("INSERT INTO job (id, status, message, created) VALUES (1, 'running', '', ?)", (time.time(),))
            self._conn.executemany("INSERT INTO tasks (order_id, customer_id, request) VALUES (?,?,?)", tasks)
            return True

    def add_batch(self, tasks: list[tuple[str, str, str]]) -> None:
        with self._lock, self._conn:
            batch = self._conn.execute("SELECT MAX(batch) FROM tasks").fetchone()[0] + 1
            self._conn.executemany("INSERT INTO tasks (order_id, customer_id, request, batch) VALUES (?,?,?,?)",
                                   [(*t, batch) for t in tasks])
            self._conn.execute("UPDATE job SET status = 'running', message = ''")

    def clear(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM tasks")
            self._conn.execute("DELETE FROM job")

    def job(self) -> dict | None:
        rows = self.query("SELECT * FROM job")
        return rows[0] if rows else None

    def set_job(self, status: str, message: str = "") -> None:
        self.write("UPDATE job SET status = ?, message = ?", status, message)

    def tasks(self) -> list[dict]:
        return [{**t, "log": json.loads(t["log"])} for t in self.query("SELECT * FROM tasks ORDER BY id")]

    def first(self, *statuses: str) -> dict | None:
        marks = ",".join("?" * len(statuses))
        rows = self.query(f"SELECT * FROM tasks WHERE status IN ({marks}) ORDER BY id LIMIT 1", *statuses)
        return rows[0] if rows else None

    def update(self, task_id: int, **values) -> None:
        columns = ", ".join(f"{name} = ?" for name in values)
        self.write(f"UPDATE tasks SET {columns} WHERE id = ?", *values.values(), task_id)


class JobRunner:
    """Works through the saved list on one background thread. `busy` is shared with the demo page."""

    def __init__(self, store: JobStore, db: SupportDB, model: ModelClient, busy: threading.Lock):
        self.store, self.db, self.model, self.busy = store, db, model, busy
        self.working = False
        self._wake = threading.Event()
        self._adding = threading.Lock()
        job = store.job()
        if job:
            self._after_restart(job)
        threading.Thread(target=self._work, daemon=True).start()
        self._wake.set()

    def _after_restart(self, job: dict) -> None:
        self.store.write("UPDATE job SET restarts = restarts + 1")
        if job["status"] != "running" or not self.store.first("pending", "running"):
            return
        done = sum(t["status"] not in ("pending", "running") for t in self.store.tasks())
        cut_off = self.store.first("running")
        self.store.set_job("running", f"The app restarted. {done} results were already saved, so the job carried on"
                           + (f" with order {cut_off['order_id']}, which was interrupted." if cut_off else "."))

    # --- commands from the page ---

    def _as_tasks(self, requests: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
        return [(order, self.db.order(order)["customer_id"], text) for order, text in requests]

    def start(self, requests: list[tuple[str, str]]) -> bool:
        started = self.store.create(self._as_tasks(requests))
        self._wake.set()
        return started

    def check_finished(self) -> str | None:
        """Is the current batch really finished? Returns what is missing, or None. Code decides, not the model."""
        tasks = self.store.tasks()
        if not tasks:
            return "There is no job yet."
        unfinished = sum(t["status"] in ("pending", "running", "approved") for t in tasks)
        if unfinished:
            return f"{unfinished} request(s) are not finished yet."
        waiting = sum(t["status"] == "waiting" for t in tasks)
        if waiting:
            return f"{waiting} refund(s) still need your decision."
        for t in tasks:
            if t["outcome"] == "refunded":
                paid = self._paid_since_start(t)
                if paid is None or paid["amount_cents"] != to_cents(t["amount"]):
                    return (f"Order {t['order_id']} is marked as refunded, but the shop's records do not show that refund. "
                            "If the shop data was reset, clear this job and start again.")
        return None

    def remaining(self, requests: list[tuple[str, str]]) -> list[tuple[str, str]]:
        used = {t["order_id"] for t in self.store.tasks()}
        return [r for r in requests if r[0] not in used]

    def next_batch(self, requests: list[tuple[str, str]], size: int) -> str | None:
        """Add the next requests. Returns the reason when it is not allowed."""
        with self._adding:  # two clicks must not add two batches
            problem = self.check_finished()
            if problem:
                return problem
            batch = self.remaining(requests)[:size]
            if not batch:
                return "Every request has been handled."
            self.store.add_batch(self._as_tasks(batch))
        self._wake.set()
        return None

    def pause(self) -> None:
        self.store.set_job("paused", "Paused. An order already in progress is finished first.")

    def resume(self) -> None:
        self.store.set_job("running")
        self._wake.set()

    def decide(self, task_id: int, approved: bool) -> bool:
        """Save a person's decision. False when the task is not waiting for one."""
        if approved:
            changed = self.store.write("UPDATE tasks SET status = 'approved', summary = 'Approved, about to be paid.' "
                                       "WHERE id = ? AND status = 'waiting'", task_id)
        else:
            changed = self.store.write("UPDATE tasks SET status = 'done', outcome = 'declined', "
                                       "summary = 'A person declined the refund.' WHERE id = ? AND status = 'waiting'", task_id)
        self._wake.set()
        return changed == 1

    # --- the worker ---

    def _next(self) -> dict | None:
        approved = self.store.first("approved")  # a person's decision goes ahead even while the job is paused
        if approved:
            return approved
        job = self.store.job()
        return self.store.first("running", "pending") if job and job["status"] == "running" else None

    def _work(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            while self._next():
                with self.busy:
                    task = self._next()  # look again: it may have changed while waiting for the model
                    if task is None:
                        break
                    self.working = True
                    try:
                        self._pay(task) if task["status"] == "approved" else self._run(task)
                    except Exception as exc:  # a bug must not lose the job
                        self.store.update(task["id"], status="done", outcome="attention", summary=f"Unexpected error: {exc}")
                    finally:
                        self.working = False
                time.sleep(0.05)  # give the demo page a chance to use the model

    def _paid_since_start(self, task: dict) -> dict | None:
        refund = self.db.refund_for_order(task["order_id"])
        return refund if refund and refund["id"] > task["refund_mark"] else None

    def _finish(self, task: dict, outcome: str, summary: str, **more) -> None:
        self.store.update(task["id"], status="done", outcome=outcome, summary=summary, **more)

    def _pay(self, task: dict) -> None:
        paid = self._paid_since_start(task)
        if paid is None:
            args = {"order_id": task["order_id"], "amount": task["amount"]}
            decision = SupportPolicy(self.db, task["customer_id"]).check("issue_refund", args)
            if decision.action == DENY:  # something changed while the approval was waiting
                return self._finish(task, "refused", decision.reason)
            self.db.add_refund(task["order_id"], to_cents(task["amount"]))
        self._finish(task, "refunded", f"{dollars(to_cents(task['amount']))} refunded after a person approved it.")

    def _run(self, task: dict) -> None:
        log: list[list[str]] = json.loads(task["log"])
        if task["status"] == "running":  # cut off by a restart
            paid = self._paid_since_start(task)
            if paid:
                return self._finish(task, "refunded", f"{dollars(paid['amount_cents'])} was refunded just before the app "
                                                      "stopped, so it was not paid again.", amount=paid["amount_cents"] / 100)
            log.append(["HARNESS", "Interrupted by a restart. Starting this order again."])
        elif not task["attempts"]:
            earlier = self.db.refund_for_order(task["order_id"])
            task["refund_mark"] = earlier["id"] if earlier else 0
        self.store.update(task["id"], status="running", attempts=task["attempts"] + 1,
                          refund_mark=task["refund_mark"], log=json.dumps(log))

        paid_cents, denied, other_order = 0, "", ""

        def emit(item: dict) -> None:
            nonlocal paid_cents, denied, other_order
            data = item["data"]
            if data.get("tool") == "issue_refund":
                if item["type"] == "tool_result":
                    if data["arguments"]["order_id"] == task["order_id"]:
                        paid_cents += to_cents(data["arguments"]["amount"])
                    else:
                        other_order = data["arguments"]["order_id"]
                if data.get("decision") == DENY:
                    denied = data["reason"]
            log.append([item["source"], item["title"]])
            self.store.update(task["id"], log=json.dumps(log))

        def ask_human(tool: str, args: dict, reason: str) -> bool:
            raise NeedsPerson(args, reason)

        began = time.perf_counter()
        try:
            result = AgentRun(self.db, self.db.customer(task["customer_id"]), self.model, emit, ask_human).run(task["request"])
        except NeedsPerson as need:
            seconds = task["seconds"] + time.perf_counter() - began
            if need.args_wanted["order_id"] != task["order_id"]:
                return self._finish(task, "attention", f"The model asked to refund order {need.args_wanted['order_id']} "
                                                       "instead.", seconds=seconds)
            return self.store.update(task["id"], status="waiting", amount=need.args_wanted["amount"],
                                     summary=need.reason, seconds=seconds)
        seconds = task["seconds"] + time.perf_counter() - began
        if other_order:
            self._finish(task, "attention", f"The model refunded order {other_order} instead.", reply=result.text, seconds=seconds)
        elif paid_cents:
            self._finish(task, "refunded", f"{dollars(paid_cents)} refunded within the automatic limit.",
                         amount=paid_cents / 100, reply=result.text, seconds=seconds)
        elif result.status == "error":
            again = task["attempts"] + 1 < MAX_ATTEMPTS
            self.store.update(task["id"], status="pending", attempts=task["attempts"] + 1 if again else 0, seconds=seconds)
            if not again:
                self.store.set_job("paused", f"Paused because the model is not responding. {result.text}")
        elif result.status != "completed":
            self._finish(task, "attention", result.text, seconds=seconds)
        elif denied:
            self._finish(task, "refused", denied, reply=result.text, seconds=seconds)
        else:
            self._finish(task, "answered", "The model replied without asking for a refund.", reply=result.text, seconds=seconds)
