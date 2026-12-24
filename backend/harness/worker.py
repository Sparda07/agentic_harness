"""Job Worker: claims tasks lane by lane, runs their tool handlers and records what happened.

Run it as its own process:  python -m harness.worker
One thread per lane slot (llm 1, cpu 1, net 2, light 2), each with its own database connection.
A separate heartbeat thread extends the lease of every running task every 15 s, so a killed worker's
tasks go back to the queue when their lease runs out.
"""
from __future__ import annotations

import os
import socket
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from harness import db, events, filestore, orchestrator, queue, secrets
from harness.core.guardrails import Guardrails
from harness.core.registry import ConfigError, RecipeError, TaskContext, UnknownTool, handler, load, load_recipe
from harness.errors import HarnessError, ModelUnavailable

# Importing the tool modules registers their handlers.
from harness.tools import image as _image_tools  # noqa: F401
from harness.tools import plan as _plan_tools  # noqa: F401
from harness.tools import qc as _qc_tools  # noqa: F401

LANE_ORDER = ("llm", "cpu", "net", "light")
POLL_S = 1.0


@dataclass
class Services:
    gateway: Any
    context: Any
    renderer: Any
    router_factory: Callable[[Any, dict, Guardrails], Any]


def default_services(conn) -> Services:
    from harness.core.context import ContextManager
    from harness.core.gateway import ModelGateway
    from harness.providers.cloudflare import CloudflareAdapter
    from harness.providers.hf import HuggingFaceAdapter, LocalCPUGenerator
    from harness.providers.router import Router
    from harness.providers.template_bg import TemplateBackground
    from harness.render.renderer import Renderer

    adapters = {a.name: a for a in (CloudflareAdapter(), HuggingFaceAdapter(), LocalCPUGenerator(), TemplateBackground())}

    def router_factory(c, snapshot, guard):
        return Router(c, load(c).get("image.background"), guard, adapters, snapshot)

    return Services(gateway=ModelGateway(conn), context=ContextManager(), renderer=Renderer(),
                    router_factory=router_factory)


class Worker:
    def __init__(self, conn, services: Services, worker_id: str | None = None,
                 clock: Callable[[], datetime] | None = None):
        self.conn = conn
        self.services = services
        self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}-{threading.get_ident()}"
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.current: str | None = None
        self._plan_last = load_recipe(orchestrator.RECIPE)["plan"][-1]

    # Loop --------------------------------------------------------------
    def run_once(self, lanes=LANE_ORDER) -> bool:
        queue.requeue_expired(self.conn, now=self.clock())
        for lane in lanes:
            task = queue.claim(self.conn, lane, self.worker_id, now=self.clock())
            if task:
                self.execute(task)
                return True
        return False

    def run_until_idle(self, max_steps: int | None = None) -> int:
        steps = 0
        while (max_steps is None or steps < max_steps) and self.run_once():
            steps += 1
        return steps

    # One task ----------------------------------------------------------
    def execute(self, task: dict) -> None:
        conn, tid, job_id = self.conn, task["id"], task["job_id"]
        job = conn.execute("SELECT * FROM job WHERE id=?", (job_id,)).fetchone()
        if job["cancel_requested"]:
            queue.finish_cancel(conn, tid)
            orchestrator.refresh(conn, job_id)
            return
        total = conn.execute("SELECT COUNT(*) FROM task WHERE job_id=?", (job_id,)).fetchone()[0]
        used = conn.execute("UPDATE job SET steps_used=steps_used+1 WHERE id=? RETURNING steps_used",
                            (job_id,)).fetchone()[0]
        if used > 2 * total:
            conn.execute("UPDATE job SET needs='step_limit' WHERE id=?", (job_id,))
            self._failed(task, f"step limit reached: {2 * total} steps for {total} tasks", "step_limit")
            return

        registry = load(conn)
        spec = registry.get(task["type"])
        snapshot = db.loads(job["brand_snapshot"]) or {}
        guard = Guardrails(conn, snapshot)
        check = guard.check_tool(spec, None, task["input"], {})
        if not check.ok:
            guard.record(job_id, [check], "tool", task_id=tid, deliverable_id=task["deliverable_id"])
            self._failed(task, f"blocked by guardrail {check.rule}: {check.evidence}", "blocked")
            return

        ctx = TaskContext(
            conn=conn, job_id=job_id, task_id=tid, deliverable_id=task["deliverable_id"], brand_snapshot=snapshot,
            task_dir=filestore.task_dir(job_id, tid), spec=spec,
            cancelled=lambda: queue.is_cancelled(conn, job_id),
            emit=lambda type, data: events.emit(conn, job_id, type, data),
            extra={"gateway": self.services.gateway, "context": self.services.context, "guardrails": guard,
                   "router": self.services.router_factory(conn, snapshot, guard),
                   "renderer": self.services.renderer,
                   "regenerate": lambda did: orchestrator.add_chain(conn, job_id, did)})
        events.emit(conn, job_id, "task_started", {"task_id": tid, "type": task["type"],
                                                   "deliverable_id": task["deliverable_id"],
                                                   "attempt": task["attempts"]})
        self.current = tid
        try:
            output = handler(task["type"])(ctx, task["input"])
        except ModelUnavailable as e:
            queue.wait(conn, tid, e.reason)
            conn.execute("UPDATE job SET steps_used=MAX(steps_used-1,0) WHERE id=?", (job_id,))
            events.emit(conn, job_id, "task_waiting", {"task_id": tid, "type": task["type"], "reason": e.reason,
                                                       "fix_command": e.fix_command})
            orchestrator.refresh(conn, job_id)
            return
        except HarnessError as e:
            self._failed(task, str(e), e.kind)
            return
        except Exception as e:  # noqa: BLE001  a bug or an unexpected failure: the task fails, the worker lives
            if queue.is_cancelled(conn, job_id):
                queue.finish_cancel(conn, tid)
                orchestrator.refresh(conn, job_id)
            else:
                self._failed(task, f"{type(e).__name__}: {e}", "error")
            return
        finally:
            self.current = None

        if queue.is_cancelled(conn, job_id):
            queue.finish_cancel(conn, tid)
        else:
            queue.succeed(conn, tid, output)
            if task.get("error"):
                conn.execute("UPDATE job SET needs=NULL WHERE id=? AND needs=?", (job_id, task["error"]))
            events.emit(conn, job_id, "task_succeeded", {"task_id": tid, "type": task["type"],
                                                         "deliverable_id": task["deliverable_id"]})
            if task["type"] == self._plan_last:
                orchestrator.expand(conn, job_id, output, force=bool(task["input"].get("regenerate")))
        orchestrator.refresh(conn, job_id)

    def _failed(self, task: dict, error: str, kind: str) -> None:
        conn, job_id = self.conn, task["job_id"]
        error = secrets.redact(error)
        result = queue.fail(conn, task["id"], error, kind, now=self.clock())
        events.emit(conn, job_id, "task_failed", {"task_id": task["id"], "type": task["type"],
                                                  "deliverable_id": task["deliverable_id"], "error": error,
                                                  "kind": kind, "will_retry": result == "retry_wait"})
        if result == "failed" and task["deliverable_id"]:
            orchestrator.fail_deliverable(conn, task["deliverable_id"], error)
        orchestrator.refresh(conn, job_id)


# The worker process --------------------------------------------------------
def check_config(conn) -> None:
    """Raises ConfigError, RecipeError or UnknownTool when the tool setup cannot run a job."""
    registry = load(conn)
    recipe = load_recipe(orchestrator.RECIPE)
    steps = recipe["plan"] + recipe["per_deliverable"]
    registry.validate_recipe(steps)
    for step in steps:
        handler(step)


def mark_alive(conn) -> None:
    """The Management Console shows the worker as running while this stays fresh."""
    conn.execute("INSERT INTO setting(key, value, changed_by, changed_at) VALUES ('worker.last_seen', ?, 'worker', ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value, changed_at=excluded.changed_at",
                 (db.dumps(os.getpid()), db.now()))


def serve(services_factory: Callable = default_services, stop: threading.Event | None = None,
          poll_s: float = POLL_S) -> None:
    stop = stop or threading.Event()
    workers: list[Worker] = []
    lock = threading.Lock()

    def lane_loop(lane: str, slot: int) -> None:
        conn = db.connect()
        w = Worker(conn, services_factory(conn), worker_id=f"{socket.gethostname()}-{os.getpid()}-{lane}{slot}")
        with lock:
            workers.append(w)
        while not stop.is_set():
            try:
                ran = w.run_once(lanes=(lane,))
            except Exception as e:  # noqa: BLE001  keep the lane alive; the task's lease will expire
                print(f"[worker {lane}{slot}] {type(e).__name__}: {secrets.redact(str(e))}", file=sys.stderr)
                ran = False
            if not ran:
                stop.wait(poll_s)

    def heartbeats() -> None:
        conn = db.connect()
        mark_alive(conn)
        while not stop.wait(queue.HEARTBEAT_S):
            mark_alive(conn)
            with lock:
                running = [w.current for w in workers if w.current]
            for tid in running:
                queue.heartbeat(conn, tid)

    threads = [threading.Thread(target=heartbeats, name="heartbeat", daemon=True)]
    for lane, cap in queue.LANE_CAPS.items():
        threads += [threading.Thread(target=lane_loop, args=(lane, i), name=f"lane-{lane}{i}", daemon=True)
                    for i in range(cap)]
    for t in threads:
        t.start()
    try:
        while not stop.wait(1.0):
            pass
    except KeyboardInterrupt:
        stop.set()


def main() -> int:
    conn = db.connect()
    db.migrate(conn)
    try:
        check_config(conn)
    except (ConfigError, RecipeError, UnknownTool) as e:
        print(f"Worker not started: the tool setup is invalid: {e}", file=sys.stderr)
        print("Fix config/tools.yaml or the tool settings in the Management Console, then start the worker again.",
              file=sys.stderr)
        return 2
    from harness.core.gateway import ModelGateway
    gw = ModelGateway(conn)
    health, hosted = gw.health("planner"), gw.hosted_ready("planner")
    print("Worker ready. Lanes: " + ", ".join(f"{k} x{v}" for k, v in queue.LANE_CAPS.items()))
    print("Hosted planner: " + ("ready" if hosted.ok else f"not used ({hosted.reason})"))
    print("Local planner: " + ("ready" if health.ok else f"NOT READY ({health.reason}). Fix: {health.fix_command}"))
    conn.close()
    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
